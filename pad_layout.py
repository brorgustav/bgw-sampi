"""Pad identity stays fixed. Screen coordinates begin at the top left."""
from dataclasses import dataclass
from functools import lru_cache

from bgwxchords import TONICS, melody_key


STANDARD_SLOTS = 16
PIANO = 'Piano'
# Preserve the original C–D# bindings. The last three keys play E, F and F#.
PIANO_KEYS = "zsxdcvgbhnjm,l.;/'\\"
# The typing shortcuts and the old sequencer format each cover 19 pads.
# Neither is a limit on the number of sounds in a project.
PIANO_SIZE = len(PIANO_KEYS)
BANK_SIZES = (STANDARD_SLOTS, PIANO_SIZE, 25, 32, 37)
MAX_SLOTS = BANK_SIZES[-1]
SLOT_OPTIONS = (0, *BANK_SIZES[1:])  # Auto keeps the original size of each layout.
PIANO_HINT = 'Pads 1-19   ' + ' '.join(PIANO_KEYS.upper())
PIANO_NOTES = tuple(TONICS[n % 12] for n in range(PIANO_SIZE))
AUTO_NOTE = -1


def highest_start(count):
    """Leave room for every key, including the second octave setting."""
    return 128 - count - 12


# Keep saved starting notes valid. Local pitches are independent of MIDI input.
PIANO_STARTS = (*range(60), AUTO_NOTE, *range(60, highest_start(PIANO_SIZE)+1))


def first_note(start, root):
    """The first local key can differ from the note that plays unity pitch."""
    return root if start == AUTO_NOTE else start


