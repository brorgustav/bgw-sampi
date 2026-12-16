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
