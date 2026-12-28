"""Pad identity stays fixed. Screen coordinates begin at the top left."""
from dataclasses import dataclass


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

    @property
    def size(self):
        return self.cols * self.rows

    def slots(self, slot):
        start = slot // self.size * self.size
        return range(start, min(start + self.size, 16))

    def turn(self, slot):
        if self.size == 16:
            return slot
        if slot >= self.size:
            return slot - self.size
        target = self.size + slot
        if self.size == 12:
            # Keep the same cell when possible. Otherwise use the nearest
            # occupied row in this column, including pad 16 above pad 13.
            while target >= 16:
                target -= self.cols
        return min(target, 15)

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
        return candidate if candidate < 16 else slot

    def pixel(self, slot):
        row, col = self.cell(slot)
        y = 1+4*row if self.rows == 2 else row*(3 if self.rows == 3 else 2)
        return 8*y + col*(3 if self.cols == 3 else 2)


LAYOUTS = {
    '3x3': Layout(3, 3), '4x2': Layout(4, 2),
    '4x3': Layout(4, 3), '3x4': Layout(3, 4), '4x4': Layout(4, 4),
}
MAX_PAGE_SIZE = max(layout.size for layout in LAYOUTS.values() if layout.size < 16)

ORIGINS = ('Bottom left', 'Top left')
GRIDS = {(name, origin): Layout(layout.cols, layout.rows, origin)
         for name, layout in LAYOUTS.items() for origin in ORIGINS}


def should_reset_origin(previous, layout):
    return previous != layout and layout in ('3x3', '4x3', '3x4')


def grid(bank):
    return GRIDS[bank.pad_layout, getattr(bank, 'pad_origin', ORIGINS[0])]
