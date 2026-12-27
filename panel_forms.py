"""Small four-button forms. No hardware drivers or curses session required."""
from dataclasses import dataclass
from functools import partial
from string import ascii_lowercase, ascii_uppercase, digits, punctuation
import subprocess
import textwrap
import time
from ui_errors import ERRORS, explain


@dataclass(frozen=True)
class Item:
    label: str
    run: object
    hint: str = ''


@dataclass
class Page:
    title: str
    build: object
    index: int = 0
    kind: str = 'list'
    items: tuple = ()
    change: object = None
    set_number: object = None


def show(value):
    if type(value) is bool:
        return 'On' if value else 'Off'
    return str(value) if value != '' else '(default)'


class Form:
    """Cache menus between frames. Only user input or a completed scan rebuilds rows."""

    def __init__(self):
        self.stack = []
        self.changed_at = time.monotonic()

    @property
    def page(self):
        return self.stack[-1]

    @property
    def kind(self):
        return self.page.kind

    def push(self, title, build, index=0, kind='list'):
        self.stack.append(Page(title, build, index, kind))
        try:
            self.refresh()
        except Exception:
            self.stack.pop()
            raise

    def refresh(self):
        page = self.page
        page.items = tuple(page.build()) + (Item('Back', self.back, 'Return one level'),)
        if page.kind in ('number','working'):
            page.items = page.items[:-1]
        page.index = min(page.index, len(page.items)-1)
        self.changed_at = time.monotonic()

    def leave(self):
        return ''

    def back(self):
        if len(self.stack) == 1:
            return self.leave()
        self.stack.pop()
        self.refresh()

    def message(self, title, text):
        lines = textwrap.wrap(str(text), 16) or ['No details']
        self.push(title, lambda: [Item(s, self.back, 'A Return') for s in lines])

    def confirm(self, title, action, fn, hint=''):
        def accept():
            self.back()
            return fn()
        self.push(title, lambda: [Item('Cancel', self.back, hint), Item(action, accept, hint)],
                  kind='confirm')

    def screen(self):
        p = self.page
        return p.title, tuple(r.label for r in p.items), p.index, p.items[p.index].hint or 'A Back  B Open'

    def character(self, detail, now):
        title, labels, index, hint = detail
        def scroll(text):
            if len(text) <= 16:
                return text
            # Pause on both ends so long device names and paths stay readable.
            width = len(text)-16
            offset = int(max(0, now-self.changed_at)*4) % (width+10)
            start = min(width, max(0, offset-5))
            return text[start:start+16]
        if self.kind == 'fields' and '  ' in labels[index]:
            name,value = labels[index].split('  ',1)
            return scroll(name), scroll(value)
        return scroll(title if self.kind in ('confirm','text','number') else
                      f'{index+1}/{len(labels)} {title}'), scroll(labels[index])

    def key(self, key):
        p = self.page
        self.changed_at = time.monotonic()
        try:
            if key == 'A':
                return self.back()
            if key == 'B':
                return p.items[p.index].run()
            if key in 'XY' and p.kind == 'number':
                p.change(1 if key == 'X' else -1)
            elif key in 'XY':
                p.index = (p.index + (1 if key == 'Y' else -1)) % len(p.items)
        except ERRORS + (ImportError, subprocess.SubprocessError) as exc:
            self.message('Check settings', explain(exc))

    def knob(self, raw):
        if self.kind == 'number':
            self.page.set_number(raw)
        elif self.kind != 'confirm':
            self.page.index = min(len(self.page.items)-1, raw*len(self.page.items)//128)
            self.changed_at = time.monotonic()

    def choices(self, title, options, value, apply, *, labels=()):
        options = tuple(options)
        def select(item):
            self.back()
            apply(item)
        self.push(title, lambda: [Item(show(label), partial(select, v), 'B Apply  A Cancel')
                                  for v, label in zip(options, labels or options)],
                  options.index(value) if value in options else 0)

    def number(self, title, limits, value, apply, *, presets=()):
        low, high = limits
        if high-low > 255:
            # Large ranges remain exact without thousands of repeat presses.
            def select(v):
                self.back()
                apply(v)
            def rows():
                for v in presets:
                    if low <= v <= high:
                        yield Item(str(v), partial(select, v))
                for step in (1, 10, 100, 1000, 10000):
                    if step <= high-low:
                        yield Item(f'Adjust +/- {step}', partial(edit, step, select), str(value))
                yield Item('Type number', lambda: self.text(title, str(value),
                           lambda s: select(int(s)), numbers=True))
        def edit(step, done):
            current = value
            def change(which):
                nonlocal current
                current = max(low, min(high, current+which*step))
                self.refresh()
            def accept():
                self.back()
                done(current)
            def rows():
                return (Item(str(current), accept, f'X +{step}  Y -{step}  B OK'),)
            self.push(title, rows, kind='number')
            self.page.change = change
            def change_to(raw):
                nonlocal current
                current = low + round(raw*(high-low)/127)
                self.refresh()
            self.page.set_number = change_to
        if high-low <= 255:
            edit(1, apply)
        else:
            self.push(title, rows)

    def text(self, title, value, apply, *, numbers=False):
        chars = [('Digits',digits)]
        if not numbers:
            chars += [('Letters a-z',ascii_lowercase), ('Letters A-Z',ascii_uppercase),
                      ('Symbols',punctuation)]
        def finish():
            self.back()
            apply(value)
        def append(token):
            nonlocal value
            value += token
            self.page.title = value[-16:] or title
            self.changed_at = time.monotonic()
        def delete(clear=False):
            nonlocal value
            value = '' if clear else value[:-1]
            self.refresh()
        def keyboard(tokens):
            self.push(value[-16:] or title, lambda: [
                Item(token, partial(append, token), 'B Add  A Done') for token in tokens], kind='text')
        def rows():
            self.page.title = value[-16:] or title
            yield Item('Apply text', finish)
            yield Item('Backspace', delete)
            for name, tokens in chars:
                yield Item(name, partial(keyboard, tokens))
            if not numbers:
                yield Item('Space', partial(append,' '))
            yield Item('Clear text', partial(delete, True))
        self.push(title, rows, kind='text')

    def close(self):
        pass
