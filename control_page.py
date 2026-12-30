"""Small nonblocking editors shared by the terminal and four-button displays."""
import curses
import time
from ui_errors import ERRORS, explain


class Page:
    kind = 'page'

    def __init__(self, bank):
        self.b = bank
        self.origin = bank.seq
        self.index = 0
        self.editing = False
        self.message = ''
        self.until = 0

    def close(self):
        pass

    def back(self):
        return ''

    def say(self, message):
        self.message = message
        self.until = time.monotonic()+2

    def screen(self):
        if self.origin is not self.b.seq:
            return 'Project changed', ('Back',), 0, 'A Back'
        title, rows = self.rows()
        self.index = min(self.index, len(rows))
        hint = 'X/Y adjust  B OK' if self.editing else 'A Back  B Open'
        if time.monotonic() < self.until:
            hint = self.message
        return title, (*rows, 'Back'), self.index, hint

    def knob(self, raw):
        if self.origin is not self.b.seq:
            return
        try:
            if self.editing:
                self.adjust(0, raw)
            else:
                self.index = raw*len(self.rows()[1])//128
        except ERRORS as exc:
            self.say(explain(exc))

    @staticmethod
    def value(current, low, high, delta, raw=None):
        if raw is not None:
            return low + raw*(high-low+1)//128
        return min(high, max(low, current+delta))

    def key(self, key):
        if self.origin is not self.b.seq:
            return 'Project changed'
        self.until = 0
        try:
            if self.editing:
                if key in 'AB':
                    self.editing = False
                else:
                    self.adjust(1 if key == 'X' else -1)
                return
            size = len(self.rows()[1])
            if key == 'A' or (key == 'B' and self.index >= size):
                return self.back()
            if key in 'XY':
                self.index = (self.index + (1 if key == 'Y' else -1)) % (size+1)
            else:
                return self.select()
        except ERRORS as exc:
            self.say(explain(exc))

    def press(self, key):
        if key in (chr(27), 'q', 'Q', curses.KEY_LEFT):
            return self.key('A')
        if key in ('Enter', '\n', '\r', curses.KEY_ENTER, curses.KEY_RIGHT):
            return self.key('B')
        if key in (curses.KEY_UP, curses.KEY_DOWN):
            return self.key('X' if key == curses.KEY_UP else 'Y')

    def draw(self, line, height, width):
        title, rows, index, hint = self.screen()
        line(0, 0, title, curses.A_BOLD)
        count = max(1, height-3)
        first = max(0, min(len(rows)-count, index-count//2))
        for j in range(first, min(first+count, len(rows))):
            selected = index == j
            mark = ('* ' if self.editing else '> ') if selected else '  '
            line(j-first+1, 0, mark + rows[j], curses.A_REVERSE if selected else 0)
        if hint == 'A Back  B Open':
            hint = '← back  → open  +/- move  Enter open  Esc back'
        elif hint == 'X/Y adjust  B OK':
            hint = '← back  → done  +/- edit  Enter done'
        line(height-1, 0, hint)
