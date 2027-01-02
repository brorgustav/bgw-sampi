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


class WetLevel:
    """A short linear ramp on live wet-level edits, owned by the render thread."""
    def __init__(self, value, rate, block):
        self.value = self.target = value
        self.left = 0
        self.length = max(1, round(rate*.003))
        size = min(self.length, block)
        self.frames = np.arange(1, size+1, dtype=np.float32)[:, None]
        self.work = np.empty_like(self.frames)

    def apply(self, signal, target):
        if self.target != target:
            self.target, self.left = target, self.length
        if not self.left:
            signal *= target
            return
        n = min(len(signal), self.left)
        step = (target-self.value) / self.left
        ramp = self.work[:n]
        np.multiply(self.frames[:n], step, out=ramp)
        ramp += self.value
        signal[:n] *= ramp
        signal[n:] *= target
        self.left -= n
        self.value = self.value + step*n if self.left else target


class Dynamics:
    def __init__(self):
        self.gain = 1.


class Tail:
    def __init__(self):
        self.active = False
        self.quiet = 0


class Bus:
    """Control-thread settings snapshot with render-thread-only DSP state."""
    def __init__(self, fx, rate, block=2048, previous=None):
        self.fx, self.rate, self.block = fx, rate, block
        if previous is not None and (previous.rate != rate or previous.block != block):
            previous = None
        old = previous.fx if previous else FX()
        shared = False
        if fx.lowpass:
            same = old.lowpass == fx.lowpass
            self.lp = previous.lp if same else OnePole(fx.lowpass, rate)
            shared |= same
        if fx.highpass:
            same = old.highpass == fx.highpass
            self.hp = previous.hp if same else OnePole(fx.highpass, rate)
            shared |= same
        if fx.delay or fx.reverb:
            self.scratch = (previous.scratch if old.delay or old.reverb
                            else np.empty((block, 2), np.float32))
        if fx.delay:
            if old.delay and old.delay_ms == fx.delay_ms:
                self.echo, self.echo_level = previous.echo, previous.echo_level
                shared = True
            else:
                self.echo = Delay(round(rate * fx.delay_ms / 1000))
                self.echo_level = WetLevel(fx.delay / 100, rate, block)
        if fx.reverb:
            if old.reverb:
                self.room, self.diffusers = previous.room, previous.diffusers
                self.wet, self.room_level = previous.wet, previous.room_level
                shared = True
            else:
                self.wet = np.empty_like(self.scratch)
                self.diffusers = [Delay(round(rate * t)) for t in (.0047, .0017)]
                self.room = [Delay(round(rate * t)) for t in (.0297, .0371, .0411, .0437)]
                self.room_level = WetLevel(fx.reverb / 400, rate, block)
        if fx.compressor:
            if old.compressor:
                self.dynamics = previous.dynamics
                shared = True
            else:
                self.dynamics = Dynamics()
        self.tail = None
        if fx.delay or fx.reverb or fx.compressor or fx.lowpass or fx.highpass:
            self.tail = previous.tail if shared else Tail()
            # A quiet block may sit between echoes. Wait a full delay plus
            # several room transits and allow the compressor to recover.
            delay = len(self.echo.buffer) if fx.delay else 0
            self.hold = delay + round(rate*(1.2 if fx.compressor else .25))

    @property
    def has_tail(self):
        return self.tail is not None and self.tail.active

    def process(self, signal):
        fx = self.fx
        tail = self.tail
        if tail is not None:
            driven = signal.any()
            if driven:
                tail.active, tail.quiet = True, 0
            elif not tail.active:
                return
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
            dynamics = self.dynamics
            dynamics.gain = min(target, 1 - (1-dynamics.gain)*math.exp(-len(signal)/(.1*self.rate)))
            signal *= dynamics.gain
        if fx.limiter:
            ceiling = 32767 * fx.limiter / 100
            peak = float(np.max(np.abs(signal)))
            if peak > ceiling:
                signal *= ceiling / peak

        if tail is not None and not driven and len(signal):
            # Well below a single 16-bit PCM step. Include the delay buffer
            # in the hold even at 1% wet. A delayed hit can arrive seconds later.
            if signal.max() > .0001 or signal.min() < -.0001:
                tail.quiet = 0
            else:
                tail.quiet += len(signal)
                if tail.quiet >= self.hold:
                    tail.active = False

    def _spatial(self, signal):
        fx = self.fx
        work = self.scratch[:len(signal)]
        if fx.delay:
            self.echo.process(signal, fx.feedback / 100, work)
            self.echo_level.apply(work, fx.delay / 100)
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
            self.room_level.apply(wet, fx.reverb / 400)
            signal += wet


