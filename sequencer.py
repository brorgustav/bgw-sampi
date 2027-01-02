"""Four independent patterns of one to four bars. Mutate under Bank.lock."""
from collections import deque
from copy import copy
from dataclasses import replace
import time
from typing import NamedTuple, Optional
from random import random

from effects import Envelope, pan
from edit_history import stamp
from sound_layers import pad_number
from key_voices import Group
import sequence_notes as recorded
import loop_launch
from pad_layout import STANDARD_SLOTS, BANK_SIZES, bank_size
from sequence_notes import Note, UNITS, PAGE, MAX_STEPS, LENGTHS

# Original files used 19 columns even on a 16-pad grid.
LEGACY_RATCHET_SLOTS = 19


class Hit(NamedTuple):
    velocity: int = 127
    chance: int = 100
    pitch: int = 0
    balance: Optional[int] = None
    ratchets: int = 1


class Section(NamedTuple):
    pattern: int
    repeats: int = 1
    mix: int = 0  # 0 keeps the live mix, 1–4 recall a group, 5 clears switches.


class _Take(NamedTuple):
    bank: object
    position: tuple
    note: Note
    start: float
    # A delayed retrigger can still be cancelled before it sounds.
    previous: Optional['_Take'] = None


SONG_MODES = ('Off', 'Loop', 'Once')
MAX_SECTIONS = 64
MAX_REPEATS = 16
MAX_RATCHETS = 4
DEFAULT_STEPS = 32


