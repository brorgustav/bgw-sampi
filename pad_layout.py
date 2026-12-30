"""Pad identity stays fixed. Screen coordinates begin at the top left."""
from dataclasses import dataclass
from functools import lru_cache

from bgwxchords import TONICS, melody_key


STANDARD_SLOTS = 16
PIANO = 'Piano'
# Preserve the original C–D# bindings. The last three keys play E, F and F#.
PIANO_KEYS = "zsxdcvgbhnjm,l.;/'\\"
MAX_SLOTS = len(PIANO_KEYS)
BANK_SIZES = (STANDARD_SLOTS, MAX_SLOTS)
PIANO_HINT = 'Pads 1-19   ' + ' '.join(PIANO_KEYS.upper())
PIANO_NOTES = tuple(TONICS[n % 12] for n in range(MAX_SLOTS))
AUTO_NOTE = -1
# Place Auto next to middle C. Keep both 19-key octaves within MIDI 0–127.
PIANO_STARTS = (*range(60), AUTO_NOTE, *range(60, 128 - (MAX_SLOTS - 1) - 12))


def first_note(start, root):
    """The first local key can differ from the note that plays unity pitch."""
    return root if start == AUTO_NOTE else start


def _cells(start):
    # A leading sharp occupies the first half-column, before the first
    # natural. The two rows use the same classification as Korg playback.
    cells = []
    naturals = 0
    sharp_first = not melody_key(start)
    for n in range(start, start + MAX_SLOTS):
        if melody_key(n):
            cells.append((1, naturals))
            naturals += 1
        else:
            cells.append((0, naturals - 1 + sharp_first))
    return tuple(cells)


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
    cells: tuple = _cells(0)

    def slots(self, slot):
        # Piano always has one page, even when no note is highlighted (-1).
        return range(self.size)

    @property
    def span(self):
        return self.position(self.size - 1)[1] + 1

    def pad_rect(self, slot, width, height, gap):
        """Center two staggered rows of compact keys, about twice as tall as wide."""
        row, col = self.position(slot)
        step = (width + gap) / self.span
        w = int(step) - gap
        h = min(round(w * 2.1), (height - gap) // 2)
        row_gap = min(2 * gap, height - 2*h)
        x = round(col * step)
        y = (height - 2*h - row_gap) // 2 + row * (h + row_gap)
        return x, y, w, h

    def sounding(self, bank):
        with bank.lock:
            name = bank.key_note
            primary = bank.primary_sound(bank.chromatic)
            held = {env.key_name for slot, _, _, env in bank.voices.values()
                    if slot == primary and env.release_at is None and env.delay is None}
            # Highlight every actual pitch. The border identifies the input
            # key even when BGW maps it to a different root or octave.
            root = bank.chords.focus(bank.key_group.groups.get(primary)) if bank.chords.enabled else None
            if root is not None:
                from midi_settings import note_name
                # Korg uses the physical input row even when the generated
                # pitches are shifted by the pad or white-key transpose.
                shift = 0 if bank.chords.preset == 'Korg' else bank.pads[primary].transpose
                name = note_name(root + shift)
            else:
                held.add(name)  # Brief flash for clips shorter than one display frame.
        return (self.notes.index(name) if name in self.notes else -1,
                {i for i,n in enumerate(self.notes) if n in held})

    @property
    def size(self):
        return len(PIANO_KEYS)

    def cell(self, slot):
        return self.cells[slot % self.size]

    def position(self, slot):
        row, col = self.cell(slot)
        return row, col + .5 if row != self.cells[0][0] else col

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


@lru_cache(maxsize=12)
def piano_pads(first):
    cells = _cells(first)
    notes = tuple(TONICS[(first+i) % 12] for i in range(MAX_SLOTS))
    return PianoLayout(sum(row for row,_ in cells), 2, notes=notes, cells=cells)


LAYOUTS = {
    '3x3': Layout(3, 3), '4x2': Layout(4, 2),
    '4x3': Layout(4, 3), '3x4': Layout(3, 4), '4x4': Layout(4, 4),
    PIANO: piano_pads(0),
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
    grid = piano_pads(root % 12)
    return PianoLayout(grid.cols, grid.rows, notes=tuple(note_name(root+i) for i in range(grid.size)),
                       pitched=True, cells=grid.cells)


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
        first = bank.piano_root
        slot = key_target(bank)
        if slot is not None and not bank.slice_count:
            korg = bank.chords.enabled and bank.chords.preset == 'Korg'
            shift = 0 if korg else bank.pads[slot].transpose
            return octave(first + shift + 12 * bank.key_octave)
        return piano_pads(first % 12)
    return layout
