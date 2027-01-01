from dataclasses import replace
from collections import deque
from copy import copy
from recording import Rows, Interpolator
from pad_layout import AUTO_NOTE, MAX_SLOTS, PIANO, STANDARD_SLOTS, SLOT_OPTIONS, first_note, layout_count
from math import ceil
import random
import threading
import time
import numpy as np
from midi_settings import DEFAULTS, note_name, shift_note_name
import live_controls as live
from effects import Bus, Envelope, FX, PeakGuard, WetLevel
from key_voices import Group, LiveKeys, layer_key, source_key
from chord_player import ChordPlayer
from samples import DEFAULT_LIBRARY, Pad, new_sound_mode, put
from sample_library import LibrarySteps
from edit_history import EditHistory
from sequencer import Sequencer
import sequence_controls as sq
import loop_launch
from sound_layers import B_OFFSET, SOUND_LIMIT, PadLayers, pad_number, label as sound_label


from bank_midi import KEYS, MidiRouting
from bank_capture import Capture
from bank_render import CutPreview, Renderer


class Bank(PadLayers, MidiRouting, Capture, Renderer, EditHistory):
    def __init__(self, capacity, block, rate=0, *, preroll_ms=50, trim_db=-42, trigger_db=0,
                 silence_ms=0, pad_ab=False):
        self.slice_count = 0
        self.library_preview = None
        self.library_preview_slot = None
        self.library_position = 0
        self.preview_generation = 0
        self.sample_preview = True
        self.library_steps = LibrarySteps()
        self.library_resume = self.clipboard_location = None
        self.clipboard = None
        self.pair_clipboard = None  # A separate, session-only A+B instrument
        self.clipboard_holds = {}  # (HID source, physical key) -> clipboard action
        self.resample_buffer = np.empty(block, np.int16)
        self.sample_dir = DEFAULT_LIBRARY
        self.confirm_paste = False
        self.sample_autosave = False
        self.library_writer = self.library_buffer = self.library_notice = None
        self.library_missed = 0
        self.library_error = ''
        self.power_notice = None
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
        self.pending_take = []
        self.trigger_count = self.rejected = self.active_voices = 0
        self.rendered_pads = self.grid_rests = 0
        self.led_hits = None  # Enabled only by the optional MIDI feedback worker.
        self.inaudible_triggers = self.zero_level_triggers = 0
        self.loop_stop_events = self.key_voice_steals = 0
        self.max_wait = self.max_fx = 0.
        self.input_offline = False
        self.interrupted = self.capture_notice = None
        self.blocked_record = None
        self.record_error = None
        self.gate_ms = 1000
        self.take_id = 0
        self.loop_pass = self.loop_review = None
        self.mix = np.zeros((block, 2), dtype=np.float32)
        self.cut_preview = None
        self.balance_preview = {}
        self.last_layer_notes = ()
        self.cut_mix = np.empty_like(self.mix)
        self.looping = []
        self.loop_ready = set()  # Temporary loops paused by a pad hit.
        self.loop_launch = ['Now'] * MAX_SLOTS  # Shared by both sounds of each pad.
        self.sync = False
        self.muted_choke = False
        self.cycle = self.clock = 0
        self.starts = []
        self.edge_frames = rate // 1000
        self.frames = np.arange(block, dtype=np.intp)
        self.indices = np.empty_like(self.frames)
        self.wrapped = np.empty(block, dtype=np.int16)
        self.lengths = []
        self.positions = []
        # A zero rate bypasses processing for raw capture.
        self.readonly = False
        self.names = None
        self.rate = rate
        self.trim_db, self.preroll_ms = trim_db, preroll_ms
        self.live_notice = ''
        self.silence_ms = silence_ms
        self.silence_frames = 0
        self.trigger_db = trigger_db
        self.trigger_level = live.amplitude(trigger_db)
        self.armed = False
        self.threshold = live.amplitude(trim_db)
        self.history = np.zeros(min(capacity // 4, rate * preroll_ms // 1000), dtype=np.int16)
        self.available = 0
        self.undo_stack = deque(maxlen=31)
        self.redo_stack = deque(maxlen=32)
        self.previous = self.raw = None
        self.fade = np.linspace(0, 1, rate // 1000, dtype=np.float32)
        self.version = self.saved_version = 0
        self.load_generation = 0
        self.save_error = ""
        self.selected = 0
        from record_button import RecordButton
        self.record_button = RecordButton()
        self.strip_index = 0
        self.chord_strip = False
        self._pad_layout = '3x3'
        self._pad_slots = 0
        self.pad_origin = 'Bottom left'
        self.piano_start = AUTO_NOTE
        self.piano_transposed = False
        self.pad_colors = {}
        self.trim_lock = None
        self.trim_edge = 0
        self.trim_zoom = 1
        self.trim_flash = None
        self.wave_cache = {}
        self.follow_trim = False
        self.last_source = ''
        self.last_midi_note = None
        self.auditions = []
        self.trim_history = [deque(maxlen=32) for _ in range(SOUND_LIMIT)]
        self.owner = self.target = None
        self.pedals = set()
        self.pedal_action = 'Record'
        self.sustain = set()
        self.deferred_off = set()
        self.bend_range = 2
        self.bends = {}
        self.knob_pickup = False
        self.pickup_state = {}
        self.bank_program = 'Off'
        self.program_request = None
        self.cc_mode = 'toggle'
        self.pending_cc = {}
        self.strip_moves = deque()
        self.arrow_holds = {}
        self.held_cc = set()
        self.key_mode_holds = {}  # button -> consumed by transpose or pad selection
        self.layer_selection = []
        self.layer_cursor = 0
        self.pad_ab = pad_ab
        self.reset_layers()
        self.layer_gains = (WetLevel(1., rate or 48000, block), WetLevel(1., rate or 48000, block))
        self.layer_notice = None
        self.transpose_notice = None
        self.tempo_holds = {}  # physical button -> press time, or None after a shortcut
        self.tempo_notice = None
        self.peak = self.out_peak = 0
        self.input_clip_until = self.output_clip_until = self.mix_clip_until = 0.
        self.take_clipped = False
        self.last_adjustment = None
        self.meter_enabled = False
        self.lock = threading.RLock()
        self.storage_lock = threading.Lock()
        self.mute = set()
        self.solo = set()
        self.variation = []
        self.levels = []
        self.voice_mix = np.zeros(block, dtype=np.float32)
        self.solo_mix = np.empty_like(self.voice_mix)
        self.rgb_mode = 0
        self.rgb_brightness = 20
        self.rgb_status = 'off'
        self.input_gain = 100
        self.autosave = False
        self.normalize = False
        self.key_octave = 0
        self.chromatic = None
        self.configure_split(False)
        self.last_played_slot = None
        self.key_flash = None
        self.key_group = LiveKeys()
        self.chords = ChordPlayer()
        self.key_headroom = PeakGuard(block, 29204.)  # -1 dBFS, like take normalization.
        # Per-lane gains, same scratch arrays. Groups render one at a time.
        self.key_guards = [self.key_headroom, *(copy(self.key_headroom) for _ in range(SOUND_LIMIT-1))]
        self.sequence_guards = [copy(self.key_headroom) for _ in range(SOUND_LIMIT)]
        self.output_guard = PeakGuard(block, 32766., stereo=True)
        self.resample_guard = PeakGuard(block, 32766.)
        self.resample_guard_take = None
        self.reduction_gain = 1.
        self.reduction_until = 0.
        self.reset_output = False
        self.max_voices = 16
        self.tui_fps = self.rgb_fps = 20
        self.lcd_fps = 5
        self.taps = []
        self.tempo = 0
        self.seq = Sequencer()
        self._tempo_steps = sq.CURSOR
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
        self.dialog_open = False
        self.browsing_wavs = False
        self.project = None
        # Pad() is the unshaped format used by legacy banks and raw capture.
        # New pads get short playback fades without rewriting their audio.
        self.default_pad = Pad(attack=5, release=5) if rate else Pad()
        self.pads = []
        self.envelopes = [Envelope() for _ in range(SOUND_LIMIT)]
        self.gates = []
        self.file_slots = STANDARD_SLOTS
        self.resize_slots(STANDARD_SLOTS)
        self.bus = Bus(FX(), self.sample_rate, len(self.mix))

    @property
    def slot_count(self):
        return self._slot_count

    @property
    def piano_root(self):
        return first_note(self.piano_start, self.mapping['root'])

    @property
    def pad_layout(self):
        return self._pad_layout

    @pad_layout.setter
    def pad_layout(self, layout):
        with self.lock:
            count = layout_count(layout, self.pad_slots)
            if count > self.slot_count:
                self.resize_slots(count)
            self._pad_layout = layout

    @property
    def pad_slots(self):
        """Device preference. A project can contain more slots than requested."""
        return self._pad_slots

    @pad_slots.setter
    def pad_slots(self, slots):
        if slots not in SLOT_OPTIONS:
            raise ValueError('Unsupported sample slot count')
        with self.lock:
            count = layout_count(self.pad_layout, slots)
            # Only a project load can drop lanes. Held gates, undo history
            # and unsaved recordings must stay reachable on a smaller setting.
            if count > self.slot_count:
                self.resize_slots(count)
            self._pad_slots = slots

    @property
    def requested_slots(self):
        return layout_count(self.pad_layout, self.pad_slots)

    def resize_slots(self, count, *, include_b=None):
        """Grow in place or match a replacement bank under the bank lock.

        Changing the view alone never discards samples, held keys or undo.
        A smaller count is used only while installing a different bank.
        """
        slots = count
        if include_b is None:
            include_b = self.has_b
        if include_b:
            count += B_OFFSET
        self.audio.extend(count)
        for items, empty in ((self.lengths, 0), (self.positions, 0), (self.levels, 100),
                             (self.pending_take, None), (self.looping, False), (self.starts, None),
                             (self.auditions, None), (self.gates, None), (self.variation, 1.0),
                             (self.pads, self.default_pad)):
            del items[count:]
            items.extend([empty] * (count - len(items)))
        if self.names:
            self.names = tuple(self.names[:count]) + ('',) * max(0, count - len(self.names))
        self._slot_count = slots
        self.has_b = include_b

    def set_effects(self, fx):
        # Allocate only newly enabled or structurally changed stages. Never
        # mutate DSP memory from a control thread while a callback is using it.
        while True:
            previous = self.bus
            if previous.fx == fx:
                return
            bus = Bus(fx, self.sample_rate, len(self.mix), previous)
            with self.lock:
                if previous is not self.bus:
                    continue
                fields = tuple(k for k in vars(fx) if getattr(previous.fx, k) != getattr(fx, k))
                self.remember_bank('Effects', previous.fx, merge=('fx', fields))
                self.bus = bus
                if not self.readonly:
                    self.version += 1
                return

    def bounds(self, i):
        pad = self.pads[i]
        return pad.trim_start, pad.trim_end or self.lengths[i]

    def loop_bounds(self, i):
        p = self.pads[i]
        return (p.loop_start, p.loop_end) if p.loop_end else self.bounds(i)

    def key_bounds(self, i):
        return self.loop_bounds(i) if self.pads[i].key_loop else self.bounds(i)

    def pin_loop(self, i, clear=False):
        with self.lock:
            if not self.lengths[i] or i == self.target:
                return
            start, end = (0, 0) if clear else self.bounds(i)
            self.set_loop_bounds(i, start, end)

    def set_loop_bounds(self, i, start, end):
        with self.lock:
            if (start, end) != (0, 0) and not 0 <= start < end <= self.lengths[i]:
                raise ValueError('Loop outside sample')
            if (self.pads[i].loop_start, self.pads[i].loop_end) == (start, end):
                return
            self.remember_pad(i, 'loop_points', merge=False)
            self._anchor_repeat(i)
            old = self.key_bounds(i)[0]
            self.pads[i] = replace(self.pads[i], loop_start=start, loop_end=end)
            if i in self.key_group.groups and self.pads[i].key_loop:
                self.key_group.groups[i].rebase(old, *self.key_bounds(i))
            if self.looping[i] and self.starts[i] is None:
                self.positions[i] = self.loop_bounds(i)[0]
            if not self.readonly:
                self.version += 1

    def start_preview(self, audio, *, slot=None):
        """Hand off prepared mono audio without disturbing any pad playheads."""
        with self.lock:
            self.preview_generation += 1
            self.cut_preview = None
            self.balance_preview.clear()
            self.library_position = 0
            self.library_preview_slot = slot
            self.library_preview = audio

    def preview_token(self):
        """A pad hit, stop or newer preview wins over an unfinished disk read."""
        with self.lock:
            return (self.load_generation, self.edit_slot, self.take_id,
                    self.trigger_count, self.preview_generation)

    def check_library_preview(self):
        if (self.recording or self.record_button.source is not None or self.loop_pass
                or self.loop_review or self.seq.overdub or self.seq.bar_take):
            raise ValueError('Finish recording before previewing samples')

    def audition_library(self, audio, token=None, *, slot=None):
        """Start an exclusive library cue, leaving controller and menu state intact."""
        with self.lock:
            if token is not None and (not self.sample_preview or token != self.preview_token()):
                return False
            self.check_library_preview()
            self._stop_playback()
            self.start_preview(audio, slot=self.edit_slot if slot is None else slot)
            return True

    def stop_preview(self, audio):
        """A closing editor must never cancel another controller's newer preview."""
        with self.lock:
            if audio is not None and self.library_preview is audio:
                self.library_preview = self.library_preview_slot = None
                return True
            return False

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

    def display_position(self, i):
        """Show the audition cursor without moving a loop's transport."""
        cut = self.cut_preview
        return cut.position if cut is not None and cut.slot == i else self.positions[i]

    def _cancel_cut(self, i):
        if self.library_preview_slot == i:
            self.library_preview = self.library_preview_slot = None
        if i in self.balance_preview:
            self.balance_preview.clear()
        if self.cut_preview is not None and self.cut_preview.slot == i:
            self.cut_preview = None

    def cue_cut(self, i, start, end, short_edge=None, *, envelope=None):
        """Play the cut once for tuning, or audition a trim with its raw edges."""
        if start >= end or self.target == i or self.pending_take[i] is not None:
            return
        previous = None
        if self.cut_preview is not None and self.cut_preview.slot == i:
            previous = self.cut_preview.last
        if not self.looping[i] and self.positions[i] != self.lengths[i]:
            # Replace an ordinary play-through. A loop or a held pitched note
            # keeps its own clock and becomes audible again after the cue.
            previous = self.envelopes[i].last
            self.positions[i] = self.lengths[i]
            self.auditions[i] = self.gates[i] = None
        self.library_preview = None
        self.balance_preview.clear()
        self.cut_preview = CutPreview(self, i, start, end, short_edge, previous, envelope)

    def undo_trim(self, i):
        with self.lock:
            if self.trim_history[i] and self.target != i:
                a, b = self.trim_history[i].pop()
                self.trim(i, 'restore', (a, b), preview=True)

    def trim(self, i, edge=None, frame=0, *, preview=False):
        """Move one marker or reset both. Keep active playheads in source coordinates."""
        with self.lock:
            n = self.lengths[i]
            if not n or self.target == i or (preview and self.pending_take[i] is not None):
                return 'Choose a finished sample'
            old, old_end = self.bounds(i)
            start, end = old, old_end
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
            if (start, end) == (old, old_end):
                return ''
            self.remember_pad(i, edge or 'reset_trim', merge=edge in ('trim_start','trim_end'))
            if edge != 'restore':
                self.trim_history[i].append((old, old_end))
            self.auditions[i] = None
            self._anchor_repeat(i)
            self.pads[i] = replace(self.pads[i], trim_start=start, trim_end=end if end < n else 0)
            pos = self.positions[i]
            if pos != n and not start <= pos < end and not (self.looping[i] and self.pads[i].loop_end):
                self.positions[i] = start
            if self.starts[i] is not None and pos != n and self.starts[i] > self.clock:
                self.starts[i] = self.period(self.clock + self.duration(i, end - self.positions[i]))
            if i in self.key_group.groups and not (self.pads[i].key_loop and self.pads[i].loop_end):
                self.key_group.groups[i].rebase(old, start, end)
            if preview and self._restart_layers(i):
                self.library_preview = None
            elif preview:
                at_end = end != old_end and (start == old or self.trim_edge == 1)
                # Start plays through the retained clip. End cues only the tail.
                self.cue_cut(i, start, end, short_edge=1 if at_end else None)
            else:
                self._cancel_cut(i)
            if not self.readonly:
                self.version += 1
            return ''

    def _count_trigger(self, slot, *, stopping=False, invalid=False):
        # Event counters run under the bank lock, outside the audio callback.
        if self.library_preview_slot is not None:
            self.library_preview = self.library_preview_slot = None
        self.trigger_count += 1
        if invalid or slot == self.target or not self.lengths[slot]:
            self.rejected += 1
        elif stopping:
            self.loop_stop_events += 1
        elif not self.audible(slot):
            self.inaudible_triggers += 1
        elif not (self.levels[slot] if self.holding_b and slot >= B_OFFSET
                  else self.pad_has_level(pad_number(slot))):
            self.zero_level_triggers += 1

    def vary(self, i, velocity):
        pad = self.pads[i]
        speed = 1.0
        if pad.random_pitch:
            speed = 2 ** (random.uniform(-pad.random_pitch, pad.random_pitch)/1200)
        if pad.random_velocity:
            base = velocity if pad.velocity else 127
            velocity = max(1, round(base * (1-random.random()*pad.random_velocity/100)))
        return speed, velocity

    @property
    def voices(self):
        return self.key_group.voices

    def _pitch(self, offset, velocity, key, midi_note, *, slot=None):
        """Start a voice on the locked sample or the split keyboard's target."""
        self.last_source = str(key[0])
        self.layer_notice = None
        target = self.chromatic if slot is None else slot
        if self.layer_holds and self.chromatic is not None and not self.slice_count:
            # A note already used this hold. Rolling onto the other button
            # now changes tuning sides instead of forming a fresh A+B chord.
            self._layer_note_used = True
            # Resolve the original keyboard note before Korg, chord expansion,
            # sample tuning or sequencer capture can transform it.
            root = self.mapping['root'] if midi_note is None else midi_note - offset
            return self.transpose_to_note(offset, root)
        if self.holding_b:
            i = self.solo_b_sound(target)
            if i is None:
                return
        else:
            i = (self.display_sound(target) if slot is None and self.slice_count
                 else self.primary_sound(target))
            self._cancel_cut(i)
        if slot is None and self.slice_count and self.lengths[i] and self.target != i:
            start, end = self.bounds(i)
            valid = 0 <= offset < self.slice_count
            a = start + (end-start)*offset//self.slice_count if valid else 0
            b = start + (end-start)*(offset+1)//self.slice_count if valid else 0
            self._count_trigger(i, invalid=not valid or a >= b)
            if valid and a < b:
                self.play(i, velocity, key)
                self.envelopes[i].solo_b = self.holding_b
                self.auditions[i] = (a, b)
                self.positions[i] = a
            return
        self._count_trigger(i)
        other = self.layer_slot if i == self.chromatic else self.secondary_sound(i)
        paired = (other is not None and self.key_limit(i) >= 2 and
                  self.lengths[other] and self.target != other)
        if self.chords.enabled:
            if self.lengths[i] and self.target != i:
                if paired:
                    self._cancel_cut(other)
                note = self.mapping['root'] + offset if midi_note is None else midi_note
                self.chords.press(self, key, i, other if paired else None, note, note-offset, velocity)
            return
        capture = self._pitch_voice(i, offset, velocity, key, midi_note)
        if paired:
            self._cancel_cut(other)
            self._pitch_voice(other, offset, velocity, layer_key(key), midi_note, protect=key, capture=capture)
            note = self.mapping['root'] + offset if midi_note is None else midi_note
            self.last_layer_notes = ((i, offset, note, velocity), (other, offset, note, velocity))
        elif self.channel_split or self.holding_b:
            # A retrigger as a solo or on a new split target replaces both
            # old voices, even when the previous pair is sustained.
            second = layer_key(key)
            self.seq.release(second)
            self.key_group.release(second, self.pads, self.sample_rate, immediate=True)

    def _pitch_voice(self, i, offset, velocity, key, midi_note, *, protect=None, label='', delay_ms=0,
                     capture=None):
        if self.lengths[i] and self.target != i:
            if i not in self.key_group.groups and not self.key_group.transitions.get(i):
                self.key_guards[i].reset()
            pad = self.pads[i]
            incoming = velocity
            variation, velocity = self.vary(i, velocity)
            note = self.mapping['root'] + offset if midi_note is None else midi_note
            speed = pad.key_speed(offset, note)*variation
            if self.seq.overdub and capture and i >= B_OFFSET and protect is not None:
                bend = self.bends.get(key[:2], 1.) if isinstance(key, tuple) else 1.
                self.seq.capture_b(self, capture, protect, i-B_OFFSET, speed*bend/pad.speed)
            elif self.seq.overdub and (i < B_OFFSET or
                                     (not self.lengths[i-B_OFFSET] and not self.holding_b)):
                bend = self.bends.get(key[:2], 1.) if isinstance(key, tuple) else 1.
                amount = velocity if pad.velocity or pad.random_velocity else 127
                if self._legacy_layer is not None:
                    amount = round(amount * self.layer_gain(i))
                if amount:
                    capture = self.seq.capture(self, pad_number(i), incoming, offset, key=key,
                                               factor=speed*bend/pad.speed, amount=amount,
                                               delay_ms=round(delay_ms))
            name = note_name(note + pad.transpose)
            self.transpose_notice = None
            stolen = self.key_group.press(i, self.pads, key, speed,
                                          velocity, name, self.sample_rate, self.key_limit(i),
                                          protect=protect, delay=round(delay_ms*self.sample_rate/1000))
            if self.seq.keys:
                self.seq.limit_keys(self)
            if stolen is not None:
                self.key_voice_steals += 1
                self.seq.release(stolen)
                source = self.chromatic if i == self._legacy_layer else pad_number(i)
                partner = self.layer_slot if source == self.chromatic else self.secondary_sound(source)
                if partner is not None and partner != source and all(
                        self.pads[s].key_voice == 'poly' for s in (source, partner)):
                    # Prefer complete chords to orphaned half-notes, including
                    # when the voice budget is odd or both ages are zero.
                    root = source_key(stolen)
                    sibling = layer_key(root) if root is stolen else root
                    if self.key_group.owns(sibling):
                        self.seq.release(sibling)
                        self.key_group.release(sibling, self.pads, self.sample_rate, immediate=True, stolen=True)
                        self.key_voice_steals += 1
            if protect is not None:
                return
            # Short one-shots can finish between two screen refreshes.
            self.key_flash = (None if pad.key_gate else
                              (time.monotonic() + 0.25, i, key[0], label or name))
            return capture

    def play_selected(self, key):
        with self.lock:
            self.trigger(0 if self.chromatic is not None else self.control_slot, key=key)

    def choke(self, slot):
        if not self.muted_choke and not self.audible(slot):
            return
        group = self.pads[slot].choke
        if not group or not self.lengths[slot]:
            return
        for other, pad in enumerate(self.pads):
            if (pad.choke == group and pad_number(other) != pad_number(slot)
                    and other != self.target):
                # Choke the sound already playing, never a future beat/bar.
                logical = pad_number(other)
                pending = self.seq.launches.get(logical)
                self.forget_voices(other)
                self._remove_loop(other)
                if pending is not None:
                    self.seq.launches[logical] = pending
                self.positions[other] = self.lengths[other]

    def trigger(self, i, velocity=127, key=None, *, midi_note=None):
        with self.lock:
            if 0 <= i < self.slot_count and self.record_button.slot(self, i, key):
                return
            if self.key_mode_holds and midi_note is None and 0 <= i < self.slot_count:
                return self.choose_layer(i)
            if self.pad_ready(self.control_slot if self.chromatic is not None else i):
                self.record_button.strip = False
            if self.chromatic is not None:
                # Shift only local pitches, after choosing a sample, layer or
                # recording destination. External MIDI notes are absolute.
                offset = i
                if self.pad_layout == PIANO and midi_note is None and not self.slice_count:
                    offset += self.piano_root - self.mapping['root']
                    # A high starting note saved on a shorter keyboard can
                    # exceed the sequencer's signed pitch or the chord input
                    # range. Preserve the tuning and never store a broken take.
                    if offset > 127 or (self.chords.enabled and self.piano_root + i > 127):
                        self._count_trigger(self.chromatic, invalid=True)
                        return self.show_layers('Lower Pad 1 note')
                return self._pitch(offset, velocity, key or ('internal', i), midi_note)
            if self.pad_ready(i) or not self.follow_trim:
                self.select_slot(i)
            if key:
                self.last_source = str(key[0])
            if self.holding_b:
                return self.audition_b(i, velocity, key)
            self.layer_notice = None
            primary = self.primary_sound(i)
            second = self.secondary_sound(i) if primary == i else None
            if self.seq.launches.pop(i, None) is not None:
                self._count_trigger(primary, stopping=True)
                return
            stopping = self.looping[primary] or (second is not None and self.looping[second])
            self._count_trigger(primary, stopping=stopping)
            sounds = (primary, second) if second is not None else (primary,)
            if (not stopping and self.loop_launch[i] != 'Now' and
                    any(self.pads[j].mode == 'loop' or j in self.loop_ready for j in sounds)
                    and loop_launch.schedule(self, sounds, velocity, key, trigger=True)):
                return
            self._play_pad(i, sounds, velocity, key, stopping=stopping)

    def _play_pad(self, i, sounds, velocity, key, *, stopping=False, scheduled=False, released=False):
        primary = sounds[0]
        for sound in sounds:
            if scheduled:
                # Launch the pair together, without stealing the editor from a
                # different pad or waiting for the loop-length grid a second time.
                pad = self.pads[sound]
                if pad.mode == 'loop' or sound in self.loop_ready:
                    self._start_loop(sound, velocity, scheduled=True)
                elif not (released and pad.mode == 'gate'):
                    full = not pad.velocity and pad.mode == 'one-shot'
                    self.play(sound, 127 if full else velocity, key, select=False)
            else:
                self._hit_sound(sound, velocity, key, stopping)
        if self.seq.overdub and not stopping:
            pad = self.pads[primary]
            amount = self.envelopes[primary].velocity if pad.velocity or pad.random_velocity else 127
            bend = self.bends.get(key[:2], 1.) if isinstance(key, tuple) and len(key) == 3 else 1.
            captured = self.seq.capture(self, i, velocity, key=key, factor=self.variation[primary]*bend, amount=amount)
            if scheduled and captured:
                self.seq.monitored.add((self.seq.pattern, self.seq.step, i, None))
                if released:
                    self.seq.release(key)

    def _hit_sound(self, i, velocity, key, stopping):
        if stopping:
            # Stopping one looping layer must not retrigger a one-shot sibling.
            if self.looping[i] and self.toggle_loop(i, velocity) and self.pads[i].mode != 'loop':
                self.loop_ready.add(i)
        elif self.pads[i].mode == 'loop' or i in self.loop_ready:
            self.toggle_loop(i, velocity)
        else:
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
            if key is not None and key == self.record_button.pad_key:
                self.release(self.record_button.owner)
            self._release_gate(key)

    def _release_gate(self, key):
        if self.seq.launches and key is not None:
            for request in self.seq.launches.values():
                if request.key == key:
                    request.released = True
        # MIDI note numbers and CCs share numbers but have separate releases.
        # Only a local controller sends its button releases through this path.
        if self.chords.buttons and isinstance(key, tuple) and len(key) == 2:
            self.chords.button_up(self, key)
        if self.chords.held:
            self.chords.release(self, key)
        self.seq.release(key)
        for i, owner in enumerate(self.gates):
            if owner == key:
                self.gates[i] = None
                if self.pads[i].release:
                    self.envelopes[i].release_at = self.envelopes[i].age
                else:
                    self.positions[i] = self.lengths[i]
        self.key_group.release(key, self.pads, self.sample_rate)
        if isinstance(key, tuple):
            # A split keyboard can still be holding a layer after the grid
            # has returned to Pad mode. Release by identity, not current pad.
            second = layer_key(key)
            self.seq.release(second)
            self.key_group.release(second, self.pads, self.sample_rate)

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
                    self.remember_bank('Tempo', self.tempo, merge='tempo')
                    self.tempo = tempo
                    self.version += 1
                self.sync = True
            return True

    def forget_voices(self, i):
        self.seq.launches.pop(pad_number(i), None)
        if i in (self.chromatic, self.layer_slot):
            self.last_layer_notes = ()
        if self.chords.enabled:
            self.chords.forget(self, lambda r: i in (r.slot, r.layer))
        if self.key_flash and self.key_flash[1] == i:
            self.key_flash = None
        self._cancel_cut(i)
        self.seq.forget(i)
        self.auditions[i] = None
        self.gates[i] = None
        self.key_group.clear(i)

    def _retain_row(self, i, label='Recording'):
        """Keep the current clip for undo and publish writable storage under lock."""
        data = self.audio[i, :self.lengths[i]]
        self.remember_edit([(i, data, self.pads[i], self.levels[i])], label)
        self.detach_spare()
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
            original = self._retain_row(i, action.capitalize())
            data = self.audio[i, :self.lengths[i]]
            self.raw = None
            self._remove_loop(i)
            self.forget_voices(i)
            if action == 'delete':
                put(self, i, [], self.default_pad, 100)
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
            pair = self.linked_pair(i)
            if pair:
                self.shift_layers('level', pair, delta, 0, 150)
                return self.levels[i]
            value = max(0, min(150, self.levels[i]+delta))
            if value == self.levels[i]:
                return value
            self.remember_pad(i, 'level')
            self.levels[i] = value
            if (value and self.lengths[i] and self.audible(i) and self.pending_take[i] is None
                    and not self.recording and self.record_button.source is None):
                # As for a trim edit, revoice the keys still held at their
                # pitches. Otherwise replace the last cue without a pad event.
                if i in (self.key_slot, self.layer_slot) and self._restart_layers(i):
                    self.library_preview = None
                else:
                    self.cue_cut(i, *self.bounds(i), envelope=Envelope())
            if not self.readonly:
                self.version += 1
            return self.levels[i]

    @property
    def recording(self):
        return self.target is not None

    def prepare_library(self):
        """Start the worker on the control thread, before enabling capture."""
        if self.library_writer is None:
            from take_library import LibraryWriter
            try:
                self.library_writer = LibraryWriter(self)
            except (MemoryError, RuntimeError) as exc:
                raise ValueError('Cannot start WAV writer. Try fewer seconds per pad.') from exc

    def set_sample_autosave(self, enabled):
        if enabled:
            self.prepare_library()
        with self.lock:
            self.sample_autosave = enabled

    def close_library(self):
        # Called after audio and pending normalization have stopped. Never
        # wait for the filesystem with the bank lock held.
        with self.lock:
            writer = self.library_writer
            self.sample_autosave = False
            self.library_writer = self.library_buffer = None
        if writer is not None:
            writer.close()

    def toggle_sample_lock(self, i):
        """Protect the pad's audio without retriggering it or changing its controls."""
        with self.lock:
            if self.readonly:
                raise ValueError('Read-only project')
            if self.recording:
                raise ValueError('Finish recording first')
            pad = self.pads[i]
            if not self.lengths[i] and not pad.locked:
                raise ValueError(f'Sample #{sound_label(i, padded=False)} empty')
            self.pads[i] = replace(pad, locked=not pad.locked)
            self.version += 1
            self.blocked_record = None
            return f'Sample #{sound_label(i, padded=False)} {"unlocked" if pad.locked else "locked"}'

    def no_record_input(self):
        """Publish a short, nonmodal recording error for every controller."""
        mode = getattr(getattr(self, 'inputs', None), 'mode', 'Mic')
        hint = ('Playback only' if self.readonly else 'Check mic / USB' if mode == 'Mic'
                else 'Check Sampi-In' if mode == 'Apps' else 'Check Bluetooth' if mode == 'Bluetooth'
                else 'Check inputs')
        self.record_error = time.monotonic(), 'No audio input', hint
        self.live_notice = f'No audio input. {hint}'
        return self.live_notice

    def record_empty(self, owner, after):
        with self.lock:
            if owner != 'resample' and (self.readonly or self.input_offline):
                raise ValueError(self.no_record_input())
            if self.readonly or self.recording or self.loop_pass or self.chromatic is not None:
                raise ValueError('Use a writable project, finish recording and exit Key Mode')
            for offset in range(1, self.slot_count+1):
                i = self.sound_slot((pad_number(after) + offset) % self.slot_count)
                if not self.lengths[i] and not self.pads[i].locked:
                    if owner == 'resample':
                        self.record_error = None
                        self.available = 0
                        self.target, self.owner = i, owner
                        self.select_slot(i)
                        self._begin_take()
                    else:
                        self.record(i, owner)
                    if self.target != i:
                        raise ValueError('Input unavailable')
                    return pad_number(i)
            raise ValueError('No empty pads')

    def record(self, pad=0, owner='manual'):
        with self.lock:
            if self.readonly or self.input_offline:
                self.no_record_input()
                return
            if self.recording or self.loop_pass:
                return
            pad = self.sound_slot(pad)
            self.record_error = None
            if self.pads[pad].locked:
                now = time.monotonic()
                self.blocked_record = now, pad
                self.live_notice = f'Sample #{sound_label(pad, padded=False)} locked. Recording blocked.'
                self.last_adjustment = now, self.live_notice
                return
            self.blocked_record = None
            self._cancel_cut(pad)
            self.select_slot(pad)
            self.target = pad
            self.owner = owner
            self.armed = bool(self.trigger_level)
            if not self.armed:
                self._begin_take()

    def _begin_take(self):
        self.take_clipped = False
        self.input_clip_until = self.mix_clip_until = 0.
        self.take_id += 1
        self.library_buffer = self.library_writer.current if self.sample_autosave else None
        self.armed = False
        pad = self.target
        self.version += 1
        self.forget_voices(pad)
        self._remove_loop(pad)
        self.pending_take[pad] = None
        self._retain_row(pad)
        self.trim_history[pad].clear()
        self.pads[pad] = replace(self.pads[pad], trim_start=0, trim_end=0, loop_start=0, loop_end=0,
                                 root_note=-1, root_cents=0, library_file='')
        self.raw = None
        self.take_threshold = self.threshold
        self.silence_frames = 0
        self.first = self.last = None
        self.positions[pad] = self.lengths[pad] = 0
        if self.available:
            # Stream both spans of the ring straight into the take in time order.
            n, pos = self.available, self.history_pos
            self.available = 0
            if n > pos:
                self._capture_take(self.history[pos-n:])
            if pos and self.recording:
                self._capture_take(self.history[max(0, pos-n):pos])
        # Snapshot this take's stop rule after pre-roll. A previous note in
        # the history must never count as the first sound of a new take.
        if (self.silence_ms and self.rate and self.take_threshold and self.recording
                and self.owner != 'resample' and not self.timed_take()):
            self.take_input_start = self.lengths[pad]
            self.silence_frames = (self.rate * self.silence_ms + 999) // 1000

    def release(self, owner='manual'):
        with self.lock:
            if self.recording and owner == self.owner:
                if self.record_button.source is not None and owner == self.record_button.owner:
                    self.record_button.reset()
                if self.armed:
                    self.armed = False
                    self.target = self.owner = None
                    return
                i = self.target
                n = self.lengths[i]
                if n and self.take_clipped:
                    if owner == 'resample':
                        self.mix_clip_until = time.monotonic()+3
                    else:
                        self.input_clip_until = time.monotonic()+3
                self.target = self.owner = None
                start = f = 0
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
                if n:
                    self.pads[i] = new_sound_mode(self, self.pads[i], self.lengths[i])
                    self.sound_replaced(i)
                draft = None
                if self.library_buffer is not None:
                    self.library_buffer = None
                    if n:
                        draft = self.library_writer.prepare(i, start, f)
                if n and self.normalize:
                    data = self.audio[i, :self.lengths[i]]
                    if self.processing is None or len(data) <= 8192:
                        self.normalize_take(data)
                        if draft is not None:
                            draft.audio[:] = data
                    else:
                        token = self.pending_take[i] = object()
                        if draft is None:
                            self.processing.submit(self._finish_gain, i, token)
                        else:
                            self.processing.submit(self._finish_gain, i, token, draft)
                        return
                if draft is not None:
                    draft.queue()

    def _finish_gain(self, i, token, draft=None):
        # A later edit invalidates publication to the pad, but that finished
        # recording still belongs in the library. Normalize its snapshot once.
        try:
            if draft is not None:
                self.normalize_take(draft.audio)
            with self.lock:
                if not self.valid_sound(i) or token is not self.pending_take[i]:
                    return
                n = self.lengths[i]
            result = np.empty(self.audio.shape[1], np.int16)
            if draft is not None:
                result[:n] = draft.audio
            else:
                for j in range(0, n, 8192):
                    end = min(j+8192, n)
                    with self.lock:
                        if not self.valid_sound(i) or token is not self.pending_take[i]:
                            return
                        result[j:end] = self.audio[i, j:end]
                self.normalize_take(result[:n])
            with self.lock:
                if self.valid_sound(i) and token is self.pending_take[i]:
                    self.audio.rows[i] = result
                    self.audio.publish(i, 0, n)
                    self.version += 1
        except (MemoryError, ValueError):
            self.live_notice = 'Normalization failed. Original take retained.'
        finally:
            with self.lock:
                if self.valid_sound(i) and token is self.pending_take[i]:
                    self.pending_take[i] = None
            if draft is not None:
                draft.queue()

    def input_changed(self, online):
        with self.lock:
            self.input_offline = not online
            if online:
                self.record_error = None
            if not online and self.loop_pass:
                self.loop_pass.cancel(self, 'Input lost')
            if not online:
                self.record_button.reset()
            self.available = self.peak = 0
            self.input_clip_until = 0.
            if not online and self.recording and self.owner != 'resample':
                from take_recovery import interrupt
                interrupt(self)

    def restore(self, raw=False):
        if not raw and isinstance(self.previous, list):
            return self._replay(False)
        with self.lock:
            item = self.raw if raw else self.previous
            if self.recording or item is None:
                return False
            if isinstance(item, list) or self.readonly:
                return False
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
                self.selected = pad_number(slot)
                self.chords.follow(self)

    def play(self, pad=0, velocity=127, key=None, *, select=True):
        with self.lock:
            if pad != self.target:
                self._cancel_cut(pad)
                if self.loop_review and self.loop_review[0] == pad:
                    self.loop_review = None
                self.choke(pad)
                if select and self.lengths[pad]:
                    self.last_played_slot = pad_number(pad)
                    self.select_slot(pad)
                self.auditions[pad] = None
                if select and key:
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
        self.seq.launches.pop(pad_number(i), None)
        self.loop_ready.discard(i)
        if self.loop_pass and self.loop_pass.source.slot == i:
            self.loop_pass.cancel(self, 'Loop stopped')
        if self.loop_review and self.loop_review[0] == i:
            self.loop_review = None
        self.looping[i] = False
        self._leave_grid(i)

    def _leave_grid(self, i):
        self.starts[i] = None
        if self.cycle and all(start is None for start in self.starts):
            self.clock = self.cycle = 0

    def _join_grid(self, i, size):
        if not self.cycle:
            self.cycle = round(self.sample_rate*60/self.tempo) if self.tempo else self.duration(i, size)
        self.starts[i] = self.clock + (-self.clock % self.cycle)
        self.positions[i] = self.lengths[i]

    def _anchor_repeat(self, i):
        # A new duration must not reinterpret all repeats since the initial hit.
        # Move only this pad's origin, by whole multiples of its old period.
        start = self.starts[i]
        if start is not None and self.clock > start:
            a, z = self.loop_bounds(i)
            period = self.period(self.duration(i, z-a))
            self.starts[i] = self.clock - (self.clock-start) % period

    def _restart_layers(self, i):
        restart = {i: ()}
        if self.layer_slot is not None and i in (self.chromatic, self.layer_slot):
            restart = {self.chromatic: (), self.layer_slot: ()}
        return self._restart_held(restart)

    def _restart_held(self, slots):
        if not slots or not self.key_group.retrigger(
                slots, self.pads, self.sample_rate, max(self.key_limit(i) for i in slots)):
            return False
        for slot in slots:
            self._cancel_cut(slot)
        if self.seq.keys:
            self.seq.limit_keys(self)
        return True

    def _terminal_holds(self, i):
        group = self.key_group.groups.get(i)
        if not group:
            return ()
        return [(key, speed, env.velocity, env.key_name)
                for key, (_, _, speed, env) in group.voices.items()
                if key[0] == 'terminal' and env.key_down and env.release_at is None]

    def preview_layers(self, shifts=None, *, root=None, rates=None, edge=None):
        """Replay held notes, otherwise the requested root or last paired attack."""
        partner = self.mix_partner
        if partner is not None:
            slots = self.control_slot, partner
        elif self.chromatic is not None and (root is not None or shifts):
            slots = (self.primary_sound(self.chromatic),)
        else:
            return
        if (self.slice_count or self.recording or
                any(not self.lengths[i] or self.pending_take[i] is not None for i in slots)):
            return
        self.library_preview = self.cut_preview = None
        terminal = {i: self._terminal_holds(i) if self.pads[i].key_gate else () for i in slots}
        # Retain the original velocity, pitch variation and release identity.
        # A note may have ended while its physical key is still down.
        if shifts or rates:
            for i in slots:
                delta = shifts.get(i, 0) if shifts else 0
                factor = 2**(delta/12) * (rates.get(i, 1.) if rates else 1.)
                if not delta and factor == 1.:
                    continue
                for key, (slot, speed, velocity, name) in self.key_group.down.items():
                    if slot == i:
                        self.key_group.down[key] = (i, speed*factor, velocity, shift_note_name(name, delta))
                terminal[i] = [(key, speed*factor, velocity, shift_note_name(name, delta))
                               for key, speed, velocity, name in terminal[i]]
            if self.chords.enabled:
                self.chords.refresh_labels(self)
        if self._restart_held(terminal):
            return
        # Private voices can never become controller holds, chord roots or
        # recorded steps. Recompute pitch for the current pad settings.
        notes = self.last_layer_notes if self.chromatic is not None and root is None and not edge else ()
        if not notes or set(v[0] for v in notes) != set(slots):
            base = self.mapping['root'] if root is None else root
            notes = tuple((i, 0, base, 127) for i in slots)
        for i in slots:
            pad = self.pads[i]
            cue = (replace(pad, key_loop=False, attack=1, release=1) if edge else
                   replace(pad, release=min(50, max(5, pad.release))))
            # A released one-shot can still be sounding. Replace its tail
            # rather than doubling it with the audition. Respect sustain.
            live = self.key_group.groups.get(i)
            if live and all(not voice[3].key_down or key[0] in ('internal', 'terminal')
                            for key, voice in live.voices.items()):
                self.key_group.retire(i)
            previous = self.balance_preview.get(i)
            group = previous[0] if previous else Group()
            if previous:
                # Tuning plays the root, while Undo or a blend change may
                # replay a different chord. Keep only matching retrigger tails.
                replay = {('internal', i, n) for slot, _, n, _ in notes if slot == i}
                for key in (group.voices.keys() | group.held.keys()) - replay:
                    group.voices.pop(key, None)
                    group.held.pop(key, None)
            for slot, offset, note, velocity in notes:
                if slot != i:
                    continue
                key = ('internal', i, note)
                speed = pad.key_speed(offset, note) if self.chromatic is not None and not edge else pad.speed
                group.press(i, cue, key, speed, velocity, '',
                            self.sample_rate, self.max_voices, restart=True)
                if edge == 'trim_end':
                    a, z = self.bounds(i)
                    start = max(0, z-a-max(1, int(self.sample_rate*speed/4)))
                    group.voices[key] = (i, start, speed, group.voices[key][3])
                elif not edge:
                    group.voices[key][3].release_at = round(.75 * self.sample_rate)
            self.balance_preview[i] = group, cue

    def _finish_pad_edits(self, before, restart):
        # A paired transpose and its undo must finish both edits before
        # retriggering either side, otherwise the first replay is out of tune.
        if self.chromatic is not None and not self.slice_count:
            slots = self.primary_sound(self.chromatic), self.layer_slot
            shifts = {i: self.pads[i].transpose-old.transpose for i, data, old, _ in before
                      if data is None and i in slots
                      and self.pads[i].transpose != old.transpose}
            if shifts:
                return self.preview_layers(shifts)
        if (len(before) == 2 and self.mix_partner is not None
                and (before[0][0], before[1][0]) == (self.control_slot, self.mix_partner)
                and all(row[1] is None for row in before)):
            # A linked adjustment (or its undo) has one preview. Do not mix
            # it over its own running loops or record it into the sequencer.
            rates = {i: self.pads[i].speed / old.speed * 2**((self.pads[i].cents-old.cents)/1200)
                     for i, _, old, _ in before if self.pads[i].speed != old.speed
                     or (self.chromatic is not None and self.pads[i].cents != old.cents)}
            edge = next((key for key in ('trim_start','trim_end') for i, _, old, _ in before
                         if getattr(self.pads[i], key) != getattr(old, key)), None)
            if rates or edge or any(self.levels[i] != level for i, _, _, level in before):
                if self.record_button.source is not None or any(self.looping[i] for i, *_ in before):
                    return
                if self.chromatic is None:
                    for i, *_ in before:
                        self.positions[i] = self.lengths[i]
                        self.auditions[i] = self.gates[i] = None
                return self.preview_layers(rates=rates, edge=edge)
        self._restart_held(restart)

    def apply_pad_settings(self, i, pad, *, restart=None, defer_preview=False):
        # Caller holds the bank lock. Keep other pads on their existing clock.
        self._anchor_repeat(i)
        previous = self.pads[i]
        if previous.mode != pad.mode:
            self.seq.launches.pop(pad_number(i), None)
        change_key_loop = (previous.key_loop != pad.key_loop and
                           previous.key_voice == pad.key_voice and i in (self.key_slot, self.layer_slot))
        terminal = ()
        if (previous.key_voice, previous.key_loop) != (pad.key_voice, pad.key_loop):
            # Retire voices using the old gate policy. Keep physical presses
            # across a loop switch so Up can restart notes still held after Down.
            if change_key_loop:
                # A terminal has no physical key-up. Convert only currently
                # sounding terminal notes into tap-again-to-stop loops.
                if pad.key_loop:
                    terminal = self._terminal_holds(i)
                self.key_group.retire(i)
            else:
                if self.chords.enabled:
                    self.chords.forget(self, lambda r: i in (r.slot, r.layer))
                self.key_group.clear(i)
            if self.key_flash and self.key_flash[1] == i:
                self.key_flash = None
            self.seq.forget(i)
        self.pads[i] = pad
        if i == self.primary_sound(self.control_slot) and previous.chord_setup != pad.chord_setup:
            self.chords.follow(self)
        if (restart is None and self.layer_slot is not None and i in (self.chromatic, self.layer_slot)
                and previous.transpose != pad.transpose):
            self.preview_layers({i: pad.transpose-previous.transpose})
        if change_key_loop and pad.key_loop:
            if restart is None:
                self._restart_held({i: terminal})
            else:
                restart[i] = terminal  # Wait for the partner's new loop policy.
        if pad.speed != previous.speed and not defer_preview:
            # One replaceable pass, without a pad hit, choke or loop toggle.
            self.cue_cut(i, *self.bounds(i), envelope=Envelope())
        if pad.free_loop == previous.free_loop or not self.looping[i] or not self.sync:
            return
        start, end = self.loop_bounds(i)
        if not pad.free_loop:
            self._join_grid(i, end-start)
        elif self.starts[i] is not None:
            elapsed = max(0, self.clock-self.starts[i])
            point = (elapsed % self.period(self.duration(i, end-start))) * pad.speed * self.variation[i]
            self.positions[i] = start + (point if point < end-start else 0)
            self._leave_grid(i)

    def loop_rest(self, i):
        # Frames added by grid rounding, independent of edge fades or silent PCM.
        if self.starts[i] is None or not self.cycle:
            return 0
        start, end = self.loop_bounds(i)
        frames = self.duration(i, end-start)
        return self.period(frames) - frames

    def loop_label(self, i, compact=False):
        with self.lock:
            if self.seq.launches and pad_number(i) in self.seq.launches:
                return loop_launch.countdown(self, compact=compact, slot=i)
            if not self.looping[i]:
                return ''
            if self.starts[i] is None:
                return 'Free' if compact else 'Free · continuous'
            rest = self.loop_rest(i)
            if not rest:
                return 'Sync' if compact else 'Sync · continuous'
            ms = max(1, round(1000 * rest / self.sample_rate))
            return f'Rest {ms}ms' if compact else f'Sync · {ms} ms rest'

    def duration(self, i, size):
        return ceil(size / (self.pads[i].speed * self.variation[i]))

    def period(self, size):
        return ((size + self.cycle - 1) // self.cycle) * self.cycle

    def set_loop_launch(self, slot, mode):
        with self.lock:
            i = pad_number(slot)
            if mode not in loop_launch.MODES or not 0 <= i < self.slot_count:
                raise ValueError('Invalid loop launch')
            if self.loop_launch[i] != mode:
                if not self.readonly:
                    self.remember_bank('Loop launch', (i, self.loop_launch[i]), merge=('launch', i))
                    self.version += 1
                self.seq.launches.pop(i, None)
                self.loop_launch[i] = mode

    def change_loop_launch(self, slot, delta):
        with self.lock:
            modes = loop_launch.MODES
            self.set_loop_launch(slot, modes[(modes.index(self.loop_launch[pad_number(slot)]) + delta) % len(modes)])

    def control_loop(self, slot=None, enabled=None):
        """A live Loop control sets both linked sounds. Playback toggles one voice at a time."""
        with self.lock:
            i = self.setting_slot(slot)
            slots = self.linked_pair(i) or (i,)
            if self.chromatic is not None or any(j == self.target or not self.lengths[j] for j in slots):
                return False
            pad = pad_number(i)
            if pad in self.seq.launches:
                if not enabled:
                    self.seq.launches.pop(pad)
                return True
            if enabled is None:
                enabled = not any(self.looping[j] for j in slots)
            if enabled and loop_launch.schedule(self, slots):
                return True
            for j in slots:
                if not enabled:
                    self.loop_ready.discard(j)
                if self.looping[j] != enabled:
                    self.toggle_loop(j, immediate=True)
            return True

    def toggle_loop(self, pad=None, velocity=127, *, immediate=False):
        """Latch a playing pad in place or start an idle pad from frame zero."""
        with self.lock:
            i = self.edit_slot if pad is None or self.chromatic is not None else pad
            if pad_number(i) == self.chromatic or i == self.target or not self.lengths[i]:
                return False
            self.select_slot(i)
            cancelled = self.seq.launches.pop(pad_number(i), None)
            if cancelled is not None and not immediate:
                return True
            if self.looping[i]:
                self._cancel_cut(i)
                self._remove_loop(i)
                self.positions[i] = self.lengths[i]
                return True
            if immediate or not loop_launch.schedule(self, (i,), velocity):
                self._start_loop(i, velocity)
            return True

    def _start_loop(self, i, velocity, *, scheduled=False):
        self.loop_ready.discard(i)
        self._cancel_cut(i)
        if not scheduled:
            self.last_played_slot = pad_number(i)
        self.choke(i)
        self.gates[i] = None
        self.variation[i], velocity = self.vary(i, velocity)
        self.envelopes[i] = Envelope(velocity)
        self.looping[i] = True
        self.auditions[i] = None
        start, end = self.loop_bounds(i)
        if self.sync and not self.pads[i].free_loop:
            self._join_grid(i, end-start)
            if scheduled:
                self.starts[i] = self.clock
        elif scheduled or not start <= self.positions[i] < end:
            self.positions[i] = start

    def _stop_playback(self, replacement_bus=None):
        """Silence all voices and old effects under the lock, retaining pad settings."""
        # A warning may arrive before the first block of the next project.
        self.active_voices = self.rendered_pads = self.grid_rests = 0
        self.out_peak = 0
        self.preview_generation += 1
        self.library_preview = self.cut_preview = None
        self.balance_preview.clear()
        self.last_layer_notes = ()
        self.auditions[:] = [None]*len(self.pads)
        self.looping[:] = [False]*len(self.pads)
        self.solo_loop_pads.clear()
        self.starts[:] = [None]*len(self.pads)
        self.clock = self.cycle = 0
        self.positions[:] = self.lengths
        self.sustain.clear()
        self.deferred_off.clear()
        self.seq.stop()
        self.chords.reset()
        self.key_group.clear()
        self.reset_output = True
        self.key_flash = None
        if self.led_hits is not None:
            self.led_hits = 0
        self.gates[:] = [None]*len(self.pads)
        self.bus = (replacement_bus if replacement_bus is not None
                    else Bus(self.bus.fx, self.sample_rate, len(self.mix)))

    def stop(self, *, replacement_bus=None):
        with self.lock:
            if self.loop_pass:
                self.loop_pass.cancel(self, 'Stopped')
            self.loop_review = None
            if self.recording:
                self.release(self.owner)
            self._stop_playback(replacement_bus)
            self.loop_ready.clear()
            self.owner = self.target = None
            self.record_button.reset()
            self.record_error = None
            self.pedals.clear()
            self.bends.clear()
            self.pickup_state.clear()
            self.pending_cc.clear()
            self.program_request = None
            self.held_cc.clear()
            self.key_mode_holds.clear()
            self.layer_holds.clear()
            self.clipboard_holds.clear()
            self.library_steps.cancel()
            self.layer_selection.clear()
            self.layer_notice = None
            self.tempo_holds.clear()
            self.tempo_notice = None
            self.seq.browsed_at = None
            self.transpose_notice = None
            self.arrow_holds.clear()
            self.strip_moves.clear()

    @property
    def pedal(self):
        return bool(self.pedals)

    def key_mode_button(self, button, pressed):
        """A tap toggles. Pad picks take effect together on the last release."""
        with self.lock:
            if pressed:
                if not self.key_mode_holds:
                    self.layer_selection.clear()
                    self.layer_cursor = self.control_slot
                self.key_mode_holds.setdefault(button, False)
                return
            used = self.key_mode_holds.pop(button, None)
            if used is None or self.key_mode_holds:
                return
            if self.layer_selection:
                slots = self._picked_layers()
                self.layer_selection.clear()
                return self.set_key_layers(*slots)
            if not used:
                self.live_notice = self.key_mode(self.chromatic is None)
                self.last_adjustment = (time.monotonic(), self.live_notice)
                return self.live_notice

    def _picked_layers(self):
        # A single new pick adds B to the playing instrument. Wait until
        # release so two explicit picks can still choose an entirely new pair.
        picks = tuple(self.layer_selection)
        if (len(picks) == 1 and self.chromatic is not None and not self.slice_count
                and self.layer_slot is None and picks[0] != self.chromatic
                and self.secondary_sound(self.chromatic) is None and self.secondary_sound(picks[0]) is None):
            return self.chromatic, picks[0]
        return picks

    def set_key_layers(self, primary, secondary=None):
        with self.lock:
            if self.recording or self.record_button.source is not None:
                return self.show_layers('Finish recording')
            if secondary is not None and secondary < B_OFFSET and self.max_voices < 2:
                return self.show_layers('Need two voices')
            if (primary == secondary or not 0 <= primary < self.slot_count or not self.pad_ready(primary)
                    or (secondary is not None and (not self.valid_sound(secondary)
                        or (secondary >= B_OFFSET and secondary != primary + B_OFFSET) or not self.lengths[secondary]))):
                return self.show_layers('Choose ready pads')
            if (secondary is not None and secondary < B_OFFSET and
                    any(self.secondary_sound(i) is not None for i in (primary, secondary))):
                return self.show_layers('Choose pads without B')
            octave = self.key_octave if primary == self.chromatic and not self.slice_count else 0
            if self.chromatic is not None:
                self.key_mode(False)
            self.select_slot(primary)
            self.key_mode(True)
            self.key_octave = octave
            self.layer_slot = secondary
            if secondary is not None:
                self.stop_pad_loop(secondary)
            self.record_button.strip = False
            return self.show_layers('Key Mode ' + self.key_pad_label())

    def show_layers(self, text, *, focus=False):
        self.live_notice = text
        self.last_adjustment = self.layer_notice = (time.monotonic(), text)
        if focus:
            self.layer_focus_notice = self.layer_notice
        return text

    def choose_layer(self, slot):
        """Called under the bank lock. Selecting pads makes no sound or hits."""
        for button in self.key_mode_holds:
            self.key_mode_holds[button] = True
        if self.recording or not self.pad_ready(slot):
            return self.show_layers(f'Pad {slot+1:02} empty' if not self.pad_ready(slot) else 'Finish recording')
        if slot not in self.layer_selection:
            if len(self.layer_selection) >= 2:
                return self.show_layers('Two layers max')
            if self.layer_selection and any(self.secondary_sound(i) is not None
                                            for i in (self.layer_selection[0], slot)):
                return self.show_layers('Choose pads without B')
            if self.layer_selection and self.max_voices < 2:
                return self.show_layers('Need two voices')
            self.layer_selection.append(slot)
            self.layer_cursor = slot
        return self.show_layers('Picked ' + '+'.join(f'{i+1:02}' for i in self._picked_layers()))

    @property
    def grid_slot(self):
        return self.layer_cursor if self.key_mode_holds else self.control_slot

    def shift_layers(self, field, pair, delta, low, high):
        """One relative movement, preserving the interval at both limits."""
        with self.lock:
            a, b = self.layer_values(field, pair)
            step = max(low-min(a,b), min(high-max(a,b), delta))
            self.edit_layers(field, (a+step, b+step), pair=pair)

    def edit_layers(self, field, values, *, pair=None):
        """Validate both sounds first, then commit a single reversible edit."""
        with self.lock:
            if pair is None:
                if self.chromatic is None or self.layer_slot is None:
                    raise ValueError('Choose two layers first')
                pair = (self.chromatic, self.layer_slot)
            slots = pair
            if self.readonly or self.recording or not all(self.lengths[i] for i in slots):
                raise ValueError('Choose two recorded pads in a writable project')
            if any(self.pending_take[i] is not None for i in slots):
                raise ValueError('Finishing take')
            if self.layers_linked and any(self.pads[i].locked for i in slots):
                raise ValueError('Unlock both layers first')
            if field == 'level' and not all(type(v) is int and 0 <= v <= 150 for v in values):
                raise ValueError('Level must be 0 to 150')
            before = [(i, None, self.pads[i], self.levels[i]) for i in slots]
            after = [(self.pads[i], value) if field == 'level' else
                     (replace(self.pads[i], **{field:value}), self.levels[i])
                     for i,value in zip(slots, values, strict=True)]
            if all(p == self.pads[i] and level == self.levels[i] for i,(p,level) in zip(slots,after)):
                return
            if not any(self.pads[i].locked for i in slots):
                self.remember_edit(before, 'Layer '+field.replace('_', ' '),
                                   merge=(slots,field) if type(values[0]) is int else None)
            restart = {}
            for i,(pad,level) in zip(slots, after):
                self._apply_metadata(i, pad, level, restart, defer_preview=True)
            self._finish_pad_edits(before, restart)
            self.version += 1

    def transpose_pair(self, delta):
        self.shift_layers('transpose', (self.chromatic, self.layer_slot), delta, -24, 24)

    def layer_gain(self, i):
        if self.layer_slot is not None:
            if i == self.layer_slot:
                return min(1., self.layer_balance / 50)
            if i == self.chromatic:
                return min(1., (100-self.layer_balance) / 50)
        return 1.

    def key_pad_label(self):
        main = f'{self.chromatic+1:02}'
        if self.secondary_sound(self.chromatic) is not None and self._legacy_layer is None:
            return main + (' A+B' if self.lengths[self.chromatic] else ' B')
        return main if self.layer_slot is None else main + f'+{self.layer_slot+1:02}'

    def cancel_modifiers(self, source):
        with self.lock:
            self.library_steps.cancel(source)
            for button in tuple(self.layer_holds):
                if button[0] == source:
                    self.release_layer(button)
            for held in (self.key_mode_holds, self.tempo_holds, self.clipboard_holds):
                for button in tuple(held):
                    if button[0] == source:
                        del held[button]
            if not self.key_mode_holds:
                self.layer_selection.clear()

    def show_tempo(self, text):
        self.live_notice = text
        self.last_adjustment = self.tempo_notice = (time.monotonic(), text)
        return text

    @property
    def tempo_steps(self):
        return self._tempo_steps

    @tempo_steps.setter
    def tempo_steps(self, mode):
        if mode not in sq.STEP_MODES:
            raise ValueError('Unknown Tempo +/- mode')
        with self.lock:
            if self._tempo_steps != mode:
                self.seq.cancel_browse()
                self._tempo_steps = mode

    def tempo_button(self, button, pressed):
        """Use press time for a tap, even though its purpose is known on release."""
        with self.lock:
            if pressed:
                if not self.tempo_holds:
                    self.seq.browsed_at = None
                self.tempo_holds.setdefault(button, time.monotonic())
                return
            at = self.tempo_holds.pop(button, None)
            if at is None:
                return
            if not self.tap(at):
                return self.show_tempo('Stop loops first')
            return self.show_tempo(f'{self.tempo:g} BPM' if len(self.taps) > 1 else 'Tap again')

    @property
    def arrow_modifier(self):
        return bool(self.key_mode_holds or self.tempo_holds or self.library_steps.button)

    def modifier_arrow(self, dx, dy):
        """Handle a fresh direction before any strip adjustment or repeat."""
        if dy and self.library_steps.button:
            with self.lock:
                if self.library_steps.button:
                    self.library_steps.move(self, -dy)
                    self.live_notice = 'Next WAV' if dy < 0 else 'Previous WAV'
                    return True
        if self.tempo_holds and (dx or dy):
            with self.lock:
                if not self.tempo_holds:
                    return False
                for button in self.tempo_holds:
                    self.tempo_holds[button] = None
                if dy:
                    q = self.seq
                    if self.tempo_steps == sq.JUMP:
                        if q.bar_take:
                            self.show_tempo('Count-in active')
                            return True
                        p, step = q.jump(-dy)
                    else:
                        p, step = q.browse(self, -dy, preview=self.tempo_steps == sq.PREVIEW)
                    self.live_notice = f'P{p+1} Step {step+1:02}/{q.lengths[p]}'
                    return True
                self.seq.browsed_at = None
                tempo = min(300., max(30., round((self.tempo or 120) + .1 * dx, 1)))
                previous = self.tempo
                error = live.apply(self, 'tempo', tempo)
                if self.tempo != previous:
                    self.version += 1
                self.show_tempo('Stop loops first' if error else f'{self.tempo:.1f} BPM')
                return True
        # Screen coordinates grow downwards. Up raises the pitch.
        return bool(self.key_mode_holds) and self.transpose_step(dx - 12 * dy)

    def transpose_to_note(self, offset, root):
        """Consume a layer + note gesture under the bank lock, without a note-on."""
        from performance_cc import PAD
        side = self.edit_layer
        i = self.edit_slot
        if side == 'B' and self._legacy_layer is not None:
            i = self._legacy_layer
        title = f'Pad {self.chromatic+1:02} {side}'
        _, _, low, high = PAD['transpose']
        if self.recording or self.record_button.source is not None or self.loop_pass or self.seq.bar_take:
            text = 'Finish recording'
        elif self.readonly:
            text = 'Read-only'
        elif not self.valid_sound(i) or not self.lengths[i]:
            text = f'Layer {side} empty'
        elif self.pending_take[i] is not None:
            text = 'Finishing take'
        elif self.pads[i].locked:
            text = 'Pad locked'
        elif not low <= offset <= high:
            text = f'Range {note_name(root+low)} to {note_name(root+high)}'
        else:
            delta = offset - self.pads[i].transpose
            if delta:
                # Each chosen note is a distinct undo, unlike a continuous
                # knob turn. Defer playback until the reference pitch is set.
                self.remember_pad(i, 'transpose', merge=False)
                self.apply_pad_settings(i, replace(self.pads[i], transpose=offset), restart={})
                self.version += 1
            self.preview_layers({i: delta} if delta else None, root=root)
            title += f' {offset:+d} st'
            if self.layer_slot is None:
                text = f'{note_name(root)} -> {note_name(root+offset)}'
            else:
                text = '  '.join(('>' if label == side else '') + label + ' ' +
                                 note_name(root + self.pads[slot].transpose)
                                 for label, slot in (('A', self.chromatic), ('B', self.layer_slot)))
        self._show_transpose(title, text)

    def _show_transpose(self, title, text, name=None):
        self.live_notice = f'{name or title}  {text}'
        now = time.monotonic()
        self.layer_notice = None
        self.last_adjustment = (now, self.live_notice)
        self.transpose_notice = (now, title, text)

    def transpose_step(self, delta):
        """Transpose one pad or the active pair by the requested semitones."""
        from performance_cc import PAD
        from samples import edit
        with self.lock:
            if not self.key_mode_holds:
                return False
            for button in self.key_mode_holds:
                self.key_mode_holds[button] = True
            i = self.primary_sound(self.control_slot)
            _, _, low, high = PAD['transpose']
            value = max(low, min(high, self.pads[i].transpose + delta))
            try:
                if not self.lengths[i]:
                    raise ValueError('Empty pad')
                if self.pads[i].locked:
                    raise ValueError('Pad locked')
                if self.readonly or self.recording:
                    raise ValueError('Read-only project' if self.readonly else 'Finish recording')
                if self.layer_slot is not None:
                    if self.pads[self.layer_slot].locked:
                        raise ValueError('Pad locked')
                    self.transpose_pair(delta)
                    text = f'A {self.pads[i].transpose:+d}  B {self.pads[self.layer_slot].transpose:+d} st'
                else:
                    if self.pads[i].transpose != value:
                        edit(self, i, 'settings', {'transpose': value})
                    text = f'Transpose {value:+d} st'
            except ValueError as exc:
                text = str(exc)
            # Freeze both targets with the pitches. The selection can change
            # again before the LCD or desktop consumes this gesture.
            title = f'Sample #{sound_label(i, padded=False)}'
            name = f'Pad {sound_label(i)}'
            if self.layer_slot is not None:
                title += ' A+B' if self.layer_slot >= B_OFFSET else f'+#{self.layer_slot+1}'
                name = 'Pads ' + self.key_pad_label()
            self._show_transpose(title, text, name)
            return True

    def stop_pad_loop(self, i):
        self.seq.launches.pop(pad_number(i), None)
        if self.looping[i]:
            self._remove_loop(i)
            self.positions[i] = self.lengths[i]

    def key_mode(self, enabled):
        with self.lock:
            self.balance_preview.clear()
            self.last_layer_notes = ()
            self.slice_count = 0
            self.layer_notice = None
            if not enabled:
                self.parked_keys = None
                self.chord_strip = False
                if self.channel_split:
                    if self.chords.enabled:
                        self.chords.forget(self, lambda r: len(r.key) != 3)
                    # A second local press now plays a pad. Retire latched
                    # local keys, leaving MIDI (source, channel, note) alone.
                    keys = set(self.key_group.down)
                    for slot in (self.chromatic, self.layer_slot):
                        group = self.key_group.groups.get(slot)
                        if group:
                            keys.update(group.voices)
                            keys.update(group.held)
                    for key in keys:
                        original = source_key(key)
                        if not isinstance(original, tuple) or len(original) != 3:
                            self.seq.release(key)
                            self.key_group.release(key, self.pads, self.sample_rate, immediate=True)
                else:
                    for slot in (self.chromatic, self.layer_slot):
                        if slot is not None:
                            self.seq.finish(slot=slot)
                    self.chords.reset()
                    self.key_group.clear()
                    self.reset_output = True
                self.key_flash = None
                self.chromatic = self.layer_slot = None
                self._legacy_balance = 50
                self.chords.follow(self)
                return self.key_status(note='') or 'Pad mode'
            if not self.pad_ready(self.selected) or self.selected == pad_number(self.target):
                return 'Select a finished sample for Key Mode'
            if self.chromatic is None:
                self.key_octave = 0
            self.stop_pad_loop(self.selected)
            other = self.secondary_sound(self.selected)
            if other is not None:
                self.stop_pad_loop(other)
            self.chromatic = self.selected
            self.parked_keys = None
            self.chords.follow(self)
            return self.key_status(note='')

    def display_keys(self, slot):
        """One displayed pitch per attack, including independent B auditions."""
        group = self.key_group.groups.get(slot)
        main = group.voices if group else {}
        other = self.key_group.groups.get(slot + B_OFFSET)
        if not other:
            return main
        # Ignore the accompanying B voices of normal pairs. The controller's
        # press order spans both sound groups, even within one audio block.
        solo = {k:v for k,v in other.voices.items() if source_key(k) is k}
        if not solo:
            return main
        if not main:
            return solo
        notes = main | solo
        for key in self.key_group.down:
            if key in notes:
                notes[key] = notes.pop(key)
        return notes

    @property
    def key_note(self):
        """Newest active key wins. Prefer a held note over a fading release."""
        with self.lock:
            slot = self.key_slot
            if slot is None:
                return ''
            tail = ''
            for key, (_, _, _, env) in reversed(self.display_keys(slot).items()):
                if env.release_at is None:
                    return self.chords.name(key, env.key_name)
                if not tail:
                    tail = self.chords.name(key, env.key_name)
            if tail:
                return tail
            flash = self.key_flash
            if flash and pad_number(flash[1]) == slot and time.monotonic() < flash[0]:
                return flash[3]
            return ''

    def key_status(self, *, note=None):
        """Pass an empty note for notifications that outlive the current voice."""
        with self.lock:
            chords = ' | ' + self.chords.status() if self.chords.enabled else ''
            name = self.key_note if note is None else note
            if name and self.chords.capacity:
                name += f' · {self.chords.capacity} notes'
            if self.chromatic is None:
                if not self.channel_split:
                    return ''
                channel = f'ch{self.keyboard_channel}' if self.keyboard_channel else 'all others'
                target = f'Pad {self.split_slot+1:02} {name}'.rstrip() if self.key_slot is not None else 'Play a pad'
                return f'Split | {target}{chords} | Pads ch{self.pad_channel} | Keys {channel}'
            if self.slice_count:
                return f'{self.slice_count} slices | Slot {self.chromatic+1:02} | C exits'
            transpose = self.pads[self.display_sound(self.chromatic)].transpose
            offset = f' | {transpose:+d} st' if transpose else ''
            heading = ('Key Mode ' + name).rstrip()
            inputs = f'Pads ch{self.pad_channel}' if self.channel_split else 'All inputs'
            looping = ' | Key loop' if self.pads[self.display_sound(self.chromatic)].key_loop else ''
            return f'{heading}{chords} | Slot {self.key_pad_label()}{offset}{looping} | {inputs} | Numpad +{self.key_octave} oct'

    @property
    def split_slot(self):
        """Empty pad hits and page changes must not steal the keyboard target."""
        i = self.last_played_slot
        if self.chromatic is not None or i is None or not self.pad_ready(i):
            return self.control_slot
        return i

    @property
    def key_slot(self):
        """Show the keyboard target without turning local pads into piano keys."""
        if self.slice_count:
            return None
        if self.chromatic is None and self.channel_split:
            slot = self.split_slot
            return slot if self.pad_ready(slot) else None
        return self.chromatic

    @property
    def control_slot(self):
        return self.selected if self.chromatic is None else self.chromatic

    @property
    def trim_slot(self):
        if self.trim_lock is None and not self.follow_trim:
            return self.setting_slot()
        return self.edit_slot if self.chromatic is not None or self.trim_lock is None else self.trim_lock

    def mute_group(self, index, *, store=False):
        """Store both switches per pad. Recall changes only live mixer state."""
        with self.lock:
            if not 0 <= index < 4:
                raise ValueError('Choose mute group 1-4')
            group = self.seq.mute_groups[index]
            if store:
                if self.readonly:
                    raise ValueError('Read-only project')
                current = (frozenset(self.mute), frozenset(self.solo))
                if group != current:
                    self.remember_bank('Mute group', (index, group))
                    self.seq.mute_groups[index] = current
                    self.version += 1
                return f'Stored mute group {index+1}'
            if group is None:
                return f'Mute group {index+1} is empty'
            self.mute, self.solo = map(set, group)
            return f'Recalled mute group {index+1}'

    def mute_labels(self):
        with self.lock:
            return ['Empty' if group is None else 'Live' if group == (self.mute, self.solo)
                    else f'{len(group[0])}M {len(group[1])}S' for group in self.seq.mute_groups]

    def audible(self, i):
        if i >= B_OFFSET:
            i -= B_OFFSET
        return i not in self.mute and (not self.solo or i in self.solo)
