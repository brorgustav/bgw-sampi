"""One capture clock per mode. Never wait for the other device in a callback."""
from collections import deque
import threading
import time
import numpy as np
from input_modes import MIXED, MIX_BT, MODES


class QueueStats:
    """One consumer per queue. Keep counts across intentional queue swaps."""
    def __init__(self):
        self.dropped = self.missing = 0
        self.last_gap = None


class Queue:
    """Four blocks, with producer frame offsets to detect evictions at consumption."""
    def __init__(self, stats=None):
        self.stats = stats or QueueStats()
        self.blocks = deque(maxlen=4)
        self.sent = self.next_frame = 0
        self.partial = None

    def put(self, data):
        self.blocks.append((self.sent, data.copy()))
        self.sent += len(data)

    def clear(self):
        self.blocks.clear()
        self.partial = None
        self.next_frame = self.sent

    def take(self, out):
        out.fill(0)
        pos = 0
        while pos < len(out):
            if self.partial is not None:
                data, self.partial = self.partial, None
            elif self.blocks:
                frame, data = self.blocks.popleft()
                if frame > self.next_frame:
                    self.stats.dropped += frame-self.next_frame
                    self.stats.last_gap = time.monotonic()
                self.next_frame = frame
            else:
                self.stats.missing += len(out)-pos
                self.stats.last_gap = time.monotonic()
                break
            n = min(len(data), len(out)-pos)
            out[pos:pos+n] = data[:n]
            pos += n
            self.next_frame += n
            if n < len(data):
                self.partial = data[n:]


