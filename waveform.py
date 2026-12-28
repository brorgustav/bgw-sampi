"""Shared time windows and peak fitting. Scan PCM outside the audio lock."""
from dataclasses import dataclass

import numpy as np


GLYPHS = ' .:-=+*#%@'


PANEL_COLUMNS = 110


def zoom_limit(length, columns):
    """Last reversible power-of-two step, at one source frame per column."""
    return 1 << ((max(int(length), 1)-1)//max(1, int(columns))).bit_length()


@dataclass(frozen=True)
class Window:
    length: int
    first: int
    stop: int           # Exclusive, like the audio and trim ranges.
    label: str

    @property
    def span(self):
        return self.stop - self.first

    @property
    def zoomed(self):
        return self.span < self.length

    def column(self, frame, columns):
        if frame is None or not self.first <= frame < self.stop:
            return -1
        return int((frame-self.first)*columns//self.span)

    def marker(self, frame, *, end=False):
        # A right boundary belongs to its preceding frame, even at clip end.
        if not self.first <= frame-int(end) < self.stop:
            return -1
        if self.zoomed and self.span > 1:
            return int(frame-self.first-int(end))*100/(self.span-1)
        return int((frame-self.first)*100/self.span)

    def locator(self, columns):
        """Show the visible interval in the context of the whole sample."""
        left = self.first*columns//self.length
        right = (self.stop-1)*columns//self.length + 1
        return '-'*left + '='*(right-left) + '-'*(columns-right)


def marker_window(length, columns, frame, zoom=1, *, fine=False):
    """Center a source frame when possible. Never add padding beyond the clip."""
    limit = zoom_limit(length, columns)
    zoom = limit if fine else min(limit, max(1, zoom))
    span = min(length, max(columns, (length+zoom-1)//zoom))
    first = max(0, min(length-span, int(frame)-span//2))
    label = '1:1' if zoom > 1 and span == columns else f'{zoom}x'
    return Window(length, first, first+span, label)


def fine_active(bank, slot, edge, now):
    flash = bank.trim_flash
    return bool(flash and flash[0] == slot and now < flash[1] and flash[2]
                and bank.trim_edge == edge)


def strip_window(bank, slot, key, columns, now):
    """Show nearby audio on long clips. Keep several 1% nudges in view."""
    length = bank.lengths[slot]
    if key not in ('trim_start', 'trim_end'):
        return Window(length, 0, length, '1x')
    edge = int(key == 'trim_end')
    frame = bank.bounds(slot)[edge] - edge
    zoom = min(16, zoom_limit(length, bank.sample_rate*2))
    return marker_window(length, columns, frame, zoom,
                         fine=fine_active(bank, slot, edge, now))


def _bins(length, width):
    # Frame i appears in column i * width // length, just like trim markers.
    return (np.arange(width) * length + width - 1) // width


def _magnitudes(samples, width):
    bins = _bins(len(samples), width)
    # Widen only the extrema. In int16, negating -32768 overflows.
    return np.maximum(np.maximum.reduceat(samples, bins).astype(np.int32),
                      -np.minimum.reduceat(samples, bins).astype(np.int32))


def _peak(samples):
    return max(int(samples.max()), -int(samples.min()))


def _scale(values, height):
    peak = max(1, int(values.max()))
    return (values * height + peak - 1) // peak


def _fit(samples, values, height, start, stop):
    """Fit the visible cut. Keep excluded material at its original overview scale."""
    bars = _scale(values, height)
    n, width = len(samples), len(values)
    if start >= stop or (start == 0 and stop == n):
        return bars
    left, right = start * width // n, (stop - 1) * width // n
    kept = values[left:right+1].copy()
    # Loud frames just outside either marker can share a column with the cut.
    if left == right:
        kept[0] = _peak(samples[start:stop])
    else:
        kept[0] = _peak(samples[start:((left+1)*n + width-1)//width])
        kept[-1] = _peak(samples[(right*n + width-1)//width:stop])
    if kept.max() < values.max():
        bars[left:right+1] = _scale(kept, height)
    return bars


def _live(samples, width, previous):
    """Summarize append-only takes without skipping transients or rescanning old PCM."""
    block = 128
    count, tail = divmod(len(samples), block)
    if count < width:
        return _magnitudes(samples, width), None
    done = len(previous) if previous is not None else 0
    if count > done:
        more = _magnitudes(samples[done*block:count*block], count-done)
        previous = more if not done else np.concatenate((previous, more))
    values = np.append(previous, np.int32(_peak(samples[-tail:]))) if tail else previous
    return np.maximum.reduceat(values, _bins(len(values), width)), previous


@dataclass(frozen=True, eq=False)
class Preview:
    source: np.ndarray
    window: tuple
    bounds: tuple | None
    peaks: np.ndarray
    bars: tuple
    blocks: np.ndarray | None


def preview(source, first, end, columns, height, *, bounds=None, live=False, cache=None):
    """Return one immutable frame. Reuse its peaks while only the markers move."""
    if source is None or end <= first or columns <= 0:
        return None
    samples = source[first:end]
    n = len(samples)
    if not n:
        return None
    width = min(n, columns)
    window = (first, end, columns, height, live)
    same = cache is not None and cache.source is source
    unchanged = same and cache.window == window
    if unchanged and cache.bounds == bounds:
        return cache
    blocks = None
    if live:
        growing = same and cache.window[0] == first and cache.window[1] <= end
        values, blocks = _live(samples, width, cache.blocks if growing else None)
    else:
        values = cache.peaks if unchanged else _magnitudes(samples, width)
    a, z = bounds or (first, end)
    levels = _fit(samples, values, height, max(0, a-first), min(n, z-first))
    if width < columns:
        # Expand short clips at the same floor-rounded columns as their markers.
        levels = levels[((np.arange(columns)+1)*width - 1)//columns]
    bars = tuple(levels.tolist())
    if unchanged and bars == cache.bars:
        bars = cache.bars
    return Preview(source, window, bounds, values, bars, blocks)


def fit_columns(levels, width):
    """Reduce display resolution without dropping the tallest bar or the tail."""
    n = len(levels)
    if n <= width:
        return levels
    return tuple(max(levels[j*n//width:(j+1)*n//width]) for j in range(width))


def text(samples, columns):
    if not len(samples) or columns <= 0:
        return ''
    values = _magnitudes(samples, min(columns, len(samples)))
    return ''.join(GLYPHS[i] for i in _scale(values, len(GLYPHS)-1))
