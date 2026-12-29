"""Save and request a Pi power action from one physical keyboard."""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
import sys
from typing import NamedTuple

import calculator
import pi_power


HOLD_SECONDS = 3


class Status(NamedTuple):
    title: str
    detail: str
    seconds: int = 0


class Hold:
    """Track real evdev state, never infer a power request from key repeat."""
    def __init__(self, hub):
        self.hub = hub
        self.bank = hub.controls.bank
        self.source = self.reader = self.job = None
        self.until = self.check_at = 0
        self.requested = False
        self.undo = {}  # One possible Undo tap per physical input.

    @property
    def active(self):
        return bool(self.source or self.job or self.until or self.requested or self.undo)

    def show(self, status):
        b = self.bank
        if status == getattr(b, 'power_notice', None):
            return
        b.power_notice = status
        panel = getattr(b, 'panel', None)
        if panel:
            panel.touch()
            panel.poll()
        if status and getattr(self.hub.controls, 'headless', False):
            print(status.title, '|', status.detail, flush=True)

    def cancel(self, now, reason='Cancelled'):
        self.source = self.reader = None
        self.until = now + 2
        self.show(Status(reason[:16], 'Pi stays on'))

    def disconnect(self, source, now):
        self.undo.pop(source, None)
        if self.source == source:
            self.cancel(now, 'HID disconnected')

    def held(self):
        reader = self.reader
        if reader.device is None or any(calculator.KeyUp(name) in reader.pending for name in self.names):
            return False
        try:
            return self.codes.issubset(reader.device.active_keys())
        except (AttributeError, OSError, TypeError, ValueError):
            return False

    def press(self, key, config, src, now):
        action = config['keys'].get(key, self.hub.controls.keymap.get(key))
        directions = action in calculator.NAVIGATE
        if not directions and action not in (*calculator.REBOOT_ACTIONS, 'Undo latest'):
            return False
        for pad, _, source in getattr(self.hub, 'queue', ()):
            if source != src or pad is None:
                continue
            if directions:
                # Decode all four together before Up + Down can reset a control.
                if len(pad.key_routes) < len(calculator.NAVIGATE):
                    return False
                mapping = self.hub.controls.keymap | config['keys']
                return self.start(pad, src, now, mapping, calculator.NAVIGATE, 'poweroff')
            if key not in pad.reboot_keys:
                return False
            # Copy and Paste are already modifiers. If Undo arrives first,
            # keep it inert until release. An overlapping press cancels the tap.
            self.undo.pop(src, None)
            undo = pad.reboot_keys[key] == 'Undo'
            if undo and not any(s == src for s, _ in self.bank.clipboard_holds):
                self.undo[src] = (key, action, self.bank.project, self.bank.version)
            # LocalPad can decode a whole chord at once. Wait for the last
            # down so no queued Undo can leak through after a cancellation.
            if (not any(k in pad.reboot_keys for k in pad.pending) and
                    self.start(pad, src, now, pad.reboot_keys, calculator.REBOOT_ACTIONS, 'reboot')):
                for name in self.names:
                    self.bank.clipboard_holds.pop((src, name), None)
                return True
            return undo
        return False

    def start(self, pad, src, now, mapping, actions, command):
        buttons = {mapping.get(pad.keys.get(code)): code
                   for code, routed in pad.key_routes.items()
                   if routed and pad.keys.get(code) not in pad.piano_down}
        if not all(action in buttons for action in actions):
            return False
        self.reader = pad
        self.codes = {buttons[action] for action in actions}
        self.names = {pad.keys[code] for code in self.codes}
        if not self.held():
            self.reader = None
            return False
        self.source, self.since, self.command = src, now, command
        self.check_at = now + .05
        self.until = 0
        self.undo.clear()
        self.countdown(HOLD_SECONDS)
        return True

    def countdown(self, remaining):
        seconds = ceil(remaining)
        title = 'Save & reboot' if self.command == 'reboot' else 'Save & shut down'
        self.show(Status(title, f'{seconds}s  Lift to stop', seconds))

    def poll(self, event, now, *, blocked=False):
        if self.requested:
            return True
        if blocked:
            self.undo.clear()
        if self.until and now >= self.until:
            self.until = 0
            self.show(None)
        if self.job is not None:
            if self.job.done() and now >= self.ready_at:
                self.finish(now)
            return not event or not isinstance(event[0], calculator.KeyUp)
        if self.source:
            if blocked:
                self.cancel(now)
                return False
            if event:
                key, _, src = event
                if isinstance(key, calculator.KeyUp):
                    if src == self.source and key.key in self.names:
                        self.cancel(now)
                        return True
                    return False  # Never swallow an unrelated note release.
                if src != self.source or key not in self.names:
                    self.cancel(now)
                    return False
            remaining = self.since + HOLD_SECONDS - now
            if now >= self.check_at or remaining <= 0:
                if not self.held():
                    self.cancel(now)
                    return True
                self.check_at = now + .05
            if remaining > 0:
                self.countdown(remaining)
            else:
                self.begin_save(now)
            return True
        if event and not blocked:
            key, config, src = event
            if not isinstance(src, str) or not src.startswith('pad:') or config.get('gamepad'):
                return False
            if isinstance(key, calculator.KeyUp):
                pending = self.undo.get(src)
                if pending and key.key == pending[0]:
                    self.undo.pop(src)
                    action = config['keys'].get(key.key, self.hub.controls.keymap.get(key.key))
                    if pending[1:] == (action, self.bank.project, self.bank.version):
                        self.hub.dispatch((key.key, config, src))
                return False  # Still deliver the real release.
            if isinstance(key, str):
                return self.press(key, config, src, now)
        return False

    def begin_save(self, now):
        self.source = self.reader = None
        try:
            save = pi_power.Save.capture(self.bank)
        except ValueError as exc:
            self.cancel(now, str(exc))
            return
        self.show(Status('Saving project', 'Please wait'))
        self.ready_at = now + .3
        try:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi power')
            try:
                self.job = pool.submit(save.write)
            finally:
                pool.shutdown(wait=False)
        except (RuntimeError, OSError):
            self.cancel(now, 'Save failed')

    def finish(self, now):
        job, self.job = self.job, None
        try:
            saved = job.result()
            saved.verify()
            detail = 'Rebooting Pi' if self.command == 'reboot' else 'Shutting down'
            self.show(Status('Project saved', detail))
            pi_power.request(self.command, saved)
            self.requested = True
        except Exception as exc:
            print('Power request cancelled:', exc, file=sys.stderr, flush=True)
            reason = str(exc).split('.')[0] if isinstance(exc, ValueError) else 'Save failed'
            self.cancel(now, reason)
