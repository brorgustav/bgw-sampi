"""Key-first keyboard setup shared by the terminal and four-button display."""
from functools import partial
import time

import bgwxchords
import calculator
from keyboard_maps import Draft, Keyboard
import keypad_config
import pad_layout
import pad_navigation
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
    def __init__(self, ui, values, save, bank=None, *, saved=False):
        self.ui, self.values, self.save = ui, values, save
        self.draft = None
        self.sequence = None
        self.slots = tuple(f'Play slot {i+1}' for i in range(pad_layout.configured_count(values, bank)))
        self.notes = ()
        if values['pad_layout'] == pad_layout.PIANO:
            first = pad_layout.first_note(values['piano_start'], values['midi_root'])
            self.notes = pad_layout.octave(first).notes
        if saved:
            ui.push('Saved keyboards', self.profiles)
        else:
            ui.push('Map keyboard', self.root)

    def root(self):
        yield Item('Quick setup', self.pick, 'Choose actions, then play keys', opens_page=True)
        yield Item('Map one key', self.listen, 'Only assigned keys work', opens_page=True)

    def profiles(self):
        if not self.values['keyboard_maps']:
            yield Item('No keyboards saved', self.ui.back, 'Start with Map keyboard')
        for identity, profile in self.values['keyboard_maps'].items():
            board = Keyboard(identity, profile['name'])
            yield Item(board.label + '  ' + board.name, partial(self.open, board),
                       f'{len(profile["keys"])} mapped / Edit')

    def pick(self):
        self.chosen = [] if self.draft else list(self.slots)
        self.ui.push('Choose actions', self.checklist, kind='checklist')

    def toggle(self, actions):
        if all(a in self.chosen for a in actions):
            self.chosen = [a for a in self.chosen if a not in actions]
        else:
            self.chosen.extend(a for a in actions if a not in self.chosen)
        self.ui.refresh()

    def check(self, label, actions):
        count = sum(a in self.chosen for a in actions)
        mark = 'x' if count == len(actions) else '-' if count else ' '
        hint = 'Uncheck' if mark == 'x' else 'Check'
        return Item(f'[{mark}] {label}', partial(self.toggle, actions),
                    f'{hint} / {len(self.chosen)} selected')

    def checklist(self):
        count = len(self.chosen)
        yield Item(f'Start {count} key' + ('s' if count != 1 else ''), self.begin,
                   'Slots first, then pick order' if count else 'Check actions below')
        yield self.check(f'Slots 1-{len(self.slots)}', self.slots)
        yield self.check('Four arrows', tuple(calculator.NAVIGATE))
        for label, actions in groups(self.values):
            if label == 'Play slots':
                actions = self.slots
            checked = sum(a in self.chosen for a in actions)
            yield Item(f'{label}  {checked}/{len(actions)}', partial(self.pick_group, label, actions),
                       'Choose individual actions')
        if count:
            yield Item('Clear selection', partial(self.toggle, tuple(self.chosen)), 'Keep all saved keys')

    def pick_group(self, label, actions):
        def choices():
            yield self.check('All in group', actions)
            for action in actions:
                yield self.check(action, (action,))
        self.ui.push(label, choices, kind='checklist')

    def enabled(self):
        v = self.values
        if not (v['all_keyboards'] or (v['calculator'] and (
                v['keypad_device'] or any(p['enabled'] for p in v['extra_pads'])))):
            self.ui.message('Enable input', f'Turn on Auto-connect local HIDs in {calculator.MENU_TITLE} / Input options / Setup.')
            return False
        return True

    def begin(self):
        if not self.chosen:
            self.ui.page.index = 1
            return
        if not self.enabled():
            return
        # Sample keys always follow slot order. Other controls follow the
        # order in which the user checked them, even across groups.
        self.actions = [a for a in self.slots if a in self.chosen]
        self.actions.extend(a for a in self.chosen if a not in self.slots)
        self.sequence = keypad_config.KeySequence(len(self.actions))
        self.target = self.draft.keyboard if self.draft else None
        self.batch_prompt()

    def batch_prompt(self):
        self.ui.learn_action = self
        self.ui.learn_batch = object()
        self.ui.push('Press keys', self.batch_rows, kind='learn_key')
        self.ui.page.on_back = self.pause
        self.progress()

    def batch_rows(self):
        seq = self.sequence
        action = self.actions[seq.index]
        if self.notes and action in self.slots:
            action += ' ' + self.notes[self.slots.index(action)]
        yield Item(action, self.ui.back, seq.notice or 'Press key / Esc pauses')
        if seq.last_key:
            yield Item('Last ' + seq.last_key, self.ui.back)
        if self.target:
            yield Item(self.target.label, self.ui.back)

    def progress(self):
        seq = self.sequence
        self.ui.learn_deadline = time.monotonic() + keypad_config.LEARN_TIMEOUT
        self.ui.page.title = f'Key {seq.index+1}/{len(seq.keys)}'
        self.ui.refresh()

    def pause(self):
        seq = self.sequence
        if seq.state == 'press':
            seq.press('Escape')
        def options():
            for label, command in seq.options():
                yield Item(label, partial(self.resume, command), seq.notice or self.actions[seq.index])
        self.ui.push('Paused', options)
        self.ui.page.on_back = self.cancel_pass

    def cancel_pass(self):
        self.sequence = None

    def resume(self, command):
        self.ui.pop()
        if command == 'cancel':
            self.cancel_pass()
            return
        self.sequence.choose(command)
        if self.sequence.state == 'review':
            self.finish_pass()
        else:
            self.batch_prompt()

    def finish_pass(self):
        seq, self.sequence = self.sequence, None
        if not any(seq.keys):
            self.ui.notice = 'No keys assigned'
            return
        self.ui.pop()  # checklist
        if self.draft is None:
            self.open(self.target)
        for key, action in zip(seq.keys, self.actions):
            if key:
                self.draft.assign(key, action)
        self.ui.refresh()
        self.ui.page.index = 1 if self.draft.changes else 0

    def batch_press(self, key, keyboard):
        if key is not None and keyboard and self.target and keyboard.id != self.target.id:
            self.ui.notice = 'Use ' + self.target.label
            return
        self.ui.notice = ''
        if key not in (None, 'Escape'):
            if not keyboard:
                self.ui.notice = 'No stable keyboard ID'
                return
            self.target = keyboard
        self.sequence.press(key)
        if self.sequence.state == 'press':
            self.progress()
        elif self.sequence.state == 'options':
            self.ui.back()
        else:
            self.ui.pop()
            self.finish_pass()

    def listen(self):
        if not self.enabled():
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
        if self.sequence is not None:
            self.batch_press(key, keyboard)
            return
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
        else:
            self.draft.keyboard = keyboard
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
                       'Only assigned keys work' if draft.keys else
                       'Use numpad mappings' if draft.keyboard.inherited else 'Use shared keys again')
        yield Item('Map more keys', self.pick, 'Choose another group')
        if draft.history:
            yield Item('Undo last edit', self.undo, 'Keep other edits')
        for key in dict.fromkeys((*draft.keys, *draft.original)):
            label = ('* ' if key in changes else '') + key_name(key)
            action = self.assignment(key)
            yield Item(label + '  ' + action, partial(self.edit, key), key_name(key) + ' / ' + action)
        if draft.keys:
            yield Item('Clear mappings', self.clear, 'Review before Apply')

    def undo(self):
        self.draft.undo()
        self.ui.refresh()

    def clear(self):
        self.draft.clear()
        self.ui.page.index = 0
        self.ui.refresh()

    def assignment(self, key):
        draft = self.draft
        keys = dict(draft.keyboard.inherited) | draft.keys
        return keys.get(key, 'Unassigned') if keys else self.values[calculator.field(key)]

    def edit(self, key):
        draft = self.draft
        name = key_name(key)
        current = draft.keys.get(key)
        hint = 'Now ' + self.assignment(key)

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
                yield Item('Remove mapping', partial(assign, None), 'Remove this assignment')

        self.ui.push(name + ' / ' + draft.keyboard.label, rows)

    def apply(self):
        self.draft.apply(self.values)
        self.ui.pop()
        self.discard()
        self.save()


