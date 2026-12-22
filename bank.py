from dataclasses import replace
from collections import deque
from recording import Rows, Interpolator
from math import ceil
import random
import threading
import time
import numpy as np
from midi_settings import ARROWS, DEFAULTS
import live_controls as live
import performance_cc
from effects import Bus, Envelope, FX, pan
from samples import DEFAULT_LIBRARY, Pad, put, snapshot
from sequencer import Sequencer


KEYS = '1234qwerasdfzxcv'


class Bank:
    def __init__(self, capacity, block, rate=0, *, preroll_ms=50, trim_db=-42, trigger_db=0):
        self.slice_count = 0
        self.library_preview = None
        self.library_position = 0
        self.clipboard = None
        self.resample_buffer = np.empty(block, np.int16)
        self.sample_dir = DEFAULT_LIBRARY
        self.audio = Rows(capacity)
        self.spare = np.empty(capacity, np.int16)
        self.original = np.empty(capacity, np.int16)
        self.interpolator = Interpolator(block)
        self.gain_buffer = np.empty(block, np.float32)
        self.capture_buffer = np.empty(block, np.int16)
        self.magnitudes = np.empty(block, np.int32)
        self.hits = np.empty(block, np.bool_)
        self.history_pos = 0
        self.processing = None
        self.pending_take = [None]*16
        self.trigger_count = self.rejected = self.active_voices = 0
        self.max_wait = self.max_fx = 0.
        self.input_offline = False
        self.gate_ms = 1000
        self.take_id = 0
        self.mix = np.zeros((block, 2), dtype=np.float32)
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
        self.trim_db, self.preroll_ms = trim_db, preroll_ms
        self.live_notice = ''
        self.trigger_db = trigger_db
        self.trigger_level = live.amplitude(trigger_db)
        self.armed = False
        self.threshold = live.amplitude(trim_db)
        self.history = np.zeros(min(capacity // 4, rate * preroll_ms // 1000), dtype=np.int16)
        self.available = 0
        self.undo_stack = deque(maxlen=7)
        self.redo_stack = deque(maxlen=8)
        self.previous = self.raw = None
        self.fade = np.linspace(0, 1, rate // 1000, dtype=np.float32)
        self.version = self.saved_version = 0
        self.save_error = ""
        self.selected = 0
        from record_button import RecordButton
        self.record_button = RecordButton()
        self.strip_index = 0
        self.pad_layout = '3x3'
        self.pad_origin = 'Bottom left'
        self.pad_colors = {}
        self.trim_lock = None
        self.trim_edge = 0
        self.trim_zoom = 1
        self.trim_flash = None
        self.wave_cache = {}
        self.follow_trim = False
        self.last_source = ''
        self.last_midi_note = None
        self.auditions = [None]*16
        self.trim_history = [deque(maxlen=32) for _ in range(16)]
        self.owner = self.target = None
        self.pedals = set()
        self.cc_mode = 'toggle'
        self.pending_cc = {}
        self.strip_moves = deque()
        self.held_cc = set()
        self.peak = self.out_peak = 0
        self.last_adjustment = None
        self.meter_enabled = False
        self.lock = threading.RLock()
        self.storage_lock = threading.Lock()
        self.mute = set()
        self.solo = set()
        self.variation = [1.0]*16
        self.levels = [100]*16
        self.voice_mix = np.zeros(block, dtype=np.float32)
        self.rgb_mode = 0
        self.rgb_brightness = 20
        self.rgb_status = 'off'
        self.input_gain = 100
        self.autosave = False
        self.normalize = False
        self.key_octave = 0
        self.chromatic = None
        self.voices = {}
        self.max_voices = 16
        self.tui_fps = self.rgb_fps = 20
        self.lcd_fps = 5
        self.taps = []
        self.tempo = 0
        self.seq = Sequencer()
        self.sample_rate = rate or 48000
        # Prepare both metronome tones outside the callback.
        t = np.arange(max(1, round(self.sample_rate*.025))) / self.sample_rate
        self.clicks = tuple((level * np.exp(-220*t) * np.cos(2*np.pi*hz*t)).astype(np.float32)
                            for level, hz in ((3500, 1000), (5500, 1500)))
        self.click_mix = np.empty(block, np.float32)
        self.midi_devices = {}
        self.device_maps = False
        self.mapping = DEFAULTS.copy()
        self.last_note_channel = 0
        self.last_device_map = None
        self.midi_editor = None
        self.project = None
        self.pads = [Pad() for _ in KEYS]
        self.envelopes = [Envelope() for _ in KEYS]
        self.gates = [None]*16
        self.bus = Bus(FX(), self.sample_rate)

    def set_effects(self, fx):
        bus = Bus(fx, self.sample_rate, len(self.mix))
        with self.lock:
            self.bus = bus
            if not self.readonly:
                self.version += 1

    def bounds(self, i):
        pad = self.pads[i]
        return pad.trim_start, pad.trim_end or self.lengths[i]

    def loop_bounds(self, i):
        p = self.pads[i]
        return (p.loop_start, p.loop_end) if p.loop_end else self.bounds(i)

    def pin_loop(self, i, clear=False):
        with self.lock:
            if not self.lengths[i] or i == self.target:
                return
            start, end = (0, 0) if clear else self.bounds(i)
            self.pads[i] = replace(self.pads[i], loop_start=start, loop_end=end)
            if self.looping[i] and self.starts[i] is None:
                self.positions[i] = self.loop_bounds(i)[0]
            if not self.readonly:
                self.version += 1

    def audition(self, i, part):
        with self.lock:
            if i == self.target or not self.lengths[i]:
                return
            start, end = self.bounds(i)
            frames = max(1, self.sample_rate//4)
            if part == 'original':
                start, end = 0, self.lengths[i]
            elif part == 'start':
                end = min(end, start+frames)
            elif part == 'end':
                start = max(start, end-frames)
            self._remove_loop(i)
            self.play(i)
            self.auditions[i] = (start, end)
            self.positions[i] = start

    def undo_trim(self, i):
        with self.lock:
            if self.trim_history[i] and self.target != i:
                a, b = self.trim_history[i].pop()
                self.trim(i, 'restore', (a, b))

    def trim(self, i, edge=None, frame=0):
        """Move one marker or reset both. Keep active playheads in source coordinates."""
        with self.lock:
            n = self.lengths[i]
            if not n or self.target == i:
                return 'Choose a finished sample'
            old, end = self.bounds(i)
            start = old
            if edge == 'trim_start':
                start = max(0, min(frame, end-1))
            elif edge == 'trim_end':
                end = min(n, max(frame, start+1))
            elif edge == 'restore':
                start, end = frame
            elif edge is None:
                start, end = 0, n
            else:
                raise ValueError(edge)
            if (start, end) == self.bounds(i):
                return ''
            if edge != 'restore':
                self.trim_history[i].append(self.bounds(i))
            self.auditions[i] = None
            self.pads[i] = replace(self.pads[i], trim_start=start, trim_end=end if end < n else 0)
            pos = self.positions[i]
            if pos != n and not start <= pos < end and not (self.looping[i] and self.pads[i].loop_end):
                self.positions[i] = start
            if self.starts[i] is not None and pos != n and self.starts[i] > self.clock:
                self.starts[i] = self.period(self.clock + self.duration(i, end - self.positions[i]))
            for key, (slot, pos, step, env) in self.voices.items():
                if slot == i:
                    absolute = old + pos
                    offset = absolute-start if start <= absolute < end else 0.
                    self.voices[key] = (slot, offset, step, env)
            if not self.readonly:
                self.version += 1
            return ''

    def _count_trigger(self, slot):
        # Called under the bank lock, after MIDI mapping and before allocation.
        self.trigger_count += 1
        if slot == self.target or not self.lengths[slot]:
            self.rejected += 1

    def vary(self, i, velocity):
        pad = self.pads[i]
        speed = 1.0
        if pad.random_pitch:
            speed = 2 ** (random.uniform(-pad.random_pitch, pad.random_pitch)/1200)
        if pad.random_velocity:
            base = velocity if pad.velocity else 127
            velocity = max(1, round(base * (1-random.random()*pad.random_velocity/100)))
        return speed, velocity

    def _pitch(self, offset, velocity, key):
        """Start a voice in semitones relative to the locked sample, under lock."""
        self.last_source = str(key[0])
        i = self.chromatic
        self._count_trigger(i)
        if self.slice_count and self.lengths[i] and self.target != i:
            if not 0 <= offset < self.slice_count:
                return
            start, end = self.bounds(i)
            a = start + (end-start)*offset//self.slice_count
            b = start + (end-start)*(offset+1)//self.slice_count
            if a < b:
                self.play(i, velocity, key)
                self.auditions[i] = (a, b)
                self.positions[i] = a
            return
        if self.lengths[i] and self.target != i:
            # Insertion order breaks age ties inside one callback. A
            # retrigger becomes the newest note without stealing another.
            previous = self.voices.pop(key, None)
            if len(self.voices) >= self.max_voices:
                def priority(k):
                    slot, _, _, env = self.voices[k]
                    return self.audible(slot), env.release_at is None, -env.age
                self.voices.pop(min(self.voices, key=priority))
            pad = self.pads[i]
            self.seq.capture(self, i, velocity, offset)
            variation, velocity = self.vary(i, velocity)
            pitch = offset + pad.transpose + pad.cents/100
            self.voices[key] = (i, 0., pad.speed * variation * 2**(pitch/12), Envelope(velocity, previous[3] if previous else None))

    def play_selected(self, key):
        with self.lock:
            self.trigger(0 if self.chromatic is not None else self.control_slot, key=key)

    def choke(self, slot):
        group = self.pads[slot].choke
        if not group or not self.lengths[slot]:
            return
        for other, pad in enumerate(self.pads):
            if other != slot and pad.choke == group and other != self.target:
                self.forget_voices(other)
                self._remove_loop(other)
                self.positions[other] = self.lengths[other]

    def trigger(self, i, velocity=127, key=None, *, replay_loop=False):
        with self.lock:
            if 0 <= i < 16 and self.record_button.slot(self, i):
                return
            if self.lengths[self.control_slot if self.chromatic is not None else i]:
                self.record_button.strip = False
            if self.chromatic is not None:
                return self._pitch(i, velocity, key or ('internal', i))
            if self.lengths[i] or not self.follow_trim:
                self.select_slot(i)
            self._count_trigger(i)
            if key:
                self.last_source = str(key[0])
            self.seq.capture(self, i, velocity)
            if self.pads[i].mode == 'loop' and not (replay_loop and self.looping[i]):
                self.toggle_loop(i, velocity)
                return
            self.preview(i, velocity, key)

    def preview(self, i, velocity=127, key=None):
        with self.lock:
            if self.starts[i] is not None and i != self.target:
                # Replay alone, then rejoin the shared grid after the clip.
                start, end = self.bounds(i)
                self.starts[i] = self.period(self.clock + self.duration(i, end - start))
            if not self.pads[i].velocity and self.pads[i].mode == 'one-shot':
                self.play(i)
            else:
                self.play(i, velocity, key)

    def release_gate(self, key):
        with self.lock:
            self._release_gate(key)

    def _release_gate(self, key):
        for i, owner in enumerate(self.gates):
            if owner == key:
                self.gates[i] = None
                if self.pads[i].release:
                    self.envelopes[i].release_at = self.envelopes[i].age
                else:
                    self.positions[i] = self.lengths[i]
        if key in self.voices:
            i, _, _, env = self.voices[key]
            if self.pads[i].mode == 'gate':
                if self.pads[i].release:
                    env.release_at = env.age
                else:
                    del self.voices[key]

    def tap(self, now=None):
        with self.lock:
            if any(self.looping):
                return False
            now = time.monotonic() if now is None else now
            if self.taps and not .2 <= now-self.taps[-1] <= 2:
                self.taps.clear()
            self.taps = (self.taps+[now])[-6:]
            if len(self.taps) > 1:
                tempo = round(60*(len(self.taps)-1)/(now-self.taps[0]), 1)
                if self.tempo != tempo:
                    self.tempo = tempo
                    self.version += 1
                self.sync = True
            return True

    def forget_voices(self, i):
        self.seq.voices.pop(i, None)
        self.auditions[i] = None
        self.gates[i] = None
        for key in list(self.voices):
            if self.voices[key][0] == i:
                del self.voices[key]

    def remember_edit(self, entries):
        self.redo_stack.clear()
        if isinstance(self.previous, list):
            # The spare row will be reused on the next take.
            self.undo_stack.append([(i, data.copy() if data is not None and data.base is self.spare else data, pad, level)
                                    for i, data, pad, level in self.previous])
        self.previous = entries
        # Always keep the latest edit, including an atomic two-pad move.
        budget = 16 * 1024 * 1024
        for group in reversed(self.undo_stack):
            budget -= sum(row[1].nbytes for row in group if row[1] is not None)
        while budget < 0 and self.undo_stack:
            budget += sum(row[1].nbytes for row in self.undo_stack.popleft() if row[1] is not None)

    def _inverse(self, row):
        i = row[0]
        if row[1] is None:
            return i, None, self.pads[i], self.levels[i]
        return snapshot(self, i)

    def _apply_edit(self, entry):
        i, data, pad, level = entry
        if data is None:
            if self.pads[i].mode != pad.mode:
                self.forget_voices(i)
                self._remove_loop(i)
                self.positions[i] = self.lengths[i]
            self.pads[i] = pad
        else:
            put(self, *entry)

    def redo(self):
        with self.lock:
            if self.recording or self.readonly or not self.redo_stack:
                return False
            entries = self.redo_stack[-1]
            if any(self.pads[row[0]].locked for row in entries):
                return False
            if isinstance(self.previous, list):
                self.undo_stack.append(self.previous)
            self.previous = [self._inverse(row) for row in entries]
            for entry in self.redo_stack.pop():
                self._apply_edit(entry)
            self.raw = None
            self.version += 1
            return True

    def _retain_row(self, i):
        """Keep the current clip for undo and publish writable storage under lock."""
        data = self.audio[i, :self.lengths[i]]
        self.remember_edit([(i, data, self.pads[i], self.levels[i])])
        self.audio.rows[i], self.spare = self.spare, self.audio.rows[i]
        self.audio.publish(i)
        return data

    def edit(self, i, action):
        with self.lock:
            if self.recording or self.readonly or self.pads[i].locked or not self.lengths[i]:
                return False
            if action not in ('delete', 'reverse', 'normalize'):
                raise ValueError(action)
            self.pending_take[i] = None
            original = self._retain_row(i)
            data = self.audio[i, :self.lengths[i]]
            self.raw = None
            self._remove_loop(i)
            self.forget_voices(i)
            if action == 'delete':
                put(self, i, [], Pad(), 100)
            elif action == 'reverse':
                start, end = self.bounds(i)
                self.trim_history[i].clear()
                a, b = self.loop_bounds(i)
                if self.pads[i].loop_end:
                    self.pads[i] = replace(self.pads[i], loop_start=len(data)-b, loop_end=len(data)-a)
                self.pads[i] = replace(self.pads[i], trim_start=len(data)-end,
                                       trim_end=len(data)-start if start else 0)
                data[:] = original[::-1]
            else:
                self.normalize_take(original, out=data)
            self.positions[i] = self.lengths[i]
            self.version += 1
            return True

    @staticmethod
    def normalize_take(data, out=None):
        peak = max(int(data.max()), -int(data.min()))
        if peak >= 32:
            np.multiply(data, 29204/peak, out=data if out is None else out, casting='unsafe')
        elif out is not None:
            out[:] = data

    def change_level(self, i, delta):
        with self.lock:
            self.levels[i] = max(0, min(150, self.levels[i]+delta))
            if not self.readonly:
                self.version += 1
            return self.levels[i]

    @property
    def recording(self):
        return self.target is not None

    def record_empty(self, owner, after):
        with self.lock:
            if self.readonly or self.recording or self.chromatic is not None:
                raise ValueError('Use a writable bank, finish recording and exit Key Mode')
            for offset in range(1, 17):
                i = (after + offset) % 16
                if not self.lengths[i] and not self.pads[i].locked:
                    if owner == 'resample':
                        self.available = 0
                        self.target, self.owner = i, owner
                        self.select_slot(i)
                        self._begin_take()
                    else:
                        self.record(i, owner)
                    if self.target != i:
                        raise ValueError('Input unavailable')
                    return i
            raise ValueError('No empty pads')

    def record(self, pad=0, owner='manual'):
        with self.lock:
            if self.readonly or self.recording or self.input_offline:
                return
            if self.pads[pad].locked:
                self.live_notice = 'Pad locked. Unlock in Pads.'
                return
            self.select_slot(pad)
            self.target = pad
            self.owner = owner
            self.armed = bool(self.trigger_level)
            if not self.armed:
                self._begin_take()

    def _begin_take(self):
        self.take_id += 1
        self.armed = False
        pad = self.target
        self.version += 1
        self.forget_voices(pad)
        self._remove_loop(pad)
        self.pending_take[pad] = None
        self._retain_row(pad)
        self.trim_history[pad].clear()
        self.pads[pad] = replace(self.pads[pad], trim_start=0, trim_end=0, loop_start=0, loop_end=0)
        self.raw = None
        self.take_threshold = self.threshold
        self.first = self.last = None
        self.positions[pad] = self.lengths[pad] = 0
        if self.available:
            # Stream both spans of the ring straight into the take in time order.
            n, pos = self.available, self.history_pos
            self.available = 0
            if n > pos:
                self._append(self.history[pos-n:])
            if pos:
                self._append(self.history[max(0, pos-n):pos])

    def release(self, owner='manual'):
        with self.lock:
            if self.recording and owner == self.owner:
                if self.armed:
                    self.armed = False
                    self.target = self.owner = None
                    return
                i = self.target
                n = self.lengths[i]
                self.target = self.owner = None
                if not n:
                    self.restore()
                elif self.rate:
                    self.raw = (i, self.original[:n])
                    start, end = 0, n
                    if self.first is not None:
                        start = max(0, self.first - self.rate * 3 // 1000)
                        end = min(n, self.last + self.rate // 50)
                    # Only publish the final range once the take is complete.
                    take = self.audio.publish(i, start, end)
                    f = min(len(self.fade), len(take)//4)
                    if f >= 2:
                        ramp = self.fade if f == len(self.fade) else np.linspace(0, 1, f)
                        take[:f] = take[:f] * ramp
                        take[-f:] = take[-f:] * ramp[::-1]
                    self.positions[i] = self.lengths[i] = len(take)
                if n and self.gate_ms:
                    long_take = self.lengths[i] * 1000 >= self.gate_ms * self.sample_rate
                    self.pads[i] = replace(self.pads[i], mode='gate' if long_take else 'one-shot')
                if n and self.normalize:
                    data = self.audio[i, :self.lengths[i]]
                    if self.processing is None or len(data) <= 8192:
                        self.normalize_take(data)
                    else:
                        token = self.pending_take[i] = object()
                        self.processing.submit(self._finish_gain, i, token)

    def _finish_gain(self, i, token):
        # Leave playback available during normalization. Never publish over an edit.
        try:
            with self.lock:
                if token is not self.pending_take[i]:
                    return
                n = self.lengths[i]
            result = np.empty(self.audio.shape[1], np.int16)
            for j in range(0, n, 8192):
                end = min(j+8192, n)
                with self.lock:
                    if token is not self.pending_take[i]:
                        return
                    result[j:end] = self.audio[i, j:end]
            self.normalize_take(result[:n])
            with self.lock:
                if token is self.pending_take[i]:
                    self.audio.rows[i] = result
                    self.audio.publish(i, 0, n)
                    self.version += 1
        except (MemoryError, ValueError):
            self.live_notice = 'Normalization failed. Original take retained.'
        finally:
            with self.lock:
                if token is self.pending_take[i]:
                    self.pending_take[i] = None

    def input_changed(self, online):
        with self.lock:
            self.input_offline = not online
            self.available = self.peak = 0
            if not online and self.recording and self.owner != 'resample':
                armed = self.armed
                self.armed = False
                self.target = self.owner = None
                if not armed:
                    self.restore()
                self.live_notice = 'Input lost. Cancelled interrupted take.'

    def restore(self, raw=False):
        with self.lock:
            item = self.raw if raw else self.previous
            if self.recording or item is None:
                return False
            if isinstance(item, list):
                if any(self.pads[row[0]].locked for row in item):
                    return False
                self.redo_stack.append([self._inverse(row) for row in item])
                for entry in item:
                    self._apply_edit(entry)
                self.previous = self.undo_stack.pop() if self.undo_stack else None
                self.raw = None
                self.version += 1
                return True
            i, data = item
            if self.pads[i].locked:
                return False
            self.select_slot(i)
            self._remove_loop(i)
            self.forget_voices(i)
            self.pads[i] = replace(self.pads[i], trim_start=0, trim_end=0, loop_start=0, loop_end=0)
            self.pending_take[i] = None
            self.trim_history[i].clear()
            if raw and isinstance(data, np.ndarray) and data.base is self.original:
                self.audio.rows[i], self.original = self.original, self.audio.rows[i]
                self.audio.publish(i, 0, len(data))
            else:
                self.audio.publish(i)
                self.audio[i, :len(data)] = data
            self.lengths[i] = self.positions[i] = len(data)
            self.version += 1
            self.raw = None
            if not raw:
                self.previous = None
            return True

    def select_slot(self, slot):
        """Share one sample target across controllers, including future pitched notes."""
        with self.lock:
            if self.chromatic is None:
                self.selected = slot

    def play(self, pad=0, velocity=127, key=None):
        with self.lock:
            if pad != self.target:
                self.choke(pad)
                if self.lengths[pad]:
                    self.select_slot(pad)
                self.auditions[pad] = None
                if key:
                    self.last_source = str(key[0])
                active = self.positions[pad] < self.lengths[pad] or self.looping[pad]
                bounds = self.loop_bounds if self.looping[pad] and self.starts[pad] is None else self.bounds
                self.positions[pad] = bounds(pad)[0]
                self.variation[pad], velocity = self.vary(pad, velocity)
                self.envelopes[pad] = Envelope(velocity, self.envelopes[pad] if active else None)
                # A latched loop owns its envelope until explicitly stopped.
                # A retrigger must not let note-off silence the shared voice.
                gated = self.pads[pad].mode == 'gate' and not self.looping[pad]
                self.gates[pad] = key if gated else None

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

    def duration(self, i, size):
        return ceil(size / (self.pads[i].speed * self.variation[i]))

    def period(self, size):
        return ((size + self.cycle - 1) // self.cycle) * self.cycle

    def toggle_loop(self, pad=None, velocity=127):
        """Latch a playing pad in place or start an idle pad from frame zero."""
        with self.lock:
            i = self.selected if pad is None or self.chromatic is not None else pad
            if i == self.chromatic or i == self.target or not self.lengths[i]:
                return False
            self.select_slot(i)
            if self.looping[i]:
                self._remove_loop(i)
                self.positions[i] = self.lengths[i]
                return True
            self.choke(i)
            self.gates[i] = None
            self.variation[i], velocity = self.vary(i, velocity)
            self.envelopes[i] = Envelope(velocity)
            self.looping[i] = True
            self.auditions[i] = None
            start, end = self.loop_bounds(i)
            if self.sync:
                if not self.cycle:
                    self.cycle = round(self.sample_rate*60/self.tempo) if self.tempo else self.duration(i, end-start)
                self.starts[i] = self.clock + (-self.clock % self.cycle)
                # Positions remain available for independent one-shot triggers.
                self.positions[i] = self.lengths[i]
            elif not start <= self.positions[i] < end:
                self.positions[i] = start
            return True

    def stop(self):
        with self.lock:
            if self.recording:
                self.release(self.owner)
            self.auditions[:] = [None]*16
            self.looping[:] = [False]*16
            self.starts[:] = [None]*16
            self.clock = self.cycle = 0
            self.positions[:] = self.lengths
            self.owner = self.target = None
            self.record_button.reset()
            self.pedals.clear()
            self.held_cc.clear()
            self.seq.stop()
            self.voices.clear()
            self.gates[:] = [None]*16
            self.bus = Bus(self.bus.fx, self.sample_rate, len(self.mix))

    @property
    def pedal(self):
        return bool(self.pedals)

    def key_mode(self, enabled):
        with self.lock:
            self.slice_count = 0
            if not enabled:
                self.voices.clear()
                self.chromatic = None
                return 'Pad mode'
            if not self.lengths[self.selected] or self.selected == self.target:
                return 'Select a finished sample for Key Mode'
            if self.chromatic is None:
                self.key_octave = 0
            if self.looping[self.selected]:
                self._remove_loop(self.selected)
                self.positions[self.selected] = self.lengths[self.selected]
            self.chromatic = self.selected
            return self.key_status()

    def key_status(self):
        with self.lock:
            if self.chromatic is None:
                return ''
            if self.slice_count:
                return f'{self.slice_count} slices | Slot {self.chromatic+1:02} | C exits'
            return f'Key Mode | Slot {self.chromatic+1:02} | All inputs | Numpad +{self.key_octave} oct'

    def disconnect(self, source):
        with self.lock:
            if self.seq.source == source:
                self.seq.stop()
            for key in list(self.voices):
                if key[0] == source:
                    del self.voices[key]
            for key in self.gates.copy():
                if key is not None and key[0] == source:
                    self.release_gate(key)
            self.held_cc = {key for key in self.held_cc if key[0] != source}
            if self.record_button.source == source or (isinstance(self.record_button.source, tuple) and self.record_button.source[0] == source):
                self.release(self.record_button.owner)
                self.record_button.reset()
            self.pedals.discard(source)
            if isinstance(self.owner, tuple) and self.owner[0] == source:
                self.release(self.owner)

    def first_play_note(self, channel, mapping=None):
        mapping = mapping or self.mapping
        # Mido numbers channels 0–15. Keep explicit mappings and loop ranges usable.
        if (channel == 9 and mapping['play'] == DEFAULTS['play']
                and abs(mapping['loop'] - 36) >= len(KEYS)):
            return 36
        return mapping['play']

    def _cc_switch(self, button, value, current):
        if self.cc_mode == 'value':
            return value >= 64
        if value < 64 or button in self.held_cc:
            return None
        self.held_cc.add(button)
        return not current

    def midi(self, msg, source='MIDI', profile=None):
        mapping = self.mapping
        if profile and profile['role'] == 'Disabled':
            return
        if msg.type in ('start', 'continue', 'stop', 'clock'):
            with self.lock:
                self.seq.midi(self, source, msg.type)
            return
        if not self.device_maps:
            profile = None
        if profile:
            role = profile['role']
            channel = profile['channel']
            if channel and getattr(msg, 'channel', -1) != channel-1:
                return
            if role == 'Controls only' and msg.type != 'control_change':
                return
            if role == 'Notes only' and msg.type not in ('note_on','note_off'):
                return
            mapping = profile['mapping'] or mapping
        with self.lock:
            if msg.type == 'note_off' or (msg.type == 'note_on' and not msg.velocity):
                key = (source, getattr(msg, 'channel', 0), msg.note)
                self.release_gate(key)
                self.release(key)
                return
            if msg.type == 'control_change':
                button = (source, getattr(msg, 'channel', 0), msg.control)
                # Releases also rearm buttons while MIDI Learn owns the input.
                arrow = next((key for key in ARROWS if mapping[key] == msg.control), None)
                if msg.value < (2 if arrow else 64):
                    self.held_cc.discard(button)
            if self.midi_editor is not None:
                self.midi_editor.receive(msg)
                return
            if msg.type == 'note_on':
                self.last_midi_note = (str(source), getattr(msg, 'channel', 0) + 1, msg.note)
                self.last_device_map = profile['mapping'] if profile else None
                self.last_note_channel = getattr(msg, 'channel', 0)
                first = self.first_play_note(self.last_note_channel, mapping)
            if msg.type == 'control_change' and msg.control == mapping['sync']:
                enabled = self._cc_switch(button, msg.value, self.sync)
                if enabled is not None:
                    self.set_sync(enabled)
            elif msg.type == 'control_change' and msg.control == mapping['pedal']:
                if msg.value >= 64:
                    self.pedals.add(source)
                    self.live_notice = self.record_button.press(self, button)
                else:
                    self.pedals.discard(source)
                    self.record_button.release(self, button)
            elif msg.type == 'control_change' and msg.control == mapping['seq_play']:
                enabled = self._cc_switch(button, msg.value, self.seq.running)
                if enabled is not None and enabled != self.seq.running:
                    self.seq.start() if enabled else self.seq.stop()
            elif msg.type == 'control_change' and msg.control == mapping['seq_record']:
                enabled = self._cc_switch(button, msg.value, self.seq.overdub)
                if enabled is not None and not self.readonly:
                    if enabled and not self.seq.running:
                        self.seq.start()
                    self.seq.overdub = enabled
            elif msg.type == 'control_change' and msg.control == mapping['key_mode']:
                enabled = self._cc_switch(button, msg.value, self.chromatic is not None)
                if enabled is not None:
                    self.live_notice = self.key_mode(enabled)
            elif msg.type == 'control_change':
                if arrow:
                    if msg.value > 1 and button not in self.held_cc:
                        self.held_cc.add(button)
                        self.strip_moves.append(ARROWS[arrow])
                    return
                for key in performance_cc.FIELDS:
                    if msg.control == mapping[key]:
                        self.live_notice = performance_cc.apply(self, key, button, msg.value)
                        return
                for key, spec in live.CONTROLS.items():
                    if msg.control == mapping[key]:
                        if spec.low == 0 and spec.high == 1:
                            value = self._cc_switch(button, msg.value, live.read(self, key))
                            if value is None:
                                return
                        else:
                            value = spec.decode(msg.value)
                        self.live_notice = live.apply(self, key, value)
                        if self.meter_enabled:
                            self.last_adjustment = (time.monotonic(), self.live_notice or
                                                    f'{spec.label}  {spec.format(live.read(self, key))}')
                        break
            elif msg.type == 'note_on' and self.chromatic is not None:
                key = (source, getattr(msg, 'channel', 0), msg.note)
                self.trigger(msg.note - mapping['root'], msg.velocity, key)
            elif msg.type == 'note_on' and mapping['loop'] <= msg.note < mapping["loop"] + len(KEYS) and msg.velocity:
                i = msg.note - mapping['loop']
                self._count_trigger(i)
                if self.pads[i].velocity:
                    self.toggle_loop(i, msg.velocity)
                else:
                    self.toggle_loop(i)
            elif msg.type == 'note_on' and first <= msg.note < first + len(KEYS):
                key = (source, getattr(msg, 'channel', 0), msg.note)
                self.trigger(msg.note - first, msg.velocity, key)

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
                if self.armed and level >= self.trigger_level:
                    first = int(self._threshold_hits(chunk, self.trigger_level).argmax())
                    self._remember(chunk[:first])
                    self._begin_take()
                    self._append(chunk[first:])
                    if not self.recording:
                        break
                elif self.recording and not self.armed:
                    remaining = self.audio.shape[1] - self.lengths[self.target]
                    self._append(chunk)
                    if remaining <= len(chunk):
                        break
                else:
                    self._remember(chunk)
                captured_take = self.take_id
        self.peak = peak
        return captured_take if self.recording else None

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

    def _append(self, data):
        i = self.target
        start = self.lengths[i]
        limit = self.owner[1] if isinstance(self.owner, tuple) and self.owner[0] == 'bar-take' else self.audio.shape[1]
        end = min(start + len(data), limit)
        chunk = data[:end-start]
        self.audio[i, start:end] = chunk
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

    def _mix_synced(self, i, source, mix):
        size = len(source)
        # Absolute frame offsets keep scheduling independent of callback size.
        elapsed = self.clock - self.starts[i]
        skip = max(0, -elapsed)
        if skip >= len(mix):
            return
        dest = mix[skip:]
        speed = self.pads[i].speed * self.variation[i]
        period = self.period(self.duration(i, size))
        pos = (elapsed + skip) % period
        fade = min(self.edge_frames, size // 4)
        width = min(size//2, self.pads[i].crossfade*self.sample_rate//1000)
        if width and period == self.duration(i, size):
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
        if pos >= size and pos + len(dest) <= period:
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

    @property
    def control_slot(self):
        return self.selected if self.chromatic is None else self.chromatic

    @property
    def trim_slot(self):
        return self.control_slot if self.chromatic is not None or self.trim_lock is None else self.trim_lock

    def audible(self, i):
        return i not in self.mute and (not self.solo or i in self.solo)

    def render(self, block, channels, silence=None):
        out = np.frombuffer(block, dtype=np.int16).reshape(-1, channels)
        if not len(out):
            return
        if len(out) > len(self.mix):
            # A backend may deliver a larger block after changing latency.
            for offset in range(0, len(out), len(self.mix)):
                self.render(out[offset:offset+len(self.mix)], channels)
            return
        total = self.mix[:len(out)]
        total.fill(0)
        waiting = time.monotonic()
        with self.lock:
            self.max_wait = max(self.max_wait, time.monotonic()-waiting)
            active = 0
            for i, pos in enumerate(self.positions):
                size = self.lengths[i]
                if pos == size and not self.looping[i]:
                    continue
                active += 1
                full = size
                start, end = self.auditions[i] or self.bounds(i)
                if self.looping[i] and self.starts[i] is None:
                    start, end = self.loop_bounds(i)
                if pos != full and not start <= pos < end:
                    pos = start
                source = self.audio[i, start:end]
                size = end-start
                pos = size if pos == full else pos-start
                pad = self.pads[i]
                env = self.envelopes[i]
                speed = pad.speed * self.variation[i]
                if speed == 1:
                    pos = int(pos)
                # Contiguous, unshaped playback needs no intermediate mix or envelope pass.
                width = (min(size//2, pad.crossfade*self.sample_rate//1000)
                         if self.looping[i] and self.starts[i] is None else 0)
                if width and speed == 1 and width <= pos and pos+len(out) <= size-width:
                    width = 0
                if (not width and speed == 1 and self.starts[i] is None and pos+len(out) < size and not pad.attack
                        and not pad.release and not pad.velocity and not pad.random_velocity and env.release_at is None
                        and env.transition is None and self.levels[i] == 100 and not pad.pan):
                    chunk = source[pos:pos+len(out)]
                    self.positions[i] = start + pos + len(out)
                    env.age += len(out)
                    env.last = float(chunk[-1])
                    if self.audible(i):
                        total[:, 0] += chunk
                        total[:, 1] += chunk
                    continue
                mix = self.voice_mix[:len(out)]
                mix.fill(0)
                if self.starts[i] is not None:
                    a, b = self.loop_bounds(i)
                    self._mix_synced(i, self.audio[i, a:b], mix)
                if (width or speed != 1) and pos < size:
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
                    pan(total, mix, pad, self.levels[i], channels == 2)
            for key, (i, pos, step, env) in list(self.voices.items()):
                start, end = self.bounds(i)
                source = self.audio[i, start:end]
                size = end-start
                pad = self.pads[i]
                # Pitched notes never latch, even on a saved Loop pad.
                if not self.audible(i):
                    # Muted notes keep time and release without resampling.
                    env.age += len(out)
                    env.transition = env.last = None
                    done = (env.release_at is not None and
                            env.age >= env.release_at + round(pad.release*self.sample_rate/1000))
                else:
                    wave = self.interpolator.render(source, self.frames[:len(out)], pos, step, False)
                    remaining = (size-pos)/step
                    done = env.apply(wave, self.frames[:len(wave)], pad, self.sample_rate, remaining)
                    pan(total[:len(wave)], wave, pad, self.levels[i], channels == 2)
                pos += step*len(out)
                if done or pos >= size:
                    del self.voices[key]
                else:
                    self.voices[key] = (i, pos, step, env)
            if self.library_preview is not None:
                pos = self.library_position
                chunk = self.library_preview[pos:pos+len(out)]
                total[:len(chunk)] += chunk[:, None]
                self.library_position += len(chunk)
                if self.library_position >= len(self.library_preview):
                    self.library_preview = None
            click = None
            if self.seq.running:
                if self.seq.metronome or self.seq.bar_take:
                    click = self.click_mix[:len(out)]
                    click.fill(0)
                self.seq.render(self, total, channels == 2, click)
            if self.cycle:
                self.clock += len(out)
            self.active_voices = active + len(self.voices) + len(self.seq.voices)
            resample = self.take_id if self.owner == 'resample' else None
            bus = self.bus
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
            np.clip(mono, -32768, 32767, out=mono)
            take = self.resample_buffer[:len(out)]
            take[:] = mono
            with self.lock:
                if self.owner == 'resample' and resample == self.take_id:
                    self._append(take)
        if click is not None:
            total[:, 0] += click
            if channels == 2:
                total[:, 1] += click
        np.clip(total, -32768, 32767, out=total)
        out[:] = total[:, :channels]
