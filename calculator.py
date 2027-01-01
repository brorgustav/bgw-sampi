"""Calculator controller layout and optional Linux keypad input."""
from collections import deque, namedtuple

import errno
import subprocess
import threading
from pathlib import Path
import re
import time
import pad_layout
import sequence_controls as sq
import sound_layers as layers
import bgwxchords

MENU_TITLE = 'USB HID'
KeyUp = namedtuple("KeyUp", "key")
_WizardPress = namedtuple("_WizardPress", "batch key")
PIANO_PUNCTUATION = {',': 'Comma', '.': 'Period', ';': 'Semicolon', '/': 'Slash',
                     "'": 'Quote', chr(92): 'Backslash'}
PIANO_HID = {PIANO_PUNCTUATION.get(key, 'Key ' + key.upper()): n
             for n, key in enumerate(pad_layout.PIANO_KEYS)}
MODIFIERS = {side+' '+mod for side in ('Left', 'Right') for mod in ('shift','Ctrl','Alt','Meta')}


DEFAULTS = {str(n): f'Page pad {n}' for n in range(1, 10)}
DEFAULTS.update({'0': 'Switch page', '.': 'Loop',
                 '/': 'Key Mode', '*': 'Sync', '-': 'Reverse',
                 '+': 'Tap tempo', 'Enter': 'Record / finish', 'Escape': 'Escape', 'Backspace': 'Escape'})
COMMANDS = {
    'Play selected': 'p', 'Record / finish': 'r', 'Stop selected': 's',
    'Stop all': '\x1b', 'Loop': 'l', 'Sync': 't', 'Tap tempo': 'b',
    'Save project': 'k', 'Undo': 'u', 'Volume up': '+', 'Volume down': '-',
    'Pad louder': ']', 'Pad quieter': '[', 'Gain up': '.', 'Gain down': ',',
    'Key Mode': 'c', 'Reverse': 'x', 'Normalize': 'f',
}
HOLD_HINT = ('Up + Down resets. Hold to repeat. Hold Page 550 ms for menu. Hold Menu for Shortcuts. '
             'Hold 3s on one HID to save and reboot (Copy + Paste + Undo) '
             'or shut down (all 4 directions).')
NAVIGATE = {'Navigate Left': 'Left', 'Navigate Right': 'Right',
               'Navigate Up': 'Up', 'Navigate Down': 'Down'}
PAD_CLIPBOARD = ('Copy pad', 'Paste pad')
PAIR_ACTIONS = {'Copy both': 'copy_both', 'Paste both': 'paste_both'}
CLIPBOARD_ACTIONS = (*PAD_CLIPBOARD, *PAIR_ACTIONS)
REBOOT_ACTIONS = (*PAD_CLIPBOARD, 'Undo')
ACTIONS = ('Disabled', 'Escape', 'Open menu', *NAVIGATE, 'Switch page', 'Next slot', 'Previous slot',
           *layers.ACTIONS, *CLIPBOARD_ACTIONS, 'Undo latest', 'Redo latest', 'Sample library', 'Record mix to WAV', *COMMANDS, *sq.ACTIONS, *bgwxchords.ACTIONS,
           *(f'Page pad {n}' for n in range(1, pad_layout.MAX_PAGE_SIZE + 1)),
           *(f'Play slot {n}' for n in range(1, pad_layout.MAX_SLOTS + 1)))
LABELS = {'.': 'Decimal', '/': 'Divide', '*': 'Multiply', '-': 'Minus', '+': 'Plus'}
KEYS = {str(n): f'KEY_KP{n}' for n in range(10)}
KEYS.update({'.': 'KEY_KPDOT', '/': 'KEY_KPSLASH', '*': 'KEY_KPASTERISK',
             '-': 'KEY_KPMINUS', '+': 'KEY_KPPLUS', 'Enter': 'KEY_KPENTER', 'Escape': 'KEY_ESC',
             'Backspace': 'KEY_BACKSPACE'})


# Separate physical names keep KP1 and the number row independent. The
# original calculator field names remain the on-disk and terminal format.
PAD_KEYS = tuple(KEYS)
NUMBER_PAD = frozenset(PAD_KEYS) - {'Escape', 'Backspace'}


def key_name(key):
    """Distinguish a keypad digit or Enter from its full keyboard counterpart."""
    return 'KP ' + key if key in NUMBER_PAD else key


