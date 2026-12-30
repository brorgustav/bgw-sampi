"""Shared session controls for the terminal and MIDI callbacks."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace

from pad_layout import STANDARD_SLOTS
from rgb_matrix import MODES


@dataclass(frozen=True)
class Control:
    label: str
    cc: int
    low: int
    high: int
    unit: str = ''
    curve: tuple = ()

    def decode(self, value, *, slot_count=STANDARD_SLOTS):
        if self.curve:
            return self.curve[value]
        if self.label == 'Slot':
            return 1 + value * slot_count // 128
        if self.low == -100:
            return round((value-64)*100/(64 if value < 64 else 63))
        if self.low > 0 and value == 0:
            return 0
        if self.high == 0:
            return 0 if not value else self.low + round((value-1)*(-1-self.low)/126)
        offset = int(self.low > 0)
        return self.low + round((value-offset)*(self.high-self.low)/(127-offset))

    def curve_position(self, value):
        """Nearest physical knob position, including edits between detents."""
        i = bisect_left(self.curve, value)
        return i-1 if i and value-self.curve[i-1] < self.curve[i]-value else i

    def step(self, current, direction, *, fine=False, slot_count=STANDARD_SLOTS):
        if self.label == "RGB mode":
            return max(0, min(len(MODES)-1, current+direction))
        if self.label == 'Slot':
            return max(1, min(slot_count, current + direction))
        if self.curve and not fine and direction:
            # Follow the knob's fine end. Keep 10 ms precision on longer fades.
            if direction > 0:
                i = bisect_right(self.curve, current) + direction - 1
                return min(self.curve[min(i, 127)], current + 10*direction)
            i = bisect_left(self.curve, current) + direction
            return max(self.curve[max(i, 0)], current + 10*direction)
        if self.high == 0 and not current:
            return self.low if direction > 0 else -1
        if self.low > 0 and not current:
            return 120 if direction > 0 else 0
        value = round(current) + direction
        if value < self.low:
            return 0 if self.low > 0 else self.low
        return min(value, self.high)

    def format(self, value):
        if self.label == 'RGB mode':
            return MODES[value]
        if not value and (self.high == 0 or self.low > 0):
            return 'Free' if self.low > 0 else 'Off'
        if self.high == 1:
            return 'On' if value else 'Off'
        return f'{value}{self.unit}'


SESSION = {
    'input_gain': Control('Input gain', 70, 0, 400, '%'),
    'trim_db': Control('Trim', 71, -90, 0, ' dBFS'),
    'preroll_ms': Control('Pre-roll', 72, 0, 250, ' ms'),
    'trigger_db': Control('Trigger', 73, -90, 0, ' dBFS'),
    'normalize': Control('Normalize', 21, 0, 1),
    'rgb_mode': Control('RGB mode', 74, 0, 3),
    'rgb_brightness': Control('RGB light', 75, 0, 20),
    'tempo': Control('Tempo', 76, 30, 300, ' BPM'),
}


def session_field(row):
    """The tempo belongs to the bank. Every other row has a settings page."""
    if row >= len(SESSION):
        return None
    key = tuple(SESSION)[row]
    return {'input_gain': 'gain', 'tempo': None}.get(key, key)


# One scale for the dedicated MIDI CCs, strip knob, and their soft takeover.
# 128 distinct positions with single milliseconds at the start of the travel.
FADE_MS = (*range(11), *range(12, 51, 2), *range(60, 401, 10),
           *range(450, 2001, 50), *range(2100, 5001, 100))

SLOTS = {
    'slot': Control('Slot', 77, 1, STANDARD_SLOTS),
    'level': Control('Slot level', 78, 0, 150, '%'),
    'pan': Control('Pan', 79, -100, 100),
    'attack': Control('Attack', 80, 0, 5000, ' ms', FADE_MS),
    'release': Control('Release', 81, 0, 5000, ' ms', FADE_MS),
    'velocity': Control('Velocity', 23, 0, 1),
    'mute': Control('Mute', 94, 0, 1),
    'solo': Control('Solo', 95, 0, 1),
}
MIXER = {key: spec for key, spec in SLOTS.items() if key != 'slot'}
TRIM = {
    'trim_start': Control('Clip start', 82, 0, 127),
    'trim_end': Control('Clip end', 83, 0, 127),
}
FINE = {
    'fine_start': Control('Nudge start', 84, 0, 127, ' fr'),
    'fine_end': Control('Nudge end', 85, 0, 127, ' fr'),
}
CONTROLS = {**SESSION, **SLOTS, **TRIM, **FINE}


def trim_step(length, *, zoom=1, speed=1, fine=False):
    # Use the full source so reversing a move uses the same step after trimming.
    return 1 if fine else max(1, round(length * speed / (100 * zoom)))


def set_trim(bank, slot, key, *, raw=None, direction=0, fine=False, link=True):
    """Scale each clip independently. The dedicated wave editor stays local."""
    edge = int(key == 'trim_end')
    def frame(i):
        length = bank.lengths[i]
        if raw is not None:
            return round(raw * (length-1) / 127) + edge
        return bank.bounds(i)[edge] + direction * trim_step(length, fine=fine)
    if link and (pair := bank.linked_pair(slot)):
        values = []
        for i in pair:
            start,end = bank.bounds(i)
            if edge:
                end = max(start+1, min(bank.lengths[i], frame(i)))
                values.append(0 if end == bank.lengths[i] else end)
            else:
                values.append(max(0, min(end-1, frame(i))))
        try:
            bank.edit_layers(key, values, pair=pair)
        except ValueError as exc:
            return str(exc)
        return ''
    return bank.trim(slot, key, frame(slot), preview=True)


def move_trim(bank, slot, key, direction, *, fine=False):
    edge = int(key == 'trim_end')
    error = set_trim(bank, slot, key, direction=direction, fine=fine)
    if not error and not bank.follow_trim and bank.trim_lock is None:
        if fine:
            import time
            bank.trim_edge = edge
            bank.trim_flash = (slot, time.monotonic()+3, True)
        else:
            bank.trim_flash = None
    return error


def read(bank, key):
    if key in FINE:
        i = bank.trim_slot
        return bank.bounds(i)[int(key == 'fine_end')]
    if key in TRIM:
        i = bank.trim_slot
        offset = int(key == 'trim_end')
        return round(127 * (bank.bounds(i)[offset]-offset) / max(1, bank.lengths[i]-1)) if bank.lengths[i] else 0
    if key not in SLOTS:
        return getattr(bank, key)
    i = bank.control_slot if key in ('slot', 'mute', 'solo') else bank.setting_slot()
    if key == 'slot':
        return i+1
    if key == 'level':
        return bank.levels[i]
    if key in ('mute', 'solo'):
        return i in getattr(bank, key)
    return getattr(bank.pads[i], key)


def step_value(bank, key, direction, *, fine=False, slot=None):
    """Linked fades use the shorter fade's precision, whichever side was last."""
    spec = CONTROLS[key]
    current = read(bank, key) if slot is None else getattr(bank.pads[slot], key)
    if spec.curve and (pair := bank.linked_pair(bank.edit_slot if slot is None else slot)):
        base = min(bank.layer_values(key, pair))
        return current + spec.step(base, direction, fine=fine) - base
    return spec.step(current, direction, fine=fine, slot_count=bank.slot_count)


