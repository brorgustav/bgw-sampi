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
        self.error = ''
        self.listen_take = None
        self.peaks = [0, 0]
        self.level = 0
        self.last_level = 25
        self.record_only = False
        self.mix, self.listen = Queue(), Queue()
        self.lock = threading.Lock()
        self.sum = np.empty(block, np.int32)
        self.mono = np.empty(block, np.int16)
        self.output = np.empty(block, np.int32)
        self.monitor = np.empty(block, np.int32)

    def changed(self, online):
        self.online = online
        self.peaks[0] = 0
        if self.mode in ('Mic', 'Mix'):
            self.bank.input_changed(online and not self.error)

    def poll(self):
        # Called by the control loop. Never tear down the output or bank
        # because the separate parec reader stopped.
        if self.mode == 'Mic' or self.error:
            return
        try:
            if self.virtual and self.virtual.active:
                return
            reason = 'Virtual input stopped'
        except (RuntimeError, OSError) as exc:
            reason = str(exc)
        b = self.bank
        with self.lock, b.lock:
            self.error = reason or 'Virtual input stopped'
            self.mix.blocks.clear()
            self.listen = Queue()
            self.peaks[1] = 0
            interrupted = b.recording and b.owner != 'resample'
            b.input_changed(False)
            if not interrupted:
                b.live_notice = 'Input offline. O then Enter to retry.'

    def switch(self, mode):
        b = self.bank
        if mode == 'Bluetooth':
            from bluetooth_power import require_enabled
            require_enabled()
        if mode not in self.modes:
            raise ValueError('Unknown input')
        with b.lock:
            if b.recording or b.pedal:
                raise ValueError('Finish recording and release the pedal first')
        if mode in ('Mic', 'Mix') and self.mic is None:
            self.mic = self.open_mic()
        if mode != 'Mic':
            try:
                ready = self.virtual is not None and self.virtual.active
            except (RuntimeError, OSError):
                ready = False
            if not ready:
                bluetooth = mode == 'Bluetooth' or (mode == 'Mix' and bool(
                    self.virtual and self.virtual.bluetooth))
                self.virtual = self.open_apps(bluetooth)
                if not self.virtual.active:
                    raise RuntimeError('Virtual input stopped')
        with self.lock, b.lock:
            if b.recording or b.pedal:
                raise ValueError('Finish recording and release the pedal first')
            if self.virtual is not None and mode != 'Mix':
                self.virtual.set_bluetooth(mode == 'Bluetooth')
            self.mode = mode
            self.error = ''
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

    @property
    def monitor_mode(self):
        return 'Off' if not self.level else 'Record only' if self.record_only else 'Live'

    def change_monitor_mode(self, direction):
        current = 0 if not self.level else 1 if self.record_only else 2
        mode = (current + direction) % 3
        self.set_monitor(self.last_level if mode else 0, mode == 1)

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
        with self.lock:
            if self.error:
                return
            # Reuse the engine meter for an unscaled, single-source block.
            reuse = (self.mode != 'Mix' and self.bank.input_gain == 100
                     and side == int(self.mode != 'Mic') and len(mono) <= len(self.sum))
            if not reuse:
                self.peaks[side] = max(int(mono.max()), -int(mono.min()))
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
                    total //= 2
                    part = self.mono[:len(part)]
                    part[:] = total
                elif not part.flags.c_contiguous:
                    self.mono[:len(part)] = part
                    part = self.mono[:len(part)]
                take = self.bank.capture(part, 1)
                if reuse:
                    self.peaks[side] = self.bank.peak
                if self.monitoring and (not self.record_only or take == self.bank.take_id):
                    if self.record_only and self.listen_take != self.bank.take_id:
                        self.listen = Queue()
                        self.listen_take = take
                    self.listen.put(part)

    def render(self, data, channels):
        # Only the output callback consumes this deque. The producer only
        # appends, and control changes swap in a fresh queue.
        take = self.listen_take
        queue = self.listen
        if self.record_only and take != self.bank.take_id:
            return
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