KEYS.update({f'Row {n}': f'KEY_{n}' for n in range(10)})
KEYS.update({f'Key {ch}': 'KEY_' + ch for ch in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'})
KEYS.update({f'F{n}': f'KEY_F{n}' for n in range(1, 25)})
KEYS.update({label: 'KEY_' + code for label, code in (
    ('Return','ENTER'), ('Space','SPACE'), ('Tab','TAB'),
    ('Left','LEFT'), ('Right','RIGHT'), ('Up','UP'), ('Down','DOWN'),
    ('Home','HOME'), ('End','END'), ('Page up','PAGEUP'), ('Page down','PAGEDOWN'),
    ('Insert','INSERT'), ('Delete','DELETE'), ('Pause','PAUSE'), ('Print','SYSRQ'),
    ('Comma','COMMA'), ('Period','DOT'), ('Slash','SLASH'), ('Dash','MINUS'),
    ('Equals','EQUAL'), ('Semicolon','SEMICOLON'), ('Quote','APOSTROPHE'),
    ('Left bracket','LEFTBRACE'), ('Right bracket','RIGHTBRACE'),
    ('Backslash','BACKSLASH'), ('Grave','GRAVE'), ('ISO key','102ND'),
    ('Left shift','LEFTSHIFT'), ('Right shift','RIGHTSHIFT'),
    ('Left Ctrl','LEFTCTRL'), ('Right Ctrl','RIGHTCTRL'),
    ('Left Alt','LEFTALT'), ('Right Alt','RIGHTALT'),
    ('Left Meta','LEFTMETA'), ('Right Meta','RIGHTMETA'), ('Menu','COMPOSE'),
    ('Caps Lock','CAPSLOCK'), ('Scroll Lock','SCROLLLOCK'), ('Num Lock','NUMLOCK'),
    ('KP equals','KPEQUAL'), ('KP comma','KPCOMMA'), ('KP plus/minus','KPPLUSMINUS'),
    ('KP left paren','KPLEFTPAREN'), ('KP right paren','KPRIGHTPAREN'),
    ('Calculator','CALC'), ('Clear','CLEAR'), ('Undo','UNDO'), ('Redo','REDO'),
    ('Copy','COPY'), ('Cut','CUT'), ('Paste','PASTE'), ('Find','FIND'),
    ('Play/Pause','PLAYPAUSE'), ('Next track','NEXTSONG'), ('Prev track','PREVIOUSSONG'),
    ('Mute','MUTE'), ('Volume up','VOLUMEUP'), ('Volume down','VOLUMEDOWN'),
)})
# HID button controllers can use the same Learn screen as a keyboard.
KEYS.update({'Button ' + name: 'BTN_' + name for name in (
    'SOUTH','EAST','NORTH','WEST','C','Z','TL','TR','TL2','TR2','SELECT','START',
    'MODE','THUMBL','THUMBR','DPAD_UP','DPAD_DOWN','DPAD_LEFT','DPAD_RIGHT',
    'TRIGGER','THUMB','THUMB2','TOP','TOP2','PINKIE','BASE','BASE2','BASE3',
    'BASE4','BASE5','BASE6','SIDE','EXTRA', *map(str,range(10)))})
DEFAULTS.update({key: 'Disabled' for key in KEYS if key not in DEFAULTS})
DEFAULTS.update({f'Row {n}': DEFAULTS[str(n)] for n in range(10)})
DEFAULTS.update({f'F{n}': f'Play slot {n}' for n in range(1, 13)})
DEFAULTS.update({direction: action for action,direction in NAVIGATE.items()})


def tempo_direction(key, action):
    """Follow learned navigation first. Keep other custom shortcuts intact."""
    if action in NAVIGATE:
        return NAVIGATE[action]
    if key in ('+', '-') and action in (DEFAULTS[key], 'Volume up', 'Volume down'):
        return 'Up' if key == '+' else 'Down'


def piano_shortcuts(mapping, overrides=None):
    """Automatic piano notes belong to the shared layout only."""
    if overrides:
        return set()
    learned = {action for key, action in mapping.items() if action != DEFAULTS.get(key)}
    return {key for key, i in PIANO_HID.items()
            if mapping.get(key, 'Disabled') == 'Disabled'
            and f'Play slot {i+1}' not in learned and f'Page pad {i+1}' not in learned}


def navigation_keys(keymap, overrides=None):
    """Show only the active map, preferring learned keys over stock arrows."""
    mapping = overrides or keymap
    chosen, ranks = {}, {}
    for key, action in mapping.items():
        if action not in NAVIGATE:
            continue
        rank = (action != DEFAULTS.get(key), key in PAD_KEYS)
        if action not in chosen or rank > ranks[action]:
            chosen[action], ranks[action] = key, rank
    return chosen


def key_codes(ecodes):
    codes = {getattr(ecodes, code, None): key for key, code in KEYS.items()}
    codes[getattr(ecodes, 'KEY_BACK', None)] = 'Backspace'
    codes.pop(None, None)
    return codes


def terminal_button(key):
    return {chr(13): 'Enter', chr(10): 'Enter', ',': '.',
            chr(8): 'Backspace', chr(127): 'Backspace'}.get(key, key)


def field(key):
    if key in PAD_KEYS:
        return 'keypad_' + LABELS.get(key, key).lower()
    return 'keypad_hid_' + KEYS[key].removeprefix('KEY_').lower()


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


def combined_interface(ecodes, capabilities):
    # A grab affects every event on this interface, including pointer motion.
    return any(getattr(ecodes, kind, None) in capabilities for kind in ('EV_REL', 'EV_ABS', 'EV_SW'))


def dedicated_device(device, ecodes, capabilities):
    """Distinguish a numeric-only keypad from the numpad on a full keyboard."""
    codes = set(capabilities.get(ecodes.EV_KEY, ()))
    if not all(getattr(ecodes, 'KEY_KP'+str(i)) in codes for i in range(10)):
        return False
    info = device.info
    if (info.bustype, info.vendor, info.product) == (3, 0x2dc8, 0x5204):
        # The USB Retro 18 keyboard reports letters, volume and horizontal
        # scroll. Its separate pointer has X/Y. Never take that interface.
        rel = set(capabilities.get(ecodes.EV_REL, ()))
        axes = {a[0] if isinstance(a, tuple) else a for a in capabilities.get(ecodes.EV_ABS, ())}
        return (not capabilities.get(ecodes.EV_SW) and
                rel <= {getattr(ecodes, 'REL_HWHEEL', None), getattr(ecodes, 'REL_HWHEEL_HI_RES', None)} and
                axes <= {getattr(ecodes, 'ABS_VOLUME', None)})
    return not combined_interface(ecodes, capabilities) and not any(
        getattr(ecodes, 'KEY_'+k, None) in codes for k in ('SPACE', *'ABCDEFGHIJKLMNOPQRSTUVWXYZ'))


def dedicated(path):
    try:
        import evdev
        dev = open_bluetooth(evdev, path) if bluetooth_id(path) else evdev.InputDevice(path)
        try:
            return dedicated_device(dev, evdev.ecodes, dev.capabilities())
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


RELEASE_CHECK_SECONDS = .075


class LocalPad:
    """Read one selected controller or a verified, hot-plugged HID interface."""
    def __init__(self, path, exclusive=False, *, hid=None, gamepad_settings=None):
        self.hid = hid
        self.keyboard = getattr(hid, 'keyboard', None)
        self.device_map = False
        self.on_open = None
        self.gamepad_settings = gamepad_settings or {}
        self.decoder = None
        self.allowed = None  # The mapping editor explicitly reads one unassigned key.
        self.isolate_mapped = False
        # The temporary Piano layer must not alter the saved map or the
        # passthrough device's capabilities when opening an editor.
        self.piano_keys = frozenset()
        self.piano_modifiers = frozenset()
        self.reboot_keys = {}
        self.piano_enabled = False
        self.piano_down = set()
        self.modifiers = set()
        self.passthrough = None
        self.isolation_pending = False
        self.key_routes = {}
        self.next_release_check = 0.
        self.possible_releases = set()
        self.exclusive = exclusive
        self.grabbed = False
        self.path = path
        self.bluetooth = bluetooth_id(path)
        self.device = None
        self.retry = self.health_check = 0
        self.keys = {}
        self.pending = deque()
        self.track_echo = False
        self.echoes = deque(maxlen=32)
        self.releases = False
        self.status = ''
        self.auto_connect = False
        self.next_connect = 0
        self.worker = None
        self.cancelled = threading.Event()
        self.bt_status = 'Waiting for Bluetooth pad'

    def set_allowed(self, allowed):
        if self.device is not None and self.isolate_mapped and not self.grabbed and self.allowed != allowed:
            # Learn can activate the first mapped key on a shared interface.
            self.isolation_pending = True
        self.allowed = allowed

    def isolate_keys(self):
        import evdev
        from local_hid import passthrough
        self.isolation_pending = False
        self.status = self.status.removesuffix(' shared (check uinput)')
        try:
            self.passthrough = passthrough(evdev, self.device, self.keys, self.allowed)
        except Exception:
            # Some evdev versions raise their own UInputError.
            # If forwarding is unavailable, leave the keyboard shared.
            self.status += ' shared (check uinput)'
        else:
            if self.passthrough is not None:
                self.device.grab()
                self.grabbed = True
                self.status += ' mapped keys isolated'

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
        self.decoder = None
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
        if self.passthrough is not None:
            try:
                self.passthrough.close()
            except OSError:
                pass
            self.passthrough = None
        self.isolation_pending = False
        self.key_routes.clear()
        self.possible_releases.clear()
        self.next_release_check = 0.
        self.pending.clear()
        self.echoes.clear()
        self.piano_down.clear()
        self.modifiers.clear()

    def consume_echo(self, keys):
        # A burst of repeated taps must consume one local copy per press.
        oldest = time.monotonic() - .2
        while self.echoes and self.echoes[0][1] < oldest:
            self.echoes.popleft()
        for event in self.echoes:
            if event[0] in keys:
                self.echoes.remove(event)
                return True
        return False

    def key_held(self, key):
        """Confirm a timed hold against this input device, outside the audio thread."""
        if self.device is None:
            return False
        if KeyUp(key) in self.pending:
            # Rapid chords can arrive as down, down, up, up in one read.
            # Honor their order even if the kernel already sees both keys up.
            return True
        if self.decoder is not None:
            # Stick and hat directions have no EV_KEY bit.
            return key in self.decoder.held.values()
        if not hasattr(self.device, 'active_keys'):
            return True  # Event-only readers supply explicit releases.
        try:
            return any(self.keys.get(code) == key for code in self.device.active_keys())
        except (OSError, ValueError):
            return False  # Never repeat while the device is unavailable.

    def reconcile_releases(self):
        """Recover a missed evdev up without timing out a held chord."""
        if (not self.releases or not self.key_routes or self.decoder is not None
                or self.device is None or not hasattr(self.device, 'active_keys')):
            return
        now = time.monotonic()
        if now < self.next_release_check:
            return
        self.next_release_check = now + RELEASE_CHECK_SECONDS
        routed = {code for code, down in self.key_routes.items() if down and code in self.keys}
        if not routed:
            return
        try:
            missing = routed.difference(self.device.active_keys())
        except (OSError, ValueError):
            # A failed query is not evidence that the player let go.
            self.possible_releases.clear()
            return
        # The kernel can be one packet ahead of read(). Require two
        # snapshots and give queued presses/releases precedence over both.
        for code in missing & self.possible_releases:
            key = self.keys[code]
            del self.key_routes[code]
            self.piano_down.discard(key)
            self.modifiers.discard(key)
            self.pending.append(KeyUp(key))
        self.possible_releases = missing

    def discard(self):
        """Ignore menu-time presses while retaining the exclusive descriptor."""
        self.pending.clear()
        self.key_routes.clear()
        self.possible_releases.clear()
        self.piano_down.clear()
        self.modifiers.clear()
        if self.decoder is not None:
            self.decoder.held.clear()
        if self.device is not None:
            try:
                while True:
                    if not list(self.device.read()):
                        break
            except BlockingIOError:
                pass
            except OSError:
                self.close()

    def _next_event(self, batch):
        while self.pending:
            event = self.pending.popleft()
            if not isinstance(event, _WizardPress):
                return event
            # A quick tap can be in the same read as the previous slot.
            # Only the original wizard may receive it, never a later menu.
            if event.batch is batch:
                return event.key

    def poll(self, *, learn=False, batch=None):
        if self.pending:
            event = self._next_event(batch)
            if event is not None:
                return event
        if self.device is None and time.monotonic() < self.retry:
            return None
        try:
            if self.device is None:
                import evdev
                if not valid_device(self.path):
                    raise ValueError('Invalid keypad path')
                if self.exclusive and not self.hid and not stable_device(self.path):
                    raise ValueError('Choose a stable keypad ID')
                self.keys = key_codes(evdev.ecodes)
                self.device = (open_bluetooth(evdev, self.path) if self.bluetooth
                               else evdev.InputDevice(self.path))
                if self.hid:
                    self.hid.verify(self.device, evdev.ecodes, self.exclusive)
                elif self.on_open:
                    import keyboard_maps
                    self.keyboard = keyboard_maps.identify(self.device)
                    self.on_open()
                label = 'Bluetooth' if self.bluetooth or (self.hid and self.hid.bluetooth) else 'USB'
                self.status = label + (' HID' if self.hid and not self.hid.dedicated else ' keypad')
                if self.hid and self.hid.gamepad:
                    import gamepad
                    self.decoder = gamepad.Decoder(evdev.ecodes, self.device.capabilities(),
                        self.gamepad_settings.get('gamepad_threshold', 65),
                        self.gamepad_settings.get('gamepad_stick', True),
                        gamepad.resolve_layout(self.device, self.gamepad_settings.get('gamepad_layout', 'auto')))
                    self.status = label + ' gamepad'
                elif self.exclusive:
                    self.device.grab()
                    self.grabbed = True
                    self.status = label + ' isolated'
                elif self.isolate_mapped and self.allowed:
                    self.isolate_keys()
                self.cancelled.set()
                self.next_connect = 0
            # Let the original keyboard receive any outstanding releases
            # before taking a new grab after Learn.
            if self.isolation_pending and not self.key_routes:
                self.isolate_keys()
            if time.monotonic() >= self.health_check:
                self.health_check = time.monotonic()+2
                if hasattr(self.device, 'active_keys'):
                    self.device.active_keys()
                if not self.bluetooth and hasattr(self.device,'fd') and isinstance(self.device.fd,int):
                    import os
                    if not os.path.samestat(os.stat(self.path), os.fstat(self.device.fd)):
                        raise OSError('Input device replaced')
            # The release of the key that opened Learn can arrive in the
            # same read as the new press. Only a press fills the Learn slot.
            learned = False
            for event in self.device.read():
                if event.type == 0 and event.code == 3:  # EV_SYN / SYN_DROPPED
                    # A queued release may have been lost. Disconnect this input
                    # and reopen cleanly instead of replaying the stale packet.
                    raise OSError('HID event loss')
                if self.decoder is not None:
                    for key, down in self.decoder.decode(event):
                        if self.allowed is not None and key not in self.allowed and not learn:
                            continue
                        if down and not learned:
                            self.pending.append(key)
                            learned = learn
                        elif not down and self.releases:
                            self.pending.append(KeyUp(key))
                    continue
                if event.type != 1:
                    continue
                key = self.keys.get(event.code)
                self.possible_releases.discard(event.code)
                if key in MODIFIERS:
                    if event.value:
                        self.modifiers.add(key)
                    else:
                        self.modifiers.discard(key)
                if (event.value == 1 and self.piano_enabled and key in self.piano_keys
                        and not learn and self.modifiers <= self.piano_modifiers):
                    self.piano_down.add(key)
                # Release through the same route even if the performer has
                # since opened a menu, changed layout or pressed Shift.
                piano = key in self.piano_down
                if piano and event.value == 0:
                    self.piano_down.discard(key)
                # Keep down/up together across a live rebind. In particular,
                # never leave the terminal holding a forwarded Ctrl or Shift.
                routed = piano or self.allowed is None or key in self.allowed
                if event.value == 1:
                    if learn and self.passthrough is not None and key is not None:
                        routed = True
                    self.key_routes[event.code] = routed
                elif event.value == 0:
                    routed = self.key_routes.pop(event.code, routed)
                else:
                    routed = self.key_routes.get(event.code, routed)
                if self.track_echo and not learn and key is not None and event.value in (1, 2):
                    # Ignore the local terminal / SDL copy of unassigned keys
                    # on a custom keyboard too, even when forwarded via uinput.
                    visible = not self.grabbed or (not routed and self.passthrough is not None)
                    if visible and (routed or self.device_map):
                        self.echoes.append((key, time.monotonic()))
                if not routed:
                    if self.passthrough is not None:
                        self.passthrough.write_event(event)
                        self.passthrough.syn()
                    if not learn or learned or event.value != 1:
                        continue
                if key is None:
                    continue
                if event.value == 1 and learn and batch is not None:
                    self.pending.append(_WizardPress(batch, key))
                elif event.value == 1 and not learned:
                    self.pending.append(key)
                    learned = learn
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
            if self.hid and self.hid.gamepad:
                self.status = self.status.replace('Keypad', 'Gamepad').replace('Pi keypad', 'gamepad')
        if not self.pending:
            self.reconcile_releases()
        return self._next_event(batch) if self.pending else None