class Inputs:
    modes = MODES

    def __init__(self, bank, block, mode, open_mic, open_apps):
        self.bank, self.mode = bank, mode
        self.startup_mode = mode
        self.open_mic, self.open_apps = open_mic, open_apps
        self.mic = self.virtual = None
        self.online = True
        self.auto_retry = False
        self.retry_executor = self.retry_job = None
        self.retry_at, self.retry_delay = 0., 2.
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
        self.monitor = np.empty(block, np.float32)

    def changed(self, online):
        self.online = online
        self.peaks[0] = 0
        if self.mode in ('Mic', *MIXED):
            self.bank.input_changed(online and not self.error)

    @property
    def stale(self):
        return (self.mode != 'Mic' and self.virtual is not None and
                getattr(self.virtual, 'stalled', False) is True)

    def poll(self):
        # Called by the control loop. Never tear down the output or bank
        # because the separate parec reader stopped.
        if self.mode == 'Mic':
            return
        if self.error:
            if (self.auto_retry and time.monotonic() >= self.retry_at
                    and not self.bank.recording and not self.bank.pedal and not self.bank.loop_pass):
                try:
                    if self.retry_job is not None:
                        if not self.retry_job.done():
                            return
                        job, self.retry_job = self.retry_job, None
                        self.virtual = job.result()
                        self.switch(self.mode, reopen=False)
                    elif self.retry_executor is not None and not self._ready():
                        # Only the control thread changes modes or opens a mic.
                        # PipeWire cleanup and discovery can take several seconds.
                        bluetooth = self.mode in ('Bluetooth', MIX_BT)
                        if bluetooth:
                            from bluetooth_power import require_enabled
                            require_enabled()
                        self.virtual = None
                        self.retry_job = self.retry_executor.submit(self.open_apps, bluetooth)
                    else:
                        self.switch(self.mode)
                except (ValueError, RuntimeError, OSError) as exc:
                    self.error = str(exc) or 'Virtual input stopped'
                    self.retry_delay = min(30., self.retry_delay * 2)
                    self.retry_at = time.monotonic() + self.retry_delay
            return
        try:
            if self.virtual and self.virtual.active:
                # A suspended source can be idle. Only interrupt an actual take.
                if (not self.stale or not (self.bank.recording or self.bank.loop_pass) or self.bank.armed
                        or self.bank.owner == 'resample'):
                    return
                reason = 'No PCM from virtual input'
            else:
                reason = 'Virtual input stopped'
        except (RuntimeError, OSError) as exc:
            reason = str(exc)
        self.unavailable(reason)

    def unavailable(self, reason):
        """One offline state for a missing server at launch or a lost reader."""
        b = self.bank
        with self.lock, b.lock:
            self.error = reason or 'Virtual input stopped'
            self.retry_at = time.monotonic() + self.retry_delay
            self.mix.clear()
            self.listen = Queue(self.listen.stats)
            self.peaks[1] = 0
            interrupted = b.recording and b.owner != 'resample'
            b.input_changed(False)
            if not interrupted:
                b.live_notice = ('Input offline · Retrying' if self.auto_retry else
                                 'Input offline. O then Enter to retry.')

    def _ready(self):
        try:
            return self.virtual is not None and self.virtual.active and not self.stale
        except (RuntimeError, OSError):
            return False

    def switch(self, mode, *, reopen=True):
        b = self.bank
        if self.retry_job is not None:
            raise ValueError('Input reconnecting. Try again shortly.')
        bluetooth = mode in ('Bluetooth', MIX_BT)
        if bluetooth:
            from bluetooth_power import require_enabled
            require_enabled()
        if mode not in self.modes:
            raise ValueError('Unknown input')
        with b.lock:
            if b.recording or b.pedal or b.loop_pass:
                raise ValueError('Finish recording and release the pedal first')
        if mode in ('Mic', *MIXED) and self.mic is None:
            self.mic = self.open_mic()
        if mode != 'Mic' and not self._ready():
            if reopen:
                self.virtual = self.open_apps(bluetooth)
            if not self._ready():
                raise RuntimeError('Virtual input stopped')
        with self.lock, b.lock:
            if b.recording or b.pedal or b.loop_pass:
                raise ValueError('Finish recording and release the pedal first')
            if self.virtual is not None:
                self.virtual.set_bluetooth(bluetooth)
            self.mode = mode
            if self.error and self.auto_retry:
                b.live_notice = 'Input online'
            self.error = ''
            self.retry_delay = 2.
            self.mix.clear()
            self.listen = Queue(self.listen.stats)
            b.input_changed(self.online or mode not in ('Mic', *MIXED))

    @property
    def monitoring(self):
        return self.level and (not self.record_only or self.bank.loop_pass is not None or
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
            self.listen = Queue(self.listen.stats)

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
            reuse = (self.mode not in MIXED and self.bank.input_gain == 100
                     and side == int(self.mode != 'Mic') and len(mono) <= len(self.sum))
            if not reuse:
                self.peaks[side] = max(int(mono.max()), -int(mono.min()))
            if self.mode in MIXED and side:
                self.mix.put(mono)
                return
            if side != int(self.mode in ('Apps', 'Bluetooth')):
                return
            for pos in range(0, len(mono), len(self.sum)):
                part = mono[pos:pos+len(self.sum)]
                if self.mode in MIXED:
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
                        self.listen = Queue(self.listen.stats)
                        self.listen_take = take
                    self.listen.put(part)

    def mix_monitor(self, frames):
        # Consume after FX/resampling but before the final gain guard and
        # conversion to PCM. Never acquire the producer lock from output.
        take, queue = self.listen_take, self.listen
        if self.record_only and take != self.bank.take_id:
            return
        if not self.monitoring:
            if queue.blocks or queue.partial is not None:
                queue.clear()
            return
        scale = self.level * self.bank.input_gain / 10000
        for pos in range(0, len(frames), len(self.monitor)):
            part = frames[pos:pos+len(self.monitor)]
            signal = self.monitor[:len(part)]
            queue.take(signal)
            signal *= scale
            part[:, 0] += signal
            if part.shape[1] == 2:
                part[:, 1] += signal

    def render(self, data, channels):
        # Compatibility for callers supplying an already rendered PCM bed.
        # The sampler uses mix_monitor directly on its floating-point sum.
        frames = np.frombuffer(data, np.int16).reshape(-1, channels)
        scratch = self.bank.mix
        for pos in range(0, len(frames), len(scratch)):
            part = frames[pos:pos+len(scratch)]
            signal = scratch[:len(part), :channels]
            signal[:] = part
            self.mix_monitor(signal)
            self.bank.finish_output(signal, part)
