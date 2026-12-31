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
    on_back: object = None
    opens_page: bool = False


@dataclass
class Page:
    title: str
    build: object
    index: int = 0
    kind: str = 'list'
    items: tuple = ()
    change: object = None
    set_number: object = None
    on_back: object = None

    def focus(self, index):
        # Only value rows opt in. The final Back row keeps the last edit.
        if index != self.index and self.kind in ('options', 'devices') and index < len(self.items)-1:
            self.on_back = self.items[index].on_back
        self.index = index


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

    @property
    def menu_links(self):
        return tuple(i for i, item in enumerate(self.page.items) if item.opens_page)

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

    def pop(self):
        self.stack.pop()
        self.refresh()

    def back(self):
        if len(self.stack) == 1:
            return self.leave()
        save = self.page.on_back
        self.pop()
        if save is not None:
            return save()

    def message(self, title, text):
        lines = textwrap.wrap(str(text), 16) or ['No details']
        self.push(title, lambda: [Item(s, self.back, 'A Return') for s in lines])

    def confirm(self, title, action, fn, hint='', *, on_cancel=None):
        def accept():
            self.pop()
            return fn()
        self.push(title, lambda: [Item('Cancel', self.back, hint), Item(action, accept, hint)],
                  kind='confirm')
        self.page.on_back = on_cancel

    def screen(self):
        p = self.page
        row = p.items[p.index]
        saves = p.on_back and p.kind in ('options', 'devices', 'text', 'number')
        hint = 'Save and return' if row.label == 'Back' and saves else row.hint
        return p.title, tuple(r.label for r in p.items), p.index, hint or 'A Back  B Open'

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
        return scroll(title if self.kind in ('confirm','text','number','learn_key') else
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
                p.focus((p.index + (1 if key == 'Y' else -1)) % len(p.items))
        except ERRORS + (ImportError, subprocess.SubprocessError) as exc:
            self.message('Check settings', explain(exc))

    def knob(self, raw):
        if self.kind == 'number':
            self.page.set_number(raw)
        elif self.kind != 'confirm':
            self.page.focus(min(len(self.page.items)-1, raw*len(self.page.items)//128))
            self.changed_at = time.monotonic()

    def option(self, label, value, original, apply):
        def select():
            self.pop()
            apply(value)
        save = partial(apply, value) if value != original else None
        return Item(label, select, 'A/B keep value', save)

    def choices(self, title, options, value, apply, *, labels=()):
        options = tuple(options)
        self.push(title, lambda: [self.option(show(label), v, value, apply)
                                  for v, label in zip(options, labels or options)],
                  options.index(value) if value in options else 0, kind='options')

    def number(self, title, limits, value, apply, *, presets=()):
        low, high = limits
        large = high-low > 255
        presets = tuple(v for v in presets if low <= v <= high)

        def keep(current):
            # Back from a step editor returns to the step list. A second
            # adjustment must start from the newly saved number.
            nonlocal value
            if current != value:
                apply(current)
                value = current
                if large:
                    self.refresh()

        def parse(text):
            if not text or not low <= int(text) <= high:
                raise ValueError(f'Choose {low} to {high}.')
            return int(text)

        def select(current):
            if large:
                self.pop()
            apply(current)

        def rows():
            for v in presets:
                yield self.option(str(v), v, value, apply)
            for step in (1, 10, 100, 1000, 10000):
                if step <= high-low:
                    yield Item(f'Adjust +/- {step}', partial(edit, step), str(value))
            yield Item('Type number', lambda: self.text(
                title, str(value), lambda s: select(parse(s)), numbers=True,
                on_back=lambda s: keep(parse(s))))

        def edit(step):
            current = value
            def change_to(v):
                nonlocal current
                current = max(low, min(high, v))
                self.page.on_back = partial(keep, current) if current != value else None
                self.refresh()
            def accept():
                self.pop()
                select(current)
            def display():
                return (Item(str(current), accept, f'X +{step}  Y -{step}  A/B keep'),)
            self.push(title, display, kind='number')
            self.page.change = lambda d: change_to(current + d*step)
            self.page.set_number = lambda raw: change_to(low + round(raw*(high-low)/127))
        if large:
            index = presets.index(value) if value in presets else 0
            self.push(title, rows, index, kind='options')
        else:
            edit(1)

    def text(self, title, value, apply, *, numbers=False, on_back=None, secret=False):
        initial = value
        def heading():
            if secret and value:
                return f'Password: {len(value)}'
            return value[-16:] or title
        def edited():
            if on_back is not False:
                field.on_back = partial(on_back or apply, value) if value != initial else None
        chars = [('Digits',digits)]
        if not numbers:
            chars += [('Letters a-z',ascii_lowercase), ('Letters A-Z',ascii_uppercase),
                      ('Symbols',punctuation)]
        def finish():
            self.pop()
            apply(value)
        def append(token):
            nonlocal value
            value += token
            edited()
            self.page.title = heading()
            self.changed_at = time.monotonic()
        def delete(clear=False):
            nonlocal value
            value = '' if clear else value[:-1]
            edited()
            self.refresh()
        def keyboard(tokens):
            self.push(heading(), lambda: [
                Item(token, partial(append, token), 'B Add  A Done') for token in tokens], kind='text')
        def rows():
            self.page.title = heading()
            yield Item('Connect' if secret else 'Apply text', finish,
                       'A/B keep text' if on_back is not False else 'B Apply  A Back')
            yield Item('Backspace', delete)
            for name, tokens in chars:
                yield Item(name, partial(keyboard, tokens))
            if not numbers:
                yield Item('Space', partial(append,' '))
            yield Item('Clear text', partial(delete, True))
        self.push(title, rows, kind='text')
        field = self.page

    def close(self):
        pass
