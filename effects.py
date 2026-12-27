"""Small stereo master bus. All controls bypass by default."""
from dataclasses import dataclass
import math
import numpy as np


@dataclass(frozen=True)
class FX:
    reverb: int = 0
    delay: int = 0
    delay_ms: int = 300
    feedback: int = 35
    lowpass: int = 0
    highpass: int = 0
    compressor: int = 0
    limiter: int = 0
    crusher: int = 0
    saturation: int = 0

    def __post_init__(self):
        for name, value in vars(self).items():
            low, high = {'delay_ms': (10, 2000), 'feedback': (0, 90),
                         'lowpass': (0, 20000), 'highpass': (0, 20000)}.get(name, (0, 100))
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f'{name} must be {low} to {high}')


class Delay:
    def __init__(self, length):
        self.buffer = np.zeros((max(1, length), 2), dtype=np.float32)
        self.index = 0

    def process(self, signal, feedback, wet):
        offset = 0
        while offset < len(signal):
            count = min(len(signal)-offset, len(self.buffer)-self.index)
            output = wet[offset:offset+count]
            ring = self.buffer[self.index:self.index+count]
            output[:] = ring
            ring *= feedback
            ring += signal[offset:offset+count]
            self.index = (self.index + count) % len(self.buffer)
            offset += count
        return wet


class OnePole:
    def __init__(self, hz, rate):
        p = math.exp(-2 * math.pi * min(hz/rate, .49))
        # Factor the recursive filter into a scaled prefix sum. Limit the
        # exponent range so both factors remain finite even near Nyquist.
        size = min(2048, int(450 / -math.log(p)))
        self.decay = p ** np.arange(1, size+1, dtype=np.float64)[:, None]
        self.weights = (1-p) / self.decay
        self.work = np.empty((size, 2), dtype=np.float64)
        self.state = np.zeros(2)

    def apply(self, signal, high=False):
        for start in range(0, len(signal), len(self.work)):
            chunk = signal[start:start+len(self.work)]
            n = len(chunk)
            work = self.work[:n]
            np.multiply(chunk, self.weights[:n], out=work)
            np.cumsum(work, axis=0, out=work)
            work += self.state
            work *= self.decay[:n]
            self.state[:] = work[-1]
            if high:
                chunk -= work
            else:
                chunk[:] = work


class Bus:
    def __init__(self, fx, rate, block=2048):
        self.fx = fx
        self.has_tail = bool(fx.delay or fx.reverb or fx.compressor or fx.lowpass or fx.highpass)
        if fx.lowpass:
            self.lp = OnePole(fx.lowpass, rate)
        if fx.highpass:
            self.hp = OnePole(fx.highpass, rate)
        if fx.delay or fx.reverb:
            self.scratch = np.empty((block, 2), np.float32)
        if fx.delay:
            self.echo = Delay(round(rate * fx.delay_ms / 1000))
        if fx.reverb:
            self.wet = np.empty_like(self.scratch)
            self.diffusers = [Delay(round(rate * t)) for t in (.0047, .0017)]
            self.room = [Delay(round(rate * t)) for t in (.0297, .0371, .0411, .0437)]
        self.gain = 1.
        self.rate = rate

    def process(self, signal):
        fx = self.fx
        if fx.saturation:
            drive = 1 + fx.saturation * .09
            signal *= drive / 32768
            np.tanh(signal, out=signal)
            signal *= 32768 / math.tanh(drive)
        if fx.crusher:
            step = 2 ** (1 + round(fx.crusher * .13))
            signal /= step
            np.rint(signal, out=signal)
            signal *= step
        if fx.highpass:
            self.hp.apply(signal, high=True)
        if fx.lowpass:
            self.lp.apply(signal)
        if fx.delay or fx.reverb:
            for start in range(0, len(signal), len(self.scratch)):
                self._spatial(signal[start:start+len(self.scratch)])
        if fx.compressor:
            peak = max(1., float(np.max(np.abs(signal))))
            threshold = 32767 * 10 ** (-fx.compressor * .24 / 20)
            target = min(1., (threshold / peak) ** .75)
            # Linked stereo, fast attack and 100 ms recovery.
            self.gain = min(target, 1 - (1-self.gain)*math.exp(-len(signal)/(.1*self.rate)))
            signal *= self.gain
        if fx.limiter:
            ceiling = 32767 * fx.limiter / 100
            peak = float(np.max(np.abs(signal)))
            if peak > ceiling:
                signal *= ceiling / peak

    def _spatial(self, signal):
        fx = self.fx
        work = self.scratch[:len(signal)]
        if fx.delay:
            self.echo.process(signal, fx.feedback / 100, work)
            work *= fx.delay / 100
            signal += work
        if fx.reverb:
            wet = self.wet[:len(signal)]
            self.room[0].process(signal, .74, wet)
            for i in range(1, 4):
                self.room[i].process(signal, .74 - .03*i, work)
                wet += work[:, ::-1] if i % 2 else work
            for diffuser in self.diffusers:
                diffuser.process(wet, .5, work)
                work *= .75
                wet *= -.5
                wet += work
            wet *= fx.reverb / 400
            signal += wet


class Envelope:
    def __init__(self, velocity=127, previous=None):
        self.last = previous.last if previous else None
        self.transition = self.last
        self.age = 0
        self.velocity = velocity
        self.midi_channel = None
        self.release_at = None

    def apply(self, data, frames, pad, rate, remaining=None):
        if (pad.velocity or pad.random_velocity) and self.velocity != 127:
            data *= self.velocity / 127
        attack = round(pad.attack * rate / 1000) if pad.attack else 0
        release = round(pad.release * rate / 1000) if pad.release else 0
        if attack and self.age < attack:
            data *= np.minimum(1., (frames + self.age) / attack)
        if release and remaining is not None and remaining <= release + len(data):
            data *= np.clip((remaining - frames) / release, 0., 1.)
        if self.release_at is not None:
            data *= np.clip((self.release_at + release - self.age - frames) / max(1, release), 0., 1.)
        if len(data):
            if self.transition is not None:
                # Smooth large discontinuities over 0.5 ms without shifting the playhead.
                span = max(1, rate // 2000)
                if self.age == 0 and abs(self.transition - float(data[0])) < 512:
                    self.transition = None
                else:
                    n = min(len(data), span-self.age)
                    weight = (frames[:n]+self.age+1) / span
                    data[:n] = self.transition + (data[:n]-self.transition)*weight
                    if self.age+n >= span:
                        self.transition = None
            self.last = float(data[-1])
        self.age += len(data)
        return self.release_at is not None and self.age >= self.release_at + release


def pan(bus, data, pad, level, stereo):
    if level == 100 and not pad.pan:
        bus[:, 0] += data
        bus[:, 1] += data
        return
    gain = level / 100
    pan = pad.pan / 100 if stereo else 0
    bus[:, 0] += data * (gain * min(1, 1-pan))
    bus[:, 1] += data * (gain * min(1, 1+pan))
