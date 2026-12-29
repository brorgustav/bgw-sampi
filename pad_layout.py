"""Pad identity stays fixed. Screen coordinates begin at the top left."""
from dataclasses import dataclass
from functools import lru_cache


STANDARD_SLOTS = 16
PIANO = 'Piano'
# Preserve the original C–D# bindings. The last three keys play E, F and F#.
PIANO_KEYS = "zsxdcvgbhnjm,l.;/'\\"
PIANO_NOTES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B',
               'C', 'C#', 'D', 'D#', 'E', 'F', 'F#')
PIANO_ROWS = ("sd ghj l; \\", "zxcvbnm,./'")
MAX_SLOTS = len(PIANO_KEYS)
BANK_SIZES = (STANDARD_SLOTS, MAX_SLOTS)
PIANO_HINT = "Piano   Z X C V B N M , . / '   |   S D G H J L ; \\"
PIANO_CELLS = tuple((row, keys.index(k)) for k in PIANO_KEYS
                    for row, keys in enumerate(PIANO_ROWS) if k in keys)


def cell(slot):
    row, col = divmod(slot, 4)
    return 3 - row, col


def move(slot, dy, dx):
    row, col = cell(slot)
    row = max(0, min(3, row + dy))
    col = max(0, min(3, col + dx))
    return (3 - row)*4 + col


def pixels(slot):
    row, col = cell(slot)
    first = row*16 + col*2
    return first, first+1, first+8, first+9


@dataclass(frozen=True)
class Layout:
    # Screen snapshots must still compare equal after a process boundary.
    cols: int
    rows: int
    origin: str = "Bottom left"
    count: int = STANDARD_SLOTS
    piano = False
    pitched = False

    @property
    def size(self):
        return self.cols * self.rows

    @property
    def pages(self):
        return (self.count + self.size - 1) // self.size

    def slots(self, slot):
        start = slot // self.size * self.size
        return range(start, min(start + self.size, self.count))

    def turn(self, slot):
        page, index = divmod(slot, self.size)
        target = ((page + 1) % self.pages) * self.size + index
        if self.size == 12:
            # Keep the same cell when possible. Otherwise use the nearest
            # occupied row in this column, including pad 16 above pad 13.
            while target >= self.count:
                target -= self.cols
        return min(target, self.count - 1)

    def cell(self, slot):
        row, col = divmod(slot % self.size, self.cols)
        if self.origin == "Bottom left":
            row = self.rows - 1 - row
        return row, col

    def move(self, slot, dy, dx):
        row, col = self.cell(slot)
        if not (0 <= row+dy < self.rows and 0 <= col+dx < self.cols):
            return slot
        row_step = -dy if self.origin == "Bottom left" else dy
        candidate = slot + row_step*self.cols + dx
        return candidate if candidate < self.count else slot

    def position(self, slot):
        return self.cell(slot)

    def leds(self, slot):
        start = self.pixel(slot)
        return start, start+1, start+8, start+9

    def pixel(self, slot):
        row, col = self.cell(slot)
        y = 1+4*row if self.rows == 2 else row*(3 if self.rows == 3 else 2)
        return 8*y + col*(3 if self.cols == 3 else 2)


