"""Fixed-capacity mono rows and reusable Key Mode scratch space."""
import numpy as np
from pad_layout import STANDARD_SLOTS


class Rows:
    def __init__(self, capacity, count=STANDARD_SLOTS):
        self.shape = (count, capacity)
        self.rows = [np.zeros(capacity, np.int16) for _ in range(count)]
        self.clips = self.rows.copy()

    def extend(self, count):
        """Keep existing clips and any zero-based recording views intact."""
        if count > self.shape[0]:
            extra = [np.zeros(self.shape[1], np.int16) for _ in range(count-self.shape[0])]
            self.rows.extend(extra)
            self.clips.extend(extra)
            self.shape = count, self.shape[1]

    def publish(self, i, start=0, end=None):
        """Install a zero-based view once, retaining the full allocation for reuse."""
        self.clips[i] = self.rows[i][start:end]
        return self.clips[i]

    def __getitem__(self, key):
        i, column = key if isinstance(key, tuple) else (key, slice(None))
        return self.clips[i][column]

    def __setitem__(self, key, value):
        i, column = key if isinstance(key, tuple) else (key, slice(None))
        self.clips[i][column] = value

    def __array__(self, dtype=None, copy=None):
        data = np.zeros(self.shape, dtype=dtype or np.int16)
        for i in range(self.shape[0]):
            data[i, :len(self[i])] = self[i]
        return data

    def copy(self):
        return np.asarray(self)


class Interpolator:
    def __init__(self, block):
        self.points = np.empty(block, np.float64)
        # At a loop seam we blend both interpolation neighbours together.
        # Reserve the second half up front instead of allocating per voice.
        self.index = np.empty(2*block, np.intp)
        self.samples = np.empty(2*block, np.int16)
        self.opposite = np.empty(2*block, np.intp)
        self.mirror = np.empty(2*block, np.int16)
        self.weight = np.empty(2*block, np.float64)
        self.blended = np.empty(2*block, np.float64)
        self.left = np.empty(block, np.float32)
        self.wave = np.empty(block, np.float64)

    def render(self, source, frames, pos, step, loop, period=None, fade=0, crossfade=0,
               *, ramp=False):
        n = len(frames)
        if not n:
            return self.wave[:0]
        # Most blocks lie entirely inside a loop. Only wrap or blend blocks
        # that touch the seam, including the right interpolation neighbour.
        # A pitch glide has already populated the sample positions.
        last = self.points[n-1] if ramp else pos + (n-1)*step
        if period is None and loop and last < len(source)-1:
            loop = False
            if crossfade <= pos and last < len(source)-crossfade-1:
                crossfade = 0
        if (not ramp and step == 1 and pos == int(pos) and crossfade <= pos
                and pos + n <= len(source)-crossfade and (period is None or pos+n <= period)):
            self.wave[:n] = source[int(pos):int(pos)+n]
            return self.wave[:n]
        points = self.points[:n]
        if period is not None:
            np.add(frames, pos, out=points)
            if pos + n > period:
                np.remainder(points, period, out=points)
            points *= step
            edge = max(crossfade, fade)
            if points[-1] < len(source)-edge-1 and points[0] >= edge and pos+n <= period:
                period = None
                crossfade = 0
        elif not ramp:
            np.multiply(frames, step, out=points)
            points += pos
        if period is not None:
            silent = points >= len(source)
            if fade >= 2:
                gain = np.clip(np.minimum(points, len(source)-1-points)/(fade-1), 0, 1)
        elif loop:
            np.remainder(points, len(source), out=points)
        elif points[-1] >= len(source):
            n = int(points.searchsorted(len(source)))
            points = points[:n]
        index, samples = self.index[:n], self.samples[:n]
        left, wave = self.left[:n], self.wave[:n]
        index[:] = points
        points -= index
        if crossfade:
            whole = not ramp and step == 1 and pos == int(pos)
            values = self._blend(source, n, loop, crossfade, whole)
            left[:] = values[:n]
            if whole:
                wave[:] = left
            else:
                np.subtract(values[n:], left, out=wave)
                wave *= points
                wave += left
        else:
            source.take(index, mode='clip', out=samples)
            left[:] = samples
            index += 1
            source.take(index, mode='wrap' if loop else 'clip', out=samples)
            np.subtract(samples, left, out=wave)
            wave *= points
            wave += left
        if period is not None:
            wave[silent] = 0
            if fade >= 2:
                wave *= gain
        return wave

    def _blend(self, source, n, loop, width, whole):
        # The first n indices are already populated. At unit speed and a
        # whole-sample position the right neighbour contributes nothing.
        size = n if whole else 2*n
        index = self.index[:size]
        if not whole:
            np.add(index[:n], 1, out=index[n:])
        samples, mirror = self.samples[:size], self.mirror[:size]
        source.take(index, mode='wrap' if loop else 'clip', out=samples)
        if not whole:
            np.remainder(index[n:], len(source), out=index[n:])

        # Blend toward the opposite edge. The weight falls from 1/2 to 0
        # over "width" samples. Reuse the consumed indices for edge distance.
        opposite, weight = self.opposite[:size], self.weight[:size]
        np.subtract(len(source)-1, index, out=opposite)
        source.take(opposite, mode='clip', out=mirror)
        np.minimum(index, opposite, out=index)
        np.clip(index, 0, width, out=index)
        np.divide(index, width, out=weight)
        np.subtract(1., weight, out=weight)
        weight *= .5
        values = self.blended[:size]
        np.subtract(mirror, samples, out=values, dtype=np.float64)
        values *= weight
        values += samples
        return values
