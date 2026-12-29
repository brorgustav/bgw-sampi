"""Linux gamepad controls. Decode input in the HID loop, never in the audio callback."""
import re

from pad_layout import STANDARD_SLOTS
import sequence_controls as sq

MODES = ('auto', 'on', 'off')
LAYOUTS = ('auto', 'sn30-d', 'sn30-x', 'standard')
LAYOUT_NAMES = ('Auto', 'SN30 Pro B + Start', 'SN30 Pro X + Start', 'Linux standard')

NEXT = 'Next four pads'
PREVIOUS = 'Previous four pads'
GROUP = tuple(f'Group pad {n}' for n in range(1, 5))
# Physical positions avoid guessing whether the controller uses Nintendo or Xbox lettering.
BUTTONS = {
    'SOUTH': ('Bottom face (B)', GROUP[0]), 'EAST': ('Right face (A)', GROUP[1]),
    'WEST': ('Left face (Y)', GROUP[2]), 'NORTH': ('Top face (X)', GROUP[3]),
    'TL': ('L1 / shoulder', NEXT), 'TR': ('R1 / shoulder', 'Record / finish'),
    'SELECT': ('Select / minus', 'Stop all'), 'START': ('Start / plus', 'Open menu'),
    'TL2': ('L2 / trigger', 'Key Mode'), 'TR2': ('R2 / trigger', sq.PLAY),
    'THUMBL': ('L3 / stick click', PREVIOUS), 'THUMBR': ('R3 / stick click', 'Loop'),
    'MODE': ('Home', 'Disabled'),
    **{'DPAD_' + d.upper(): ('D-pad ' + d.lower(), 'Navigate ' + d)
       for d in ('Up', 'Down', 'Left', 'Right')},
}
KEYS = {'Button ' + code: 'gamepad_' + code.lower() for code in BUTTONS}
MENU = {'Button SOUTH': 'OK', 'Button EAST': 'Back', 'Button START': 'Back'}


def enabled(mode, keyboards):
    return mode == 'on' or (mode == 'auto' and keyboards)


def bindings(values):
    return {key: values.get(field, BUTTONS[key[7:]][1]) for key, field in KEYS.items()}


def label(key):
    return BUTTONS[key[7:]][0]


def name_matches(name):
    """For BlueZ status and reconnect only. Actual input requires gamepad event codes."""
    return bool(re.search(r'\b(game[ -]?pad|pro controller|wireless controller|8bitdo|sn30[ -]?pro)\b', name, re.I)
                and not re.search(r'key(board|pad)|num[ -]?pad|retro\s*18|mouse', name, re.I))


def resolve_layout(device, requested='auto'):
    """Identify the SN30 Pro Bluetooth mode before mapping the face buttons."""
    if requested != 'auto':
        return requested
    info = device.info
    if re.search(r'\bsn30[ -]?pro\b', getattr(device, 'name', '') or '', re.I):
        # X-input advertises a Microsoft ID. D-input uses 8BitDo's own ID.
        if info.vendor == 0x045e:
            return 'sn30-x'
        if info.vendor == 0x2dc8:
            return 'sn30-d'
    if (info.vendor, info.product) in ((0x2dc8, 0x6101), (0x2dc8, 0x6001)):
        return 'sn30-d'
    return 'standard'


def detect(codes, caps):
    buttons = set(caps.get(codes.EV_KEY, ()))
    # A pointer with side buttons or a controller's motion-only interface is not a pad.
    def has(code):
        return getattr(codes, 'BTN_' + code, None) in buttons
    return (has('SOUTH') and has('EAST') and
            (has('START') or has('TL') or has('DPAD_UP') or has('NORTH') or
             bool(caps.get(getattr(codes, 'EV_ABS', None)))))


def next_group(offset, action, count=STANDARD_SLOTS):
    groups = (count + 3) // 4
    current = offset // 4 if offset < count else 0
    return (current + (1 if action == NEXT else -1)) % groups * 4


def change_group(controls, profile, action):
    count = controls.bank.slot_count
    profile['offset'] = next_group(profile['offset'], action, count)
    text = group_label(profile, count)
    controls.say(text)
    panel = getattr(controls.bank, 'panel', None)
    if panel:
        panel.touch()
        panel.notice(text)
        if hasattr(controls.bank, 'lcd_wake'):
            controls.bank.lcd_wake.set()


