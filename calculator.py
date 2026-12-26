"""Calculator controller layout and optional Linux keypad input."""
from collections import deque, namedtuple

import errno
import subprocess
import threading
from pathlib import Path
import re
import time

KeyUp = namedtuple("KeyUp", "key")


DEFAULTS = {str(n): f'Page pad {n}' for n in range(1, 9)}
DEFAULTS.update({'9': 'Play slot 9', '0': 'Switch page', '.': 'Loop',
                 '/': 'Key Mode', '*': 'Sync', '-': 'Reverse',
                 '+': 'Tap tempo', 'Enter': 'Record / finish', 'Escape': 'Escape', 'Backspace': 'Escape'})
COMMANDS = {
    'Play selected': 'p', 'Record / finish': 'r', 'Stop selected': 's',
    'Stop all': '\x1b', 'Loop': 'l', 'Sync': 't', 'Tap tempo': 'b',
    'Save bank': 'k', 'Undo': 'u', 'Volume up': '+', 'Volume down': '-',
    'Pad louder': ']', 'Pad quieter': '[', 'Gain up': '.', 'Gain down': ',',
    'Key Mode': 'c', 'Reverse': 'x', 'Normalize': 'f',
}
HOLD_HINT = 'Hold Navigate or Switch page 550 ms for main menu. Tap Navigate for strip or menu arrows.'
QUICK_STRIP = {'Navigate Left': 'Left', 'Navigate Right': 'Right',
               'Navigate Up': 'Up', 'Navigate Down': 'Down'}
ACTIONS = ('Disabled', 'Escape', 'Control strip', *QUICK_STRIP, 'Switch page', 'Next slot', 'Previous slot', *COMMANDS,
           *(f'Page pad {n}' for n in range(1, 10)),
           *(f'Play slot {n}' for n in range(1, 17)))
LABELS = {'.': 'Decimal', '/': 'Divide', '*': 'Multiply', '-': 'Minus', '+': 'Plus'}
KEYS = {str(n): f'KEY_KP{n}' for n in range(10)}
KEYS.update({'.': 'KEY_KPDOT', '/': 'KEY_KPSLASH', '*': 'KEY_KPASTERISK',
             '-': 'KEY_KPMINUS', '+': 'KEY_KPPLUS', 'Enter': 'KEY_KPENTER', 'Escape': 'KEY_ESC',
             'Backspace': 'KEY_BACKSPACE'})


def terminal_button(key):
    return {chr(13): 'Enter', chr(10): 'Enter', ',': '.',
            chr(8): 'Backspace', chr(127): 'Backspace'}.get(key, key)


def field(key):
    return 'keypad_' + LABELS.get(key, key).lower()


def bluetooth_id(path):
    return bool(re.fullmatch(r'bt:(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', path))


def stable_device(path):
    return bluetooth_id(path) or (valid_device(path) and path.startswith('/dev/input/by-id/usb-'))


def valid_device(path):
    return bluetooth_id(path) or bool(re.fullmatch(r'/dev/input/(?:by-id/[^/]+-event-kbd|event[0-9]+)', path))


def bluetooth_nodes():
    # Resolve the address again on every open. Event numbers change on reconnect.
    for event in Path('/sys/class/input').glob('event*'):
        node = event / 'device'
        try:
            if int((node / 'id/bustype').read_text().strip(), 16) != 5:
                continue
            identity = 'bt:' + (node / 'uniq').read_text().strip().upper()
            if bluetooth_id(identity):
                yield identity, '/dev/input/' + event.name
        except (OSError, ValueError):
            continue


def open_bluetooth(evdev, identity):
    for address, node in bluetooth_nodes():
        if address.lower() != identity.lower():
            continue
        try:
            device = evdev.InputDevice(node)
        except FileNotFoundError:
            continue
        # Recheck the open descriptor before grabbing. A device may have
        # multiple interfaces or the event number may already be reused.
        try:
            if (device.info.bustype == 5 and 'bt:' + device.uniq.upper() == address
                    and evdev.ecodes.KEY_KP1 in device.capabilities().get(1, [])):
                return device
        except OSError:
            pass
        device.close()
    raise FileNotFoundError('Waiting for Bluetooth keypad')


def dedicated(path):
    # A full keyboard typically has the same numeric keys. Never grab on detection.
    try:
        import evdev
        dev = open_bluetooth(evdev, path) if bluetooth_id(path) else evdev.InputDevice(path)
        try:
            codes = set(dev.capabilities().get(evdev.ecodes.EV_KEY, ()))
            return (all(getattr(evdev.ecodes, 'KEY_KP'+str(i)) in codes for i in range(10))
                    and not codes.intersection({evdev.ecodes.KEY_A, evdev.ecodes.KEY_Z,
                                               evdev.ecodes.KEY_SPACE}))
        finally:
            dev.close()
    except (ImportError, OSError, ValueError):
        return False


