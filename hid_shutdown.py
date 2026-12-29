"""Save and power off from four mapped keys on one physical keyboard."""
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

    def start(self, src, config, now):
        # LocalPad decodes a whole packet before handing over the first key.
        # Consume the whole combination so it cannot reset a strip control.
        for pad, _, source in getattr(self.hub, 'queue', ()):
            if source != src or len(pad.key_routes) < 4:
                continue
            mapping = self.hub.controls.keymap | config['keys']
            buttons = {mapping.get(pad.keys.get(code)): code
                       for code, routed in pad.key_routes.items()
                       if routed and pad.keys.get(code) not in pad.piano_down}
            if not calculator.NAVIGATE.keys() <= buttons.keys():
                continue
            self.reader = pad
            self.codes = {buttons[action] for action in calculator.NAVIGATE}
            self.names = {pad.keys[code] for code in self.codes}
            if not self.held():
                self.reader = None
                return False
            self.source, self.since = src, now
            self.check_at = now + .05
            self.until = 0
            self.countdown(HOLD_SECONDS)
            return True
        return False

    def countdown(self, remaining):
        seconds = ceil(remaining)
        self.show(Status('Save & shut down', f'{seconds}s  Lift to stop', seconds))

    def poll(self, event, now, *, blocked=False):
        if self.requested:
            return True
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
            if (isinstance(key, str) and isinstance(src, str) and src.startswith('pad:') and not config.get('gamepad')
                    and config['keys'].get(key, self.hub.controls.keymap.get(key)) in calculator.NAVIGATE):
                return self.start(src, config, now)
        return False

    def begin_save(self, now):
        self.source = self.reader = None
        try:
            save = pi_power.Save.capture(self.bank)
        except ValueError as exc:
            self.cancel(now, str(exc))
            return
        self.show(Status('Saving bank', 'Please wait'))
        self.ready_at = now + .3
        try:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi shutdown')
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
            self.show(Status('Bank saved', 'Shutting down'))
            pi_power.request('poweroff', saved)
            self.requested = True
        except Exception as exc:
            print('Shutdown cancelled:', exc, file=sys.stderr, flush=True)
            reason = str(exc).split('.')[0] if isinstance(exc, ValueError) else 'Save failed'
            self.cancel(now, reason)