def group_label(profile, count=STANDARD_SLOTS):
    base = profile['offset'] if profile['offset'] < count else 0
    return f'Pads {base+1}-{min(base+4, count)}'


class Decoder:
    """Emit a single down/up per control across digital, hat and analog reports."""

    def __init__(self, codes, caps, threshold=65, stick=True, layout='standard'):
        self.codes = codes
        self.buttons = {getattr(codes, 'BTN_' + code): 'Button ' + code
                        for code in BUTTONS if hasattr(codes, 'BTN_' + code)}
        # Normalize the *physical* B/A/Y/X positions before user bindings, Learn
        # and menu OK/Back. SN30 Pro D-input swaps A/B, X-input swaps X/Y.
        self.layout = layout
        swap = {'sn30-d': ('SOUTH', 'EAST'), 'sn30-x': ('WEST', 'NORTH')}.get(layout)
        if swap:
            a, b = (getattr(codes, 'BTN_' + k, None) for k in swap)
            if a in self.buttons and b in self.buttons:
                self.buttons[a], self.buttons[b] = self.buttons[b], self.buttons[a]
        # Some D-input drivers use the four legacy hat button codes.
        for n, direction in enumerate(('LEFT', 'RIGHT', 'UP', 'DOWN'), 1):
            code = getattr(codes, f'BTN_TRIGGER_HAPPY{n}', None)
            if code is not None:
                self.buttons[code] = 'Button DPAD_' + direction
        self.axes = {}
        self.held = {}
        self.press = threshold / 100
        self.release = self.press * .55
        axes = {a[0]: a[1] for a in caps.get(codes.EV_ABS, ()) if isinstance(a, tuple)}

        def add(axis, low, high):
            code = getattr(codes, axis, None)
            info = axes.get(code)
            if info is not None and info.max > info.min:
                self.axes[code] = (info.min, info.max, 'Button ' + low if low else None, 'Button ' + high)

        # X/Y can be the only digital D-pad on a smaller controller.
        xy = [axes.get(getattr(codes, 'ABS_' + a, None)) for a in ('X', 'Y')]
        digital = all(info is not None and info.max - info.min == 2 for info in xy)
        for prefix in (('ABS_HAT0', 'ABS_') if stick or digital else ('ABS_HAT0',)):
            add(prefix + 'X', 'DPAD_LEFT', 'DPAD_RIGHT')
            add(prefix + 'Y', 'DPAD_UP', 'DPAD_DOWN')
        for side, dedicated, fallback in (('TL2', 'ABS_BRAKE', 'ABS_Z'), ('TR2', 'ABS_GAS', 'ABS_RZ')):
            if getattr(codes, 'BTN_' + side, None) in caps.get(codes.EV_KEY, ()):
                continue
            if getattr(codes, dedicated, None) in axes:
                add(dedicated, None, side)
            else:
                # A centered Z/RZ pair is often a right stick on D-input pads.
                info = axes.get(getattr(codes, fallback, None))
                if info and (getattr(codes, 'ABS_RX', None) in axes or
                             getattr(info, 'value', info.min) == info.min):
                    add(fallback, None, side)

    def decode(self, event):
        if event.type == self.codes.EV_KEY:
            key = self.buttons.get(event.code)
            if key is None or event.value not in (0, 1):
                return ()
            active = key if event.value else None
        elif event.type == self.codes.EV_ABS and event.code in self.axes:
            minimum, maximum, low, high = self.axes[event.code]
            value = (event.value - minimum) / (maximum - minimum)
            if low is not None:
                value = value * 2 - 1
            prev = self.held.get((event.type, event.code))
            if value >= (self.release if prev == high else self.press):
                active = high
            elif low is not None and -value >= (self.release if prev == low else self.press):
                active = low
            else:
                active = None
        else:
            return ()

        source = (event.type, event.code)
        previous = self.held.get(source)
        if active == previous:
            return ()
        result = []
        if previous:
            self.held.pop(source)
            if previous not in self.held.values():
                result.append((previous, 0))
        if active:
            if active not in self.held.values():
                result.append((active, 1))
            self.held[source] = active
        return result