def devices():
    paths = sorted(str(p) for p in Path('/dev/input/by-id').glob('*-event-kbd'))
    try:
        import evdev
    except ImportError:
        return paths
    for identity in sorted({address for address, _ in bluetooth_nodes()}):
        try:
            open_bluetooth(evdev, identity).close()
            paths.append(identity)
        except OSError:
            continue
    return paths


def reconnect_pad(identity, cancelled):
    """Only reconnect the explicitly selected, trusted HID device."""
    from ble_picker import ctl
    if not bluetooth_id(identity):
        return 'Invalid Bluetooth pad'
    address = identity[3:]
    try:
        info = ctl('info', address, seconds=4)
        flags = {line.strip() for line in info.splitlines()}
        if 'Connected: yes' in flags:
            return 'Waiting for keypad input'
        if 'Paired: yes' not in flags or 'Trusted: yes' not in flags:
            return 'Check numpad pairing and trust'
        if 'Connected: no' in flags and not cancelled.is_set():
            ctl('connect', address, seconds=10)
        return 'Waiting for Bluetooth pad'
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return 'Wake Bluetooth pad, retrying'


class LocalPad:
    """Only grab an explicitly selected stable input interface."""
    def __init__(self, path, exclusive=False):
        self.exclusive = exclusive
        self.grabbed = False
        self.path = path
        self.bluetooth = bluetooth_id(path)
        self.device = None
        self.retry = self.health_check = 0
        self.keys = {}
        self.pending = deque()
        self.releases = False
        self.status = ''
        self.auto_connect = False
        self.next_connect = 0
        self.worker = None
        self.cancelled = threading.Event()
        self.bt_status = 'Waiting for Bluetooth pad'

    def retry_bluetooth(self):
        now = time.monotonic()
        if now < self.next_connect or (self.worker and self.worker.is_alive()):
            return
        self.next_connect = now + 15
        self.cancelled = threading.Event()

        def run(cancelled):
            status = reconnect_pad(self.path, cancelled)
            if not cancelled.is_set():
                self.bt_status = status

        self.worker = threading.Thread(target=run, args=(self.cancelled,), daemon=True)
        self.worker.start()

    def close(self):
        self.cancelled.set()

        self.close_device()

    def close_device(self):
        if self.device is not None:
            if self.grabbed:
                try:
                    self.device.ungrab()
                except OSError:
                    pass  # Unplugged while open.
                self.grabbed = False
            try:
                self.device.close()
            except OSError:
                pass  # Device already removed.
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
                if self.exclusive and not stable_device(self.path):
                    raise ValueError('Choose a stable keypad ID')
                self.keys = {getattr(evdev.ecodes, code): key for key, code in KEYS.items()}
                if hasattr(evdev.ecodes, 'KEY_BACK'):
                    self.keys[evdev.ecodes.KEY_BACK] = 'Backspace'
                self.keys.update({getattr(evdev.ecodes, f'KEY_F{n}'): n for n in range(1, 13)})
                self.device = (open_bluetooth(evdev, self.path) if self.bluetooth
                               else evdev.InputDevice(self.path))
                if self.exclusive:
                    self.device.grab()
                    self.grabbed = True
                self.cancelled.set()
                self.next_connect = 0
                label = 'Bluetooth' if self.bluetooth else 'USB'
                self.status = label + (' isolated' if self.grabbed else ' keypad')
            if time.monotonic() >= self.health_check:
                self.health_check = time.monotonic()+2
                if hasattr(self.device, 'active_keys'):
                    self.device.active_keys()
                if not self.bluetooth and hasattr(self.device,'fd') and isinstance(self.device.fd,int):
                    import os
                    if not os.path.samestat(os.stat(self.path), os.fstat(self.device.fd)):
                        raise OSError('Input device replaced')
            for event in self.device.read():
                if event.type != 1 or event.code not in self.keys:
                    continue
                key = self.keys[event.code]
                if event.value == 1:
                    self.pending.append(key)
                elif self.releases and event.value == 0:
                    self.pending.append(KeyUp(key))
        except BlockingIOError:
            pass
        except (OSError, ImportError, ValueError) as error:
            self.close_device()
            self.retry = time.monotonic() + 0.5
            if isinstance(error, OSError) and error.errno == errno.EBUSY:
                self.status = 'Keypad busy, retrying'
            elif isinstance(error, ValueError):
                self.status = str(error)
            elif isinstance(error, PermissionError):
                self.status = 'Keypad access denied'
            elif isinstance(error, ImportError):
                self.status = 'Install python3-evdev'
            else:
                if self.auto_connect and self.bluetooth and isinstance(error, FileNotFoundError):
                    self.retry_bluetooth()
                self.status = self.bt_status if self.bluetooth else 'Waiting for Pi keypad'
        return self.pending.popleft() if self.pending else None