def _cells(start, count=PIANO_SIZE):
    # A leading sharp occupies the first half-column, before the first
    # natural. The two rows use the same classification as Korg playback.
    cells = []
    naturals = 0
    sharp_first = not melody_key(start)
    for n in range(start, start + count):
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
        start = ((page + 1) % self.pages) * self.size
        target = start + index
        if self.size == 12:
            # Keep the same cell when possible. Otherwise use the nearest
            # occupied row in this column, including pad 16 above pad 13.
            while target >= self.count and target - self.cols >= start:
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
    count: int = PIANO_SIZE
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

    @property
    def split(self):
        """First slot of the upper register on small screens, or zero."""
        if self.size <= PIANO_SIZE:
            return 0
        return 12 if self.size == 25 else (self.size + 1) // 2

    def register(self, slot):
        """Return the visible half of a folded keyboard, low notes at the bottom."""
        if not self.split:
            return range(self.size)
        return range(self.split) if slot < self.split else range(self.split, self.size)

    def pad_rect(self, slot, width, height, gap):
        """Fold longer keyboards into two registers without changing pad IDs."""
        row, col = self.position(slot)
        start = 0
        span = self.span
        if self.split:
            keys = self.register(slot)
            left = self.position(keys.start)[1]
            col -= left
            span = self.position(keys.stop - 1)[1] - left + 1
            height = (height - 3*gap) // 2
            if slot < self.split:
                start = height + 3*gap
        step = (width + gap) / span
        w = int(step) - gap
        h = min(round(w * 2.1), (height - gap) // 2)
        row_gap = min(2 * gap, height - 2*h)
        x = round(col * step)
        y = (height - 2*h - row_gap) // 2 + row * (h + row_gap)
        return x, start + y, w, h

    def sounding(self, bank):
        from midi_settings import note_name, shift_note_name
        with bank.lock:
            name = bank.key_note
            voices = bank.display_keys(bank.chromatic)
            transposed = bank.piano_transposed
            held = set()
            for key, (slot, _, _, env) in voices.items():
                if env.release_at is not None or (env.delay is not None and env.overlap is None):
                    continue
                if not transposed and bank.chords.enabled and key in bank.chords.labels:
                    held.update(note_name(n) for n in bank.chords.piano_pitches(key))
                else:
                    shift = bank.pads[slot].transpose if not transposed else 0
                    held.add(shift_note_name(env.key_name, -shift) if shift else env.key_name)
            # Keep the border on the triggering key, independently of voicing.
            focus = bank.chords.focus(voices) if bank.chords.enabled else None
            if focus is not None:
                primary, root = focus
                shift = bank.pads[primary].transpose if transposed and bank.chords.preset != 'Korg' else 0
                name = note_name(root + shift)
            else:
                if not transposed and name and not bank.chords.enabled:
                    # The brief flash for an ended one-shot can outlive its voice.
                    slot = next((i for i,_,_,env in reversed(voices.values()) if env.key_name == name),
                                bank.key_flash[1] if bank.key_flash else bank.chromatic)
                    if bank.pads[slot].transpose:
                        name = shift_note_name(name, -bank.pads[slot].transpose)
                held.add(name)  # Brief flash for clips shorter than one display frame.
        return (self.notes.index(name) if name in self.notes else -1,
                {i for i,n in enumerate(self.notes) if n in held})

    @property
    def size(self):
        return self.count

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
        if self.size > PIANO_SIZE:
            # Use two LEDs per pad up to 32 slots, then one per pad.
            width = 2 if self.size <= 32 else 1
            row, col = divmod(slot * width, 8)
            return (7 - row) * 8 + col
        # The lower 12 pads retain 2x2 blocks. Share the upper two rows
        # between pads 13–16 and 17–19, with two distinct LEDs per pad.
        if slot < 12:
            return pixels(slot)[0]
        return (8 if slot < 16 else 0) + slot % 4 * 2

    def leds(self, slot):
        if self.size > PIANO_SIZE:
            first = self.pixel(slot)
            return (first, first+1) if self.size <= 32 else (first,)
        if slot < 12:
            return super().leds(slot)
        first = self.pixel(slot)
        return first, first + 1


@lru_cache(maxsize=64)
def piano_pads(first, count=PIANO_SIZE):
    cells = _cells(first, count)
    notes = tuple(TONICS[(first+i) % 12] for i in range(count))
    return PianoLayout(sum(row for row,_ in cells), 2, count=count, notes=notes, cells=cells)


LAYOUTS = {
    '3x3': Layout(3, 3), '4x2': Layout(4, 2),
    '4x3': Layout(4, 3), '3x4': Layout(3, 4), '4x4': Layout(4, 4),
    PIANO: piano_pads(0),
}
MAX_PAGE_SIZE = MAX_SLOTS  # Piano is always one page.

ORIGINS = ('Bottom left', 'Top left')


def layout_count(layout, slots):
    return max(slots, PIANO_SIZE if layout == PIANO else STANDARD_SLOTS)


def bank_size(required):
    """Smallest supported project size that contains this many pads."""
    return next(size for size in BANK_SIZES if size >= required)


def configured_count(values, bank=None):
    requested = layout_count(values.get('pad_layout'), values.get('pad_slots', 0))
    return max(requested, getattr(bank, 'slot_count', STANDARD_SLOTS))


def learn_count(values, bank=None):
    """Map the chosen keyboard span even when a larger project remains open."""
    return values.get('pad_slots') or configured_count(values, bank)


def single_page(values, bank=None):
    layout = LAYOUTS[values['pad_layout']]
    return layout.piano or layout.size >= configured_count(values, bank)


@lru_cache(maxsize=len(BANK_SIZES))
def _grids(count):
    return {(name, origin): piano_pads(0, max(PIANO_SIZE, count)) if layout.piano
            else Layout(layout.cols, layout.rows, origin, count)
            for name, layout in LAYOUTS.items() for origin in ORIGINS}


GRIDS = _grids(STANDARD_SLOTS)
EXTENDED_GRIDS = _grids(PIANO_SIZE)


def should_reset_origin(previous, layout):
    return previous != layout and layout in ('3x3', '4x3', '3x4')


@lru_cache(maxsize=32)
def octave(root, count=PIANO_SIZE):
    from midi_settings import note_name
    grid = piano_pads(root % 12, count)
    return PianoLayout(grid.cols, grid.rows, count=count, notes=tuple(note_name(root+i) for i in range(count)),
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
    count = getattr(bank, 'slot_count', STANDARD_SLOTS)
    if bank.pad_layout == PIANO:
        count = max(PIANO_SIZE, count)
        first = bank.piano_root
        slot = key_target(bank)
        if slot is not None and not bank.slice_count:
            korg = bank.chords.enabled and bank.chords.preset == 'Korg'
            shift = bank.pads[slot].transpose if bank.piano_transposed and not korg else 0
            return octave(first + shift + 12 * bank.key_octave, count)
        return piano_pads(first % 12, count)
    return _grids(count)[bank.pad_layout, getattr(bank, 'pad_origin', ORIGINS[0])]
