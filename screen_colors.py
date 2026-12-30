"""Shared display preferences. Pad colors and warnings keep their own meaning."""
from typing import NamedTuple


FONT_SIZES = ('Compact', 'Large')
DEFAULT_FONT = 'Large'


def large_font(options):
    return options.get('screen_font', DEFAULT_FONT) == 'Large'


class Accent(NamedTuple):
    rgb: str
    xterm: int


ACCENTS = {
    'Mint': Accent('#52e3ca', 86),
    'Amber': Accent('#ffc257', 215),
    'White': Accent('#ffffff', 231),
    'Pink': Accent('#ff83bc', 211),
}
