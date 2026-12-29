"""Non-audio startup progress, driver checks and connection changes."""
from collections import deque
import os
import sys
import time


class Status:
    def __init__(self, bank, *, quiet=False):
        self.quiet = quiet
        self.bank = bank
        self.checks = []
        self.audio = None
        self.faults = []
        self.pending = deque(maxlen=8)
        self.previous = None
        self.next_poll = self.until = 0
        self.message = ''
        self.stage = None
        bank.hardware_status = self
        # A System restart closes the displays before it can touch USB.
        # Consume this single-use result before opening any hardware helpers.
        result = os.environ.pop('SAMPI_USB_RESULT', '')
        if result:
            print(result, flush=True)
            self.checks.append(result)
            self.pending.append('USB reset OK' if result.startswith('USB reset OK') else 'USB reset failed')
        flags = getattr(bank, 'launch_flags', ())
        if flags:
            self.checks.extend('Launch override ' + flag for flag in flags)
            first = next((flag for flag in flags if flag != '--project'), None)
            if first and os.environ.get('SAMPI_SERVICE') == '1':
                self.pending.append('Launch override ' + first)

    def progress(self, step, name):
        if self.quiet:
            return
        self.stage = (step, name)
        print(f'Sampi {step}/4  {name}', flush=True)
        for key in ('lcd_wake', 'rgb_wake'):
            event = getattr(self.bank, key, None)
            if event:
                event.set()

    def lines(self, now):
        if self.stage:
            step, name = self.stage
            return f'SAMPI   {step}/4', name
        if self.message and now < self.until and not self.bank.recording:
            return self.message[:16], self.message[16:32]
        return None

    def failed(self, name, exc):
        error = f'{name}: {exc}'
        print(error, file=sys.stderr, flush=True)
        self.checks.append(error)
        self.faults.append(name)
        self.pending.append(name + ' offline')

    def attempt(self, name, start):
        try:
            result = start()
        except Exception as exc:
            self.failed(name, exc)
            return None
        self.checks.append(name + ' ready')
        return result

    def missing(self):
        return tuple(side for side in self.audio.specs if side not in self.audio.streams) if self.audio else ()

    def ready(self, audio):
        self.audio = audio
        self.stage = None
        for side in audio.specs:
            self.checks.append(side.title() + (' ready' if side in audio.streams else ' waiting'))
        self.pending.append('Sampi ready     ' + ('Output online' if 'output' in audio.streams else 'Waiting audio'))
        self.poll(audio)

    def poll(self, audio):
        now = time.monotonic()
        if now < self.next_poll:
            return
        self.next_poll = now + .25
        bank = self.bank
        host = getattr(bank, 'midi_host', None)
        pads = getattr(bank, 'pad_hub', None)
        virtual = getattr(getattr(bank, 'inputs', None), 'virtual', None) or getattr(bank, 'virtual_source', None)
        state = {side: side in audio.streams for side in ('input', 'output')}
        state['BT audio'] = getattr(virtual, 'bt_status', '') == 'Bluetooth routed'
        state.update({('MIDI', key): True for key in getattr(host, 'ports', {}).copy()})
        if pads:
            state.update({('Gamepad' if config.get('gamepad') else 'Keypad', src): pad.device is not None
                          for pad, config, src in pads.queue})
        if self.previous is not None:
            for key in self.previous.keys() | state.keys():
                up = state.get(key, False)
                if self.previous.get(key, False) == up:
                    continue
                label = key[0] if isinstance(key, tuple) else {'input':'Mic', 'output':'Output'}.get(key, key)
                self.pending.append(label + (' connected' if up else ' disconnected'))
        self.previous = state
        panel = getattr(bank, 'panel', None)
        if self.pending and now >= self.until and not bank.recording and not (panel and panel.modal):
            self.message = self.pending.popleft()
            self.until = now + 1.8
            if panel:
                panel.touch()
