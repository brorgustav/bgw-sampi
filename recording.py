"""Fixed-capacity mono rows and reusable Key Mode scratch space."""
import numpy as np


class Rows:
    def __init__(self, capacity):
        self.shape = (16, capacity)
        self.rows = [np.zeros(capacity, np.int16) for _ in range(16)]
        self.clips = self.rows.copy()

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
        for i in range(16):
            data[i, :len(self[i])] = self[i]
        return data

    def copy(self):
        return np.asarray(self)


class Interpolator:
    def __init__(self, block):
        self.points = np.empty(block, np.float64)
        self.index = np.empty(block, np.intp)
        self.samples = np.empty(block, np.int16)
        self.left = np.empty(block, np.float32)
        self.wave = np.empty(block, np.float64)

    def render(self, source, frames, pos, step, loop, period=None, fade=0, crossfade=0):
        n = len(frames)
        if not n:
            return self.wave[:0]
        # Most blocks lie entirely inside a loop. Only wrap or blend blocks
        # that touch the seam, including the right interpolation neighbour.
        last = pos + (n-1)*step
        if period is None and loop and last < len(source)-1:
            loop = False
            if crossfade <= pos and last < len(source)-crossfade-1:
                crossfade = 0
        if (step == 1 and pos == int(pos) and crossfade <= pos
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
        else:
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
        source.take(index, mode='clip', out=samples)
        left[:] = samples
        if crossfade:
            self.blend(source, index, left, crossfade)
        points -= index
        index += 1
        source.take(index, mode='wrap' if loop else 'clip', out=samples)
        if crossfade:
            wave[:] = samples
            self.blend(source, index % len(source), wave, crossfade)
            wave -= left
        else:
            np.subtract(samples, left, out=wave)
        wave *= points
        wave += left
        if period is not None:
            wave[silent] = 0
            if fade >= 2:
                wave *= gain
        return wave

    @staticmethod
    def blend(source, index, values, width):
        # Blend opposite edges toward their shared midpoint without changing BPM.
        edge = np.minimum(index, len(source)-1-index)
        weight = np.clip(1 - edge / width, 0, 1) * .5
        opposite = source.take(len(source)-1-index, mode='clip')
        values += (opposite-values)*weight
