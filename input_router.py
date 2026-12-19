"""One capture clock per mode. Never wait for the other device in a callback."""
from collections import deque
import threading
import numpy as np


class Queue:
    """Bounded mono audio, tolerant of different callback sizes and clocks."""
    def __init__(self):
        self.blocks = deque(maxlen=4)

    def put(self, data):
        self.blocks.append(data.copy())

    def take(self, out):
        out.fill(0)
        pos = 0
        while self.blocks and pos < len(out):
            data = self.blocks.popleft()
            n = min(len(data), len(out)-pos)
            out[pos:pos+n] = data[:n]
            pos += n
            if n < len(data):
                self.blocks.appendleft(data[n:])


class Inputs:
    modes = ('Mic', 'Apps', 'Bluetooth', 'Mix')

    def __init__(self, bank, block, mode, open_mic, open_apps):
        self.bank, self.mode = bank, mode
        self.open_mic, self.open_apps = open_mic, open_apps
        self.mic = self.virtual = None
        self.online = True
        self.peaks = [0, 0]
        self.level = 0
        self.last_level = 25
        self.record_only = False
        self.mix, self.listen = Queue(), Queue()
        self.lock = threading.Lock()
        self.sum = np.empty(block, np.int32)
        self.output = np.empty(block, np.int32)
        self.monitor = np.empty(block, np.int32)

    def changed(self, online):
        self.online = online
        self.peaks[0] = 0
        if self.mode in ('Mic', 'Mix'):
            self.bank.input_changed(online)

    def switch(self, mode):
        b = self.bank
        if mode not in self.modes:
            raise ValueError('Unknown input')
        with b.lock:
            if b.recording or b.pedal:
                raise ValueError('Finish recording and release the pedal first')
        if mode in ('Mic', 'Mix') and self.mic is None:
            self.mic = self.open_mic()
        if mode != 'Mic' and self.virtual is None:
            self.virtual = self.open_apps(mode == 'Bluetooth')
        if mode != 'Mic' and not self.virtual.active:
            raise RuntimeError('Virtual input stopped')
        with self.lock, b.lock:
            if b.recording or b.pedal:
                raise ValueError('Finish recording and release the pedal first')
            if self.virtual is not None and mode != 'Mix':
                self.virtual.set_bluetooth(mode == 'Bluetooth')
            self.mode = mode
            self.mix.blocks.clear()
            self.listen = Queue()
            b.input_changed(self.online or mode not in ('Mic', 'Mix'))

    @property
    def monitoring(self):
        return self.level and (not self.record_only or
                               (self.bank.recording and not self.bank.armed))

    @property
    def monitor_label(self):
        if not self.level:
            return 'OFF'
        return ('REC ' if self.record_only else 'LIVE ') + f'{self.level}%'

    def toggle_monitor(self, record_only=False):
        turn_off = self.level and self.record_only == record_only
        self.set_monitor(0 if turn_off else self.last_level, record_only)

    def set_monitor(self, level, record_only=None):
        with self.lock:
            self.level = max(0, min(100, level))
            if self.level:
                self.last_level = self.level
            if record_only is not None:
                self.record_only = record_only
            self.listen = Queue()

    def capture(self, data, channels):
        self.feed(1, data, channels)

    def feed(self, side, data, channels):
        mono = np.frombuffer(data, np.int16)[::channels]
        if not len(mono):
            return
        self.peaks[side] = max(int(mono.max()), -int(mono.min()))
        with self.lock:
            if self.mode == 'Mix' and side:
                self.mix.put(mono)
                return
            if side != int(self.mode in ('Apps', 'Bluetooth')):
                return
            for pos in range(0, len(mono), len(self.sum)):
                part = mono[pos:pos+len(self.sum)]
                if self.mode == 'Mix':
                    total = self.sum[:len(part)]
                    self.mix.take(total)
                    total += part
                    part = (total // 2).astype(np.int16)
                self.bank.capture(np.ascontiguousarray(part), 1)
                if self.monitoring:
                    self.listen.put(part)

    def render(self, data, channels):
        # Only the output callback consumes this deque. The producer only
        # appends, and control changes swap in a fresh queue.
        queue = self.listen
        if not self.monitoring:
            if queue.blocks:
                queue.blocks.clear()
            return
        frames = np.frombuffer(data, np.int16).reshape(-1, channels)
        for pos in range(0, len(frames), len(self.monitor)):
            part = frames[pos:pos+len(self.monitor)]
            signal = self.monitor[:len(part)]
            queue.take(signal)
            signal *= self.level * self.bank.input_gain
            signal //= 10000
            work = self.output[:len(part)]
            for lane in part.T:
                np.add(signal, lane, out=work)
                np.clip(work, -32768, 32767, out=work)
                lane[:] = work