class PeakGuard:
    """Reduce only peaks above a ceiling, with linked channels and no extra buffering."""

    def __init__(self, block, ceiling, stereo=False):
        self.ceiling = ceiling
        self.channels = np.empty((block, 2), np.float32) if stereo else None
        self.frames = np.arange(1, block+1, dtype=np.float64)
        self.work = np.empty_like(self.frames)
        self.reset()

    def reset(self):
        self.gain = 1.
        self.hold = 0

    def apply(self, signal, rate, *, level=100, fresh=False, recover=False, pcm=False,
              polyphonic=False):
        if recover:
            target = 1.
        else:
            high, low = float(signal.max()), float(signal.min())
            peak = max(high, -low) * (level / 100)
            # A legal, full-scale PCM sample must survive a unity-gain round trip.
            if pcm and high <= 32767 and low >= -32768:
                target = 1.
            else:
                target = min(1., self.ceiling / max(1., peak))
        gain = self.gain
        if target == gain == 1.:
            return
        if target <= gain:
            # A new chord can start at its calibrated level. When adding a
            # note to a held one, reach the required attenuation smoothly.
            # Fit one straight ramp in peak space above every onset sample
            # in this block. No look-ahead delay and no hard-clipped peaks.
            if not fresh and target < gain:
                n = min(len(signal), max(1, round(.005 * rate)))
                t, work = self.frames[:n], self.work[:n]
                start = self.ceiling / gain
                if signal.ndim == 2:
                    channels = self.channels[:n]
                    np.abs(signal[:n], out=channels)
                    np.maximum(channels[:, 0], channels[:, 1], out=work)
                else:
                    np.abs(signal[:n], out=work)
                work *= level / 100
                work -= start
                work /= t
                slope = max(float(work.max()), (peak - start) / n)
                np.multiply(t, slope, out=work)
                work += start
                np.minimum(work, peak, out=work)
                np.divide(self.ceiling, work, out=work)
                signal[:n] *= work[:, None] if signal.ndim == 2 else work
                signal = signal[n:]
            signal *= target
            self.gain = target
            self.hold = round((.300 if polyphonic else .020) * rate)
            return
        # Different pitches drift in and out of phase. Do not chase those
        # troughs. A peak within ~1.4 dB of the loudest one refreshes the
        # chord hold. A quiet tail still recovers, without boosting it.
        if polyphonic:
            if target < 1. and target < gain * 1.18:
                self.hold = round(.300 * rate)
        else:
            # Back to one note or ordinary playback. Drop the long hold and
            # resume the original smooth recovery over at most 100 ms.
            self.hold = min(self.hold, round(.020 * rate))
        hold = min(len(signal), self.hold)
        signal[:hold] *= gain
        self.hold -= hold
        if hold < len(signal):
            n = len(signal) - hold
            work = self.work[:n]
            np.multiply(self.frames[:n], (.5 if polyphonic else 10) / rate, out=work)
            work += gain
            np.minimum(work, target, out=work)
            signal[hold:] *= work[:, None] if signal.ndim == 2 else work
            self.gain = float(work[-1])


class Envelope:
    key_name = ''  # Set by Key Mode at note-on.
    solo_b = False  # A pad audition keeps its level even after the modifier is up.
    glide_left = 0
    delay = None  # Frames before a strummed voice starts. Zero is still pending.
    overlap = None  # Previous playhead of this pitch until its next attack.
    restart_by = None  # Held roots requesting that delayed attack.

    def __init__(self, velocity=127, previous=None):
        self.last = previous.last if previous else None
        self.transition = self.last
        self.age = 0
        self.velocity = velocity
        self.midi_channel = None
        self.release_at = None

    def start_delayed(self):
        offset, self.delay = self.delay, None
        if self.overlap is not None:
            # Use the sample immediately before the attack for click protection.
            self.last = self.transition = self.overlap[3].last
            self.overlap = None
        self.restart_by = None
        return offset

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
