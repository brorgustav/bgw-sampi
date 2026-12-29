"""Input callback, threshold detection and pre-roll for Bank."""
import time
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
                if self.loop_pass is not None:
                    self.loop_pass.feed(self, chunk)
                    if level >= 32767:
                        self.input_clip_until = time.monotonic()+1.5
                    continue
                if self.armed and level >= self.trigger_level:
                    first = int(self._threshold_hits(chunk, self.trigger_level).argmax())
                    self._remember(chunk[:first])
                    self._begin_take()
                    if self.recording:
                        self._capture_take(chunk[first:], level)
                    if not self.recording:
                        break
                elif self.recording and not self.armed:
                    self._capture_take(chunk,level)
                    if not self.recording:
                        break
                else:
                    if level >= 32767:
                        self.input_clip_until = time.monotonic()+1.5
                    self._remember(chunk)
                captured_take = self.take_id
        self.peak = peak
        if self.loop_pass is not None:
            return self.take_id
        return captured_take if self.recording else None

    def _capture_take(self, data, level=None):
        # Pre-roll and the resampled mix have no input peak. A timed take can end
        # inside any span. Only inspect the recorded portion when it might clip.
        if not self.take_clipped and (level is None or level >= 32767):
            left = self.take_limit() - self.lengths[self.target]
            span = data[:left]
            if len(span) and (span.max() >= 32767 or span.min() <= -32768):
                self.take_clipped = True
        self._append(data)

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

    def timed_take(self):
        return isinstance(self.owner, tuple) and self.owner[0] == 'bar-take'

    def take_limit(self):
        return self.owner[1] if self.timed_take() else self.audio.shape[1]

    def _append(self, data):
        i = self.target
        start = self.lengths[i]
        limit = self.take_limit()
        end = min(start + len(data), limit)
        chunk = data[:end-start]
        self.audio[i, start:end] = chunk
        if self.library_buffer is not None:
            # Mirror one block at a time. Never copy a whole take at stop.
            self.library_buffer[start:end] = chunk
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
        elif (self.silence_frames and self.last is not None
              and self.last > self.take_input_start and end - self.last >= self.silence_frames):
            # Reuse the trim detector's exclusive end. No extra scan or timer.
            self.release(self.owner)
            self.live_notice = 'Take finished after silence'
