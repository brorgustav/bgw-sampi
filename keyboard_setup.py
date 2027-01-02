"""One keyboard editor for the terminal and four-button display."""
from functools import partial
import time

import calculator
from keyboard_maps import Draft, Keyboard, KeyPrompt, automatic_slots, binding, shared_action
import keypad_config
import pad_layout
import pad_navigation
from panel_forms import Form, Item
from keypad_config import MENU_KEYS, groups, key_name, group_hint


def source_label(source, action):
    prefix = {'Shared keymap': 'Shared', 'Piano layout': 'Piano auto',
              'Manual mapping': 'Manual', 'Device map': 'Device'}
    return f'{prefix[source]} / {action}'


def action_picker(ui, values, key, apply, *, device=None, current=None, source=None, remove_hint=None):
    """Pick one action explicitly. Browsing or backing out never rebinds a key."""
    name = key_name(key)
    automatic = None
    if device is None:
        current = values[calculator.field(key)]
        automatic = automatic_slots(values, clear=key).get(key)
    if source:
        hint = source_label(source, current)
    else:
        hint = f'Now Auto slot {automatic}' if automatic and current == 'Disabled' else 'Now ' + current

    def assign(action, nested=False):
        if nested:
            ui.pop()
        ui.pop()
        apply(action)

    def category(label, actions):
        def options():
            for action in actions:
                yield Item(action, partial(assign, action, True), name + ' / ' + hint)
        ui.push(name + ' / ' + label, options, actions.index(current) if current in actions else 0)

    def rows():
        for label, actions in groups(values):
            yield Item(label, partial(category, label, actions), hint, opens_page=True)
        if automatic:
            yield Item('Use Piano shortcut', partial(assign, 'Disabled'), f'Auto slot {automatic}')
        else:
            yield Item('Disabled', partial(assign, 'Disabled'),
                       'Block key on this device' if device else 'Disable shared shortcut')
        if remove_hint is not None:
            yield Item('Remove mapping', partial(assign, None), 'After removal / ' + remove_hint)

    ui.push(name + ' / ' + (device or 'Shared'), rows)


def choose_shared(win, values, key, choose):
    """Use the same grouped action picker as the LCD and the device wizard."""
    form, result = Form(), []
    form.push('Performance keys', lambda: ())
    action_picker(form, values, key, result.append)
    while len(form.stack) > 1:
        page = form.page
        index = choose(win, page.title, [r.label for r in page.items[:-1]],
                       page.index, lambda i: page.items[i].hint)
        if index is None:
            form.back()
        else:
            page.index = index
            page.items[index].run()
    return result[0] if result else None


