"""System restart choices shared by the terminal and the four-button panel."""
from dataclasses import replace
from functools import partial
import subprocess

from panel_forms import Item
from runtime_config import busy, defer_restart
import usb_audio_reset as usb


def service(action, *args):
    """Only the separate sampi-config command controls the user's service."""
    try:
        result = subprocess.run(['systemctl', '--user', action, *args, 'sampi.service'],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                timeout=4 if action == 'show' else 30, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'Cannot {action} sampi.service. Check systemctl --user status sampi.') from exc
    return result.stdout.strip()


def service_pid():
    state = dict(line.split('=', 1) for line in service(
        'show', '-p', 'ActiveState', '-p', 'MainPID').splitlines() if '=' in line)
    pid = state.get('MainPID', '')
    if state.get('ActiveState') != 'active' or not pid.isdecimal() or int(pid) < 2:
        raise ValueError('Headless service inactive. Use All settings > System in the running sampler.')
    return int(pid)


def restart_service(pid, card):
    if service_pid() != pid:
        raise ValueError('Headless session changed. Select Restart Sampi again.')
    if card is None:
        service('restart')
        return 'Headless Sampi restarted.'
    usb.verify(card, running=True, owner_pid=pid)
    try:
        service('stop')
        # reset() rechecks the exact USB identity and requires all streams idle.
        result = usb.unattended(card)
    finally:
        # A timed-out stop may still complete in the service manager.
        service('start')
    return result


class RestartMenu:
    def __init__(self, form, session, *, panel=None):
        self.form, self.session = form, session
        self.panel = panel
        self.bank = session.runtime.bank if session else None
        self.base = len(form.stack)
        self.request = None

    def open(self):
        if self.session:
            self.options()
        else:
            self.form.worker('Checking Sampi', service_pid, self.options)

    def options(self, pid=None):
        self.pid = pid
        b = self.bank
        self.dirty = bool(b and not b.readonly and b.version != b.saved_version)
        self.source = (b.project, b.load_generation, b.version) if b else None
        later = self.session and self.session.restart
        hint = ('Stops playback and closes devices.' if b else
                'Headless service only. Save first. Unsaved recordings may be lost.')
        self.form.push('Restart Sampi?' if b else 'Restart headless?', lambda: [
            Item('Later' if later else 'Cancel', self.form.back, hint),
            Item('Save project + restart' if self.dirty else 'Restart now', self.accept, hint),
            Item('Reset USB + restart', self.scan, 'Choose one USB sound card')], kind='confirm')
        if later:
            self.form.page.on_back = partial(defer_restart, b)

    def check_bank(self):
        b = self.bank
        if b:
            if (b.project, b.load_generation, b.version) != self.source:
                raise ValueError('Project changed. Select Restart Sampi again.')
            if busy(b):
                raise ValueError('Finish recording and release the pedal before restarting.')

    def scan(self):
        self.check_bank()
        self.form.worker('USB audio', partial(usb.cards, owner_pid=self.pid), self.picker)

    def picker(self, devices):
        if len(self.form.stack) > self.base + 1:
            self.form.pop()
        def rows():
            # Keep the physical port visible even with identical card names.
            for card in sorted(devices, key=lambda c: c.state != 'Sampi'):
                yield Item(f'{card.port} {card.name} ({card.state})', partial(self.select, card),
                           f'Card {card.number}  {card.state}')
            yield Item('Refresh', self.scan, 'Rescan USB audio')
        self.form.push('USB audio' if devices else 'No USB audio', rows)

    def select(self, card):
        self.check_bank()
        card.check(running=True)
        usb.reset_command()
        hint = f'Disconnects {card.name} including its MIDI and buttons.'
        self.form.confirm(f'Reset {card.port}?', 'Save + reset + restart' if self.dirty else 'Reset + restart',
                          partial(self.accept, card), hint)

    def accept(self, card=None):
        self.form.page.index = 0
        self.check_bank()
        if not self.session:
            self.form.worker('Restarting Sampi', partial(restart_service, self.pid, card), self.report)
            return
        if card is not None or self.dirty:
            self.form.worker('Saving project' if self.dirty else 'Checking USB',
                             partial(self.prepare, card), self.finish)
        else:
            return self.finish(self.prepare(None))

    def prepare(self, card):
        if card is not None:
            usb.verify(card, running=True)
        self.check_bank()
        request = self.session.request_restart(self.dirty, usb_card=card)
        return replace(request, unattended_usb=True) if card else request

    def finish(self, request):
        self.request = request
        self.close()
        if self.panel is not None:
            self.panel.restart_request = request
            self.panel.notice('Restarting')
        return 'Restarting'

    def close(self):
        while len(self.form.stack) > self.base:
            self.form.pop()

    def report(self, result):
        self.close()
        self.form.message('Sampi restarted', result)
