"""Pad identity stays fixed. Screen coordinates begin at the top left."""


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


def page(slot):
    return slot // 9


def page_slots(slot):
    start = page(slot)*9
    return range(start, min(start+9, 16))


def turn(slot):
    # Keep the same physical key when possible. Page two ends at key 7.
    return slot-9 if page(slot) else min(slot+9, 15)


def calculator_cell(slot):
    row, col = divmod(slot % 9, 3)
    return 2-row, col


def calculator_move(slot, dy, dx):
    row, col = calculator_cell(slot)
    row, col = row+dy, col+dx
    if not (0 <= row < 3 and 0 <= col < 3):
        return slot
    candidate = page(slot)*9 + (2-row)*3 + col
    return candidate if candidate < 16 else slot


def calculator_pixels(slot):
    row, col = calculator_cell(slot)
    first = row*24 + col*3
    return first, first+1, first+8, first+9