class Wizard:
    """Use one set of pages, capture rules and draft actions on both displays."""
    def __init__(self, ui, values, save, bank=None, *, saved=False, check=False):
        self.ui, self.values, self.save = ui, values, save
        self.draft = None
        self.sequence = None
        self.bank = bank
        self.layout = {k: values[k] for k in ('pad_layout', 'pad_slots', 'piano_start')}
        self.update_slots()
        if check:
            self.listen(check=True)
        elif saved:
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
            hint = 'Layout for all keyboards'
            if key == 'pad_slots':
                hint = f'{len(self.slots)} slots / All keyboards'
            elif key == 'piano_start':
                if not self.notes:
                    continue
                title = 'Starting note'
                if value == pad_layout.AUTO_NOTE:
                    label = 'Auto ' + self.notes[0]
                warning = schema.piano_warning(self.values | self.layout, self.bank)
                hint = warning or f'{self.notes[0]} to {self.notes[-1]} / All keyboards'
            yield Item(f'{title}  {label}', partial(self.ui.choices, title, field.choices, value,
                       partial(self.set_option, key), labels=field.labels), hint, opens_page=True)

    def root(self):
        yield Item('Quick setup', self.pick, 'Map a row of keys', opens_page=True)
        yield Item('Map one key', self.listen, 'Press key, choose action', opens_page=True)
        yield Item('Map by action', self.by_action, 'Choose action, move key', opens_page=True)

    def profiles(self):
        if not self.values['keyboard_maps']:
            yield Item('No keyboards saved', partial(self.ui.push, 'Map keyboard', self.root),
                       'Open keyboard setup', opens_page=True)
        hub = getattr(self.bank, 'pad_hub', None)
        for identity, profile in self.values['keyboard_maps'].items():
            connected = hub.connected_keyboard(identity) if hub else None
            board = connected or Keyboard(identity, profile['name'])
            yield Item(board.name + '  ' + board.label, partial(self.open, board),
                       ('Online / ' if connected else '') + f'{len(profile["keys"])} keys / {board.label}',
                       opens_page=True)

    def pick(self, missing=()):
        self.before_pick = self.layout.copy()
        # A standalone navigation pass must never take a key from the pads
        # the player has just learned. Map one key can still replace it.
        self.missing = tuple(missing)
        self.chosen = list(missing) if self.draft else list(self.slots)
        self.ui.push('Add menu keys' if missing else 'Choose actions', self.checklist, kind='checklist')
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

    def check(self, label, actions, description=''):
        count = sum(a in self.chosen for a in actions)
        mark = 'x' if count == len(actions) else '-' if count else ' '
        hint = 'Uncheck' if mark == 'x' else 'Check'
        return Item(f'[{mark}] {label}', partial(self.toggle, actions),
                    description or f'{hint} / {len(self.chosen)} selected')

    def checklist(self):
        count = len(self.chosen)
        start = f'Start {count} key' + ('s' if count != 1 else '') if count else 'Select actions'
        yield Item(start, self.begin,
                   'Choose actions below' if not count else 'Use free keys only' if self.missing
                   else 'This keyboard only / Slots first')
        if self.missing:
            for action in self.missing:
                yield self.check(action, (action,))
            return
        yield self.check(f'Slots 1-{len(self.slots)}', self.slots, 'Same pad on every page')
        yield self.check('Four arrows', tuple(calculator.NAVIGATE), 'Browse and adjust')
        yield self.check('Open menu', ('Open menu',), 'Add a menu button')
        yield Item('More actions', partial(self.ui.push, 'More actions', self.more_actions),
                   'Pick individual controls', opens_page=True)
        yield from self.layout_rows()
        if count:
            yield Item('Clear selection', self.clear_selection, 'Keep all saved keys')

    def clear_selection(self):
        self.ui.page.index = 0
        self.toggle(tuple(self.chosen))

    def more_actions(self):
        for label, actions in groups(self.values):
            if label == 'Play slots':
                actions = self.slots
            elif label == 'Page pads':
                actions = actions[:self.page_size]
            checked = sum(a in self.chosen for a in actions)
            yield Item(f'{label}  {checked}/{len(actions)}', partial(self.pick_group, label, actions),
                       group_hint(label), opens_page=True)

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
            self.ui.notice = 'Choose at least one action'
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
        self.ui.notice = ''
        self.ui.learn_action = self
        self.ui.learn_batch = object()
        self.ui.push('Press keys', self.batch_rows, kind='learn_key')
        self.ui.page.on_back = self.pause
        self.progress()

    def batch_rows(self):
        seq = self.sequence
        yield Item(self.action_label(self.actions[seq.index]), self.ui.back,
                   seq.notice or 'Esc maps / repeat to pause')
        if seq.index+1 < len(self.actions):
            yield Item('Next  ' + self.action_label(self.actions[seq.index+1]), self.ui.back)
        if seq.last_key:
            yield Item('Last ' + seq.last_key, self.ui.back)
        if self.target:
            yield Item(self.target.label, self.ui.back)

    def action_label(self, action):
        if self.notes and action in self.slots:
            return action + ' ' + self.notes[self.slots.index(action)]
        return action

    def prompt(self, *, panel_button=None):
        """Only physical keys count here. Keep normal menu hints off this screen."""
        seq = self.sequence
        board = self.target if seq else self.draft.keyboard if self.draft else None
        label = f'{board.label}  {board.name}' if board else 'USB or Bluetooth'
        warning = getattr(self.ui, 'notice', '')
        gesture = 'pause' if seq else 'cancel'
        if panel_button is None:
            controls = f'SSH Esc to {gesture}'
        elif panel_button:
            controls = f'Panel {panel_button} to {gesture}'
        else:
            controls = f'Wait {keypad_config.LEARN_TIMEOUT}s to {gesture}'
        if seq is None:
            action = ('Check a key' if self.checking else
                      self.action_label(self.pending_action) if self.pending_action else 'Map one key')
            instruction = 'No sound or edits' if self.checking else 'Esc can be mapped'
            return KeyPrompt(action, label, instruction, controls, warning=warning)
        i = seq.index
        following = self.action_label(self.actions[i+1]) if i+1 < len(self.actions) else ''
        previous = (key_name(seq.keys[i-1]) if seq.keys[i-1] else 'Skipped') if i else ''
        instruction = 'Esc again pauses' if 'Escape' in seq.keys else 'Esc can be mapped'
        return KeyPrompt(self.action_label(self.actions[i]), label, instruction, controls,
                         i+1, len(self.actions), following, previous, warning or seq.notice)

    def progress(self):
        seq = self.sequence
        self.ui.learn_deadline = time.monotonic() + keypad_config.LEARN_TIMEOUT
        self.ui.page.title = f'Key {seq.index+1}/{len(seq.keys)}'
        self.ui.refresh()

    def pause(self):
        seq = self.sequence
        self.ui.notice = ''
        if seq.state == 'press':
            seq.press(keypad_config.PAUSE)
        def options():
            for label, command in seq.options():
                yield Item(label, partial(self.resume, command), seq.notice or self.actions[seq.index])
        self.ui.push('Paused', options)
        self.ui.page.on_back = self.continue_pass

    def continue_pass(self):
        self.sequence.choose('resume')
        self.batch_prompt()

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

    def focus_apply(self):
        pending = self.draft.changes or self.layout_changes()
        self.ui.page.index = 1 if pending else 0
        if not pending:
            self.ui.notice = 'Already mapped'

    def finish_pass(self):
        seq, self.sequence = self.sequence, None
        if not any(seq.keys):
            self.ui.notice = 'No keys assigned'
            return
        self.ui.pop()  # checklist
        if self.draft is None:
            self.open(self.target)
        single = pad_layout.single_page(self.values | self.layout, self.bank)
        learned = set()
        for key, action in zip(seq.keys, self.actions):
            if key:
                # Move a re-learned action off its old device keys. Keep
                # deliberate pairs (page pad and fixed slot) in this pass.
                self.draft.move(key, action, single=single, keep=learned)
                learned.add(key)
        self.ui.refresh()
        self.focus_apply()

    def batch_press(self, key, keyboard):
        if key is not None and keyboard and self.target and keyboard.id != self.target.id:
            self.ui.notice = 'Wrong keyboard / Use ' + self.target.label
            return
        self.ui.notice = ''
        if key is not None:
            if not keyboard:
                self.ui.notice = 'No stable keyboard ID'
                return
            if self.draft:
                # The profile might have been opened while disconnected.
                self.draft.keyboard = keyboard
            if self.missing and self.assignment(key) not in ('Unassigned', 'Disabled'):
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

    def by_action(self):
        def categories():
            for label, actions in groups(self.values):
                yield Item(label, partial(self.action_page, label, actions),
                           group_hint(label), opens_page=True)
        self.ui.push('Map by action', categories)

    def action_page(self, label, actions):
        def options():
            current = self.draft.device_keys if self.draft else {}
            single = pad_layout.single_page(self.values | self.layout, self.bank)
            for action in actions:
                target = shared_action(action, single)
                keys = [key_name(k) for k,v in current.items() if shared_action(v, single) == target]
                hint = 'Moves ' + ', '.join(keys) if keys else 'Press a key to assign'
                yield Item(self.action_label(action), partial(self.listen, action=action), hint)
        self.ui.push(label, options)

    def listen(self, *, action=None, check=False):
        if not self.enabled():
            return
        self.ui.notice = ''
        self.pending_action, self.checking = action, check
        self.ui.learn_action = self
        self.ui.learn_batch = None
        self.ui.learn_deadline = time.monotonic() + keypad_config.LEARN_TIMEOUT
        self.ui.push('Check a key' if check else 'Press a key', self.waiting, kind='learn_key')

    def waiting(self):
        target = self.draft.keyboard if self.draft else None
        if self.checking:
            yield Item('Press any key', self.ui.back, 'No playback or changes')
        elif self.pending_action:
            yield Item(self.action_label(self.pending_action), self.ui.back, 'Press the new key')
        yield Item(target.label if target else 'USB or Bluetooth', self.ui.back,
                   f'{keypad_config.LEARN_TIMEOUT}s / Esc OK / Back cancels')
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
            self.ui.notice = 'Wrong keyboard / Use ' + self.draft.keyboard.label
            return
        self.ui.notice = ''
        self.ui.pop()
        if key is None:
            self.ui.message('No key received', 'Check the keyboard and Auto-connect local HIDs.')
            return
        if not keyboard:
            self.ui.message('No stable ID', 'Try a USB keyboard or paired Bluetooth keyboard.')
            return
        if self.checking:
            self.checked(key, keyboard)
            return
        if self.pending_action:
            self.ui.pop()  # action list
            self.ui.pop()  # categories
        if self.draft is None:
            self.open(keyboard)
        else:
            self.draft.keyboard = keyboard
        if self.pending_action:
            self.draft.move(key, self.pending_action,
                            single=pad_layout.single_page(self.values | self.layout, self.bank))
            self.ui.refresh()
            self.focus_apply()
            return
        self.edit(key)

    def checked(self, key, keyboard):
        """Inspect the same device, manual and shared precedence used on the grid."""
        source, action = binding(self.values, keyboard, key)
        def repeat():
            self.ui.pop()
            self.listen(check=True)
        def edit():
            self.ui.pop()
            self.open(keyboard)
            self.edit(key)
        def rows():
            yield Item(f'{key_name(key)}  {self.action_label(action)}', edit,
                       f'{keyboard.label} / {keyboard.name}', opens_page=True)
            yield Item('Check another key', repeat, 'No playback or changes')
            yield Item('Edit this key', edit, 'Only on ' + keyboard.label, opens_page=True)
        self.ui.push(source, rows, kind='fields')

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
        assigned = draft.device_keys
        missing = [action for action in MENU_KEYS if action not in assigned.values()]
        yield Item('Map next key', self.listen, draft.keyboard.name, opens_page=True)
        if changes or options:
            count = len(changes) + len(options)
            if draft.keys and not draft.original and not draft.keyboard.inherited:
                summary = 'Device keys only / Layout for all' if options else 'Shared keys off on this keyboard'
            elif options:
                summary = 'Layout for all keyboards'
            elif not draft.keys:
                summary = 'Manual keys remain' if draft.keyboard.inherited else 'Use shared keys again'
            else:
                summary = 'Only on ' + draft.keyboard.label
            yield Item(f'Apply {count} change' + ('s' if count > 1 else ''), partial(self.review_menu_keys, missing),
                       summary)
            yield Item('Review changes', partial(self.ui.push, 'Review changes', self.change_rows, kind='fields'),
                       'Includes shared layout' if options else 'Compare old and new', opens_page=True)
        if draft.history:
            yield Item('Undo last edit', self.undo, 'Keep other edits')
        if assigned and missing:
            yield Item(f'Menu keys  {len(MENU_KEYS)-len(missing)}/{len(MENU_KEYS)}', partial(self.pick, missing),
                       'Add missing controls', opens_page=True)
        if assigned:
            yield Item(f'Assigned keys  {len(assigned)}', partial(self.ui.push, 'Assigned keys',
                       self.key_rows, kind='fields'), 'Keys on this device only', opens_page=True)
        yield Item('Map by action', self.by_action, 'Move an existing action', opens_page=True)
        yield Item('Map more keys', self.pick, 'Choose another group', opens_page=True)
        if draft.keys:
            yield Item('Clear mappings', self.clear,
                       'Manual keys remain' if draft.keyboard.inherited else 'Restore shared keys on Apply')

    def key_rows(self):
        changes = self.draft.changes
        for key, action in self.draft.device_keys.items():
            label = ('* ' if key in changes else '') + key_name(key)
            origin = 'Device map' if key in self.draft.keys else 'Manual mapping'
            yield Item(label + '  ' + action, partial(self.edit, key), source_label(origin, action))

    def change_rows(self):
        """Only show pending edits, including the shared scope of layout edits."""
        from preferences import FIELDS
        draft = self.draft
        for field, value in self.layout_changes().items():
            spec = FIELDS[field]
            title = 'Starting note' if field == 'piano_start' else spec.title
            yield Item(f'{title}  {spec.label(value)}', self.ui.back,
                       f'All keyboards / Was {spec.label(self.values[field])}')
        changes = draft.changes
        values = self.values | self.layout
        for key in dict.fromkeys((*draft.keys, *draft.original)):
            if key not in changes:
                continue
            source, previous = binding(self.values, draft.keyboard, key, keys=draft.original)
            new_source, action = binding(values, draft.keyboard, key, keys=draft.keys)
            if key not in draft.keys:
                hint = 'After removal / ' + source_label(new_source, action)
            else:
                hint = 'Was ' + (previous if source == 'Device map' else source_label(source, previous))
            yield Item(f'{key_name(key)}  {action}', partial(self.edit, key), hint)

    def undo(self):
        self.draft.undo()
        self.ui.refresh()

    def clear(self):
        self.draft.clear()
        self.ui.page.index = 0
        self.ui.refresh()

    def assignment(self, key):
        draft = self.draft
        return binding(self.values | self.layout, draft.keyboard, key, keys=draft.keys)[1]

    def edit(self, key):
        draft = self.draft
        def assign(action):
            draft.assign(key, action)
            self.ui.refresh()
            if len(self.ui.page.items) == 1:  # Last assigned key or pending change removed.
                self.ui.pop()
            if self.ui.page.title == draft.keyboard.label:
                self.ui.page.index = 0  # Map next key

        after = None
        if key in draft.keys:
            remaining = draft.keys.copy()
            del remaining[key]
            after = source_label(*binding(self.values | self.layout, draft.keyboard, key, keys=remaining))
        source, current = binding(self.values | self.layout, draft.keyboard, key, keys=draft.keys)
        action_picker(self.ui, self.values, key, assign, device=draft.keyboard.label,
                      current=current, source=source, remove_hint=after)

    def review_menu_keys(self, missing):
        """Only interrupt Apply if the keyboard driving this menu loses controls."""
        draft = self.draft
        hub = getattr(self.bank, 'pad_hub', None)
        router = getattr(getattr(hub, 'controls', None), 'keypad_router', None)
        owner = hub.keyboard_for(router.owner) if router and router.owner else None
        previous = dict(draft.keyboard.inherited) | draft.original
        if (not owner or owner.id != draft.keyboard.id or not draft.keys or not missing or
                (previous and set(missing).isdisjoint(previous.values()))):
            return self.apply()

        def add_keys():
            self.ui.pop()
            self.pick(missing)

        def accept():
            self.ui.pop()
            return self.apply()

        def choices():
            yield Item('Add menu keys', add_keys, f'Missing {len(missing)} of {len(MENU_KEYS)} on this keyboard',
                       opens_page=True)
            yield Item('Apply anyway', accept, 'Use another controller or SSH')

        self.ui.push('Menu keys missing', choices)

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


