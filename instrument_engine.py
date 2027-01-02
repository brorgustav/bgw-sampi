"""Instrument-only polyphonic playback. The audio thread never reads a file."""
from collections import deque
from dataclasses import dataclass
import math
import threading
import time

import numpy as np

from instrument_sets import PAGE


def page_at(region, position):
    return 0 if position < region.head else 1 + (int(position) - region.head) // PAGE


class Tails:
    """One reader. Keep only the current and two upcoming pages per sounding region."""
    def __init__(self):
        self.needs = ()
        self.pages = {}
        self.error = ''
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True, name='Instrument tails')

    def fill(self):
        needs = self.needs
        wanted = {}
        for region, position, step in needs:
            index = page_at(region, position)
            for i in range(max(1, index), index + 3):
                start, _ = region.span(i)
                if start >= region.frames:
                    break
                key = (region, i)
                wanted[key] = min(wanted.get(key, math.inf), (start - position) / step)

        # Only this worker writes pages. Render keeps a local reference to the
        # exact array it is reading, even if a note is stolen or retriggered.
        for key in tuple(self.pages):
            if key not in wanted:
                del self.pages[key]
        for key in sorted(wanted, key=wanted.get):
            if self.done.is_set():
                break
            if key not in self.pages:
                region, index = key
                try:
                    self.pages[key] = region.page(index)
                except (OSError, ValueError) as error:
                    self.error = str(error)
                    self.pages[key] = None  # Retry when this region is played again.

    def _serve(self):
        previous = None
        while not self.done.is_set():
            if self.needs is not previous:
                previous = self.needs
                self.fill()
            self.done.wait(.004 if self.needs else .009)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.done.set()
        self.thread.join(timeout=1)


@dataclass
class Channel:
    pedal: bool = False
    pitch: float = 1.
    volume: float = 1.
    expression: float = 1.


@dataclass(eq=False)
class Voice:
    key: tuple
    channel: Channel
    region: object
    attack: np.ndarray
    speed: float
    gain: float
    position: float = 0.
    age: int = 0
    held: bool = True
    left: int = 0
    release: int = 0

    def fade(self, frames):
        self.held = False
        if not self.release:
            self.release = self.left = frames
        elif self.left > frames:
            # Preserve the envelope's current level when shortening a release.
            self.gain *= self.left / self.release
            self.release = self.left = frames