@dataclass(frozen=True)
class PianoLayout(Layout):
    count: int = MAX_SLOTS
    piano = True
    notes: tuple = PIANO_NOTES
    pitched: bool = False

    def slots(self, slot):
        # Piano always has one page, even when no note is highlighted (-1).
        return range(self.size)

    @property
    def span(self):
        # The last accidental extends half a pad beyond the last natural.
        return self.cols + .5

    def pad_rect(self, slot, width, height, gap, aspect):
        """Center the two rows, keeping the pad proportions of this display."""
        row, col = self.position(slot)
        step = (width + gap) / self.span
        w = int(step) - gap
        h = round(w / aspect)
        x = round(col * step)
        y = (height - 2*h - gap)//2 + row * (h + gap)
        return x, y, w, h

    def sounding(self, bank):
        with bank.lock:
            name = bank.key_note
            held = {env.key_name for slot, _, _, env in bank.voices.values()
                    if slot == bank.chromatic and env.release_at is None}
            # Highlight every actual pitch. The border identifies the input
            # key even when BGW maps it to a different root or octave.
            root = bank.chords.focus(bank.key_group.groups.get(bank.chromatic)) if bank.chords.enabled else None
            if root is not None:
                from midi_settings import note_name
                name = note_name(root + bank.pads[bank.chromatic].transpose)
            else:
                held.add(name)  # Brief flash for clips shorter than one display frame.
        return (self.notes.index(name) if name in self.notes else -1,
                {i for i,n in enumerate(self.notes) if n in held})

    @property
    def size(self):
        return len(PIANO_KEYS)

    def cell(self, slot):
        return PIANO_CELLS[slot % self.size]

    def position(self, slot):
        row, col = self.cell(slot)
        return row, col + .5 if row == 0 else col

    def move(self, slot, dy, dx):
        row, col = self.position(slot)
        # Skip the E/F and B/C gaps. At the edge stay on this key.
        candidates = []
        for other in self.slots(slot):
            y, x = self.position(other)
            if y == row + dy and (not dx or (x-col)*dx > 0):
                candidates.append((abs(x-col), other))
        return min(candidates)[1] if candidates else slot

    def pixel(self, slot):
        # The lower 12 pads retain 2x2 blocks. Share the upper two rows
        # between pads 13–16 and 17–19, with two distinct LEDs per pad.
        if slot < 12:
            return pixels(slot)[0]
        return (8 if slot < 16 else 0) + slot % 4 * 2

    def leds(self, slot):
        if slot < 12:
            return super().leds(slot)
        first = self.pixel(slot)
        return first, first + 1


LAYOUTS = {
    '3x3': Layout(3, 3), '4x2': Layout(4, 2),
    '4x3': Layout(4, 3), '3x4': Layout(3, 4), '4x4': Layout(4, 4),
    PIANO: PianoLayout(len(PIANO_ROWS[1]), 2),
}
MAX_PAGE_SIZE = max(layout.size for layout in LAYOUTS.values())

ORIGINS = ('Bottom left', 'Top left')


def configured_count(values, bank=None):
    if values.get('pad_layout') == PIANO or getattr(bank, 'slot_count', None) == MAX_SLOTS:
        return MAX_SLOTS
    return STANDARD_SLOTS


def _grids(count):
    return {(name, origin): layout if layout.piano else Layout(layout.cols, layout.rows, origin, count)
            for name, layout in LAYOUTS.items() for origin in ORIGINS}


GRIDS = _grids(STANDARD_SLOTS)
EXTENDED_GRIDS = _grids(MAX_SLOTS)


def should_reset_origin(previous, layout):
    return previous != layout and layout in ('3x3', '4x3', '3x4')


@lru_cache(maxsize=32)
def octave(root):
    from midi_settings import note_name
    grid = LAYOUTS[PIANO]
    return PianoLayout(grid.cols, grid.rows, notes=tuple(note_name(root+i) for i in range(grid.size)),
                       pitched=True)


def key_target(bank):
    # The armed Piano shows actual sample slots. Never apply the octave
    # offset to a recording destination, even when Key Mode is still on.
    slot = getattr(bank, 'chromatic', None)
    if getattr(bank, 'key_mode_holds', None):
        return None  # The modifier selects real sample pads, even on a high octave.
    if slot is not None and bank.pad_layout == PIANO and bank.record_button.source is not None:
        return None
    return slot


def grid(bank):
    grids = EXTENDED_GRIDS if getattr(bank, 'slot_count', STANDARD_SLOTS) == MAX_SLOTS else GRIDS
    layout = grids[bank.pad_layout, getattr(bank, 'pad_origin', ORIGINS[0])]
    if layout.piano:
        slot = key_target(bank)
        if slot is not None and not bank.slice_count:
            return octave(bank.mapping['root'] + bank.pads[slot].transpose + 12 * bank.key_octave)
    return layout
