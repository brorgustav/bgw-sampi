"""Input callback, threshold detection and pre-roll for Bank."""
import numpy as np


class Capture:
    def capture(self, block, channels):
        data = np.frombuffer(block, dtype=np.int16)[::channels]
        if not len(data):
            return
        size = len(self.capture_buffer)
        gain = self.input_gain
        captured_take = None
        peak = 0
        for offset in range(0, len(data), size):
            chunk = data[offset:offset+size]
            if gain != 100:
                scaled = self.gain_buffer[:len(chunk)]
                np.multiply(chunk, gain/100, out=scaled, dtype=np.float32)
                np.clip(scaled, -32768, 32767, out=scaled)
                chunk = self.capture_buffer[:len(chunk)]
                chunk[:] = scaled
            level = max(int(chunk.max()), -int(chunk.min()))
            peak = max(peak, level)
            with self.lock:
                if self.owner == 'resample':
                    return None
                if self.armed and level >= self.trigger_level:
                    first = int(self._threshold_hits(chunk, self.trigger_level).argmax())
                    self._remember(chunk[:first])
                    self._begin_take()
                    self._append(chunk[first:])
                    if not self.recording:
                        break
                elif self.recording and not self.armed:
                    remaining = self.audio.shape[1] - self.lengths[self.target]
                    self._append(chunk)
                    if remaining <= len(chunk):
                        break
                else:
                    self._remember(chunk)
                captured_take = self.take_id
        self.peak = peak
        return captured_take if self.recording else None

    def _threshold_hits(self, chunk, threshold):
        # Widen before abs so the full-scale negative sample stays detectable.
        magnitude = self.magnitudes[:len(chunk)]
        mask = self.hits[:len(chunk)]
        np.absolute(chunk, dtype=np.int32, out=magnitude)
        np.greater_equal(magnitude, threshold, out=mask)
        return mask

    def _remember(self, data):
        n = min(len(data), len(self.history))
        if n:
            pos = self.history_pos
            first = min(n, len(self.history)-pos)
            self.history[pos:pos+first] = data[len(data)-n:len(data)-n+first]
            if n > first:
                self.history[:n-first] = data[-(n-first):]
            self.history_pos = (pos+n) % len(self.history)
            self.available = min(len(self.history), self.available + n)

    def recent(self, n):
        pos = self.history_pos
        if n <= pos:
            return self.history[pos-n:pos]
        if pos == 0:
            return self.history[-n:]
        return np.concatenate((self.history[pos-n:], self.history[:pos]))

    def _append(self, data):
        i = self.target
        start = self.lengths[i]
        limit = self.owner[1] if isinstance(self.owner, tuple) and self.owner[0] == 'bar-take' else self.audio.shape[1]
        end = min(start + len(data), limit)
        chunk = data[:end-start]
        self.audio[i, start:end] = chunk
        if self.rate:
            self.original[start:end] = chunk
        if self.rate and self.take_threshold:
            # Track edges per block so release never scans the full sample.
            size = len(self.hits)
            for offset in range(0, len(chunk), size):
                hits = self._threshold_hits(chunk[offset:offset+size], self.take_threshold)
                if hits.any():
                    if self.first is None:
                        self.first = start + offset + int(hits.argmax())
                    self.last = start + offset + len(hits) - int(hits[::-1].argmax())
        self.positions[i] = self.lengths[i] = end
        if end == limit:
            self.release(self.owner)
