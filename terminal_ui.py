"""SSH-friendly controls. Terminal key releases are not portable."""
from concurrent.futures import ThreadPoolExecutor
import curses
import time

from audio_settings import adjust
from bank import NOTE_BASE, LOOP_BASE
import storage


ARROWS = {curses.KEY_UP: (-1, 0), curses.KEY_DOWN: (1, 0),
          curses.KEY_LEFT: (0, -1), curses.KEY_RIGHT: (0, 1)}


class Controls:
    def __init__(self, bank, gain):
        self.bank = bank
        self.selected = 0
        self.gain = gain
        self.mode = ''
        self.saved = bank.version
        self.notice = ''
        self.until = 0

    def say(self, text):
        self.notice = text
        self.until = time.monotonic() + 2

    def press(self, key):
        bank = self.bank
        if key in ARROWS:
            self.mode = ''
            self.until = 0
            row, col = divmod(self.selected, 4)
            dy, dx = ARROWS[key]
            self.selected = 4 * max(0, min(3, row+dy)) + max(0, min(3, col+dx))
            return
        key = key.lower()
        prior, self.mode = self.mode, ''
        self.until = 0
        if key == 'q':
            if bank.version == self.saved or prior == 'quit':
                return 'quit'
            self.mode = 'quit'
        elif key == '\x1b':
            bank.stop()
        elif key == 'r':
            with bank.lock:
                if bank.readonly:
                    self.say('Read-only bank')
                elif bank.owner == 'terminal':
                    bank.release('terminal')
                elif bank.recording:
                    self.say('Release the recording control first')
                else:
                    bank.record(self.selected, 'terminal')
        elif key == 'l':
            if not bank.toggle_loop(self.selected):
                self.say('Choose a recorded slot')
        elif key in ('p', ' '):
            bank.play(self.selected)
        elif key == 's':
            with bank.lock:
                if bank.target == self.selected:
                    if bank.owner == 'terminal':
                        bank.release('terminal')
                    else:
                        self.say('Release the recording control first')
                else:
                    bank._remove_loop(self.selected)
                    bank.positions[self.selected] = bank.lengths[self.selected]
        elif key == 't':
            if not bank.set_sync(not bank.sync):
                self.say('Stop loops before switching sync')
        elif key in ('+', '=', '-'):
            try:
                self.gain.level = adjust('-' if key == '-' else '+')
            except OSError as error:
                self.say(str(error))
        elif key in ('u', 'i'):
            if not bank.restore(raw=key == 'i'):
                self.say('Nothing to restore')
        elif key == 'k' and not bank.readonly:
            if bank.recording:
                self.say('Finish recording before saving')
            else:
                return 'save'

    def snapshot(self):
        b = self.bank
        with b.lock:
            pads = []
            for i, size in enumerate(b.lengths):
                state = 'READY' if size else 'EMPTY'
                if i == b.target:
                    state = 'REC'
                elif b.looping[i]:
                    state = 'WAIT' if b.starts[i] is not None and b.starts[i] > b.clock else 'LOOP'
                elif b.positions[i] < size:
                    state = 'PLAY'
                pads.append((state, size))
            return pads, self.selected, b.sync, b.clock, b.cycle, b.pedal, b.peak, b.version


def draw(win, controls, rate, glitches, midi, saving):
    pads, selected, sync, clock, cycle, pedal, peak, version = controls.snapshot()
    height, width = win.getmaxyx()
    win.erase()

    def line(y, x, text, attr=0):
        if y < height and x < width-1:
            try:
                win.addnstr(y, x, text, width-x-1, attr)
            except curses.error:
                pass  # A resize can race with drawing.

    if width < 60 or height < 16:
        line(0, 0, 'Resize to 60x16 or larger. Q quits.')
        win.refresh()
        return
    cell = min(19, (width-1)//4)
    title = 'LIVE'
    if controls.bank.readonly:
        title = 'DEMO' if controls.bank.names else 'PLAY ONLY'
    dirty = 'SAVING' if saving else 'UNSAVED' if version != controls.saved else ''
    line(0, 0, f'Sampi  {title}    Vol {controls.gain.level:3}%    Sync {"ON" if sync else "OFF"}    {dirty}', curses.A_BOLD)
    line(1, 0, f'MIDI {"[CC64] " if pedal else ""}{midi or "off"}')
    if cycle:
        fill = 24 * (clock % cycle) // cycle
        line(2, 0, f'Cycle [{"#"*fill}{"."*(24-fill)}] {cycle/rate:.2f}s')
    else:
        line(2, 0, f'Input [{"#" * min(24, peak*24//32768):24}]  Warnings {sum(glitches)}')
    for i, (state, size) in enumerate(pads):
        y, x = 4+2*(i//4), cell*(i%4)
        attr = curses.A_REVERSE if state in ('REC','PLAY','LOOP','WAIT') else 0
        mark = f'[{i+1:02}]' if i == selected else f' {i+1:02} '
        line(y, x, f'{mark} {state:5} {NOTE_BASE+i:2}', attr | (curses.A_BOLD if i == selected else 0))
        desc = controls.bank.names[i] if controls.bank.names else f'{size/rate:.2f}s'
        line(y+1, x, '   '+desc, curses.A_DIM)
    info = f'Slot {selected+1:02}  |  MIDI {NOTE_BASE+selected} play / {LOOP_BASE+selected} loop'
    if any(state == 'REC' for state, _ in pads):
        info += '  |  Recording'
    if controls.until > time.monotonic():
        info = controls.notice
    if controls.mode == 'quit':
        info = 'Unsaved audio - Q again discards it, K saves'
    line(12, 0, info, curses.A_BOLD)
    line(13, 0, 'Arrows select | P/Space play | S stop | L loop | T sync')
    if not controls.bank.readonly:
        line(14, 0, 'R record/finish | K save | U undo | I raw')
    line(15, 0, '+/- volume | Esc stop all | Q quit')
    win.refresh()


def run(bank, rate, active, glitches, project, gain, midi):
    controls = Controls(bank, gain)

    def session(win):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        if hasattr(curses, 'set_escdelay'):
            curses.set_escdelay(25)
        win.keypad(True)
        win.timeout(50)
        pending = None
        with ThreadPoolExecutor(max_workers=1) as worker:
            while active():
                if pending and pending.done():
                    try:
                        controls.saved = pending.result()
                        controls.say('Saved')
                    except Exception as error:
                        controls.say(f'Save failed: {error}')
                    pending = None
                draw(win, controls, rate, glitches, midi, pending is not None)
                code = win.getch()
                if code not in ARROWS and not 0 <= code < 128:
                    continue
                action = controls.press(code if code in ARROWS else chr(code))
                if action == 'quit':
                    if pending:
                        controls.say('Waiting for save')
                    else:
                        return
                elif action == 'save' and not pending:
                    pending = worker.submit(storage.save, bank, rate, project)
            raise RuntimeError('Audio stream stopped')

    curses.wrapper(session)
