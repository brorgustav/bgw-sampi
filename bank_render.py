"""Audio output callback and synchronized loop mixer for Bank."""
from math import ceil, log10
import time
import numpy as np
from effects import pan
from key_voices import glide, source_key
from sound_layers import B_OFFSET


class CutPreview:
    """One replaceable, pitch-aware play-through or quarter-second edge cue."""

    def __init__(self, bank, slot, start, end, short_edge, previous, envelope=None):
        self.slot = slot
        self.speed = bank.pads[slot].speed
        width = end - start
        if short_edge is None:
            self.length = ceil(width / self.speed)
        else:
            budget = max(1, bank.sample_rate // 4)
            width = min(width, max(1, int(budget * self.speed)))
            self.length = min(budget, ceil(width / self.speed))
        self.start = end - width if short_edge == 1 else start
        # A view of the existing row. Never copy or resample a clip on edit.
        self.source = bank.audio[slot, self.start:self.start + width]
        self.age = 0
        self.previous = self.last = previous
        self.envelope = envelope

    @property
    def position(self):
        return self.start + self.age * self.speed

    def mix(self, bank, total, stereo):
        i = self.slot
        n = min(len(total), self.length - self.age)
        if bank.audible(i):
            wave = bank.interpolator.render(self.source, bank.frames[:n],
                                             self.age * self.speed, self.speed, False)
            if self.envelope is not None:
                # The playhead keeps advancing even while muted or solo-excluded.
                self.envelope.age = self.age
                self.envelope.apply(wave, bank.frames[:n], bank.pads[i], bank.sample_rate,
                                    self.length - self.age)
            # Only this pad was routed to cut_mix. Crossfade its running
            # voices back in at the exact end, even in the middle of a block.
            bed = bank.cut_mix[:len(total)]
            fade = bank.fade
            width = len(fade) if 1 < len(fade) <= self.length // 4 else 0
            head = min(n, max(0, width - self.age))
            tail = min(n, max(0, self.age + n + width - self.length))
            if head:
                ramp = fade[self.age:self.age+head]
                if self.previous is None:
                    bed[:head] *= fade[::-1][self.age:self.age+head, None]
                    wave[:head] *= ramp
                else:
                    bed[:head].fill(0)
                    wave[:head] -= self.previous
                    wave[:head] *= ramp
                    wave[:head] += self.previous
            bed[head:n-tail].fill(0)
            if tail:
                offset = self.age + n - tail + width - self.length
                bed[n-tail:n] *= fade[offset:offset+tail, None]
                wave[n-tail:n] *= fade[::-1][offset:offset+tail]
            self.last = float(wave[-1])
            total += bed
            pan(total[:n], wave, bank.pads[i], bank.sound_level(i), stereo)
        self.age += n
        return self.age >= self.length


class Renderer:
    def _mix_synced(self, i, source, mix):
        size = len(source)
        # Absolute frame offsets keep scheduling independent of callback size.
        elapsed = self.clock - self.starts[i]
        skip = max(0, -elapsed)
        if skip >= len(mix):
            return True
        dest = mix[skip:]
        speed = self.pads[i].speed * self.variation[i]
        duration = self.duration(i, size)
        period = self.period(duration)
        pos = (elapsed + skip) % period
        if pos >= duration and pos + len(dest) <= period:
            return True  # Entire block is a scheduled grid rest, even at non-unit speed.
        fade = min(self.edge_frames, size // 4)
        width = min(size//2, self.pads[i].crossfade*self.sample_rate//1000)
        if width and period == duration:
            dest += self.interpolator.render(source, self.frames[:len(dest)], pos, speed,
                                             True, period=period, crossfade=width)
            return
        if speed != 1:
            dest += self.interpolator.render(source, self.frames[:len(dest)], pos, speed,
                                             False, period=period, fade=fade)
            return
        if pos >= fade and pos + len(dest) <= size - fade:
            dest += source[pos:pos+len(dest)]
            return
        idx = self.indices[:len(dest)]
        np.add(self.frames[:len(dest)], pos, out=idx)
        np.remainder(idx, period, out=idx)
        samples = self.wrapped[:len(dest)]
        np.take(source, idx, out=samples, mode='clip')
        samples[idx >= size] = 0
        if fade >= 2:
            distance = np.minimum(idx, size - 1 - idx)
            gain = np.clip(distance, 0, fade - 1) / (fade - 1)
            np.multiply(samples, gain, out=samples, casting='unsafe')
        dest += samples

    def pad_output(self, slot, total):
        # Keep the edited pad separate so its preview can replace its sound
        # while the underlying loop, keys and sequence advance as usual.
        if self.cut_preview is not None and self.cut_preview.slot == slot:
            return self.cut_mix[:len(total)]
        return total

    def _mix_keys(self, i, dest, stereo, group, guard, pad, *, live=False):
        # One shared, mono sum per instrument before gain protection and pan.
        n = len(dest)
        start, end = self.loop_bounds(i) if pad.key_loop else self.bounds(i)
        source = self.audio[i, start:end]
        size = end-start
        width = min(size//2, pad.crossfade*self.sample_rate//1000) if pad.key_loop else 0
        audible = self.audible(i)
        voices = group.voices
        count = len(voices)
        # Group once per layer so the short balance ramp advances once per
        # output frame, regardless of chord size. Other sources bypass it.
        blend = None
        level = self.sound_level(i)
        if live and self.layer_slot is not None and i in (self.chromatic, self.layer_slot):
            level = self.levels[i]  # The live pair uses the smoothed balance below.
            target = self.layer_gain(i)
            lane = self.layer_gains[int(i == self.layer_slot)]
            if target != 1. or lane.value != 1. or lane.left:
                blend = lane
        # A normal B voice is the sibling of its A key. A B audition owns
        # the physical key directly. Keep that identity through note-off,
        # even if a normal pair is still held on the same instrument.
        separate_b = (live and i >= B_OFFSET and self.key_group.groups.get(i) is group
                      and (blend is not None or level != self.levels[i]))
        solo = None
        grouped = count > 1 or guard.gain < 1. or blend is not None or separate_b
        if audible and grouped:
            mix = self.voice_mix[:n]
            mix.fill(0)
        fresh = True
        block = self.frames[:n]
        for key, voice in list(voices.items()):
            _, pos, step, env = voice
            offset = 0
            frames = block
            pending = None
            if env.delay is not None:
                if env.overlap is not None and env.delay:
                    # One voice, two consecutive spans. Keep the existing
                    # sound up to the exact frame of the scheduled restart.
                    pending = env
                    frames = block[:env.delay]
                    _, pos, step, env = pending.overlap
                elif env.delay >= n:
                    env.delay -= n
                    continue
                else:
                    offset = env.start_delayed()
                    frames = block[:n-offset]
            bend = self.bends.get(key[:2], 1.) if live and self.bends and isinstance(key, tuple) else 1.
            while True:
                rate = step * bend
                ramp = bool(env.glide_left)
                if ramp:
                    following = glide(env, step, bend, pos, frames,
                                      self.interpolator.points if audible else None)
                else:
                    following = pos + rate*len(frames)
                if not audible:
                    env.age += len(frames)
                    env.transition = env.last = None
                    done = (env.release_at is not None and
                            env.age >= env.release_at + round(pad.release*self.sample_rate/1000))
                else:
                    fresh = fresh and not env.age and env.transition is None
                    wave = self.interpolator.render(source, frames, pos, rate, pad.key_loop,
                                                    crossfade=width, ramp=ramp)
                    remaining = None if pad.key_loop else (size-pos)/rate
                    done = env.apply(wave, frames[:len(wave)], pad, self.sample_rate, remaining)
                    if separate_b and source_key(key) is key:
                        if solo is None:
                            solo = self.solo_mix[:n]
                            solo.fill(0)
                        solo[offset:offset+len(wave)] += wave
                    elif grouped:
                        mix[offset:offset+len(wave)] += wave
                    else:
                        pan(dest[offset:offset+len(wave)], wave, pad, level, stereo)
                ended = done or (following >= size and not pad.key_loop)
                advanced = None if ended else (i, following % size if pad.key_loop else following, step, env)
                if pending is None:
                    if ended:
                        del voices[key]
                        if not voices:
                            group.held.clear()
                    else:
                        voices[key] = advanced
                    break
                pending.overlap = advanced
                if pending.delay >= n:
                    pending.delay -= n
                    break
                _, pos, step, env = voice
                offset = env.start_delayed()
                frames = block[:n-offset]
                pending = None
        if audible and grouped:
            if blend is not None and fresh:
                blend.value = blend.target = target
                blend.left = 0
            if solo is not None:
                # Apply the blend only to paired notes. Both sums still go
                # through the same polyphonic gain protection and pad level.
                if blend is not None:
                    blend.apply(mix[:,None], target)
                else:
                    # In split mode the level already includes the balance.
                    # separate_b can only be true here for a nonzero base level.
                    mix *= level / self.levels[i]
                mix += solo
                level = self.levels[i]
            if count > 1 and level > 0:
                self._polyphonic_mix = True
            guard.apply(mix, self.sample_rate, level=level,
                        fresh=fresh, recover=count == 1, polyphonic=count > 1)
            if blend is not None and solo is None:
                blend.apply(mix[:,None], target)
            pan(dest, mix, pad, level, stereo)
        if live and not fresh:
            self._fresh_mix = False
        return audible and level > 0

    def gain_label(self, short=False, now=None):
        # Log conversion and formatting belong to the displays, not the mixer.
        if (time.monotonic() if now is None else now) >= self.reduction_until:
            return ''
        db = max(1, round(-20 * log10(max(self.reduction_gain, .00001))))
        return f'GR{db}' if short else f'GR {db}dB'

    def finish_output(self, signal, out, key_gain=1., *, polyphonic=False, fresh=False):
        # One linked gain after all audible sources. Ordinary full-scale
        # samples are unchanged. No look-ahead queue or extra audio block.
        if fresh:
            self.output_guard.reset()
        self.output_guard.apply(signal if signal.shape[1] == 2 else signal[:, 0],
                                self.sample_rate, pcm=True, polyphonic=polyphonic, fresh=fresh)
        gain = self.output_guard.gain * key_gain
        if gain < .99:
            now = time.monotonic()
            if now >= self.reduction_until or gain <= self.reduction_gain:
                self.reduction_gain = gain
                self.reduction_until = now + .6
        out[:] = signal

    def render(self, block, channels, silence=None):
        out = np.frombuffer(block, dtype=np.int16).reshape(-1, channels)
        while len(out):
            used = self._render_block(out, channels)
            if used == len(out):
                return
            out = out[used:]

    def _render_block(self, out, channels):
        waiting = time.monotonic()
        with self.lock:
            self.max_wait = max(self.max_wait, time.monotonic()-waiting)
            # Live pads mix before sequencer voices. While a pad is waiting,
            # stop at a step boundary, then fire due launches before mixing
            # the next frame. The MIDI clock advances in midi() instead.
            if len(out) > len(self.mix):
                out = out[:len(self.mix)]
            seq = self.seq
            if seq.launches and seq.running and not seq.external:
                if seq._cue is not None or seq.left < .5:
                    seq.advance(self)
                if seq.launches:
                    out = out[:max(1, int(seq.left+.5))]
            total = self.mix[:len(out)]
            total.fill(0)
            # Never bridge an old note across silence or a scheduled delay.
            if self.key_group.transitions:
                self.key_group.transitions.clear()
            # Only the render thread mutates final gain, even during a
            # bank switch, panic or mode change while the FX bus is running.
            if self.reset_output:
                self.output_guard.reset()
                self.reduction_until = 0.
                self.reset_output = False
            inputs = getattr(self, 'inputs', None)
            monitor = inputs is not None and getattr(inputs, 'level', 0)
            active = rendered = rests = 0
            cut = self.cut_preview
            if (cut is None and not self.balance_preview and not self.key_group.groups
                    and not self.seq.running and not self.seq.step_preview and self.library_preview is None
                    and self.positions == self.lengths and not any(self.looping)
                    and not self.cycle and self.owner != 'resample' and not self.bus.has_tail
                    and not (monitor and inputs.monitoring)):
                self.active_voices = self.rendered_pads = self.grid_rests = 0
                self.output_guard.reset()
                out.fill(0)
                return len(out)
            if cut is not None:
                self.cut_mix[:len(total)].fill(0)
            # Only start at a new calibrated gain when the *whole* mix is
            # starting. A new keyboard voice must not lift existing pads,
            # monitored input or effect tails out of gain reduction.
            self._fresh_mix = not (cut or self.balance_preview or self.seq.running or self.seq.step_preview
                                   or self.library_preview is not None or self.bus.has_tail
                                   or (monitor and inputs.monitoring))
            for i, pos in enumerate(self.positions):
                size = self.lengths[i]
                if pos == size and not self.looping[i]:
                    continue
                active += 1
                rendered |= 1 << i
                full = size
                start, end = self.auditions[i] or self.bounds(i)
                if self.looping[i] and self.starts[i] is None:
                    start, end = self.loop_bounds(i)
                if pos != full and not start <= pos < end:
                    pos = start
                review = self.loop_review
                alternate = (review[2] if review and review[0] == i and self.looping[i]
                             and review[1] is self.audio.clips[i] else None)
                source = self.audio[i, start:end] if alternate is None else alternate[start:end]
                size = end-start
                pos = size if pos == full else pos-start
                pad = self.pads[i]
                env = self.envelopes[i]
                if env.age or env.transition is not None:
                    self._fresh_mix = False
                speed = pad.speed * self.variation[i]
                if env.midi_channel is not None and self.starts[i] is None:
                    speed *= self.bends.get(env.midi_channel, 1.)
                # Centering the wheel restores speed without discarding fractional phase.
                whole = speed == 1 and pos == int(pos)
                if whole:
                    pos = int(pos)
                # Contiguous, unshaped playback needs no intermediate mix or envelope pass.
                width = (min(size//2, pad.crossfade*self.sample_rate//1000)
                         if self.looping[i] and self.starts[i] is None else 0)
                if width and whole and width <= pos and pos+len(out) <= size-width:
                    width = 0
                attack_done = not pad.attack or env.age >= round(pad.attack*self.sample_rate/1000)
                if self.solo_loop_pads and i in self.solo_loop_pads:
                    level = 0  # Run A silently so a loop resumes in phase.
                elif env.solo_b or (self.solo_loop_pads and i-B_OFFSET in self.solo_loop_pads):
                    level = self.levels[i]
                else:
                    level = self.sound_level(i)
                before_release = (not pad.release or self.looping[i] or
                                  size-pos > round(pad.release*self.sample_rate/1000) + len(out))
                if (not width and whole and self.starts[i] is None and pos+len(out) < size
                        and attack_done and before_release and not pad.velocity and not pad.random_velocity
                        and env.release_at is None and env.transition is None and level == 100 and not pad.pan):
                    chunk = source[pos:pos+len(out)]
                    self.positions[i] = start + pos + len(out)
                    env.age += len(out)
                    env.last = float(chunk[-1])
                    if self.audible(i):
                        dest = self.pad_output(i, total)
                        dest[:, 0] += chunk
                        dest[:, 1] += chunk
                    continue
                mix = self.voice_mix[:len(out)]
                mix.fill(0)
                if self.starts[i] is not None:
                    a, b = self.loop_bounds(i)
                    loop = self.audio[i, a:b] if alternate is None else alternate[a:b]
                    waiting = self._mix_synced(i, loop, mix)
                    if waiting and pos == size:
                        rests |= 1 << i
                if (width or not whole) and pos < size:
                    loop = self.starts[i] is None and self.looping[i]
                    wave = self.interpolator.render(source, self.frames[:len(out)], pos, speed, loop, crossfade=width)
                    mix[:len(wave)] += wave
                    following = pos + speed*len(out)
                    if loop:
                        following %= size
                    self.positions[i] = full if following >= size else start + following
                elif self.starts[i] is None and self.looping[i] and pos + len(out) >= size:
                    idx = self.indices[:len(out)]
                    np.add(self.frames[:len(out)], pos, out=idx)
                    wrapped = self.wrapped[:len(out)]
                    np.take(source, idx, out=wrapped, mode='wrap')
                    mix += wrapped
                    self.positions[i] = start + (pos + len(out)) % size
                else:
                    n = min(len(out), size-pos)
                    mix[:n] += source[pos:pos+n]
                    self.positions[i] = full if pos+n == size else start+pos+n
                remaining = None if self.looping[i] else (size-pos)/speed
                skip = 0 if self.starts[i] is None or pos < size else min(len(out), max(0, self.starts[i]-self.clock))
                if self.envelopes[i].apply(mix[skip:], self.frames[:len(out)-skip], pad,
                                           self.sample_rate, remaining):
                    self.positions[i] = full
                if self.positions[i] == full:
                    self.auditions[i] = None
                    self.gates[i] = None
                if self.audible(i):
                    pan(self.pad_output(i, total), mix, pad, level, channels == 2)
            key_gain = 1.
            # Both live and sequenced groups contribute to this block. Keep
            # the final linked guard from undoing the steadier per-layer gain.
            self._polyphonic_mix = False
            for i, group in self.key_group.active:
                rendered |= 1 << i
                rests &= ~(1 << i)
                guard = self.key_guards[i]
                if self._mix_keys(i, self.pad_output(i, total), channels == 2,
                                  group, guard, self.pads[i], live=True):
                    key_gain = min(key_gain, guard.gain)
                active += len(group.voices)
                if not group.voices:
                    self.key_group.retire(i)
            if self.balance_preview:
                playing = 0
                for i, (group, pad) in self.balance_preview.items():
                    if group.voices:
                        rendered |= 1 << i
                        self._mix_keys(i, total, channels == 2, group, self.key_guards[i], pad, live=True)
                        playing += len(group.voices)
                active += playing
                if not playing:
                    self.balance_preview.clear()
            if self.seq.step_preview:
                playing = 0
                for i, (group, pad, guard) in self.seq.step_preview.items():
                    if group.voices:
                        rendered |= 1 << i
                        rests &= ~(1 << i)
                        if self._mix_keys(i, total, channels == 2, group, guard, pad):
                            key_gain = min(key_gain, guard.gain)
                        playing += len(group.voices)
                active += playing
                if not playing:
                    self.seq.step_preview.clear()
            if self.library_preview is not None:
                active += 1
                pos = self.library_position
                chunk = self.library_preview[pos:pos+len(out)]
                total[:len(chunk)] += chunk[:, None]
                self.library_position += len(chunk)
                if self.library_position >= len(self.library_preview):
                    self.library_preview = None
            self.rendered_pads, self.grid_rests = rendered, rests
            click = None
            if self.seq.running:
                if self.seq.metronome or self.seq.bar_take:
                    click = self.click_mix[:len(out)]
                    click.fill(0)
                self.seq.render(self, total, channels == 2, click)
            if cut is not None and cut is self.cut_preview:
                active += 1
                self.rendered_pads |= 1 << cut.slot
                self.grid_rests &= ~(1 << cut.slot)
                if cut.mix(self, total, channels == 2):
                    self.cut_preview = None
            if self.cycle:
                self.clock += len(out)
            self.active_voices = active + self.seq.voice_count
            if self.has_b:
                # Meter and LED consumers address pads. A pad is resting only
                # when neither of its two rendered sounds is playing.
                active_mask = self.rendered_pads & ~self.grid_rests
                mask = (1 << self.slot_count) - 1
                self.rendered_pads = (self.rendered_pads | self.rendered_pads >> B_OFFSET) & mask
                self.grid_rests = self.rendered_pads & ~(active_mask | active_mask >> B_OFFSET)
            if self.led_hits is not None:
                # A short sample can finish between two LED refreshes. The
                # worker drains this mask under the same lock, then sends it.
                self.led_hits |= self.rendered_pads & ~self.grid_rests
            resample = self.take_id if self.owner == 'resample' else None
            bus = self.bus
            if self.seq.running:
                key_gain = min(key_gain, self.seq.key_gain)
        started = time.monotonic()
        bus.process(total)
        self.max_fx = max(self.max_fx, time.monotonic()-started)
        if resample is not None:
            mono = self.voice_mix[:len(out)]
            if channels == 2:
                np.add(total[:, 0], total[:, 1], out=mono)
                mono *= .5
            else:
                mono[:] = total[:, 0]
            if resample != self.resample_guard_take:
                self.resample_guard.reset()
                self.resample_guard_take = resample
            self.resample_guard.apply(mono, self.sample_rate, pcm=True, polyphonic=self._polyphonic_mix,
                                      fresh=self._fresh_mix)
            take = self.resample_buffer[:len(out)]
            take[:] = mono
            with self.lock:
                if self.owner == 'resample' and resample == self.take_id:
                    self._capture_take(take)
        if click is not None:
            total[:, 0] += click
            if channels == 2:
                total[:, 1] += click
        signal = total[:, :channels]
        if monitor:
            inputs.mix_monitor(signal)
        self.finish_output(signal, out, key_gain, polyphonic=self._polyphonic_mix, fresh=self._fresh_mix)
        return len(out)
