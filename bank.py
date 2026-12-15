import threading
import numpy as np


KEYS = '1234qwerasdfzxcv'
NOTE_BASE = 48
LOOP_BASE = 64


class Bank:
    def __init__(self, capacity, block, rate=0):
        self.audio = np.zeros((16, capacity), dtype=np.int16)
        self.mix = np.zeros(block, dtype=np.int32)
        self.looping = [False]*16
        self.sync = False
        self.cycle = self.clock = 0
        self.starts = [None]*16
        self.edge_frames = rate // 1000
        self.frames = np.arange(block, dtype=np.intp)
        self.indices = np.empty_like(self.frames)
        self.wrapped = np.empty(block, dtype=np.int16)
        self.lengths = [0]*16
        self.positions = [0]*16
        # A zero rate bypasses processing for raw capture.
        self.readonly = False
        self.names = None
        self.rate = rate
        self.history = np.zeros(min(capacity // 4, rate // 20), dtype=np.int16)
        self.available = 0
        self.previous = self.raw = None
        self.fade = np.linspace(0, 1, rate // 1000, dtype=np.float32)
        self.version = 0
        self.selected = 0
        self.owner = self.target = None
        self.pedals = set()
        self.peak = 0
        self.lock = threading.RLock()

    @property
    def recording(self):
        return self.target is not None

    def record(self, pad=0, owner='manual'):
        with self.lock:
            if self.readonly or self.recording:
                return
            self.version += 1
            self._remove_loop(pad)
            self.previous = (pad, self.audio[pad, :self.lengths[pad]].copy())
            self.raw = None
            self.first = self.last = None
            self.selected = self.target = pad
            self.owner = owner
            self.positions[pad] = self.lengths[pad] = 0
            if self.available:
                self._append(self.history[-self.available:])
                self.available = 0

    def release(self, owner='manual'):
        with self.lock:
            if self.recording and owner == self.owner:
                i = self.target
                n = self.lengths[i]
                self.target = self.owner = None
                if not n:
                    self.restore()
                elif self.rate:
                    self.raw = (i, self.audio[i, :n].copy())
                    start, end = 0, n
                    if self.first is not None:
                        start = max(0, self.first - self.rate * 3 // 1000)
                        end = min(n, self.last + self.rate // 50)
                    take = self.audio[i, :end-start]
                    take[:] = self.raw[1][start:end]
                    f = min(len(self.fade), len(take)//4)
                    if f >= 2:
                        ramp = self.fade if f == len(self.fade) else np.linspace(0, 1, f)
                        take[:f] = take[:f] * ramp
                        take[-f:] = take[-f:] * ramp[::-1]
                    self.positions[i] = self.lengths[i] = len(take)

    def restore(self, raw=False):
        with self.lock:
            item = self.raw if raw else self.previous
            if self.recording or item is None:
                return False
            i, data = item
            self.selected = i
            self._remove_loop(i)
            self.audio[i, :len(data)] = data
            self.lengths[i] = self.positions[i] = len(data)
            self.version += 1
            self.raw = None
            if not raw:
                self.previous = None
            return True

    def play(self, pad=0):
        with self.lock:
            if pad != self.target:
                self.selected = pad
                self.positions[pad] = 0

    def set_sync(self, enabled):
        with self.lock:
            if any(self.looping):
                return False
            self.sync = enabled
            return True

    def _remove_loop(self, i):
        self.looping[i] = False
        self.starts[i] = None
        if not any(self.looping):
            self.clock = self.cycle = 0

    def period(self, size):
        return ((size + self.cycle - 1) // self.cycle) * self.cycle

    def toggle_loop(self, pad=None):
        """Latch a playing pad in place or start an idle pad from frame zero."""
        with self.lock:
            i = self.selected if pad is None else pad
            if i == self.target or not self.lengths[i]:
                return False
            self.selected = i
            if self.looping[i]:
                self._remove_loop(i)
                self.positions[i] = self.lengths[i]
                return True
            self.looping[i] = True
            if self.sync:
                if not self.cycle:
                    self.cycle = self.lengths[i]
                self.starts[i] = self.clock + (-self.clock % self.cycle)
                # Positions remain available for independent one-shot triggers.
                self.positions[i] = self.lengths[i]
            elif self.positions[i] == self.lengths[i]:
                self.positions[i] = 0
            return True

    def stop(self):
        with self.lock:
            if self.recording:
                self.release(self.owner)
            self.looping[:] = [False]*16
            self.starts[:] = [None]*16
            self.clock = self.cycle = 0
            self.positions[:] = self.lengths
            self.owner = self.target = None
            self.pedals.clear()

    @property
    def pedal(self):
        return bool(self.pedals)

    def disconnect(self, source):
        with self.lock:
            self.pedals.discard(source)
            if isinstance(self.owner, tuple) and self.owner[0] == source:
                self.release(self.owner)

    def midi(self, msg, source='MIDI'):
        with self.lock:
            if msg.type == 'control_change' and msg.control == 80:
                self.set_sync(msg.value >= 64)
            elif msg.type == 'control_change' and msg.control == 64:
                if msg.value >= 64:
                    self.pedals.add(source)
                else:
                    self.disconnect(source)
            elif msg.type == 'note_on' and LOOP_BASE <= msg.note < LOOP_BASE + len(KEYS) and msg.velocity:
                self.toggle_loop(msg.note - LOOP_BASE)
            elif msg.type in ('note_on', 'note_off') and NOTE_BASE <= msg.note < NOTE_BASE + len(KEYS):
                key = (source, msg.channel, msg.note)
                if msg.type == 'note_off' or not msg.velocity:
                    self.release(key)
                elif source in self.pedals:
                    self.record(msg.note - NOTE_BASE, key)
                else:
                    self.play(msg.note - NOTE_BASE)

    def capture(self, block, channels):
        data = np.frombuffer(block, dtype=np.int16)[::channels]
        self.peak = max(int(data.max()), -int(data.min()))
        with self.lock:
            if self.recording:
                self._append(data)
            elif len(self.history):
                n = min(len(data), len(self.history))
                if n < len(self.history):
                    self.history[:-n] = self.history[n:]
                self.history[-n:] = data[-n:]
                self.available = min(len(self.history), self.available + n)

    def _append(self, data):
        i = self.target
        start = self.lengths[i]
        end = min(start + len(data), self.audio.shape[1])
        chunk = data[:end-start]
        self.audio[i, start:end] = chunk
        if self.rate:
            # Track edges per block so release never scans the full sample.
            hits = np.flatnonzero((chunk >= 260) | (chunk <= -260))
            if hits.size:
                if self.first is None:
                    self.first = start + int(hits[0])
                self.last = start + int(hits[-1]) + 1
        self.positions[i] = self.lengths[i] = end
        if end == self.audio.shape[1]:
            self.release(self.owner)

    def _mix_synced(self, i, size, mix):
        # Absolute frame offsets keep scheduling independent of callback size.
        elapsed = self.clock - self.starts[i]
        skip = max(0, -elapsed)
        if skip >= len(mix):
            return
        dest = mix[skip:]
        period = self.period(size)
        pos = (elapsed + skip) % period
        fade = min(self.edge_frames, size // 4)
        if pos >= fade and pos + len(dest) <= size - fade:
            dest += self.audio[i, pos:pos+len(dest)]
            return
        if pos >= size and pos + len(dest) <= period:
            return
        idx = self.indices[:len(dest)]
        np.add(self.frames[:len(dest)], pos, out=idx)
        np.remainder(idx, period, out=idx)
        samples = self.wrapped[:len(dest)]
        np.take(self.audio[i, :size], idx, out=samples, mode='clip')
        samples[idx >= size] = 0
        if fade >= 2:
            distance = np.minimum(idx, size - 1 - idx)
            gain = np.clip(distance, 0, fade - 1) / (fade - 1)
            np.multiply(samples, gain, out=samples, casting='unsafe')
        dest += samples

    def render(self, block, channels, silence=None):
        out = np.frombuffer(block, dtype=np.int16).reshape(-1, channels)
        mix = self.mix[:len(out)]
        mix.fill(0)
        with self.lock:
            for i, pos in enumerate(self.positions):
                size = self.lengths[i]
                if self.starts[i] is not None:
                    self._mix_synced(i, size, mix)
                elif self.looping[i] and pos + len(out) >= size:
                    # Even a one-frame sample costs one gather per block.
                    idx = self.indices[:len(out)]
                    np.add(self.frames[:len(out)], pos, out=idx)
                    wrapped = self.wrapped[:len(out)]
                    np.take(self.audio[i, :size], idx, out=wrapped, mode='wrap')
                    mix += wrapped
                    self.positions[i] = (pos + len(out)) % size
                    continue
                n = min(len(out), size - pos)
                if n:
                    mix[:n] += self.audio[i, pos:pos+n]
                    self.positions[i] += n
            if self.cycle:
                self.clock += len(out)
        np.clip(mix, -32768, 32767, out=mix)
        out[:] = mix[:, None]