class Engine:
    """Only render mutates voices. MIDI and HID callbacks enqueue short messages."""
    def __init__(self, instrument, rate, block, channels, *, voices=16, release=100,
                 transpose=0, bend=2, channel=0):
        self.instrument = instrument
        self.block, self.release_ms = block, release
        self.limit, self.transpose, self.bend, self.channel = voices, transpose, bend, channel
        self.configure_output(rate, channels)
        self.volume = 100
        self.channels = {}
        self.voices = []
        self.fading = deque(maxlen=4)
        self.tails = Tails()
        self.events = deque()
        self.retired = deque()
        self.midi_devices = {}
        self.changes = deque(maxlen=1)
        self.programs = deque(maxlen=1)
        self.online = True
        self.last = None
        self.starts = self.stolen = self.misses = self.overloads = self.limited = 0
        self._time = np.arange(block, dtype=np.float64)
        self._pos = np.empty(block, np.float64)
        self._index = np.empty(block, np.intp)
        self._pcm = np.empty(block*2, np.int16)
        self._first = np.empty(block*2, np.float32)
        self._next = np.empty_like(self._first)
        self._envelope = np.empty(block, np.float32)
        self._fade = np.empty_like(self._envelope)

    def configure_output(self, rate, channels):
        """May be negotiated once more on a late first connection, before rendering."""
        self.rate, self.outputs = rate, channels
        self.release = max(1, round(self.release_ms * rate / 1000))
        self.ramp = max(1, round(rate * .003))
        self._mix = np.empty((self.block, channels), np.float32)

    def enqueue(self, action, *values):
        # If hardware floods an offline stream, a missed note-off must never
        # leave a note held. Do not lose the most recent instrument change.
        if len(self.events) >= 1024:
            self.overloads += 1
            self.events.clear()
            self.events.append(('panic',))
        self.events.append((action, *values))

    def midi(self, message, source, profile=None):
        kind = message.type
        ch = getattr(message, 'channel', 0)
        if self.channel and ch != self.channel-1:
            return
        if kind == 'program_change':
            self.programs.append(message.program)
        elif kind in ('note_on', 'note_off'):
            self.note(source, ch, message.note, message.velocity if kind == 'note_on' else 0)
        elif kind == 'pitchwheel':
            self.enqueue('bend', source, ch, message.pitch)
        elif kind == 'control_change' and message.control in (7, 11, 64, 120, 121, 123):
            self.enqueue('cc', source, ch, message.control, message.value)

    def output_available(self, connected):
        """Never play a backlog of stale notes after unplugging a DAC."""
        if self.online and not connected:
            self.online = False
            self.events.clear()
            self.panic()
            self.tails.needs = ()
        self.online = connected

    def note(self, source, ch, note, velocity):
        if not self.online:
            return
        self.enqueue('note', source, ch, note, velocity)

    def disconnect(self, source):
        self.enqueue('disconnect', source)

    def panic(self):
        self.enqueue('panic')

    def switch(self, instrument):
        if not instrument.attacks:
            raise ValueError('Load the instrument before playing')
        self.changes.append(instrument)

    def _start(self, key, state, velocity):
        note = key[2] + self.transpose
        if not 0 <= note <= 127:
            return
        preset = self.instrument
        region = preset.choose(note, velocity)
        ratio = (region.rate / self.rate) * 2**((note - region.root) / 12)
        level = preset.gain * .5 * (velocity / 127 if preset.mode == 'accurate' else 1)
        if len(self.voices) >= self.limit:
            # Steal a releasing note first, then pedal-only, then oldest held.
            victim = min(self.voices, key=lambda v: (not v.release, v.held))
            self.voices.remove(victim)
            victim.fade(self.ramp)
            self.fading.append(victim)
            self.stolen += 1
        self.voices.append(Voice(key, state, region, preset.attacks[region], ratio, level))
        self.last = (note, velocity, region.root, region.velocity)
        self.starts += 1

    def _apply(self, action, *data):
        if action == 'panic':
            self.voices.clear()
            self.fading.clear()
            self.channels.clear()
            self.last = None
            return
        if action == 'disconnect':
            for key in list(self.channels):
                if key[0] == data[0]:
                    del self.channels[key]
            for voice in self.voices:
                if voice.key[0] == data[0]:
                    voice.fade(self.ramp)
            return
        source, ch, *args = data
        group = (source, ch)
        state = self.channels.get(group)
        if state is None:
            state = self.channels[group] = Channel()
        if action == 'note':
            note, velocity = args
            key = (source, ch, note)
            for voice in self.voices:
                if voice.key != key:
                    continue
                if velocity:
                    voice.fade(self.ramp)
                elif voice.held:
                    voice.held = False
                    if not state.pedal:
                        voice.fade(self.release)
            if velocity:
                self._start(key, state, velocity)
        elif action == 'bend':
            state.pitch = 2 ** (args[0] * self.bend / (8192 * 12))
        elif action == 'cc':
            cc, value = args
            if cc == 7:
                state.volume = value / 127
            elif cc == 11:
                state.expression = value / 127
            elif cc in (64, 121):
                if cc == 121:
                    state.pitch = state.volume = state.expression = 1.
                state.pedal = cc == 64 and value >= 64
                if not state.pedal:
                    for voice in self.voices:
                        if voice.channel is state and not voice.held:
                            voice.fade(self.release)
            elif cc in (120, 123):
                for voice in (*self.voices, *self.fading):
                    if voice.channel is state:
                        if cc == 120:
                            voice.left = voice.release = 1
                            voice.gain = 0.
                        else:
                            voice.fade(self.release)

    def _render_voice(self, v, frames):
        """Split at page boundaries and interpolate across the guard sample."""
        region = v.region
        speed = v.speed * v.channel.pitch
        level = v.gain * v.channel.volume * v.channel.expression
        offset = 0
        while offset < frames:
            page = page_at(region, v.position)
            source = v.attack if page == 0 else self.tails.pages.get((region, page))
            if source is None:
                self.misses += 1
                return False
            start, end = region.span(page)
            count = min(frames - offset, math.ceil((end - v.position) / speed))
            if v.release:
                count = min(count, v.left)
            if count <= 0:
                return False
            t = self._time[:count]
            shape = count, region.channels
            size = count * region.channels
            a = self._first[:size].reshape(shape)
            if speed == 1 and v.position.is_integer():
                # Most chromatic instruments already have this exact recording.
                pos = int(v.position) - start
                a[:] = source[pos:pos+count]
            else:
                pos, ix = self._pos[:count], self._index[:count]
                np.multiply(t, speed, out=pos)
                pos += v.position - start
                ix[:] = pos
                np.minimum(ix, end - start - 1, out=ix)
                pos -= ix
                temp = self._pcm[:size].reshape(shape)
                b = self._next[:size].reshape(shape)
                np.take(source, ix, axis=0, out=temp, mode='clip')
                a[:] = temp
                ix += 1
                np.take(source, ix, axis=0, out=temp, mode='clip')
                np.subtract(temp, a, out=b)
                b *= pos[:, None]
                a += b
            env, fade = self._envelope[:count], self._fade[:count]
            env.fill(level)
            if v.age < self.ramp:
                np.add(t, v.age, out=fade)
                fade /= self.ramp
                np.minimum(fade, 1, out=fade)
                env *= fade
            if v.release:
                np.subtract(v.left, t, out=fade)
                fade /= v.release
                env *= fade
                v.left -= count
            remaining = (region.frames - v.position) / speed
            if remaining < count + self.ramp:
                np.subtract(remaining, t, out=fade)
                fade /= self.ramp
                np.minimum(fade, 1, out=fade)
                env *= fade
            a *= env[:, None]
            target = self._mix[offset:offset+count]
            if self.outputs == 1 and region.channels == 2:
                a[:, 0] += a[:, 1]
                a[:, 0] *= .5
                target[:, 0] += a[:, 0]
            else:
                target += a
            v.position += speed * count
            v.age += count
            offset += count
            if v.position >= region.frames or (v.release and v.left <= 0):
                return False
        return True

    def render(self, out):
        data = np.frombuffer(out, dtype=np.int16).reshape(-1, self.outputs)
        if self.changes:
            pending = self.changes.popleft()
            old = self.instrument
            self.instrument = pending
            self.retired.append(old)
            for voice in self.voices:
                voice.fade(self.ramp)
            self.last = None
        for _ in range(len(self.events)):
            try:
                event = self.events.popleft()
            except IndexError:
                break
            self._apply(*event)
        if not self.voices and not self.fading:
            data.fill(0)
            self.tails.needs = ()
            return
        for start in range(0, len(data), self.block):
            dest = data[start:start+self.block]
            mix = self._mix[:len(dest)]
            mix.fill(0)
            for group in (self.voices, self.fading):
                for voice in tuple(group):
                    if not self._render_voice(voice, len(dest)):
                        group.remove(voice)
            mix *= self.volume * .01
            if mix.max() > 32767 or mix.min() < -32768:
                self.limited += 1
                np.clip(mix, -32768, 32767, out=mix)
            dest[:] = mix
        self.tails.needs = tuple((v.region, v.position, v.speed*v.channel.pitch)
                                 for v in self.voices if v.region.frames > v.region.head)
