"""Sparse, per-keyboard assignments. The shared map stays independent."""
from dataclasses import dataclass
import hashlib
import re

import calculator


@dataclass(frozen=True)
class Keyboard:
    id: str
    name: str
    # Existing manual numpad assignments are display context, never copied
    # into the saved wizard map.
    inherited: tuple = ()

    def with_keys(self, bindings):
        return Keyboard(self.id, self.name, tuple(bindings.items())) if bindings else self

    @property
    def label(self):
        prefix = {'usb': 'USB', 'bt': 'BT', 'port': 'Port'}[self.id.split('-')[0]]
        return f'{prefix} {self.id[-4:].upper()}'

    @property
    def hint(self):
        if self.id.startswith('port-'):
            return 'Keep the same port'
        return self.name


def identify(device):
    """Derive a reconnect-safe identity from the open evdev descriptor.

    A composite keyboard can report its media keys on a second interface.
    Never key a profile on a display name or a reusable event number.
    """
    info = getattr(device, 'info', None)
    bus = getattr(info, 'bustype', None)
    unique = (getattr(device, 'uniq', '') or '').strip()
    if bus == 5:
        if not calculator.bluetooth_id('bt:' + unique) or unique == '00:00:00:00:00:00':
            return None
        kind, identity = 'bt', unique.lower()
    elif bus in (3, 0x11, 0x18, 0x1c):
        if bus == 3 and unique.strip('0:- '):
            kind, discriminator = 'usb', unique
        else:
            physical = (getattr(device, 'phys', '') or '').strip()
            discriminator = re.sub(r'/input\d+$', '', physical)
            if not discriminator:
                return None
            kind = 'port'
        identity = f'{bus}:{info.vendor}:{info.product}:{discriminator}'
    else:
        return None
    name = ''.join(c for c in getattr(device, 'name', '') or '' if c.isprintable())
    # Keep raw serial numbers, port paths and radio addresses out of exports.
    token = hashlib.sha256(identity.encode()).hexdigest()[:24]
    return Keyboard(kind + '-' + token, name.strip()[:48] or 'Keyboard')


def validate(profiles):
    if not isinstance(profiles, dict):
        raise ValueError('Invalid keyboard profiles')
    for identity, profile in profiles.items():
        if (not isinstance(identity, str) or not re.fullmatch(r'(usb|port|bt)-[a-f0-9]{24}', identity)
                or not isinstance(profile, dict) or set(profile) != {'name', 'keys'}
                or not isinstance(profile['name'], str) or not 1 <= len(profile['name']) <= 48
                or not profile['name'].isprintable() or not isinstance(profile['keys'], dict)
                or not profile['keys'] or any(k not in calculator.DEFAULTS or v not in calculator.ACTIONS
                                              for k, v in profile['keys'].items())):
            raise ValueError('Invalid keyboard profile')


class Draft:
    """Keep edits on one device until Apply, even while mapping menu keys."""
    def __init__(self, values, keyboard):
        self.keyboard = keyboard
        self.original = values['keyboard_maps'].get(keyboard.id, {}).get('keys', {})
        self.keys = self.original.copy()
        self.history = []

    def assign(self, key, action):
        if key not in calculator.DEFAULTS or (action is not None and action not in calculator.ACTIONS):
            raise ValueError('Unknown key or action')
        if self.keys.get(key) == action:
            return
        self.history.append(self.keys.copy())
        if action is None:
            self.keys.pop(key)
        else:
            self.keys[key] = action

    def clear(self):
        self.history.append(self.keys.copy())
        self.keys.clear()

    def undo(self):
        self.keys = self.history.pop()

    @property
    def changes(self):
        return {key for key in self.original.keys() | self.keys.keys()
                if self.original.get(key) != self.keys.get(key)}

    def apply(self, values):
        profiles = values['keyboard_maps'].copy()
        if self.keys:
            profiles[self.keyboard.id] = dict(name=self.keyboard.name, keys=self.keys.copy())
        else:
            profiles.pop(self.keyboard.id, None)
        validate(profiles)
        values['keyboard_maps'] = profiles