def number(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError('Invalid sequencer setting')
    return value


class Sequencer:
    def __init__(self):
        # Shortening a pattern only changes its playback boundary. Preserve
        # later hits, note lengths and step locks for Undo and re-expansion.
        self.bars = [[{} for _ in range(MAX_STEPS)] for _ in range(4)]
        self.lengths = [DEFAULT_STEPS]*4
        self.pages = [0]*4  # Edit cursors are local to the session.
        self.columns = [0]*4
        self.browsed_at = None
        self.browsed_pattern = None
        self.step_preview = {}
        self._cue = None  # (pattern, step) to enter on the next audio block or MIDI clock.
        self.edit = self.pattern = self.swing = self.link = 0
        self.chain = ()
        self.song = ()
        self.song_mode = 'Off'
        self.playlist = ()  # Immutable for a performance. Edits take effect at next Start.
        self.song_once = False
        self.repeat = 0
        self._initial_mix = None
        self.rolls = []
        self.mute_groups = [None] * 4
        self.generation = 0
        self.running = self.overdub = self.external = False
        self.source = None
        self.bar_take = None
        self.metronome = False
        self.click_pos = None
        self.step = -1
        self.left = self.period = self.silent = 0
        self.voices = {}  # One ordinary pad voice per lane.
        self.keys = {}    # Pitched groups are independent of live Key Mode.
        self.notes = {}   # (pattern, step, slot) -> immutable recorded chord
        self.pending = {}  # Physical key -> a note still being measured
        self.ends = {}    # Playback note -> release time in sixteenths
        self.elapsed = 0.
        self.key_gain = 1.
        self.monitored = set()
        self.launches = {}  # Pending live loop starts, keyed by logical pad.
        # Session-only inverse edits. Never copy samples, voices or transport state.
        self._undo = deque(maxlen=32)
        self._redo = deque(maxlen=32)
        self._pass = None
        self._swing_move = None

    def snapshot(self, tempo):
        events = [[p, s, i, *hit[:4]] for p, bar in enumerate(self.bars)
                  for s, row in enumerate(bar) for i, hit in row.items()]
        data = dict(events=events, swing=self.swing, chain=self.chain,
                    edit=self.edit, bpm=tempo)
        if any(n != PAGE for n in self.lengths) or any(row[1] >= PAGE for row in events):
            data['lengths'] = self.lengths.copy()
        # Leave seven-field legacy hits and the 17–64 ZIP extra fields unchanged.
        # Record the stride only if the original grid cannot represent the lanes.
        marks = None
        for p, s, i, *_ in events:
            count = self.bars[p][s][i].ratchets
            if count > 1:
                if marks is None:
                    stride = bank_size(max(LEGACY_RATCHET_SLOTS, 1 + max(e[2] for e in events)))
                    if stride != LEGACY_RATCHET_SLOTS:
                        data['ratchet_slots'] = stride
                    marks = ['1'] * (4*MAX_STEPS*stride)
                marks[(p*MAX_STEPS+s)*stride+i] = str(count)
        if marks is not None:
            data['ratchets'] = ''.join(marks).rstrip('1')
        if self.song:
            data['song'] = [list(section) for section in self.song]
            data['song_mode'] = self.song_mode
        if self.notes:
            data['notes'] = [[*pos, chord] for pos, chord in self.notes.items()]
        if any(self.mute_groups):
            data['mute_groups'] = [[sorted(pads) for pads in group] if group else None
                                   for group in self.mute_groups]
        return data

    @classmethod
    def load(cls, data, slot_count=STANDARD_SLOTS):
        seq = cls()
        if data is None:
            return seq, 0
        if not isinstance(data, dict):
            raise ValueError('Invalid sequencer data')
        events, chain = data.get('events'), data.get('chain')
        limit = PAGE
        if 'lengths' in data:
            lengths = data['lengths']
            if (not isinstance(lengths, list) or len(lengths) != 4
                    or any(type(n) is not int or n not in LENGTHS for n in lengths)):
                raise ValueError('Invalid pattern lengths')
            seq.lengths = lengths.copy()
            limit = MAX_STEPS  # A shortened pattern may have hidden pages.
        else:
            # A saved sequence without lengths always means one 16-step page.
            # This includes new projects deliberately shortened to one page.
            seq.lengths = [PAGE]*4
        if not isinstance(events, list) or len(events) > 4*limit*slot_count or not isinstance(chain, list) or len(chain) > 16:
            raise ValueError('Invalid pattern length')
        groups = data.get('mute_groups', [None] * 4)
        if not isinstance(groups, list) or len(groups) != 4:
            raise ValueError('Expected four mute groups')
        for i, group in enumerate(groups):
            if group is None:
                continue
            if (not isinstance(group, list) or len(group) != 2 or
                    any(not isinstance(slots, list) or len(slots) > slot_count for slots in group)):
                raise ValueError('Invalid mute group')
            seq.mute_groups[i] = tuple(frozenset(number(slot, 0, slot_count-1) for slot in slots)
                                       for slots in group)
        seq.chain = tuple(number(p, 0, 3) for p in chain)
        song = data.get('song', [])
        mode = data.get('song_mode', 'Off')
        if (not isinstance(song, list) or len(song) > MAX_SECTIONS or mode not in SONG_MODES
                or (not song and mode != 'Off')):
            raise ValueError('Invalid song')
        parts = []
        for part in song:
            if not isinstance(part, list) or len(part) != 3:
                raise ValueError('Invalid song section')
            parts.append(Section(number(part[0], 0, 3), number(part[1], 1, MAX_REPEATS),
                                 number(part[2], 0, 5)))
        seq.song, seq.song_mode = tuple(parts), mode
        seq.swing = number(data.get('swing'), 0, 50)
        seq.edit = number(data.get('edit'), 0, 3)
        bpm = data.get('bpm')
        if type(bpm) not in (int, float) or not (bpm == 0 or 30 <= bpm <= 300):
            raise ValueError('Invalid tempo')
        for event in events:
            if not isinstance(event, list) or len(event) != 7:
                raise ValueError('Invalid step')
            p, s, i, v, chance, pitch, balance = event
            row = seq.bars[number(p, 0, 3)][number(s, 0, limit-1)]
            if number(i, 0, slot_count-1) in row:
                raise ValueError('Duplicate step')
            row[i] = Hit(number(v, 1, 127), number(chance, 0, 100),
                         number(pitch, -127, 127),
                         None if balance is None else number(balance, -100, 100))
        marks = data.get('ratchets', '')
        stride = data.get('ratchet_slots', LEGACY_RATCHET_SLOTS)
        if (type(stride) is not int or stride not in BANK_SIZES
                or not LEGACY_RATCHET_SLOTS <= stride <= max(LEGACY_RATCHET_SLOTS, slot_count)
                or not isinstance(marks, str) or len(marks) > 4*MAX_STEPS*stride):
            raise ValueError('Invalid ratchets')
        for index, count in enumerate(marks):
            if count == '1':
                continue
            cell, i = divmod(index, stride)
            p, s = divmod(cell, MAX_STEPS)
            row = seq.bars[p][s]
            if count not in '234' or i not in row:
                raise ValueError('Invalid ratchet step')
            row[i] = row[i]._replace(ratchets=int(count))
        seq.notes = recorded.validate(data.get('notes', []), seq.bars, slot_count)
        if '_chord_times' in data:
            recorded.apply_timing(seq.notes, data['_chord_times'])
        return seq, bpm

    def last_change(self, redo):
        history = self._redo if redo else self._undo
        return history[-1][2] if history else 0

    def _remember(self, kind, before):
        self._pass = self._swing_move = None
        self._redo.clear()
        self._undo.append((kind, before, stamp()))

    def _write(self, position, hit, notes):
        pattern, step, slot = position
        row = self.bars[pattern][step]
        if hit is None:
            row.pop(slot, None)
        else:
            row[slot] = hit
        if notes:
            self.notes[position] = notes
        else:
            self.notes.pop(position, None)

    def set_hit(self, bank, pattern, step, slot, hit, *, recording=False, notes=None):
        if bank.readonly:
            return
        position = (pattern, step, slot)
        if not recording and self.pending:
            self.finish(position=position)
        old = self.bars[pattern][step].get(slot), self.notes.get(position, ())
        if notes is None:
            notes = old[1] if hit else ()
        if old == (hit, notes):
            return
        if recording:
            # Preserve the whole previous chord exactly once per overdub.
            if self._pass is None:
                changes = {}
                self._remember('overdub', changes)
                self._pass = changes
            self._pass.setdefault(position, old)
            if self._pass[position] == (hit, notes):
                del self._pass[position]
                if not self._pass:
                    self._undo.pop()
                    self._pass = None
        else:
            self._remember('step', {position: old})
        self._write(position, hit, notes)
        bank.version += 1

    def toggle_hit(self, bank, step, slot):
        hit = None if slot in self.bars[self.edit][step] else Hit()
        self.set_hit(bank, self.edit, step, slot, hit)

    def clear_pattern(self, bank):
        """Clear the edited pattern, including pages hidden by a shorter length."""
        if bank.readonly:
            return 'Read-only project'
        p = self.edit
        if not any(self.bars[p]):
            return f'SQ P{p+1} empty'
        before = self._swap_pattern(p, [{} for _ in range(MAX_STEPS)], {})
        self._remember('clear', before)
        bank.version += 1
        return f'SQ P{p+1} cleared'

    def _swap_pattern(self, p, rows, notes):
        # Move the rows and their recorded chords together. Undo owns the old
        # rows until the next swap, so even a full pattern needs one history item.
        old = self.bars[p]
        old_notes = {pos: self.notes.pop(pos) for pos in tuple(self.notes) if pos[0] == p}
        self.bars[p] = rows
        self.notes.update(notes)
        for key, pending in tuple(self.pending.items()):
            if pending.position[0] == p:
                del self.pending[key]  # A late key-up must not rewrite a restored hit.
        if p == self.pattern and not any(rows):
            self._silence_pattern()
        return p, old, old_notes

    @property
    def length(self):
        return self.lengths[self.edit]

    @property
    def page(self):
        return self.pages[self.edit]

    @page.setter
    def page(self, value):
        self.pages[self.edit] = value % (self.length // PAGE)

    @property
    def cursor(self):
        return self.cursor_for(self.edit)

    def cursor_for(self, pattern):
        return self.pages[pattern]*PAGE + self.columns[pattern]

    @cursor.setter
    def cursor(self, value):
        self.page, self.columns[self.edit] = divmod(value % self.length, PAGE)

    def _first_pattern(self):
        if self.song and self.song_mode != 'Off':
            return self.song[0].pattern
        return self.chain[0] if self.chain else self.edit

    @property
    def cue(self):
        """A stopped transport's next starting point, if still in the same pattern."""
        if not self.running and self._cue and self._cue[0] == self._first_pattern():
            return self._cue

    def cancel_browse(self):
        """A mode switch must not leave a pending seek or audition behind."""
        self.browsed_pattern = self.browsed_at = self._cue = None
        self.step_preview.clear()

    def browse(self, bank, delta, *, preview):
        """Follow the edit pattern, independent of the song and transport."""
        self.cursor += delta
        p, step = self.edit, self.cursor
        self.browsed_pattern, self.browsed_at = p, time.monotonic()
        self.step_preview.clear()
        if preview and not (self.bar_take or bank.recording or bank.record_button.source is not None
                            or bank.loop_pass or bank.loop_review):
            # Audition the programmed notes once, even on a probability or
            # ratchet step. Never enter capture(), choke a pad or roll dice.
            for i, hit in self.bars[p][step].items():
                if bank.pad_ready(i) and bank.target != i and bank.audible(i):
                    self._play_hit(bank, i, hit, self.notes.get((p, step, i)), preview=True)
        return p, step

    def jump(self, delta):
        """One press per step. Only the transport clock may fire the destination."""
        p = self.pattern if self.running else self._first_pattern()
        # Anchor the first press on the playing step. While Tempo stays down,
        # follow the user's last destination even if the clock has moved on.
        if self.running and self._cue and self._cue[0] == p:
            origin = self._cue[1]
        elif self.running and (self.browsed_at is None or self.browsed_pattern != p):
            origin = max(0, self.step)
        else:
            origin = self.cursor_for(p)
        target = (origin + delta) % self.lengths[p]
        self.pages[p], self.columns[p] = divmod(target, PAGE)
        self.browsed_pattern, self.browsed_at = p, time.monotonic()
        self._cue = p, target
        return p, target

    def display_window(self):
        # The playback screens follow the clock. The editors stay put.
        pattern = self.pattern if self.running else self.edit
        first = (max(0, self.step)//PAGE if self.running else self.page)*PAGE
        return pattern, first, self.bars[pattern][first:first+PAGE]

    def _resize(self, pattern, length):
        self.lengths[pattern] = length
        self.pages[pattern] = min(self.pages[pattern], length//PAGE-1)
        if self._cue and self._cue[0] == pattern and self._cue[1] >= length:
            self._cue = pattern, self.cursor_for(pattern)

    def set_length(self, bank, length):
        if type(length) is not int or length not in LENGTHS:
            raise ValueError('Choose 16, 32, 48 or 64 steps')
        if bank.readonly or length == self.length:
            return
        self._remember('length', (self.edit, self.length))
        self._resize(self.edit, length)
        bank.version += 1

    def set_chain(self, bank, chain):
        if not bank.readonly and chain != self.chain:
            self._remember('chain', self.chain)
            self.chain = chain
            bank.version += 1

    def set_song(self, bank, song, mode):
        song = tuple(song)
        if bank.readonly:
            raise ValueError('Read-only project')
        if (len(song) > MAX_SECTIONS or mode not in SONG_MODES or
                any(not isinstance(s, Section) or not recorded.integer(s.pattern, 0, 3)
                    or not recorded.integer(s.repeats, 1, MAX_REPEATS)
                    or not recorded.integer(s.mix, 0, 5) for s in song)):
            raise ValueError('Invalid song section')
        if not song:
            mode = 'Off'
        if (song, mode) != (self.song, self.song_mode):
            self._remember('song', (self.song, self.song_mode))
            self.song, self.song_mode = song, mode
            bank.version += 1

    def set_swing(self, bank, value, button=None):
        if bank.readonly or value == self.swing:
            return
        # A continuous CC sweep should consume just one undo slot.
        now = time.monotonic()
        if not (button and self._swing_move and self._swing_move[0] == button
                and now - self._swing_move[1] < .5):
            self._remember('swing', self.swing)
        self._swing_move = (button, now) if button else None
        self.swing = value
        bank.version += 1

    def undo(self, bank):
        return self._history(bank, self._undo, self._redo, 'undo', 'undid')

    def redo(self, bank):
        return self._history(bank, self._redo, self._undo, 'redo', 'redid')

    def _history(self, bank, source, target, verb, past):
        if bank.readonly:
            return 'Read-only project'
        if not source:
            return 'SQ nothing to ' + verb
        self._pass = self._swing_move = None
        kind, before, _ = source.pop()
        if kind == 'length':
            inverse = before[0], self.lengths[before[0]]
            self._resize(*before)
        elif kind == 'chain':
            inverse, self.chain = self.chain, before
        elif kind == 'song':
            inverse = self.song, self.song_mode
            self.song, self.song_mode = before
        elif kind == 'swing':
            inverse, self.swing = self.swing, before
        elif kind == 'clear':
            inverse = self._swap_pattern(*before)
        else:
            inverse = {}
            for pos, (hit, notes) in before.items():
                p, s, slot = pos
                inverse[pos] = self.bars[p][s].get(slot), self.notes.get(pos, ())
                for key, pending in tuple(self.pending.items()):
                    if pending.position == pos:
                        del self.pending[key]
                self._write(pos, hit, notes)
        target.append((kind, inverse, stamp()))
        bank.version += 1
        return 'SQ ' + past + ' ' + kind

    def record(self, enabled):
        if enabled and not self.running:
            self.start()
        if enabled != self.overdub:
            if not enabled:
                self.finish()
            self._pass = None
            self.overdub = enabled

    def _finish_song(self):
        if self._initial_mix:
            bank, mute, solo = self._initial_mix
            bank.mute, bank.solo = mute, solo
            self._initial_mix = None
        self.playlist = ()

    def _silence_pattern(self):
        self.step_preview.clear()
        self.rolls.clear()
        self.voices.clear()
        self.keys.clear()
        self.ends.clear()
        self.monitored.clear()

    def stop(self):
        self.launches.clear()
        self._finish_song()
        self._cue = None
        self.finish()
        self._pass = None
        self.bar_take = None
        self.running = self.overdub = False
        self._silence_pattern()
        self.elapsed = 0.
        self.source = None

    def start(self):
        self.launches.clear()
        self._cue = self.cue
        self._finish_song()
        self.finish()
        self._pass = None
        self.generation += 1
        self.click_pos = None
        self.running = True
        self.step = -1
        self.left = self.period = self.silent = self.link = 0
        self._silence_pattern()
        self.elapsed = 0.
        self.playlist = self.song if self.song_mode != 'Off' else ()
        self.song_once = self.song_mode == 'Once'
        self.repeat = 0
        self.pattern = self._first_pattern()

    def _next_section(self):
        if self.repeat+1 < self.playlist[self.link].repeats:
            return self.link, self.repeat+1
        return (self.link+1) % len(self.playlist), 0

    def _section_mix(self, bank):
        mix = self.playlist[self.link].mix
        if not mix:
            return
        group = ((), ()) if mix == 5 else self.mute_groups[mix-1]
        if group is not None:
            if self._initial_mix is None:
                self._initial_mix = bank, bank.mute, bank.solo
            bank.mute, bank.solo = map(set, group)

    def next_bar(self):
        if self.playlist:
            return self.playlist[self._next_section()[0]].pattern
        if not self.chain:
            return self.edit
        return self.chain[(self.link+1) % len(self.chain)]

    def capture(self, bank, slot, velocity, pitch=None, *, key=None, factor=1., amount=None, delay_ms=0):
        if not (self.running and self.overdub) or bank.readonly or not bank.pad_ready(slot) or bank.target == slot:
            return
        # A shared pitch keeps playing until its next attack, including the
        # new chord's roll. Keep the prior gate available for an early key-up.
        previous = None
        if self.pending:
            previous = self.release(key, delay=round(delay_ms * bank.sample_rate / 1000))
            if pitch is None:
                self.finish(slot=slot)
        pad = bank.pads[bank.primary_sound(slot)]
        # A single lane records the release if either sound needs it. Replay
        # applies it only to the gated sound, leaving a one-shot free to ring.
        gated = any(bank.lengths[i] and (bank.pads[i].key_gate if pitch is not None
                    else bank.pads[i].mode == 'gate') for i in bank.sounds(slot))
        gated = gated and key is not None
        if amount is None:
            amount = velocity if pad.velocity else 127
        note = Note(pitch, velocity, amount, factor, UNITS if gated else 0, delay_ms)
        s = self.step
        cue = None if self.bar_take else self._cue
        if cue:
            s = cue[1] % self.lengths[self.pattern]
        elif s < 0 or self.left * 2 <= self.period:
            s += 1
        p = self.pattern
        if s >= self.lengths[p]:
            if self.playlist and self.song_once and self._next_section() == (0, 0):
                return  # Do not quantize past the end onto the first section.
            p, s = self.next_bar(), 0
        if cue or p != self.pattern or s != self.step:
            # A seek can be cancelled or redirected before the next clock.
            # Suppress the live hit only if we actually enter its destination.
            self.monitored.add((p, s, slot, pitch))
        position = (p, s, slot)
        row = self.bars[p][s]
        hit = row.get(slot, Hit())._replace(velocity=velocity, pitch=pitch or 0)
        chord = ()
        if pitch is not None:
            existing = self.notes.get(position, ())
            chord = tuple(n for n in existing if n.pitch is not None and n.pitch != pitch)
            if len(chord) >= recorded.MAX_CHORD:
                chord = chord[1:]
        self.set_hit(bank, *position, hit, recording=True, notes=(*chord, note))
        if gated or delay_ms:
            self.pending[key] = _Take(bank, position, self.notes[position][-1], self.elapsed, previous)
        return key, position, self.notes[position][-1]

    def capture_b(self, bank, capture, key, slot, factor):
        """Complete the same hit under the dispatch lock, using B's actual
        speed (including variation and bend). Keep the original gate owner.
        """
        source, pos, note = capture
        if source != key or pos[2] != slot:
            return
        chord = self.notes.get(pos, ())
        if not chord or chord[-1] is not note:
            return
        paired = note._replace(factor_b=factor)
        hit = self.bars[pos[0]][pos[1]][slot]
        self.set_hit(bank, *pos, hit, recording=True, notes=(*chord[:-1], paired))
        if key in self.pending and self.pending[key].note is note:
            self.pending[key] = self.pending[key]._replace(note=paired)

    def release(self, key, *, delay=0, tap=False, resume=False):
        captured = self.pending.pop(key, None)
        if captured is None:
            return
        bank, pos, note, start, previous = captured
        notes = self.notes.get(pos, ())
        if not any(n is note for n in notes):
            return  # The cell was cleared, undone or replaced while the key was held.
        p, s, slot = pos
        hit = self.bars[p][s][slot]
        if note.delay_ms:
            group = bank.key_group.groups.get(bank.primary_sound(slot))
            voice = group.voices.get(key) if group else None
            if voice and voice[3].delay is not None and not tap:
                # The root was released before this tone sounded. Keep the
                # pitches of the remaining notes anchored to their last hit.
                if previous and previous.position == pos:
                    # Two presses can quantize to the same step.
                    keep = tuple(previous.note if n is note else n for n in notes)
                else:
                    keep = tuple(n for n in notes if n is not note)
                if keep:
                    hit = hit._replace(pitch=keep[-1].pitch, velocity=keep[-1].velocity)
                self.set_hit(bank, *pos, hit if keep else None, recording=True, notes=keep)
                if previous and any(n is previous.note for n in self.notes.get(previous.position, ())):
                    self.pending[key] = previous
                    if not resume:
                        return self.release(key, delay=delay, tap=True)
                return
            if not note.length:
                return  # Once started, a one-shot plays through.
        elapsed = self.elapsed - start
        if delay or note.delay_ms:
            frames = delay - round(note.delay_ms * bank.sample_rate / 1000)
            elapsed += frames * (bank.tempo or 120) / (15 * bank.sample_rate)
        length = max(1, min(recorded.MAX_LENGTH, round(elapsed * UNITS)))
        finished = note if note.length == length else note._replace(length=length)
        notes = tuple(finished if n is note else n for n in notes)
        self.set_hit(bank, *pos, hit, recording=True, notes=notes)
        if delay:
            return _Take(bank, pos, finished, start)

    def finish(self, *, position=None, slot=None, source=None):
        for key, take in tuple(self.pending.items()):
            pos = take.position
            if (position is None or pos == position) and (slot is None or slot == pos[2]):
                if source is None or key[0] == source:
                    self.release(key)

    def forget(self, slot):
        self.step_preview.pop(slot, None)
        if self.rolls:
            self.rolls[:] = [event for event in self.rolls if event[1] != slot]
        self.finish(slot=slot)
        self.voices.pop(slot, None)
        self.keys.pop(slot, None)
        for key in tuple(self.ends):
            if key[0] == slot:
                del self.ends[key]

    @property
    def voice_count(self):
        if not self.keys:
            return len(self.voices)
        return len(self.voices) + sum(len(group.voices) for group, _ in self.keys.values())

    def limit_keys(self, bank):
        # The configured polyphony budget is shared across pitched lanes.
        # A live controller has priority over recorded accompaniment.
        limit = bank.max_voices
        if limit == 1 and any(bank.key_limit(i) == 2 for i in self.keys):
            limit = 2
        room = max(0, limit-bank.key_group.count)
        while self.voice_count-len(self.voices) > room:
            def priority(item):
                slot, pitch = item
                env = self.keys[slot][0].voices[pitch][3]
                return bank.audible(slot), env.release_at is None, -env.age
            candidates = ((i, pitch) for i, (group, _) in self.keys.items() for pitch in group.voices)
            slot, pitch = min(candidates, key=priority)
            # Retire an A+B pitch together under an odd voice budget.
            for i in bank.sounds(pad_number(slot)):
                if i not in self.keys or pitch not in self.keys[i][0].voices:
                    continue
                group, _ = self.keys[i]
                del group.voices[pitch]
                group.held.pop(pitch, None)
                self.ends.pop((i, pitch), None)
                if not group.voices:
                    del self.keys[i]
                bank.key_voice_steals += 1

    def position(self, bank, slot):
        if slot in self.keys:
            group, pad = self.keys[slot]
            if group.voices:
                start = bank.loop_bounds(slot)[0] if pad.key_loop else bank.bounds(slot)[0]
                return start + next(reversed(group.voices.values()))[1]
        if slot in self.voices:
            return self.voices[slot][0]
        return None

    def advance(self, bank):
        self.rolls.clear()
        cue = None if self.bar_take else self._cue
        self._cue = None
        first = self.step < 0
        if cue:
            # A seek stays inside the same pattern, including at a wrap.
            self.left = 0
            self.click_pos = None
            self.step = cue[1] % self.lengths[self.pattern]
        elif self.step+1 >= self.lengths[self.pattern]:
            if self.playlist:
                link, repeat = self._next_section()
                if self.song_once and (link, repeat) == (0, 0):
                    self.stop()
                    return
                self.link, self.repeat = link, repeat
                self.pattern = self.playlist[link].pattern
            else:
                self.pattern = self.next_bar()
                if self.chain:
                    self.link = (self.link+1) % len(self.chain)
            self.step = 0
        else:
            self.step += 1
        # A cued start needs the opening mix even in the middle of a pattern.
        # A manual jump back to step one keeps any live mix edits.
        if self.playlist and (first or (not cue and not self.step and not self.repeat)):
            self._section_mix(bank)
        # Count-in and accents use musical bars, independent of pattern length.
        if self.step % PAGE == 0 and self.bar_take:
            slot, length, counting = self.bar_take
            if counting:
                self.bar_take = (slot, length, False)
            else:
                self.bar_take = None
                if (not bank.recording and not bank.loop_pass and not bank.input_offline
                        and not bank.lengths[bank.sound_slot(slot)]):
                    bank.available = 0
                    bank.record(slot, ('bar-take', length))
                    if bank.armed:
                        bank._begin_take()
                    bank.take_threshold = 0
        if (self.metronome or self.bar_take) and self.step % 4 == 0:
            self.click_pos = 0
            self.accent = self.step % PAGE == 0
        sign = -1 if self.step % 2 else 1
        if self.external:
            self.period = 6 + sign * round(6*self.swing/100)
        else:
            self.period = max(1, bank.sample_rate * 15 / (bank.tempo or 120) * (1 + sign*self.swing/100))
        self.left += self.period
        if self.launches and self.step % 4 == 0:
            loop_launch.due(bank)
        for i, hit in self.bars[self.pattern][self.step].items():
            if not bank.pad_ready(i) or i == bank.target or (hit.chance < 100 and random()*100 >= hit.chance):
                continue
            notes = self.notes.get((self.pattern, self.step, i))
            self._play_hit(bank, i, hit, notes)
            if hit.ratchets > 1:
                # One probability roll covers the whole group. Subdivide the
                # swung step itself so the next step stays exactly on time.
                count = min(hit.ratchets, int(self.period))
                for n in range(1, count):
                    remaining = self.period * n/count
                    if self.external:
                        remaining = int(remaining+.5)  # available MIDI clocks
                    self.rolls.append((remaining, i, hit, notes))
        if self.rolls:
            self.rolls.sort()
        self.monitored.clear()

    def _repeat_due(self, bank):
        while self.rolls and self.left < self.rolls[-1][0]+.5:
            _, i, hit, notes = self.rolls.pop()
            if bank.pad_ready(i) and bank.target != i:
                self._play_hit(bank, i, hit, notes)

    def _play_hit(self, bank, i, hit, notes, *, preview=False):
        if notes:
            for note in notes:
                if not preview and self.monitored and (self.pattern, self.step, i, note.pitch) in self.monitored:
                    continue
                if not preview and self.pending and any(take.note is note for take in self.pending.values()):
                    continue  # Still held live as the pattern wraps.
                primary = notes[-1]
                offset = hit.pitch - (primary.pitch or 0)
                amount = note.amount
                if hit.velocity != primary.velocity:
                    amount = min(127, max(1, round(note.velocity*hit.velocity/primary.velocity)))
                self._sound(bank, i, hit, note, 2**(offset/12), amount, preview)
        elif preview or not self.monitored or (self.pattern, self.step, i, None) not in self.monitored:
            self._sound(bank, i, hit, None, 2**(hit.pitch/12), hit.velocity, preview)

    def _sound(self, bank, i, hit, note, speed, amount, preview):
        # A step always addresses one grid pad, even when it plays two sounds.
        # Keep a recorded bend/velocity but apply B's independent key tuning.
        other = bank.secondary_sound(i)
        if preview:
            # Bound extra work and always admit both halves of a layer pair together.
            used = sum(len(group.voices) for group, _, _ in self.step_preview.values())
            cost = 2 if bank.lengths[i] and other is not None else 1
            if used + cost > bank.key_limit(i):
                return
        step_speed = speed
        if note:
            speed *= note.factor
        if bank.lengths[i]:
            self._sound_layer(bank, i, hit, note, speed, amount, preview)
        if other is not None and bank.target != other:
            if note and note.factor_b is not None:
                speed = step_speed * note.factor_b
            elif note and note.pitch is not None and bank.lengths[i]:
                # Legacy hits only stored A. Preserve their existing tuning.
                root = bank.mapping['root'] + note.pitch
                a, b = bank.pads[i], bank.pads[other]
                # _sound_layer applies each sample's own playback speed.
                speed *= (b.key_speed(note.pitch, root) / b.speed) / (a.key_speed(note.pitch, root) / a.speed)
            if note and bank.lengths[i] and bank.pads[other].velocity != bank.pads[i].velocity:
                amount = note.velocity if bank.pads[other].velocity else 127
            self._sound_layer(bank, other, hit, note, speed, amount, preview)

    def _sound_layer(self, bank, i, hit, note, speed, amount, preview):
        pad = bank.pads[i]
        if hit.balance is not None:
            pad = replace(pad, pan=hit.balance)
        if preview:
            self._preview_layer(bank, i, pad, note, speed * pad.speed, amount)
            return
        bank.choke(i)
        pitch = note.pitch if note else None
        identity = i, pitch
        self.ends.pop(identity, None)
        gated = pad.key_gate if pitch is not None else pad.mode == 'gate'
        retain_gate = gated or not bank.paired(pad_number(i))
        if note and note.length and retain_gate:
            self.ends[identity] = self.elapsed + note.length / UNITS
        speed *= pad.speed
        if pitch is None:
            start, end = bank.bounds(i)
            prior = self.voices.get(i)
            env = Envelope(127, prior[-1] if prior else None)
            self.voices[i] = (start, end, speed, amount, pad, env)
            return
        if note.length and not pad.key_gate and retain_gate:
            pad = replace(pad, mode='gate')
        if i not in self.keys:
            group = Group()
            bank.sequence_guards[i].reset()
        else:
            group = self.keys[i][0]
        if not pad.velocity:
            pad = replace(pad, velocity=True)  # amount already includes velocity-off.
        self.keys[i] = group, pad
        if pad.key_loop and identity not in self.ends:
            # One-shots captured before Key loop was enabled still need an end.
            self.ends[identity] = self.elapsed + 1
        delay = round(note.delay_ms * bank.sample_rate / 1000)
        if delay and identity in self.ends:
            self.ends[identity] += delay * (bank.tempo or 120) / (15 * bank.sample_rate)
        stolen = group.press(i, pad, pitch, speed, amount, '', bank.sample_rate, bank.key_limit(i), delay=delay)
        if stolen is not None:
            bank.key_voice_steals += 1
            self.ends.pop((i, stolen), None)
        if len(self.keys) > 1 or bank.key_group.groups:
            self.limit_keys(bank)

    def _preview_layer(self, bank, i, pad, note, speed, amount):
        """Short, independent voices for the audition. Never touch live note-offs."""
        rate = bank.sample_rate
        frames = rate * 15 / (bank.tempo or 120)
        if note and note.length:
            frames *= min(1., note.length / UNITS)
        duration = max(1, round(min(frames, rate / 4)))
        if i not in self.step_preview:
            guard = copy(bank.key_headroom)
            guard.reset()
            start, end = bank.bounds(i)
            fade = max(4, pad.release) if end-start > duration*speed else pad.release
            cue = replace(pad, key_loop=False, velocity=True, release=min(20, fade))
            self.step_preview[i] = Group(), cue, guard
        group, cue, _ = self.step_preview[i]
        pitch = note.pitch if note else None
        group.press(i, cue, pitch, speed, amount, '', rate, bank.key_limit(i), restart=True)
        group.voices[pitch][3].release_at = duration

    def _release_due(self, bank, tolerance=0.):
        for key, when in tuple(self.ends.items()):
            if when > self.elapsed + tolerance + 1e-10:
                continue
            del self.ends[key]
            i, pitch = key
            if pitch is None:
                if i in self.voices:
                    *_, pad, env = self.voices[i]
                    if pad.release:
                        env.release_at = env.age
                    else:
                        del self.voices[i]
            elif i in self.keys:
                group, pad = self.keys[i]
                group.release(pitch, pad, bank.sample_rate)
                if not group.voices:
                    del self.keys[i]

    def midi(self, bank, source, kind):
        if not self.external or self.source not in (None, source):
            return
        if kind == 'stop':
            self.stop()
        elif kind in ('start', 'continue'):
            self.source = source
            if kind == 'start' or self.step < 0 or self.cue:
                self.start()
            self.click_pos = None
            self.running = True
            self.silent = 0
        elif kind == 'clock' and self.running:
            self.source = source
            self.silent = 0
            if self.step >= 0:
                self.elapsed += 1/6
            if self.ends:
                self._release_due(bank, .5/UNITS)
            if self._cue is not None or self.left <= 0:
                self.advance(bank)
            elif self.rolls:
                self._repeat_due(bank)
            if self.running:
                self.left -= 1

    def render(self, bank, total, stereo, click=None):
        self.key_gain = 1.
        if self.external and self.source is not None:
            self.silent += len(total)
            if self.silent > bank.sample_rate:
                self.stop()
                return
        offset = 0
        step_rate = (bank.tempo or 120)/(15*bank.sample_rate)
        while offset < len(total):
            n = len(total)-offset
            if not self.external:
                if self._cue is not None or self.left < .5:
                    self.advance(bank)
                    if not self.running:
                        return
                if self.rolls:
                    self._repeat_due(bank)
                    if self.rolls:
                        n = min(n, max(1, int(self.left-self.rolls[-1][0]+.5)))
                n = min(n, int(self.left+.5))
                if self.ends:
                    until = (min(self.ends.values())-self.elapsed) / step_rate
                    n = min(n, max(1, round(until)))
                self.left -= n
            if click is not None and self.click_pos is not None:
                tone = bank.clicks[self.accent]
                part = tone[self.click_pos:self.click_pos+n]
                click[offset:offset+len(part)] = part
                self.click_pos += len(part)
                if self.click_pos >= len(tone):
                    self.click_pos = None
            for i, (pos, end, speed, velocity, pad, env) in list(self.voices.items()):
                bank.rendered_pads |= 1 << i
                bank.grid_rests &= ~(1 << i)
                if bank.audible(i):
                    wave = bank.interpolator.render(bank.audio[i, :end], bank.frames[:n], pos, speed, False)
                    env.apply(wave, bank.frames[:len(wave)], pad, bank.sample_rate, (end-pos)/speed)
                    dest = bank.pad_output(i, total)
                    pan(dest[offset:offset+len(wave)], wave, pad, bank.sound_level(i)*velocity/127, stereo)
                else:
                    env.age += n
                    env.transition = env.last = None
                pos += speed*n
                if pos >= end or (env.release_at is not None and
                                  env.age >= env.release_at + round(pad.release*bank.sample_rate/1000)):
                    del self.voices[i]
                    self.ends.pop((i, None), None)
                else:
                    self.voices[i] = (pos, end, speed, velocity, pad, env)
            if self.keys:
                for i, (group, pad) in tuple(self.keys.items()):
                    bank.rendered_pads |= 1 << i
                    bank.grid_rests &= ~(1 << i)
                    guard = bank.sequence_guards[i]
                    dest = bank.pad_output(i, total)[offset:offset+n]
                    if bank._mix_keys(i, dest, stereo, group, guard, pad):
                        self.key_gain = min(self.key_gain, guard.gain)
                    if not group.voices:
                        del self.keys[i]
            if not self.external:
                self.elapsed += n*step_rate
                if self.ends and min(self.ends.values()) <= self.elapsed + .5*step_rate:
                    self._release_due(bank, .5*step_rate)
            offset += n
