"""Physical Linux HID discovery. No terminal, SSH or synthetic input sources."""
from dataclasses import dataclass
import os
import threading

import calculator
import gamepad
import keyboard_maps

INPUT_CLASS = '/sys/class/input'


def via_ssh():
    return any(os.environ.get(key) for key in ('SSH_CONNECTION','SSH_CLIENT','SSH_TTY'))


def token(stat):
    # The kernel can reuse an event number after an unplug.
    return stat.st_dev, stat.st_ino, stat.st_rdev, stat.st_ctime_ns


def nodes():
    try:
        entries = os.scandir(INPUT_CLASS)
    except FileNotFoundError:
        return
    with entries:
        for event in entries:
            if not event.name.startswith('event') or not event.name[5:].isdigit():
                continue
            # Linux class links already contain the device path. Resolving
            # each USB ancestor every second competes with audio on the Pi.
            try:
                target = os.readlink(event.path) if event.is_symlink() else ''
                if not target.startswith(('../../devices/', '/sys/devices/')):
                    target = os.path.realpath(event.path, strict=True)
            except FileNotFoundError:
                continue  # Unplugged between listing and inspecting the link.
            # Exclude our own uinput keyboard but keep Bluetooth UHID devices
            # under /devices/virtual/misc/uhid.
            if '/virtual/input/' not in target:
                yield '/dev/input/' + event.name


@dataclass(frozen=True)
class Endpoint:
    path: str
    identity: tuple
    dedicated: bool
    bluetooth: bool
    keys: frozenset
    gamepad: bool = False
    name: str = ''
    keyboard: keyboard_maps.Keyboard | None = None

    def verify(self, dev, codes, exclusive):
        if token(os.fstat(dev.fd)) != self.identity:
            raise OSError('HID changed during discovery')
        if exclusive:
            if not self.dedicated or not calculator.dedicated_device(dev, codes, dev.capabilities()):
                raise ValueError('Only a verified numpad can be auto-isolated')


def inspect_device(evdev, path, identity, reserved, bluetooth, mapping):
    dev = evdev.InputDevice(path)
    try:
        # USB, Bluetooth, PS/2, I2C and SPI. Exclude host power buttons and
        # virtual devices. An SSH pseudo-terminal has no input event node.
        bus = dev.info.bustype
        if bus not in (3,5,0x11,0x18,0x1c):
            return
        if bus == 5 and (not bluetooth or 'bt:' + (dev.uniq or '').lower() in reserved):
            return
        capabilities = dev.capabilities()
        keys = set(capabilities.get(evdev.ecodes.EV_KEY, ()))
        if gamepad.detect(evdev.ecodes, capabilities):
            name = ''.join(c for c in getattr(dev, 'name', '') if c.isprintable())[:48]
            return Endpoint(path, identity, False, bus == 5, frozenset(gamepad.KEYS), True, name)
        usable = frozenset(mapping[k] for k in keys.intersection(mapping))
        if usable:
            dedicated = calculator.dedicated_device(dev, evdev.ecodes, capabilities)
            return Endpoint(path,identity,dedicated,bus == 5,usable,
                            keyboard=keyboard_maps.identify(dev))
    finally:
        dev.close()


def passthrough(evdev, dev, keys, allowed):
    """Opt-in only. Create the unmapped keyboard output before taking a grab."""
    capabilities = dev.capabilities()
    codes = set(capabilities.get(evdev.ecodes.EV_KEY, ()))
    mapped = {code for code in codes if keys.get(code) in allowed}
    if not mapped:
        return
    # A key-only output could swallow motion or axes on a composite device.
    if calculator.combined_interface(evdev.ecodes, capabilities):
        raise ValueError('Combined interface')
    if codes == mapped:
        raise ValueError('No unassigned keys')
    # A key may be unmapped again without reopening this device. LocalPad
    # filters events per press, including the matching release.
    return evdev.UInput({evdev.ecodes.EV_KEY:sorted(codes)}, name='Sampi shared keys', bustype=6)


def sync_readers(readers, devices, settings, *, releases=False):
    """Keep non-exclusive test readers open across scans and close stale event nodes."""
    for endpoint in tuple(readers):
        if endpoint not in devices:
            readers.pop(endpoint).close()
    for endpoint in devices:
        if endpoint not in readers:
            pad = calculator.LocalPad(endpoint.path, hid=endpoint, gamepad_settings=settings)
            pad.releases = releases
            readers[endpoint] = pad


class Discovery:
    """Publish immutable snapshots. Only the controller loop opens event readers."""

    def __init__(self, reserved=(), bluetooth=True, *, keyboards=True, gamepads=True):
        self.keyboards = keyboards
        self.gamepads = gamepads
        self.reserved = tuple(p for p in reserved if p)
        self.bluetooth = bluetooth
        self.devices = ()
        self.cache = {}
        self.error = ''

    def scan(self):
        import evdev
        reserved = {p.lower() if calculator.bluetooth_id(p) else os.path.realpath(p)
                    for p in self.reserved}
        mapping = None
        current = {}
        error = ''
        for path in nodes():
            if path in reserved:
                continue
            try:
                identity = token(os.stat(path))
                key = (path,identity,self.bluetooth)
                if key in self.cache:
                    current[key] = self.cache[key]
                else:
                    if mapping is None:
                        mapping = calculator.key_codes(evdev.ecodes)
                    current[key] = inspect_device(evdev,path,identity,reserved,self.bluetooth,mapping)
            except PermissionError:
                error = 'HID access denied'
            except (OSError,ValueError):
                continue  # Disconnected while scanning. Try the other devices.
        self.cache = current
        self.error = error
        self.devices = tuple(device for device in current.values() if device is not None
                             and (self.gamepads if device.gamepad else self.keyboards))

    def watch(self, stop):
        while not stop.is_set():
            try:
                self.scan()
            except ImportError:
                self.error = 'Install python3-evdev'
            except (OSError,ValueError,RuntimeError):
                self.error = 'HID scan failed, retrying'
            stop.wait(1)

    def start(self, stack):
        stop = threading.Event()
        thread = threading.Thread(target=self.watch,args=(stop,),name='Sampi HID discovery',daemon=True)
        thread.start()
        stack.callback(thread.join,2)
        stack.callback(stop.set)
        return self
