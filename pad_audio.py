"""Control-side audio edits. Workers read a snapshot and never publish a result."""
from dataclasses import replace
from math import ceil
import numpy as np

import samples


class Source:
    """Bind the preview to the actual pad and clip used by the analysis."""
    def __init__(self, bank, slot):
        with bank.lock:
            self.seq, self.slot, self.rate = bank.seq, slot, bank.sample_rate
            self.clip = bank.audio.clips[slot]
            self.size = bank.lengths[slot]
            self.pad = bank.pads[slot]
            self.start, self.end = bank.bounds(slot)
            self.loop = bank.loop_bounds(slot)
            self.capacity = bank.audio.shape[1]
            self.check(bank)

    def check(self, bank, *, write=False):
        i = self.slot
        if (bank.seq is not self.seq or not self.size or self.clip is not bank.audio.clips[i]
                or self.size != bank.lengths[i] or bank.pads[i] != self.pad
                or self.rate != bank.sample_rate):
            raise ValueError('Sample changed. Reopen tools.')
        if bank.pending_take[i] or bank.target == i:
            raise ValueError('Finish recording first')
        if write and (bank.readonly or bank.recording or self.pad.locked):
            raise ValueError('Use an unlocked pad in a writable project after recording')

    @property
    def audio(self):
        return self.clip[self.start:self.end]

    def empty(self, bank):
        from sound_layers import row_start
        start = row_start(self.slot)
        return tuple(j for j in range(start, start+bank.slot_count)
                     if j != self.slot and not bank.lengths[j] and j != bank.target and not bank.pads[j].locked)

    def chop(self, bank, spans, targets):
        with bank.lock:
            self.check(bank, write=True)
            if (not 2 <= len(spans) == len(targets) or len(set(targets)) != len(targets)
                    or not set(targets).issubset(self.empty(bank)) or
                    any(not 0 <= a < z <= len(self.audio) for a, z in spans)):
                raise ValueError('Need empty unlocked pads. Check the slices again.')
            bank.remember_edit([samples.snapshot(bank,j) for j in targets], 'Chop')
            for n, (j, (a,z)) in enumerate(zip(targets, spans),1):
                name = f'{self.pad.name[:26] or "Chop"} {n:02}'
                # The slice starts just before a drum hit. Preserve the transient.
                pad = replace(bank.default_pad, name=name, attack=min(1, bank.default_pad.attack))
                samples.put(bank, j, self.audio[a:z], pad, bank.levels[self.slot])
            bank.version += 1

    def tune(self, bank, note, cents):
        with bank.lock:
            self.check(bank, write=True)
            samples.edit(bank, self.slot, 'settings', dict(root_note=note, root_cents=cents))

    def fine_tune(self, bank, pitch):
        """Correct the raw clip once, without imposing its detected octave on Key Mode."""
        with bank.lock:
            self.check(bank, write=True)
            samples.edit(bank, self.slot, 'settings',
                         dict(fine=-pitch.cents, root_note=-1, root_cents=0))

    def pin(self, bank, suggestion):
        with bank.lock:
            self.check(bank, write=True)
            a, z, _ = suggestion
            if not 0 <= a < z <= len(self.audio):
                raise ValueError('Invalid loop suggestion')
            bank.set_loop_bounds(self.slot, self.start+a, self.start+z)

    def seam(self, suggestion):
        from recording import Interpolator
        a, z, _ = suggestion
        clip = self.audio[a:z]
        n = max(1, self.rate//3)
        width = min(len(clip)//2, self.pad.crossfade*self.rate//1000)
        start = (-n*self.pad.speed) % len(clip)
        return Interpolator(2*n).render(clip, np.arange(2*n), start, self.pad.speed,
                                        True, crossfade=width)


class LoopPass:
    """One input pass. The original loop remains playable until Keep is chosen."""
    def __init__(self, bank, source):
        self.source = source
        i = source.slot
        a, z = source.loop
        # Reserve PCM outside the audio lock. A pitched pass may need more
        # space than the source slice.
        self.data = np.empty(source.capacity, np.int16)
        self.written = 0
        self.error = ''
        self.done = False
        with bank.lock:
            source.check(bank, write=True)
            if bank.input_offline:
                raise ValueError(bank.no_record_input())
            if (bank.record_button.source is not None or
                    bank.loop_pass or bank.seq.bar_take or bank.chromatic is not None):
                raise ValueError('Check input, leave Key Mode and finish other takes')
            self.started = not bank.looping[i]
            if self.started and ceil((z-a)/source.pad.speed) > len(self.data):
                raise ValueError('Pitched loop exceeds recording capacity')
            if self.started:
                bank.positions[i] = bank.lengths[i]
                # The overdub must own an active envelope before measuring it.
                if not bank.toggle_loop(i, immediate=True):
                    raise ValueError('Cannot start loop')
            self.envelope = bank.envelopes[i]
            self.speed = bank.pads[i].speed*bank.variation[i]
            self.length = ceil((z-a)/self.speed)
            if self.length > len(self.data):
                self.stop_own_loop(bank)
                raise ValueError('Pitched loop exceeds recording capacity')
            if bank.starts[i] is None:
                pos = bank.positions[i]
                self.wait = 0 if pos == a else ceil((z-pos)/self.speed)
            else:
                elapsed = bank.clock-bank.starts[i]
                self.wait = -elapsed if elapsed < 0 else (-elapsed) % bank.period(self.length)
            bank.take_id += 1
            bank.loop_pass = self

    def stop_own_loop(self, bank):
        i = self.source.slot
        if (self.started and self.source.seq is bank.seq and bank.looping[i]
                and self.envelope is bank.envelopes[i] and self.source.clip is bank.audio.clips[i]):
            bank._remove_loop(i)
            bank.positions[i] = bank.lengths[i]
        self.started = False

    def cancel(self, bank, why):
        if bank.loop_pass is self:
            bank.loop_pass = None
        self.error = why

    def feed(self, bank, data):
        # Input callback, bank locked. No analysis, mixing, or file access.
        i = self.source.slot
        if (not bank.looping[i] or self.envelope is not bank.envelopes[i]
                or self.source.clip is not bank.audio.clips[i]
                or bank.pads[i] != self.source.pad or self.speed != bank.pads[i].speed*bank.variation[i]):
            self.cancel(bank, 'Loop changed')
            return
        begin = min(self.wait, len(data))
        self.wait -= begin
        count = min(self.length-self.written, len(data)-begin)
        self.data[self.written:self.written+count] = data[begin:begin+count]
        self.written += count
        if self.written == self.length:
            self.done = True
            bank.loop_pass = None

    def mix(self, gain, align_ms):
        """Map one input cycle back into source frames without changing pad pitch."""
        if not self.done or self.error or not (0 <= gain <= 100 and -500 <= align_ms <= 500):
            raise ValueError('Finish a loop pass first')
        src = self.source
        a, z = src.loop
        # Positive alignment compensates for a late input by advancing it.
        shift = round(align_ms*src.rate/1000)
        result = np.empty(src.capacity, np.int16)
        result[:src.size] = src.clip[:src.size]
        clipped = False
        for start in range(0,z-a,8192):
            end = min(start+8192,z-a)
            t = np.arange(start,end)/self.speed+shift
            base = np.floor(t).astype(np.intp)
            right = t-base
            layer = self.data[base % self.length]*(1.-right) + self.data[(base+1) % self.length]*right
            # Fade only the newly added signal at the recording seam.
            fade = min(src.rate//500, self.length//4)
            if fade:
                phase = t % self.length
                layer *= np.clip(np.minimum(phase, self.length-1-phase)/fade, 0., 1.)
            span = result[a+start:a+end]
            wave = span + layer*(gain/100)
            if wave.max() > 32767 or wave.min() < -32768:
                clipped = True
            span[:] = np.rint(np.clip(wave,-32768,32767))
        return result, clipped

    def check_review(self, bank, *, write=False):
        # The same PCM can be playing again after Stop or a fresh pad hit.
        # Only the loop we actually recorded against owns this preview.
        self.source.check(bank, write=write)
        i = self.source.slot
        if not self.done or not bank.looping[i] or self.envelope is not bank.envelopes[i]:
            raise ValueError('Loop stopped or restarted')

    def compare(self, bank, result=None):
        with bank.lock:
            self.check_review(bank)
            bank.loop_review = (self.source.slot, self.source.clip, result) if result is not None else None

    def close(self, bank):
        with bank.lock:
            if bank.loop_pass is self:
                self.cancel(bank, 'Cancelled')
            if bank.loop_review and bank.loop_review[1] is self.source.clip:
                bank.loop_review = None
            self.stop_own_loop(bank)

    def keep(self, bank, result):
        src, i = self.source, self.source.slot
        if not self.done or self.error or len(result) != src.capacity:
            raise ValueError('Preview a complete take first')
        old = src.clip[:src.size].copy()
        with bank.lock:
            self.check_review(bank, write=True)
            if bank.loop_pass:
                raise ValueError('Another take started')
            # Swap prepared buffers. Preserve trim, loop timing, voices and level.
            bank.remember_edit([(i,old,src.pad,bank.levels[i])], 'Loop overdub')
            bank.loop_review = None
            self.started = False
            bank.audio.rows[i] = result
            bank.audio.publish(i, 0, src.size)
            bank.raw = None
            bank.version += 1
