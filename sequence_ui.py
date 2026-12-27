"""Nonblocking 16-step grid."""
import curses
import time
from sequencer import Hit

FIELDS = {'v': ('velocity', 1, 127, 5), 'c': ('chance', 0, 100, 5),
          'p': ('pitch', -127, 127, 1), 'b': ('balance', -100, 100, 10)}


class Editor:
    def __init__(self):
        self.lane = self.step = 0
        self.back = False
        self.bars = 1

    def key(self, c, key):
        b = c.bank
        with b.lock:
            q = b.seq
            if self.back:
                if key in ('Enter', chr(10), chr(13), curses.KEY_ENTER, ';', 'q', 'Q', chr(27)):
                    self.back = False
                    key = chr(27)
                elif key in (curses.KEY_DOWN, curses.KEY_UP):
                    self.lane = 0 if key == curses.KEY_DOWN else 15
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
                self.step = (self.step + (1 if key == curses.KEY_RIGHT else -1)) % 16
            elif key in (curses.KEY_UP, curses.KEY_DOWN):
                lane = self.lane + (1 if key == curses.KEY_DOWN else -1)
                if 0 <= lane < 16:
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
                if q.external or b.input_offline or b.readonly or b.recording or b.lengths[self.lane]:
                    return c.say('Choose an empty lane, internal clock and available input')
                if length > b.audio.shape[1]:
                    return c.say('Increase recording capacity or choose fewer bars')
                if not q.running:
                    q.start()
                q.bar_take = (self.lane, length, True)
            elif key == ' ':
                q.stop() if q.running else q.start()
            elif key in ('g', 'G'):
                q.metronome = not q.metronome
                q.click_pos = None
            elif key in ('m', 'M'):
                q.stop()
                q.external = not q.external
                b.taps.clear()
            elif key in ('k', 'K'):
                return c.command('k')
            elif b.readonly:
                if key in ('[', ']'):
                    q.edit = (q.edit + (1 if key == ']' else -1)) % 4
            elif key in ('t', 'T'):
                if not q.external:
                    b.tap()
            elif key in ('r', 'R'):
                if not q.running:
                    q.start()
                q.overdub = not q.overdub
            else:
                row = q.bars[q.edit][self.step]
                i = self.lane
                if key in ('Enter', '\r', '\n', curses.KEY_ENTER):
                    if i in row:
                        del row[i]
                    else:
                        row[i] = Hit()
                elif key in ('[', ']'):
                    q.edit = (q.edit + (1 if key == ']' else -1)) % 4
                elif key in ('a', 'A') and len(q.chain) < 16:
                    q.chain += (q.edit,)
                elif key in (chr(127), chr(8), curses.KEY_BACKSPACE):
                    q.chain = q.chain[:-1]
                elif key in ('-', '=', '+') and not any(b.looping):
                    b.tempo = max(30, min(300, (b.tempo or 120)+(1 if key != '-' else -1)))
                    b.taps.clear()
                elif key in ('s', 'S'):
                    q.swing = max(0, min(50, q.swing+(5 if key == 'S' else -5)))
                elif isinstance(key, str) and key.lower() in FIELDS and i in row:
                    field, low, high, delta = FIELDS[key.lower()]
                    value = getattr(row[i], field)
                    if value is None:
                        value = b.pads[i].pan
                    value += delta if key.isupper() else -delta
                    row[i] = row[i]._replace(**{field: max(low, min(high, value))})
                else:
                    return
                b.version += 1

    def draw(self, c, line, height, width):
        b = c.bank
        with b.lock:
            q = b.seq
            bar = [row.copy() for row in q.bars[q.edit]]
            state = 'REC' if q.overdub else 'PLAY' if q.running else 'STOP'
            clock = 'MIDI' if q.external else f'{b.tempo or 120:g} BPM'
            chain = ''.join(str(p+1) for p in q.chain) or '-'
            head = f'SQ {q.edit+1}  {state}  G Click {"ON" if q.metronome else "off"}  {clock}  Swing {q.swing}%  Chain {chain}'
            play = q.step if q.running and q.edit == q.pattern else -1
            name = b.pads[self.lane].name
        compact = width < 64 or height < 12
        if compact:
            head = f'SQ {q.edit+1}  {state}  {clock}'
        line(0, 0, head, curses.A_BOLD)
        line(1, 0, '   01 02 03 04 | 05 06 07 08 | 09 10 11 12 | 13 14 15 16' if width >= 62 else '   1... 5... 9... 13..')
        count = min(16, max(1, height-(6 if compact else 7)))
        first = max(0, min(16-count, self.lane-count//2))
        for y in range(count):
            i = first+y
            line(y+2, 0, f'{i+1:02}', curses.A_BOLD if i == self.lane else 0)
            for x, row in enumerate(bar):
                attr = curses.A_REVERSE if not self.back and (i, x) == (self.lane, self.step) else 0
                line(y+2, 3+x*3+(x//4)*2 if width >= 62 else x+3+x//4, ('X' if i in row else '|') if play == x else ('o' if i in row else '.'), attr)
        hit = bar[self.step].get(self.lane)
        detail = f'Vel {hit.velocity}  Chance {hit.chance}%  Pitch {hit.pitch:+}  Pan {hit.balance}' if hit else 'Empty'
        if compact:
            position = f'{self.lane+1:02}/{self.step+1:02}'
            label = f'Vel {hit.velocity}' if hit else 'Empty'
            line(count+2, 0, f'{position} {label}  {name}')
            status = 'Count-in armed' if q.bar_take else c.notice if c.until > time.monotonic() else (
                f'G Click {"on" if q.metronome else "off"}')
            line(count+3, 0, status)
            line(count+4, 0, 'Enter Hit    Space Play')
            line(count+5, 0, 'Enter Back' if self.back else 'H Help       Esc Back',
                 curses.A_REVERSE if self.back else 0)
            return
        line(count+2, 0, f'{self.lane+1:02}/{self.step+1:02} {detail}  {name}')
        line(count+3, 0, 'Back  |  Enter to return' if self.back else 'Arrows move  Enter hit  Space play  G click  H help', curses.A_REVERSE if self.back else 0)
        line(count+4, 0, '[] pattern  A append  Backspace pop  +/- tempo  T tap  M clock')
        line(count+5, 0, f'N length {str(self.bars) + " bars" if self.bars else "manual"}  Y count-in/record  ' + ('Count-in armed' if q.bar_take else c.notice if c.until else 'K save'))
