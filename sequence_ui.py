"""Nonblocking pattern editor with sixteen steps per page."""
import curses
import time
import sequence_controls as sq
from sequence_pages import Song, Step
from sequence_notes import PAGE, MAX_STEPS

FIELDS = {'v': ('velocity', 1, 127, 5), 'c': ('chance', 0, 100, 5),
          'p': ('pitch', -127, 127, 1), 'b': ('balance', -100, 100, 10)}


class Editor:
    def __init__(self):
        self.lane = self.step = 0
        self.back = False
        self.bars = 1
        self.page = None
        self.record_press = None
        self.keys = {name: default for name, (_, default) in sq.EDITOR.items()}

    def sync_cursor(self, q):
        self.step = q.cursor

    def key(self, c, key):
        b = c.bank
        with b.lock:
            q = b.seq
            self.sync_cursor(q)
            if self.page:
                page = self.page
                result = page.press(key)
                if result is not None:
                    if isinstance(page, Step) and q is page.origin and q.edit == page.pattern:
                        q.cursor = min(page.step, q.length-1)
                        self.sync_cursor(q)
                    page.close()
                    self.page = None
                    if result:
                        c.say(result)
                return
            if key == '/':
                self.page = Song(b)
                return
            if key == chr(9):
                self.page = Step(b, self.lane, self.step)
                return
            if key == chr(25):
                result = q.redo(b)
                self.sync_cursor(q)
                return c.say(result)
            recorded, self.record_press = self.record_press, None
            if isinstance(key, str):
                symbol = 'Space' if key == ' ' else key.upper()
                for name, binding in self.keys.items():
                    if symbol == binding:
                        action = sq.EDITOR[name][0]
                        # In this editor R starts overdub itself. A simultaneous
                        # Space must not immediately stop the new pass.
                        if (action == sq.PLAY and recorded is not None and q.overdub
                                and time.monotonic() - recorded <= b.record_button.CHORD_SECONDS):
                            return c.say('SQ recording')
                        if action == sq.RECORD:
                            self.record_press = time.monotonic()
                        result = sq.perform(b, action)
                        self.sync_cursor(q)
                        return c.say(result)
            if self.back:
                if key in ('Enter', chr(10), chr(13), curses.KEY_ENTER, curses.KEY_RIGHT,
                           curses.KEY_LEFT, ';', 'q', 'Q', chr(27)):
                    self.back = False
                    key = chr(27)
                elif key in (curses.KEY_DOWN, curses.KEY_UP):
                    self.lane = 0 if key == curses.KEY_DOWN else b.slot_count-1
                    self.back = False
                    return
                else:
                    return
            if key in ('h', 'H'):
                c.help_return = 'seq'
                c.help_page = list(__import__('grid_keys').HELP).index('Sequencer (;)')
                c.help_top = 0
                c.mode = 'help'
            elif key in (';', 'q', 'Q', chr(27)):
                c.mode = ''
                if c.menu.parent:
                    c.menu.resume(c)
            elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                q.cursor += 1 if key == curses.KEY_RIGHT else -1
                self.sync_cursor(q)
            elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE, '<', '>'):
                q.page += 1 if key in (curses.KEY_NPAGE, '>') else -1
                self.sync_cursor(q)
            elif key in (',', '.'):
                if b.readonly:
                    return c.say('Read-only project')
                q.set_length(b, min(MAX_STEPS, max(PAGE, q.length + (PAGE if key == '.' else -PAGE))))
                self.sync_cursor(q)
                c.say(f'P{q.edit+1} {q.length} steps  Page {q.page+1}/{q.length//PAGE}')
            elif key in ('[', ']'):
                q.edit = (q.edit + (1 if key == ']' else -1)) % 4
                self.sync_cursor(q)
                if not b.readonly:
                    b.version += 1
            elif key in (curses.KEY_UP, curses.KEY_DOWN):
                lane = self.lane + (1 if key == curses.KEY_DOWN else -1)
                if 0 <= lane < b.slot_count:
                    self.lane = lane
                else:
                    self.back = True
            elif key in ('n', 'N'):
                self.bars = {1:2, 2:4, 4:8, 8:0, 0:1}[self.bars]
            elif key in ('y', 'Y'):
                if isinstance(b.owner, tuple) and b.owner[0] == 'bar-take':
                    b.release(b.owner)
                    return c.say('Take finished')
                if q.bar_take:
                    q.bar_take = None
                    return c.say('Count-in cancelled')
                length = round(b.sample_rate * 240 * self.bars / (b.tempo or 120)) if self.bars else b.audio.shape[1]
                if b.input_offline or b.readonly:
                    return c.say(b.no_record_input())
                if q.external or b.recording or b.lengths[b.sound_slot(self.lane)]:
                    return c.say('Choose an empty lane, internal clock and available input')
                if length > b.audio.shape[1]:
                    return c.say('Increase recording capacity or choose fewer bars')
                if not q.running:
                    q.start()
                q.bar_take = (self.lane, length, True)
            elif key in ('m', 'M'):
                q.stop()
                q.external = not q.external
                b.taps.clear()
            elif key in ('k', 'K'):
                return c.command('k')
            elif b.readonly:
                return
            elif key in ('t', 'T'):
                if not q.external:
                    b.tap()
            else:
                row = q.bars[q.edit][self.step]
                i = self.lane
                if key in ('Enter', '\r', '\n', curses.KEY_ENTER):
                    q.toggle_hit(b, self.step, i)
                elif key == '*':
                    if i not in row:
                        return c.say('Enter to add a hit first')
                    count = row[i].ratchets % 4 + 1
                    q.set_hit(b, q.edit, self.step, i, row[i]._replace(ratchets=count))
                    c.say(f'Ratchets x{count}')
                elif key in ('a', 'A') and len(q.chain) < 16:
                    q.set_chain(b, q.chain + (q.edit,))
                elif key in (chr(127), chr(8), curses.KEY_BACKSPACE):
                    q.set_chain(b, q.chain[:-1])
                elif key in ('-', '=', '+') and not any(b.looping):
                    tempo = max(30, min(300, (b.tempo or 120)+(1 if key != '-' else -1)))
                    if b.tempo != tempo:
                        b.remember_bank('Tempo', b.tempo, merge='tempo')
                        b.tempo = tempo
                        b.version += 1
                    b.taps.clear()
                elif key in ('s', 'S'):
                    q.set_swing(b, max(0, min(50, q.swing+(5 if key == 'S' else -5))))
                elif isinstance(key, str) and key.lower() in FIELDS and i in row:
                    field, low, high, delta = FIELDS[key.lower()]
                    value = getattr(row[i], field)
                    if value is None:
                        value = b.pads[i].pan
                    value += delta if key.isupper() else -delta
                    hit = row[i]._replace(**{field: max(low, min(high, value))})
                    q.set_hit(b, q.edit, self.step, i, hit)
                    if field == 'chance':
                        c.say(f'Chance {hit.chance}%')

    def draw(self, c, line, height, width):
        b = c.bank
        if self.page:
            return self.page.draw(line, height, width)
        play_key, record_key = self.keys['seq_key_play'], self.keys['seq_key_record']
        undo_key, click_key = self.keys['seq_key_undo'], self.keys['seq_key_click']
        message = c.notice if c.until > time.monotonic() else ''
        with b.lock:
            q = b.seq
            self.sync_cursor(q)
            base = q.page*PAGE
            page = f'{q.page+1}/{q.length//PAGE}'
            bar = [row.copy() for row in q.bars[q.edit][base:base+PAGE]]
            state = 'REC' if q.overdub else 'PLAY' if q.running else 'STOP'
            if cue := q.cue:
                state = f'CUE {cue[0]+1}:{cue[1]+1:02}'
            clock = 'MIDI' if q.external else f'{b.tempo or 120:g} BPM'
            chain = ''.join(str(p+1) for p in q.chain) or '-'
            play = q.step-base if q.running and q.edit == q.pattern else -1
            if q.running and q.step >= 0 and not 0 <= play < PAGE:
                state += f' {q.pattern+1}:{q.step+1:02}'
            head = f'SQ {q.edit+1}  Page {page}  {state}  {clock}  {click_key} Click {"ON" if q.metronome else "off"}  Swing {q.swing}%  Chain {chain}'
            if q.playlist:
                head = f'Song {q.link+1}/{len(q.playlist)} x{q.repeat+1}  P{q.pattern+1}  {state}  {clock}  Editing P{q.edit+1} {page}'
            elif q.song_mode != 'Off':
                head = 'Song ' + q.song_mode + '  ' + head
            name = b.pads[self.lane].name
            recorded = q.notes.get((q.edit, self.step, self.lane), ())
        compact = width < 64 or height < 12
        if compact:
            head = f'P{q.edit+1} {page} {state} {clock}'
            if len(head) >= width:
                head = head.removesuffix(' BPM')
        line(0, 0, head, curses.A_BOLD)
        if width >= 62:
            labels = ' | '.join(' '.join(f'{base+j+1:02}' for j in range(k,k+4)) for k in range(0,PAGE,4))
        else:
            labels = ' '.join(f'{base+j+1:02}..' for j in range(0,PAGE,4))
        line(1, 0, '   ' + labels)
        count = min(b.slot_count, max(1, height-(6 if compact else 7)))
        first = max(0, min(b.slot_count-count, self.lane-count//2))
        for y in range(count):
            i = first+y
            line(y+2, 0, f'{i+1:02}', curses.A_BOLD if i == self.lane else 0)
            for x, row in enumerate(bar):
                attr = curses.A_REVERSE if not self.back and (i, base+x) == (self.lane, self.step) else 0
                hit = row.get(i)
                mark = ('.' if not hit else str(hit.ratchets) if hit.ratchets > 1
                        else '?' if hit.chance < 100 else 'o')
                line(y+2, 3+x*3+(x//4)*2 if width >= 62 else x+3+x//4,
                     ('X' if hit else '|') if play == x else mark, attr)
        hit = bar[self.step-base].get(self.lane)
        detail = 'Empty'
        if hit:
            balance = 'pad' if hit.balance is None else hit.balance
            detail = f'Vel {hit.velocity}  Chance {hit.chance}%  x{hit.ratchets}  Pitch {hit.pitch:+}  Pan {balance}'
        summary = ''
        if len(recorded) > 1:
            summary = f'{len(recorded)} notes'
        elif recorded and recorded[0].length:
            from sequence_notes import UNITS
            summary = f'Gate {recorded[0].length/UNITS:.2f} steps'
        if summary:
            detail = summary + '  ' + detail
        if compact:
            position = f'{self.lane+1:02}/{self.step+1:02}'
            label = (f'{hit.chance}% x{hit.ratchets}' if hit and (hit.ratchets > 1 or hit.chance < 100)
                     else summary or (f'Vel {hit.velocity}' if hit else 'Empty'))
            line(count+2, 0, f'{position} {label}  {name}')
            status = 'Count-in armed' if q.bar_take else message or f'{record_key} Rec  {undo_key} Undo  {click_key} Click'
            line(count+3, 0, status)
            line(count+4, 0, f'Enter Hit    {play_key} Play')
            line(count+5, 0, 'Enter Back' if self.back else 'H Help       Esc Back',
                 curses.A_REVERSE if self.back else 0)
            return
        line(count+2, 0, f'{self.lane+1:02}/{self.step+1:02} {detail}  {name}')
        line(count+3, 0, 'Back  |  Enter to return' if self.back else f'Enter hit  {play_key} play/stop  {record_key} record  {undo_key} undo  H help', curses.A_REVERSE if self.back else 0)
        line(count+4, 0, '[] pattern  ,/. length  <> page  Tab Step  / Song  * Ratchets')
        take = 'manual' if not self.bars else '1 bar' if self.bars == 1 else f'{self.bars} bars'
        line(count+5, 0, f'N take {take}  Y count-in/record  ' + ('Count-in armed' if q.bar_take else message or 'K save'))
