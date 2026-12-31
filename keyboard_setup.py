"""Key-first keyboard setup shared by the terminal and four-button display."""
from functools import partial
import time

import bgwxchords
import calculator
from keyboard_maps import Draft, Keyboard
import keypad_config
from panel_forms import Form, Item
import sequence_controls
import sound_layers


def groups(values):
    """Keep long lists of slots and chord commands out of the first screen."""
    available = sound_layers.available_actions(calculator.ACTIONS, values)
    remaining = set(available) - {'Disabled'}
    for label, actions in (
        ('Navigation', (*calculator.NAVIGATE, 'Open menu', 'Escape', 'Switch page',
                        'Next slot', 'Previous slot')),
        ('Play slots', (a for a in available if a.startswith('Play slot '))),
        ('Page pads', (a for a in available if a.startswith('Page pad '))),
        ('Play & record', ('Key Mode', 'Play selected', 'Stop selected', 'Stop all',
                           'Record / finish', 'Record mix to WAV', 'Loop', 'Reverse', 'Sync')),
        ('Level & gain', ('Volume up', 'Volume down', 'Pad louder', 'Pad quieter',
                          'Gain up', 'Gain down', 'Normalize')),
        ('Sequencer', ('Tap tempo', *sequence_controls.ACTIONS)),
        ('Chords', bgwxchords.ACTIONS),
        ('Edit & files', available),
    ):
        choices = tuple(a for a in actions if a in remaining)
        if choices:
            remaining.difference_update(choices)
            yield label, choices


def key_name(key):
    if key in calculator.PAD_KEYS and key not in ('Escape', 'Backspace'):
        return 'KP ' + key
    return key


class Wizard:
    """Use one set of pages, capture rules and draft actions on both displays."""
    def __init__(self, ui, values, save):
        self.ui, self.values, self.save = ui, values, save
        self.draft = None
        ui.push('Keyboard setup', self.root)

    def root(self):
        yield Item('Map a key', self.listen, 'Press key, choose action')
        for identity, profile in self.values['keyboard_maps'].items():
            board = Keyboard(identity, profile['name'])
            yield Item(board.label + '  ' + board.name, partial(self.open, board),
                       f'{len(profile["keys"])} mapped / Edit')

    def listen(self):
        v = self.values
        if not (v['all_keyboards'] or (v['calculator'] and (
                v['keypad_device'] or any(p['enabled'] for p in v['extra_pads'])))):
            self.ui.message('Enable input', 'Turn on Auto-connect local HIDs in Numpad / Setup.')
            return
        self.ui.learn_action = self
        self.ui.learn_batch = None
        self.ui.learn_deadline = time.monotonic() + keypad_config.LEARN_TIMEOUT
        self.ui.push('Press a key', self.waiting, kind='learn_key')

    def waiting(self):
        target = self.draft.keyboard if self.draft else None
        yield Item(target.label if target else 'USB or Bluetooth', self.ui.back,
                   f'{keypad_config.LEARN_TIMEOUT}s / Back cancels')
        if target:
            yield Item(target.name, self.ui.back, target.hint)

    def press(self, key, keyboard):
        if key is not None and keyboard and self.draft and keyboard.id != self.draft.keyboard.id:
            self.ui.notice = 'Use ' + self.draft.keyboard.label
            return
        self.ui.notice = ''
        self.ui.pop()
        if key is None:
            self.ui.message('No key received', 'Check the keyboard and Auto-connect local HIDs.')
            return
        if not keyboard:
            self.ui.message('No stable ID', 'Try a USB keyboard or paired Bluetooth keyboard.')
            return
        if self.draft is None:
            self.open(keyboard)
        self.edit(key)

    def open(self, keyboard):
        self.draft = Draft(self.values, keyboard)
        self.review()

    def review(self):
        self.ui.push(self.draft.keyboard.label, self.rows, kind='fields')
        self.ui.page.on_back = self.cancel

    def cancel(self):
        if self.draft.changes:
            self.ui.confirm('Discard edits?', 'Discard', self.discard, 'This keyboard only',
                            on_cancel=self.review)
        else:
            self.discard()

    def discard(self):
        self.draft = None

    def rows(self):
        draft = self.draft
        changes = draft.changes
        yield Item('Map next key', self.listen, draft.keyboard.hint)
        if changes:
            count = len(changes)
            yield Item(f'Apply {count} change' + ('s' if count > 1 else ''), self.apply,
                       'This keyboard only')
        if draft.history:
            yield Item('Undo last edit', self.undo, 'Keep other edits')
        for key in dict.fromkeys((*draft.keys, *draft.original)):
            label = ('* ' if key in changes else '') + key_name(key)
            action = draft.keys.get(key, 'Inherit')
            yield Item(label + '  ' + action, partial(self.edit, key), action)
        if draft.keys:
            yield Item('Clear mappings', self.clear, 'Review before Apply')

    def undo(self):
        self.draft.undo()
        self.ui.refresh()

    def clear(self):
        self.draft.clear()
        self.ui.page.index = 0
        self.ui.refresh()

    def edit(self, key):
        draft = self.draft
        name = key_name(key)
        current = draft.keys.get(key)
        hint = 'Now ' + current if current else 'Inherits existing map'

        def assign(action, nested=False):
            draft.assign(key, action)
            if nested:
                self.ui.pop()
            self.ui.pop()
            self.ui.page.index = 0

        def category(label, actions):
            def options():
                for action in actions:
                    yield Item(action, partial(assign, action, True), name + ' / ' + hint)
            self.ui.push(name + ' / ' + label, options, actions.index(current) if current in actions else 0)

        def rows():
            for label, actions in groups(self.values):
                yield Item(label + ' >', partial(category, label, actions), hint)
            yield Item('Disabled', partial(assign, 'Disabled'), 'Ignore on this keyboard')
            if current is not None:
                yield Item('Inherit', partial(assign, None), 'Use underlying map')

        self.ui.push(name + ' / ' + draft.keyboard.label, rows)

    def apply(self):
        self.draft.apply(self.values)
        self.ui.pop()
        self.discard()
        self.save()


def terminal(win, values, choose, on_change=None):
    """Use the active sampler's HID readers when launched from the TUI."""
    form = Form()
    form.notice = ''
    result = None

    def save():
        nonlocal result
        result = on_change() if on_change else 'Keyboard mapped. Press S to save.'

    setup = Wizard(form, values, save)
    while result is None:
        page = form.page
        if page.kind == 'learn_key':
            try:
                event = keypad_config.capture(win, values, page.title, identify=True,
                                              rows=[r.label for r in page.items[:-1]],
                                              info=form.notice or page.items[0].hint)
            except (ValueError, ImportError, OSError) as exc:
                form.pop()
                form.notice = str(exc)
                continue
            if event is None:
                form.pop()
                form.notice = ''
            else:
                setup.press(*event)
            continue
        # Both menus supply their own Back row.
        index = choose(win, page.title, [r.label for r in page.items[:-1]], page.index,
                       lambda i: form.notice or page.items[i].hint)
        form.notice = ''
        if index is None:
            if len(form.stack) == 1:
                return ''
            form.back()
        else:
            page.index = index
            page.items[index].run()
    return result
