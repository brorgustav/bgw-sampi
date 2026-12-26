"""Saved local controllers and fair polling for both sampler front ends."""
from collections import deque
import os

import calculator


def identity(path):
    return path.lower() if calculator.bluetooth_id(path) else os.path.realpath(path)


def profile(path, isolated=False):
    return dict(path=path, isolated=isolated, enabled=True, independent=False,
                name='', keys={})


def validate(primary, pads):
    seen = {identity(primary)} if primary else set()
    for pad in pads:
        template = profile('')
        if (not isinstance(pad, dict) or set(pad) != set(template)
                or any(type(pad[k]) is not type(v) for k, v in template.items())
                or not calculator.stable_device(pad['path'])
                or not pad['path'].isprintable()
                or len(pad['name']) > 32 or not pad['name'].isprintable()
                or any(k not in calculator.DEFAULTS or v not in calculator.ACTIONS
                       for k, v in pad['keys'].items())):
            raise ValueError('Invalid additional numpad settings')
        key = identity(pad['path'])
        if key in seen:
            raise ValueError('Numpad already configured')
        seen.add(key)


def select_primary(values, path, isolated=True):
    pads = [pad for pad in values['extra_pads']
            if identity(pad['path']) != identity(path)]
    validate(path, pads)
    values.update(keypad_device=path, exclusive_numpad=isolated,
                  calculator=True, extra_pads=pads)


def remember(values, path, enabled, isolated):
    primary = values['keypad_device']
    pads = list(values['extra_pads'])
    for n, pad in enumerate(pads):
        if identity(pad['path']) == identity(path):
            pads[n] = dict(pad, enabled=enabled, isolated=isolated)
            break
    else:
        if not primary or identity(primary) == identity(path):
            values.update(keypad_device=path, exclusive_numpad=isolated,
                          calculator=enabled or bool(pads and values['calculator']))
            return
        pads.append(dict(profile(path, isolated), enabled=enabled))
    validate(primary, pads)
    values.update(extra_pads=pads, calculator=enabled or values['calculator'])


class Hub:
    def __init__(self, controls, device, exclusive, extras):
        self.controls = controls
        self.queue = deque()
        self.slots = {}
        self.on_disconnect = None
        profiles = ([profile(device, exclusive)] if device else []) + list(extras)
        for p in profiles:
            if p['enabled']:
                pad = calculator.LocalPad(p['path'], p['isolated'])
                pad.auto_connect = True
                pad.releases = True
                self.queue.append((pad, p, 'pad:' + p['path']))
        if self.queue:
            controls.bank.pad_hub = self
        self.exclusive = any(pad.exclusive for pad, _, _ in self.queue)

    def poll(self):
        for _ in range(len(self.queue)):
            pad, config, source = self.queue[0]
            self.queue.rotate(-1)
            opened = pad.device is not None
            key = pad.poll()
            if opened and pad.device is None:
                self.controls.bank.disconnect(source)
                if self.on_disconnect:
                    self.on_disconnect(source)
            if key is not None:
                return key, config, source

    def status(self):
        if len(self.queue) == 1:
            return self.queue[0][0].status
        count = sum(p.device is not None for p, _, _ in self.queue)
        return f'Pads {count}/{len(self.queue)}'

    def dispatch(self, event, *, fine=False):
        key, config, source = event
        c = self.controls
        if isinstance(key, calculator.KeyUp):
            c.bank.record_button.release(c.bank, (source, key.key))
            c.bank.release_gate((source, key.key))
            return
        c.physical_key = key
        old_map = c.keymap
        c.source = source
        c.keymap = old_map | config['keys']
        try:
            if config['independent']:
                c.private_slot = self.slots.get(source, 0)
            if isinstance(key, int):
                c.hit_slot(key - 1)
            else:
                return c.pad(key, fine=True) if fine else c.pad(key)
        finally:
            if c.bank.chromatic is None:
                self.slots[source] = c.selected
            c.private_slot = None
            c.physical_key = None
            c.source = 'terminal'
            c.keymap = old_map

    def discard(self):
        for pad, _, source in self.queue:
            opened = pad.device is not None
            pad.discard()
            # A menu may have consumed the release of a held pad.
            with self.controls.bank.lock:
                for gate in self.controls.bank.gates.copy() + list(self.controls.bank.voices):
                    if gate and gate[0] == source:
                        self.controls.bank.release_gate(gate)
            if opened and pad.device is None:
                self.controls.bank.disconnect(source)
                if self.on_disconnect:
                    self.on_disconnect(source)

    def close(self):
        for pad, _, source in self.queue:
            pad.close()
            self.controls.bank.disconnect(source)
