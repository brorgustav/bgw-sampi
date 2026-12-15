"""Calculator controller layout and optional Linux keypad input."""
from collections import deque
import errno
from pathlib import Path
import re
import time


DEFAULTS = {str(n): f'Page pad {n}' for n in range(1, 9)}
DEFAULTS.update({'9': 'Switch page', '0': 'Stop all', '.': 'Save bank',
                 '/': 'Loop', '*': 'Record / finish', '-': 'Volume down',
                 '+': 'Volume up', 'Enter': 'Play selected'})
COMMANDS = {
    'Play selected': 'p', 'Record / finish': 'r', 'Stop selected': 's',
    'Stop all': '\x1b', 'Loop': 'l', 'Sync': 't', 'Tap tempo': 'b',
    'Save bank': 'k', 'Undo': 'u', 'Volume up': '+', 'Volume down': '-',
    'Pad louder': ']', 'Pad quieter': '[', 'Gain up': '.', 'Gain down': ',',
    'Chromatic': 'c', 'Reverse': 'x', 'Normalize': 'f',
}
ACTIONS = ('Disabled', 'Switch page', 'Next slot', 'Previous slot', *COMMANDS,
           *(f'Page pad {n}' for n in range(1, 9)),
           *(f'Play slot {n}' for n in range(1, 17)),
           *(f'Select slot {n}' for n in range(1, 17)))
LABELS = {'.': 'Decimal', '/': 'Divide', '*': 'Multiply', '-': 'Minus', '+': 'Plus'}
KEYS = {str(n): f'KEY_KP{n}' for n in range(10)}
KEYS.update({'.': 'KEY_KPDOT', '/': 'KEY_KPSLASH', '*': 'KEY_KPASTERISK',
             '-': 'KEY_KPMINUS', '+': 'KEY_KPPLUS', 'Enter': 'KEY_KPENTER'})


def field(key):
    return 'keypad_' + LABELS.get(key, key).lower()


def valid_device(path):
    return bool(re.fullmatch(r'/dev/input/(?:by-id/[^/]+-event-kbd|event[0-9]+)', path))


def devices():
    return sorted(str(p) for p in Path('/dev/input/by-id').glob('*-event-kbd'))


class LocalPad:
    """Optional exclusive access is restricted to the selected stable USB path."""
    def __init__(self, path, exclusive=False):
        self.exclusive = exclusive
        self.grabbed = False
        self.path = path
        self.device = None
        self.retry = 0
        self.keys = {}
        self.pending = deque()
        self.status = ''

    def close(self):
        if self.device is not None:
            if self.grabbed:
                try:
                    self.device.ungrab()
                except OSError:
                    pass  # Unplugged while open.
                self.grabbed = False
            self.device.close()
            self.device = None
        self.pending.clear()

    def discard(self):
        """Ignore menu-time presses while retaining the exclusive descriptor."""
        self.pending.clear()
        if self.device is not None:
            try:
                while True:
                    if not list(self.device.read()):
                        break
            except BlockingIOError:
                pass
            except OSError:
                self.close()

    def poll(self):
        if self.pending:
            return self.pending.popleft()
        if self.device is None and time.monotonic() < self.retry:
            return None
        try:
            if self.device is None:
                import evdev
                if not valid_device(self.path):
                    raise ValueError('Invalid keypad path')
                if self.exclusive and not self.path.startswith('/dev/input/by-id/usb-'):
                    raise ValueError('Choose a USB keypad by ID')
                self.keys = {getattr(evdev.ecodes, code): key for key, code in KEYS.items()}
                self.keys.update({getattr(evdev.ecodes, f'KEY_F{n}'): n for n in range(1, 13)})
                self.device = evdev.InputDevice(self.path)
                if self.exclusive:
                    self.device.grab()
                    self.grabbed = True
                self.status = 'USB isolated' if self.grabbed else 'Pi keypad'
            for event in self.device.read():
                if event.type == 1 and event.value == 1 and event.code in self.keys:
                    self.pending.append(self.keys[event.code])
        except BlockingIOError:
            pass
        except (OSError, ImportError, ValueError) as error:
            self.close()
            self.retry = time.monotonic() + 2
            if isinstance(error, OSError) and error.errno == errno.EBUSY:
                self.status = 'USB busy, not isolated'
            elif isinstance(error, ValueError):
                self.status = str(error)
            elif isinstance(error, PermissionError):
                self.status = 'Keypad access denied'
            elif isinstance(error, ImportError):
                self.status = 'Install python3-evdev'
            else:
                self.status = 'Waiting for Pi keypad'
        return self.pending.popleft() if self.pending else None