def apply_slot(bank, key, value, *, relative=False):
    i = bank.control_slot if key in ('slot', 'mute', 'solo') else bank.setting_slot()
    if key == 'slot':
        if bank.chromatic is not None:
            return 'Exit Key Mode to select another sample'
        bank.select_slot(value-1)
    elif key in ('mute', 'solo'):
        slots = getattr(bank, key)
        if value:
            slots.add(i)
        else:
            slots.discard(i)
    elif pair := bank.linked_pair(i):
        try:
            if relative and key != 'velocity':
                spec = SLOTS[key]
                bank.shift_layers(key, pair, value-read(bank, key), spec.low, spec.high)
            else:
                bank.set_linked(i, key, bool(value) if key == 'velocity' else value)
        except ValueError as exc:
            return str(exc)
    elif read(bank, key) != value:
        if key == 'level':
            bank.change_level(i, value-bank.levels[i])
        else:
            if key == 'velocity':
                value = bool(value)
            pad = replace(bank.pads[i], **{key: value})
            bank.remember_pad(i, key, merge=key != 'velocity')
            bank.pads[i] = pad
            if not bank.readonly:
                bank.version += 1
    return ''


def amplitude(db):
    return round(32768 * 10 ** (db / 20)) if db else 0


def apply(bank, key, value, *, relative=False):
    """Caller holds bank.lock. Return a short reason when a change is blocked."""
    if key in TRIM or key in FINE:
        import time
        i = bank.trim_slot
        edge = int(key.endswith('_end'))
        link = bank.trim_lock is None and not bank.follow_trim
        name = ('trim_start', 'trim_end')[edge]
        if key in FINE:
            # Relative two's complement encoders: 1 forward, 127 backward.
            if value in (0, 64):
                return ''
            error = set_trim(bank, i, name, direction=value if value < 64 else value-128,
                             fine=True, link=link)
        else:
            error = set_trim(bank, i, name, raw=value, link=link)
        if not error:
            bank.trim_edge = edge
            bank.trim_flash = (i, time.monotonic()+3, key in FINE)
        return error
    if key in SLOTS:
        return apply_slot(bank, key, value, relative=relative)
    if key == 'tempo':
        if any(bank.looping):
            return 'Stop loops before changing tempo'
        if bank.tempo != value:
            bank.remember_bank('Tempo', bank.tempo, merge='tempo')
        bank.taps.clear()
        if value:
            bank.sync = True
    elif key == 'normalize':
        value = bool(value)
    elif key in ('trim_db', 'preroll_ms') and not bank.rate:
        return 'Raw mode bypasses trim and pre-roll'
    elif key == 'trim_db':
        bank.threshold = amplitude(value)
    elif key == 'trigger_db':
        bank.trigger_level = amplitude(value)
        if bank.armed and not value:
            bank._begin_take()
    elif key == 'preroll_ms':
        size = min(bank.audio.shape[1] // 4, bank.rate * value // 1000)
        if size != len(bank.history):
            import numpy as np
            history = np.zeros(size, dtype=np.int16)
            bank.available = min(bank.available, size)
            if bank.available:
                history[-bank.available:] = bank.recent(bank.available)
            bank.history = history
            bank.history_pos = 0
    setattr(bank, key, value)
    return ''