def terminal(win, values, choose, on_change=None, *, saved=False, check=False):
    """Use the active sampler's HID readers when launched from the TUI."""
    form = Form()
    form.notice = ''
    # Match the surrounding Settings page on the panel. A one-key check
    # can pop its capture prompt directly back to the caller.
    form.push(calculator.MENU_TITLE, lambda: ())
    result = None

    def save():
        nonlocal result
        status = (on_change() or '') if on_change else 'Keyboard mapped. Press S to save.'
        if isinstance(status, str) and status.startswith('Not saved.'):
            raise ValueError(status)
        result = status

    bank = win.router.hub.controls.bank if isinstance(win, pad_navigation.Window) else None
    setup = Wizard(form, values, save, bank, saved=saved, check=check)
    while result is None and len(form.stack) > 1:
        page = form.page
        if page.kind == 'learn_key':
            try:
                if setup.sequence is not None:
                    # Preserve quick taps queued in the same evdev packet.
                    with keypad_config.key_reader(win, values, identify=True) as read:
                        while form.kind == 'learn_key':
                            rows = form.page.items[:-1]
                            event = read(form.page.title, rows=[r.label for r in rows],
                                         info=form.notice or rows[0].hint, wizard=True,
                                         key_prompt=setup.prompt())
                            if event is None:
                                form.back()  # Terminal Escape pauses without assigning a key.
                            else:
                                setup.press(*event)
                    continue
                event = keypad_config.capture(win, values, page.title, identify=True,
                                              rows=[r.label for r in page.items[:-1]],
                                              info=form.notice or page.items[0].hint,
                                              key_prompt=setup.prompt())
            except (ValueError, ImportError, OSError) as exc:
                form.back()
                if len(form.stack) == 1:
                    return str(exc)
                form.notice = str(exc)
                continue
            if event is None:
                form.pop()
                form.notice = ''
            else:
                setup.press(*event)
            continue
        # Both menus supply their own Back row.
        index = choose(win, page.title, [r.label for r in page.items[:-1]], min(page.index, len(page.items)-2),
                       lambda i: form.notice or page.items[i].hint, checklist=page.kind == 'checklist')
        form.notice = ''
        if index is None:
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
    return result or ''