def terminal(win, values, choose, on_change=None, *, saved=False):
    """Use the active sampler's HID readers when launched from the TUI."""
    form = Form()
    form.notice = ''
    result = None

    def save():
        nonlocal result
        result = (on_change() or '') if on_change else 'Keyboard mapped. Press S to save.'

    bank = win.router.hub.controls.bank if isinstance(win, pad_navigation.Window) else None
    setup = Wizard(form, values, save, bank, saved=saved)
    while result is None:
        page = form.page
        if page.kind == 'learn_key':
            try:
                if setup.sequence is not None:
                    # Preserve quick taps queued in the same evdev packet.
                    with keypad_config.key_reader(win, values, identify=True) as read:
                        while form.kind == 'learn_key':
                            rows = form.page.items[:-1]
                            event = read(form.page.title, rows=[r.label for r in rows],
                                         info=form.notice or rows[0].hint, wizard=True)
                            setup.press(*(event or ('Escape', None)))
                    continue
                event = keypad_config.capture(win, values, page.title, identify=True,
                                              rows=[r.label for r in page.items[:-1]],
                                              info=form.notice or page.items[0].hint)
            except (ValueError, ImportError, OSError) as exc:
                form.back()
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
                       lambda i: form.notice or page.items[i].hint, checklist=page.kind == 'checklist')
        form.notice = ''
        if index is None:
            if len(form.stack) == 1:
                return ''
            form.back()
        else:
            page.index = index
            closed = page.items[index].run()
            if closed is not None:
                return closed
    return result
