"""Shared interface accents. Pad colors and warnings keep their own meaning."""
from typing import NamedTuple


class Accent(NamedTuple):
    rgb: str
    xterm: int


ACCENTS = {
    'Mint': Accent('#52e3ca', 86),
    'Amber': Accent('#ffc257', 215),
    'White': Accent('#ffffff', 231),
    'Pink': Accent('#ff83bc', 211),
}
