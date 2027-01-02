"""Sparse, per-keyboard assignments. The shared map stays independent."""
from dataclasses import dataclass
import hashlib
import re

import calculator
import pad_layout
import sound_layers


def shared_keys(values):
    return {key: values[calculator.field(key)] for key in calculator.DEFAULTS}


def automatic_slots(values, *, clear=None):
    """Unassigned shared keys can still play notes on the Piano layout."""
    if values['pad_layout'] != pad_layout.PIANO:
        return {}
    mapping = shared_keys(values)
    if clear is not None:
        mapping[clear] = 'Disabled'
    enabled = calculator.piano_shortcuts(mapping)
    return {key: index+1 for key,index in calculator.PIANO_HID.items() if key in enabled}


def shared_action(action, single):
    """A page pad and a fixed slot coincide only on a single-page project."""
    if single and action.startswith('Page pad '):
        return 'Play slot ' + action.split()[-1]
    return action


def binding(values, board, key, *, keys=None):
    """Return the source and grid assignment for a key without dispatching it."""
    if keys is None:
        keys = values['keyboard_maps'].get(board.id, {}).get('keys', {})
    manual = dict(board.inherited)
    if keys or manual:
        source = 'Device map' if key in keys or (keys and key not in manual) else 'Manual mapping'
        action = keys.get(key, manual.get(key, 'Unassigned'))
    else:
        source, action = 'Shared keymap', values[calculator.field(key)]
        if key in calculator.PIANO_HID and (slot := automatic_slots(values).get(key)):
            source, action = 'Piano layout', f'Play slot {slot}'
    if action in sound_layers.PAD_ACTIONS and not values['pad_ab']:
        return source, 'A/B disabled'
    return source, action


@dataclass(frozen=True)
class KeyPrompt:
    """One physical key request, shared by the terminal and Pirate LCD."""
    action: str
    keyboard: str
    instruction: str
    controls: str
    step: int = 0
    total: int = 0
    next_action: str = ''
    last_key: str = ''
    warning: str = ''

    @property
    def progress(self):
        return f'{self.step}/{self.total}' if self.total else ''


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

    @property
    def device_keys(self):
        """Include only this device's manual keys when previewing the draft."""
        return dict(self.keyboard.inherited) | self.keys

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

    def move(self, key, action, *, single=False, keep=()):
        """Move one action on this device. Undo restores all affected keys."""
        if key not in calculator.DEFAULTS or action not in calculator.ACTIONS or action == 'Disabled':
            raise ValueError('Unknown key or action')
        manual = dict(self.keyboard.inherited)
        updated = self.keys.copy()
        target = shared_action(action, single)
        for previous, value in (manual | self.keys).items():
            if previous != key and previous not in keep and shared_action(value, single) == target:
                # Removing an override alone might revive a manual assignment.
                if previous in manual:
                    updated[previous] = 'Disabled'
                else:
                    del updated[previous]
        updated[key] = action
        if updated != self.keys:
            self.history.append(self.keys)
            self.keys = updated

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
