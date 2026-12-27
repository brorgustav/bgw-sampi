"""Four bars of independent step data. All mutations run under Bank.lock."""
from collections import deque
from dataclasses import replace
import time
from typing import NamedTuple, Optional
from random import random

from effects import Envelope, pan


class Hit(NamedTuple):
    velocity: int = 127
    chance: int = 100
    pitch: int = 0
    balance: Optional[int] = None


def number(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError('Invalid sequencer setting')
    return value


class Sequencer:
    def __init__(self):
        self.bars = [[{} for _ in range(16)] for _ in range(4)]
        self.edit = self.pattern = self.swing = self.link = 0
        self.chain = ()
        self.mute_groups = [None] * 4
        self.generation = 0
        self.running = self.overdub = self.external = False
        self.source = None
        self.bar_take = None
        self.metronome = False
        self.click_pos = None
        self.step = -1
        self.left = self.period = self.silent = 0
        self.voices = {}
        self.monitored = set()
        # Session-only inverse edits. Never copy samples, voices or transport state.
        self._undo = deque(maxlen=32)
        self._pass = None
        self._swing_move = None

    def snapshot(self, tempo):
        events = [[p, s, i, *hit] for p, bar in enumerate(self.bars)
                  for s, row in enumerate(bar) for i, hit in row.items()]
        data = dict(events=events, swing=self.swing, chain=self.chain,
                    edit=self.edit, bpm=tempo)
        if any(self.mute_groups):
            data['mute_groups'] = [[sorted(pads) for pads in group] if group else None
                                   for group in self.mute_groups]
        return data

    @classmethod
    def load(cls, data):
        seq = cls()
        if data is None:
            return seq, 0
        if not isinstance(data, dict):
            raise ValueError('Invalid sequencer data')
        events, chain = data.get('events'), data.get('chain')
        if not isinstance(events, list) or len(events) > 1024 or not isinstance(chain, list) or len(chain) > 16:
            raise ValueError('Invalid pattern length')
        groups = data.get('mute_groups', [None] * 4)
        if not isinstance(groups, list) or len(groups) != 4:
            raise ValueError('Expected four mute groups')
        for i, group in enumerate(groups):
            if group is None:
                continue
            if (not isinstance(group, list) or len(group) != 2 or
                    any(not isinstance(slots, list) or len(slots) > 16 for slots in group)):
                raise ValueError('Invalid mute group')
            seq.mute_groups[i] = tuple(frozenset(number(slot, 0, 15) for slot in slots)
                                       for slots in group)
        seq.chain = tuple(number(p, 0, 3) for p in chain)
        seq.swing = number(data.get('swing'), 0, 50)
        seq.edit = number(data.get('edit'), 0, 3)
        bpm = data.get('bpm')
        if type(bpm) not in (int, float) or not (bpm == 0 or 30 <= bpm <= 300):
            raise ValueError('Invalid tempo')
        for event in events:
            if not isinstance(event, list) or len(event) != 7:
                raise ValueError('Invalid step')
            p, s, i, v, chance, pitch, balance = event
            row = seq.bars[number(p, 0, 3)][number(s, 0, 15)]
            if number(i, 0, 15) in row:
                raise ValueError('Duplicate step')
            row[i] = Hit(number(v, 1, 127), number(chance, 0, 100),
                         number(pitch, -127, 127),
                         None if balance is None else number(balance, -100, 100))
        return seq, bpm

    def _remember(self, kind, before):
        self._pass = self._swing_move = None
        self._undo.append((kind, before))

    def set_hit(self, bank, pattern, step, slot, hit, *, recording=False):
        row = self.bars[pattern][step]
        old = row.get(slot)
        if old == hit or bank.readonly:
            return
        position = (pattern, step, slot)
        if recording:
            # One inverse per touched cell for the entire overdub, even across
            # multiple loops, chains, channels and controller sources.
            if self._pass is None:
                changes = {}
                self._remember('overdub', changes)
                self._pass = changes
            self._pass.setdefault(position, old)
            if self._pass[position] == hit:
                del self._pass[position]
                if not self._pass:
                    self._undo.pop()
                    self._pass = None
        else:
            self._remember('step', {position: old})
        if hit is None:
            del row[slot]
        else:
            row[slot] = hit
        bank.version += 1

    def toggle_hit(self, bank, step, slot):
        hit = None if slot in self.bars[self.edit][step] else Hit()
        self.set_hit(bank, self.edit, step, slot, hit)

    def set_chain(self, bank, chain):
        if not bank.readonly and chain != self.chain:
            self._remember('chain', self.chain)
            self.chain = chain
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
        if bank.readonly:
            return 'Read-only bank'
        if not self._undo:
            return 'SQ nothing to undo'
        self._pass = self._swing_move = None
        kind, before = self._undo.pop()
        if kind == 'chain':
            self.chain = before
        elif kind == 'swing':
            self.swing = before
        else:
            for (pattern, step, slot), hit in before.items():
                row = self.bars[pattern][step]
                if hit is None:
                    row.pop(slot, None)
                else:
                    row[slot] = hit
        bank.version += 1
        return 'SQ undid ' + kind

    def record(self, enabled):
        if enabled and not self.running:
            self.start()
        if enabled != self.overdub:
            self._pass = None
            self.overdub = enabled

    def stop(self):
        self._pass = None
        self.bar_take = None
        self.running = self.overdub = False
        self.voices.clear()
        self.monitored.clear()
        self.source = None

    def start(self):
        self._pass = None
        self.generation += 1
        self.click_pos = None
        self.running = True
        self.step = -1
        self.left = self.period = self.silent = self.link = 0
        self.voices.clear()
        self.monitored.clear()
        self.pattern = self.chain[0] if self.chain else self.edit

    def next_bar(self):
        if not self.chain:
            return self.edit
        return self.chain[(self.link+1) % len(self.chain)]

    def capture(self, bank, slot, velocity, pitch=0):
        if not (self.running and self.overdub) or bank.readonly or not bank.lengths[slot] or bank.target == slot:
            return
        # Round to the closest swung sixteenth, including the next bar.
        s = self.step
        if s < 0 or self.left * 2 <= self.period:
            s += 1
            self.monitored.add(slot)
        p = self.next_bar() if s == 16 else self.pattern
        row = self.bars[p][s % 16]
        hit = row.get(slot, Hit())._replace(velocity=velocity, pitch=pitch)
        self.set_hit(bank, p, s % 16, slot, hit, recording=True)

    def advance(self, bank):
        if self.step == 15:
            self.pattern = self.next_bar()
            if self.chain:
                self.link = (self.link+1) % len(self.chain)
        self.step = (self.step+1) % 16
        if self.step == 0 and self.bar_take:
            slot, length, counting = self.bar_take
            if counting:
                self.bar_take = (slot, length, False)
            else:
                self.bar_take = None
                if not bank.recording and not bank.input_offline and not bank.lengths[slot]:
                    bank.available = 0
                    bank.record(slot, ('bar-take', length))
                    if bank.armed:
                        bank._begin_take()
                    bank.take_threshold = 0
        if (self.metronome or self.bar_take) and self.step % 4 == 0:
            self.click_pos = 0
            self.accent = self.step == 0
        for i, hit in self.bars[self.pattern][self.step].items():
            if i in self.monitored or not bank.lengths[i] or i == bank.target or (hit.chance < 100 and random()*100 >= hit.chance):
                continue
            bank.choke(i)
            pad = bank.pads[i]
            if hit.balance is not None:
                pad = replace(pad, pan=hit.balance)
            start, end = bank.bounds(i)
            prior = self.voices.get(i)
            env = Envelope(127, prior[-1] if prior else None)
            self.voices[i] = (start, end, pad.speed * 2**(hit.pitch/12), hit.velocity, pad, env)
        self.monitored.clear()
        sign = -1 if self.step % 2 else 1
        if self.external:
            self.period = 6 + sign * round(6*self.swing/100)
        else:
            self.period = max(1, bank.sample_rate * 15 / (bank.tempo or 120) * (1 + sign*self.swing/100))
        self.left += self.period

    def midi(self, bank, source, kind):
        if not self.external or self.source not in (None, source):
            return
        if kind == 'stop':
            self.stop()
        elif kind in ('start', 'continue'):
            self.source = source
            if kind == 'start' or self.step < 0:
                self.start()
            self.click_pos = None
            self.running = True
            self.silent = 0
        elif kind == 'clock' and self.running:
            self.source = source
            self.silent = 0
            if self.left <= 0:
                self.advance(bank)
            self.left -= 1

    def render(self, bank, total, stereo, click=None):
        if self.external and self.source is not None:
            self.silent += len(total)
            if self.silent > bank.sample_rate:
                self.stop()
                return
        offset = 0
        while offset < len(total):
            n = len(total)-offset
            if not self.external:
                if self.left < .5:
                    self.advance(bank)
                n = min(n, int(self.left+.5))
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
                    pan(dest[offset:offset+len(wave)], wave, pad, bank.levels[i]*velocity/127, stereo)
                pos += speed*n
                if pos >= end:
                    del self.voices[i]
                else:
                    self.voices[i] = (pos, end, speed, velocity, pad, env)
            offset += n
