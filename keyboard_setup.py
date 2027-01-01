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

MENU_KEYS = (*calculator.NAVIGATE, 'Open menu')


def groups(values):
    """Keep long lists of slots and chord commands out of the first screen."""
    available = sound_layers.available_actions(calculator.ACTIONS, values)
    remaining = set(available) - {'Disabled'}
    for label, actions in (
        ('Navigation', (*MENU_KEYS, 'Escape', 'Switch page',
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
        self.bank = bank
        self.layout = {k: values[k] for k in ('pad_layout', 'pad_slots', 'piano_start')}
        self.update_slots()
        if saved:
            ui.push('Saved keyboards', self.profiles)
        else:
            ui.push('Map keyboard', self.root)

    def update_slots(self):
        count = pad_layout.learn_count(self.layout, self.bank)
        self.slots = tuple(f'Play slot {i+1}' for i in range(count))
        grid = pad_layout.LAYOUTS[self.layout['pad_layout']]
        self.page_size = count if grid.piano else grid.size
        self.notes = ()
        if self.layout['pad_layout'] == pad_layout.PIANO:
            first = pad_layout.first_note(self.layout['piano_start'], self.values['midi_root'])
            self.notes = pad_layout.octave(first, count).notes

    def layout_changes(self):
        changes = {k: v for k,v in self.layout.items() if v != self.values[k]}
        if (self.values['pad_origin'] != 'Bottom left'
                and pad_layout.should_reset_origin(self.values['pad_layout'], self.layout['pad_layout'])):
            changes['pad_origin'] = 'Bottom left'
        return changes

    def set_option(self, key, value):
        old = self.slots
        self.layout[key] = value
        self.update_slots()
        # A complete run follows the new keyboard length. Keep a custom
        # subset and the user's order for any additional controls.
        if all(a in self.chosen for a in old):
            self.chosen = [*self.slots, *(a for a in self.chosen if a not in old)]
        else:
            self.chosen = [a for a in self.chosen if a not in old or a in self.slots]
        self.chosen = [a for a in self.chosen
                       if not a.startswith('Page pad ') or int(a.split()[-1]) <= self.page_size]
        self.ui.refresh()

    def layout_rows(self):
        import config_schema as schema
        for key in self.layout:
            field = schema.editor_field(key, self.layout, self.bank)
            value = self.layout[key]
            title, label = field.title, field.label(value)
            hint = 'Shared / Piano sets first note'
            if key == 'pad_slots':
                hint = f'{len(self.slots)} available / Shared'
            elif key == 'piano_start':
                if not self.notes:
                    continue
                title = 'Starting note'
                if value == pad_layout.AUTO_NOTE:
                    label = 'Auto ' + self.notes[0]
                warning = schema.piano_warning(self.values | self.layout, self.bank)
                hint = warning or f'{self.notes[0]} to {self.notes[-1]} / Shared Piano'
            yield Item(f'{title}  {label}', partial(self.ui.choices, title, field.choices, value,
                       partial(self.set_option, key), labels=field.labels), hint, opens_page=True)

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

    def pick(self, missing=()):
        self.before_pick = self.layout.copy()
        # A standalone navigation pass must never take a key from the pads
        # the player has just learned. Map one key can still replace it.
        self.free_only = bool(missing)
        self.chosen = list(missing) if self.draft else list(self.slots)
        self.ui.push('Choose actions', self.checklist, kind='checklist')
        self.ui.page.on_back = self.cancel_pick

    def cancel_pick(self):
        self.layout = self.before_pick
        self.update_slots()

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
                   'Check actions below' if not count else 'Use free keys only' if self.free_only
                   else 'Slots first, then pick order')
        yield self.check(f'Slots 1-{len(self.slots)}', self.slots)
        yield self.check('Four arrows', tuple(calculator.NAVIGATE))
        yield from self.layout_rows()
        for label, actions in groups(self.values):
            if label == 'Play slots':
                actions = self.slots
            elif label == 'Page pads':
                actions = actions[:self.page_size]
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
        yield Item(action, self.ui.back, seq.notice or 'Esc maps / repeat to pause')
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
            seq.press(keypad_config.PAUSE)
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
        self.ui.page.index = 1 if self.draft.changes or self.layout_changes() else 0

    def batch_press(self, key, keyboard):
        if key is not None and keyboard and self.target and keyboard.id != self.target.id:
            self.ui.notice = 'Use ' + self.target.label
            return
        self.ui.notice = ''
        if key is not None:
            if not keyboard:
                self.ui.notice = 'No stable keyboard ID'
                return
            if self.free_only and self.assignment(key) not in ('Unassigned', 'Disabled'):
                self.ui.notice = f'{key_name(key)} in use / Try another'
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
                   f'{keypad_config.LEARN_TIMEOUT}s / Esc maps / Back cancels')
        if target:
            yield Item(target.name, self.ui.back, target.hint)

    def press(self, key, keyboard):
        if key is not None and key not in calculator.DEFAULTS:
            self.ui.notice = 'Unsupported key'
            return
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
        if self.draft.changes or self.layout_changes():
            self.ui.confirm('Discard edits?', 'Discard', self.discard, 'Keep saved settings',
                            on_cancel=self.review)
        else:
            self.discard()

    def discard(self):
        self.draft = None
        self.layout = {key: self.values[key] for key in self.layout}
        self.update_slots()

    def rows(self):
        draft = self.draft
        changes = draft.changes
        options = self.layout_changes()
        assigned = (dict(draft.keyboard.inherited) | draft.keys).values()
        missing = [action for action in MENU_KEYS if action not in assigned]
        yield Item('Map next key', self.listen, draft.keyboard.hint)
        if changes or options:
            count = len(changes) + len(options)
            summary = f"Shared {self.layout['pad_layout']} {len(self.slots)}"
            if self.notes:
                summary += ' / ' + self.notes[0]
            yield Item(f'Apply {count} change' + ('s' if count > 1 else ''), self.apply,
                       summary if options else 'Only assigned keys work' if draft.keys else
                       'Use numpad mappings' if draft.keyboard.inherited else 'Use shared keys again')
        if draft.keys and missing:
            yield Item(f'Menu keys  {len(MENU_KEYS)-len(missing)}/{len(MENU_KEYS)}', partial(self.pick, missing),
                       'Add missing controls', opens_page=True)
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
        # A failed save keeps the draft open without leaving pending edits in Settings.
        before = self.values.copy()
        try:
            self.draft.apply(self.values)
            self.values.update(self.layout_changes())
            self.save()
        except Exception:
            self.values.update(before)
            raise
        self.ui.pop()
        self.discard()


def terminal(win, values, choose, on_change=None, *, saved=False):
    """Use the active sampler's HID readers when launched from the TUI."""
    form = Form()
    form.notice = ''
    result = None

    def save():
        nonlocal result
        status = (on_change() or '') if on_change else 'Keyboard mapped. Press S to save.'
        if isinstance(status, str) and status.startswith('Not saved.'):
            raise ValueError(status)
        result = status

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
                            if event is None:
                                form.back()  # Terminal Escape pauses without assigning a key.
                            else:
                                setup.press(*event)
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
            try:
                closed = page.items[index].run()
            except (OSError, ValueError, RuntimeError) as exc:
                form.notice = str(exc)
                continue
            if closed is not None:
                return closed
    return result
