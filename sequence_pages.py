"""Step locks and live song arrangement for all Sampi displays."""
from control_page import Page
from sequencer import Section, SONG_MODES, MAX_SECTIONS, MAX_REPEATS, MAX_RATCHETS
import sequence_controls as transport


class Step(Page):
    kind = 'step_locks'
    fields = (('chance', 0, 100, 5), ('ratchets', 1, MAX_RATCHETS, 1),
              ('velocity', 1, 127, 1), ('pitch', -127, 127, 1), ('balance', -100, 100, 5))

    def __init__(self, bank, slot, step):
        super().__init__(bank)
        self.slot = slot
        self.step = step
        self.pattern = bank.seq.edit

    def hit(self):
        return self.origin.bars[self.pattern][self.step].get(self.slot)

    def rows(self):
        with self.b.lock:
            hit = self.hit()
            title = f'P{self.pattern+1} Pad {self.slot+1:02}'
            rows = [f'Step {self.step+1:02}', 'Hit   ' + ('On' if hit else 'Off')]
            if hit:
                rows.extend((f'Chance    {hit.chance}%', f'Ratchets  x{hit.ratchets}',
                             f'Velocity  {hit.velocity}', f'Pitch     {hit.pitch:+}',
                             'Pan       ' + ('Pad' if hit.balance is None else str(hit.balance))))
            return title, rows

    def select(self):
        with self.b.lock:
            if self.index and self.b.readonly:
                raise ValueError('Read-only project')
            if self.index == 1:
                if self.origin.edit != self.pattern:
                    raise ValueError('Pattern changed')
                self.origin.toggle_hit(self.b, self.step, self.slot)
            else:
                self.editing = True

    def adjust(self, delta, raw=None):
        with self.b.lock:
            q = self.origin
            if self.index == 0:
                self.step = self.value(self.step, 0, q.lengths[self.pattern]-1, delta, raw)
                return
            hit = self.hit()
            if hit is None:
                self.index, self.editing = 1, False
                return
            key, low, high, step = self.fields[self.index-2]
            current = getattr(hit, key)
            if current is None:
                current = self.b.pads[self.slot].pan
            value = self.value(current, low, high, delta*step, raw)
            q.set_hit(self.b, self.pattern, self.step, self.slot, hit._replace(**{key: value}))


class Song(Page):
    kind = 'song'
    first = 3

    def __init__(self, bank):
        super().__init__(bank)
        self.part = None

    def rows(self):
        with self.b.lock:
            q = self.origin
            if self.part is not None and self.part >= len(q.song):
                self.part, self.editing, self.index = None, False, 0
            if self.part is not None:
                s = q.song[self.part]
                mix = ('Keep', 'G1', 'G2', 'G3', 'G4', 'Clear')[s.mix]
                if 1 <= s.mix <= 4 and q.mute_groups[s.mix-1] is None:
                    mix += ' empty'
                return f'Section {self.part+1:02}', [f'Pattern    {s.pattern+1}', f'Repeats   x{s.repeats}',
                   f'Mix   {mix}', 'Move earlier', 'Move later', 'Duplicate', 'Delete section']
            title = 'Song arranger'
            if q.playlist:
                title = f'Song {q.link+1}/{len(q.playlist)} x{q.repeat+1}'
            rows = [f'Mode   {q.song_mode}', 'Stop' if q.running else 'Start',
                    f'Add pattern {q.edit+1}']
            for n, s in enumerate(q.song):
                playing = q.playlist and q.link == n and q.song == q.playlist
                mix = ('-', 'G1', 'G2', 'G3', 'G4', 'Clear')[s.mix]
                rows.append(f'{"*" if playing else " "}{n+1:02} P{s.pattern+1} x{s.repeats} {mix}')
            return title, [*rows, 'Undo SQ', 'Redo SQ']

    def back(self):
        if self.part is None:
            return ''
        self.index = self.first+self.part
        self.part = None

    def apply(self, song, mode):
        self.origin.set_song(self.b, song, mode)
        if self.origin.running:
            self.say('Next start')

    def select(self):
        with self.b.lock:
            q, j = self.origin, self.index
            parts = list(q.song)
            if self.part is None:
                if j == 1:
                    self.say(transport.perform(self.b, transport.PLAY))
                    return
                if self.b.readonly and (j < self.first or j >= self.first+len(parts)):
                    raise ValueError('Read-only project')
                if j == 0:
                    if not parts:
                        raise ValueError('Add a pattern')
                    self.editing = True
                elif j == 2:
                    if len(parts) >= MAX_SECTIONS:
                        raise ValueError('Song full')
                    parts.append(Section(q.edit))
                    self.apply(parts, q.song_mode if q.song else 'Loop')
                    self.part, self.index = len(parts)-1, 0
                elif j < self.first+len(parts):
                    self.part, self.index = j-self.first, 0
                else:
                    redo = j > self.first+len(parts)
                    self.say(q.redo(self.b) if redo else q.undo(self.b))
                    self.index = self.first+len(q.song)+int(redo)
                return
            if self.b.readonly:
                raise ValueError('Read-only project')
            n = self.part
            if j < 3:
                self.editing = True
            elif j in (3, 4):
                to = n+(1 if j == 4 else -1)
                if 0 <= to < len(parts):
                    parts.insert(to, parts.pop(n))
                    self.apply(parts, q.song_mode)
                    self.part = to
            elif j == 5:
                if len(parts) >= MAX_SECTIONS:
                    raise ValueError('Song full')
                parts.insert(n+1, parts[n])
                self.apply(parts, q.song_mode)
                self.part, self.index = n+1, 0
            else:
                parts.pop(n)
                self.apply(parts, q.song_mode)
                self.back()
                self.index = min(self.index, self.first-1+len(parts))

    def adjust(self, delta, raw=None):
        with self.b.lock:
            q = self.origin
            if self.part is None:
                at = self.value(SONG_MODES.index(q.song_mode), 0, len(SONG_MODES)-1, delta, raw)
                self.apply(q.song, SONG_MODES[at])
            elif self.part < len(q.song):
                parts = list(q.song)
                s = parts[self.part]
                low, high = ((0, 3), (1, MAX_REPEATS), (0, 5))[self.index]
                value = self.value(s[self.index], low, high, delta, raw)
                parts[self.part] = s._replace(**{s._fields[self.index]: value})
                self.apply(parts, q.song_mode)
