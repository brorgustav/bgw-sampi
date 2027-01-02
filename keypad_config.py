"""Shared numpad bindings for performance and four-way menu navigation."""
from contextlib import contextmanager
import time

import bgwxchords
import calculator
from calculator import key_name
from keyboard_maps import automatic_slots, shared_action
import sequence_controls
import pad_layout
import sound_layers
import pad_navigation as nav
from sampler_menu import CANCEL, ENTER, NAV, menu_key, navigate, screen, prompt


LEARN_TIMEOUT = 15
# Menu Back and terminal Escape are commands. A physical KEY_ESC is a
# perfectly good controller key, including on an already mapped keyboard.
PAUSE = object()
# Keep the four strip/menu directions together and reuse the exact saved names.
LEARN_ACTIONS = tuple(dict.fromkeys((*calculator.NAVIGATE, *calculator.ACTIONS)))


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
        ('Layers', sound_layers.MENU),
        ('Edit & files', available),
    ):
        choices = tuple(a for a in actions if a in remaining)
        if choices:
            remaining.difference_update(choices)
            yield label, choices


GROUP_HINTS = {
    'Navigation': 'Menu and strip controls',
    'Play slots': 'Same sample on every page',
    'Page pads': 'Follows the current page',
    'Play & record': 'Play, loop or record',
    'Level & gain': 'Master, sample and input',
    'Sequencer': 'Tempo, transport and takes',
    'Chords': 'Chord Mode controls',
    'Layers': 'A and B layer controls',
    'Edit & files': 'Copy, undo and library',
}


def group_hint(title):
    return GROUP_HINTS[title]


def learn_actions(values):
    return sound_layers.available_actions(LEARN_ACTIONS, values)


def learn_rows(values, actions=None):
    """Show every function, including ones no physical key currently reaches."""
    bindings = {a: [] for a in (learn_actions(values) if actions is None else actions)}
    for key in calculator.DEFAULTS:
        action = values[calculator.field(key)]
        if action != 'Disabled' and action in bindings:
            bindings[action].append(f'[{key_name(key)}]')
    for key, slot in automatic_slots(values).items():
        if (action := f'Play slot {slot}') in bindings:
            bindings[action].append(f'[{key_name(key)} auto]')
    return [f'{action}  ' + (' '.join(keys) or 'Unassigned')
            if action != 'Disabled' else 'Disabled  Unmap a key'
            for action, keys in bindings.items()]


def learn_menu(values, group=None):
    """Keep the original four direction shortcuts first, then group other actions."""
    sections = {label: tuple(a for a in actions if a not in calculator.NAVIGATE)
                for label, actions in groups(values)}
    actions = sections[group] if group else tuple(calculator.NAVIGATE)
    for action, label in zip(actions, learn_rows(values, actions)):
        hint = 'Hold key + pad' if action in calculator.CLIPBOARD_ACTIONS else 'Moves this shared action'
        yield label, hint, action, None
    if not group:
        for label in sections:
            yield label, group_hint(label), None, label
        yield 'Unmap a key', 'Disable one shared key', 'Disabled', None


def learned_bindings(values, key, action, bank=None):
    """Move one action to a single key. The caller saves all edits together."""
    if action not in LEARN_ACTIONS or key not in calculator.DEFAULTS:
        raise ValueError('Unknown key or action')
    field = calculator.field(key)
    edits = {field: action} if values[field] != action else {}
    if action == 'Disabled':
        return edits
    single = pad_layout.single_page(values, bank)
    target = shared_action(action, single)
    for other in calculator.DEFAULTS:
        old = calculator.field(other)
        if old != field and shared_action(values[old], single) == target:
            edits[old] = 'Disabled'
    return edits


def learn_by_action(win, values, choose, on_change=None):
    """Learning a function replaces its previous shared key assignments."""
    bank = win.router.hub.controls.bank if isinstance(win, nav.Window) else None
    group, parent, row, message = None, 0, 0, ''
    footer = '← back  → select  +/- move  ' + ('Auto-save' if on_change else 'S save')
    while True:
        items = list(learn_menu(values, group))
        labels = [label + (' >' if child else '') for label, _, _, child in items]
        _, hint, action, child = items[row]
        code = menu_key(win, 'Shared / ' + (group or 'Learn by action'), labels, row,
                        message or hint,
                        footer=footer, browse=True)
        if code in CANCEL:
            if group:
                group, row, message = None, parent, ''
                continue
            return
        if code in (ord('s'), ord('S')):
            return 'save'
        if code in NAV:
            row = navigate(win, code, row, len(items))
            message = ''
        if code not in ENTER:
            continue
        if child:
            group, parent, row, message = child, row, 0, ''
            continue
        try:
            key = capture(win, values, 'Press a key', rows=[action],
                          info=f'Press a numpad or keyboard key within {LEARN_TIMEOUT} seconds.')
        except (ValueError, ImportError, OSError) as exc:
            message = str(exc)
            continue
        if key is None:
            message = 'Cancelled. No keys changed.'
            continue
        field = calculator.field(key)
        previous = values[field]
        edits = learned_bindings(values, key, action, bank)
        if not edits:
            message = f'{key_name(key)} is already set to {action}.'
            continue
        if previous not in ('Disabled', action) and choose(
                win, f'Replace {key_name(key)}?', ['Cancel', 'Replace'],
                message=f'{previous} -> {action}') != 1:
            message = f'Kept {key_name(key)} on {previous}.'
            continue
        values.update(edits)
        status = on_change() if on_change else 'Press S to save.'
        message = status if status.startswith('Not saved') else f'{key_name(key)} -> {action}. {status}'


class DuplicateKeys:
    """Preview shared-map removals without changing the map while navigating."""
    def __init__(self, values, bank=None):
        grouped = {}
        custom = set()
        # A page key can reach different pads after a page turn. Only collapse
        # it with an absolute slot when the entire bank fits on the page.
        single = pad_layout.single_page(values, bank)
        for key, default in calculator.DEFAULTS.items():
            action = values[calculator.field(key)]
            if action == 'Disabled':
                continue
            if action != default:
                custom.add(key)
            action = shared_action(action, single)
            grouped.setdefault(action, []).append(key)
        self.groups = {action: keys for action, keys in grouped.items() if len(keys) > 1}
        self.keep = {}
        self.first = {}
        for action, keys in self.groups.items():
            learned = [k for k in keys if k in custom]
            # Older preferences have no timestamp. Do not guess which of two
            # custom keys was learned most recently or drop stock pairs by default.
            self.keep[action] = learned[0] if len(learned) == 1 else None
            self.first[action] = (learned or keys)[0]

    def edits(self):
        return {calculator.field(key): 'Disabled' for action, keys in self.groups.items()
                if self.keep[action] for key in keys if key != self.keep[action]}

    def rows(self):
        yield 'One per action', 'Prefer custom keys, then the first listed key'
        yield 'Keep all keys', 'Clear the proposed removals'
        for action, keys in self.groups.items():
            selected = self.keep[action]
            label = 'Keep '+key_name(selected) if selected else 'Keep all'
            yield f'{action}  {label}', ' '.join('['+key_name(key)+']' for key in keys)
        count = len(self.edits())
        yield f'Unassign {count} key' + ('s' if count != 1 else ''), 'Apply these changes to the shared map'

    def options(self, action):
        choices = [None, *self.groups[action]]
        labels = ['Keep all', *('Keep '+key_name(k) for k in choices[1:])]
        return choices, labels, choices.index(self.keep[action])


def remove_duplicates(win, values, choose, on_change=None):
    bank = win.router.hub.controls.bank if isinstance(win, nav.Window) else None
    draft = DuplicateKeys(values, bank)
    if not draft.groups:
        return 'No duplicate bindings.'
    row = 0
    while True:
        labels, hints = zip(*draft.rows())
        # Leave each proposed survivor visible in the list. Open it for all keys.
        row = choose(win, 'Remove duplicates', labels, row,
                     message='Choose which keys to keep. Esc cancels.')
        if row is None:
            return 'Cancelled. Keys unchanged.'
        if row == 0:
            draft.keep.update(draft.first)
        elif row == 1:
            draft.keep = dict.fromkeys(draft.groups)
        elif row == len(labels)-1:
            edits = draft.edits()
            if not edits:
                return 'No keys changed.'
            if choose(win, labels[row]+'?', ['Cancel','Unassign'], message=hints[row]) != 1:
                continue
            values.update(edits)
            return on_change() if on_change else 'Duplicates removed. Press S to save.'
        else:
            action = tuple(draft.groups)[row-2]
            keys, options, index = draft.options(action)
            pick = choose(win, action, options, index, message=hints[row])
            if pick is not None:
                draft.keep[action] = keys[pick]


class KeySequence:
    """Consecutive physical presses with duplicate detection and pause controls."""

    def __init__(self, count):
        self.keys = [None] * count
        self.index = 0
        self.state = 'press'
        self.redo = False
        self.notice = ''

    @property
    def last_key(self):
        if self.index and not self.redo and self.keys[self.index-1]:
            return f'{self.index:02}  {key_name(self.keys[self.index-1])}'
        return ''

    def press(self, key):
        if key is None or key is PAUSE or (key == 'Escape' and key in self.keys):
            self.notice = 'No key received' if key is None else ''
            self.state = 'options'
        elif key not in calculator.DEFAULTS:
            self.notice = 'Unsupported key'
        elif key in self.keys and self.keys.index(key) != self.index:
            self.notice = f'{key_name(key)} used on {self.keys.index(key)+1:02}'
        else:
            self.keys[self.index] = key
            self.advance()

    def advance(self):
        self.notice = ''
        if self.redo or self.index == len(self.keys)-1:
            self.redo = False
            self.state = 'review'
        else:
            self.index += 1
            self.state = 'press'

    def options(self, noun='action'):
        yield 'Continue', 'resume'
        yield ('Skip this ' + noun) if not self.redo else 'Clear this step', 'skip'
        if self.index and not self.redo:
            yield 'Undo last key', 'undo'
        if any(self.keys):
            yield 'Review now', 'review'
        yield 'Cancel setup', 'cancel'

    def choose(self, action):
        self.notice = ''
        self.state = 'press'
        if type(action) is int:
            self.index = action
            self.redo = True
        elif action == 'undo':
            self.index -= 1
            self.keys[self.index] = None
        elif action == 'skip':
            self.keys[self.index] = None
            self.advance()
        elif action == 'review':
            self.redo = False
            self.state = 'review'


class SlotLearner(KeySequence):
    """One draft for the terminal and panel. Only Apply writes to the shared map."""

    def __init__(self, values, bank=None):
        super().__init__(pad_layout.learn_count(values, bank))
        self.notes = ()
        if values['pad_layout'] == pad_layout.PIANO:
            first = pad_layout.first_note(values['piano_start'], values['midi_root'])
            self.notes = pad_layout.octave(first, len(self.keys)).notes

    @property
    def title(self):
        if self.state == 'review':
            return 'Review keys'
        note = ' ' + self.notes[self.index] if self.notes else ''
        return f'Slot {self.index+1:02}/{len(self.keys)}{note}'

    def choices(self, values):
        if self.state == 'options':
            yield from self.options('slot')
        elif self.state == 'review':
            count = len(self.keys) - self.keys.count(None)
            if count:
                yield f'Apply {count} key' + ('s' if count > 1 else ''), 'apply'
            yield 'Cancel setup', 'cancel'
            for i, key in enumerate(self.keys):
                old = values[calculator.field(key)] if key else 'Disabled'
                changed = old not in ('Disabled', f'Play slot {i+1}')
                was = ' / was ' + old if changed else ''
                yield f'{i+1:02}  {key_name(key) if key else "Skipped"}{was}', i

    def edits(self):
        return {calculator.field(key): f'Play slot {i+1}'
                for i, key in enumerate(self.keys) if key}


def learn_slots(win, values, choose, on_change=None):
    """Learn absolute slots across pages without changing the map mid-session."""
    bank = win.router.hub.controls.bank if isinstance(win, nav.Window) else None
    draft = SlotLearner(values, bank)
    while True:
        if draft.state == 'press':
            # Keep the same HID readers until the user pauses or finishes.
            with key_reader(win, values) as read:
                while draft.state == 'press':
                    rows = ['Press a key for this sample']
                    if draft.last_key:
                        rows.append('Last slot  ' + draft.last_key)
                    draft.press(read(draft.title, rows=rows,
                                     info=draft.notice or 'One key per slot. Review before applying.',
                                     wizard=True))
        labels, actions = zip(*draft.choices(values))
        message = draft.notice or ('Select a slot to redo. Apply replaces the listed keys.'
                                   if draft.state == 'review' else 'Esc discards this setup.')
        index = choose(win, draft.title, labels, message=message)
        if index is None or actions[index] == 'cancel':
            return 'Learning cancelled. Mappings unchanged.'
        if actions[index] == 'apply':
            values.update(draft.edits())
            return on_change() if on_change else 'Slots learned. Press S to save.'
        draft.choose(actions[index])


def keymaps(win, action, values, choose, on_change=None):
    """Save a named copy immediately. Loading follows the normal settings save path."""
    import numpad_maps as maps
    if action == 'Save keymap':
        fallback = maps.suggestion()
        name = prompt(win, 'Save keymap', hint=f'Enter a name or leave blank for {fallback}.')
        if name is None:
            return ''
        name = name or fallback
        maps.save(name, values)
        return 'Saved keymap ' + name + ('' if on_change else '. S saves active keys.')

    names = maps.names()
    if not names:
        return 'No saved keymaps. Choose Save keymap first.'
    index = 0
    while True:
        index = choose(win, 'Saved keymaps', names, index, 'Shared performance and navigation bindings')
        if index is None:
            return ''
        name = names[index]
        while True:
            choice = choose(win, name, ['Load', 'Replace', 'Delete'],
                            message='Load these keys or manage this saved copy.')
            if choice is None:
                break
            if choice == 0:
                edits = maps.differences(name, values)
                if not edits:
                    return 'Already using ' + name
                if choose(win, f'Load {name}?', ['Cancel', 'Load'],
                          message=f'Change {len(edits)} key assignments. Keep device settings.') != 1:
                    continue
                values.update(edits)
                if on_change:
                    return on_change()
                return f'Loaded {name}. Press S to apply.'
            if choice == 1:
                if choose(win, f'Replace {name}?', ['Cancel', 'Replace'],
                          message='Overwrite this copy with the current keys.') != 1:
                    continue
                maps.save(name, values, replace=True)
                return 'Replaced keymap ' + name
            if choose(win, f'Delete {name}?', ['Cancel', 'Delete'],
                      message='Keep the current assignments.') == 1:
                maps.delete(name)
                return 'Deleted keymap ' + name


def capture(win, values, title, *, device_only=False, rows=None, info=None,
            gamepad_only=False, bluetooth_id=None, identify=False, key_prompt=None):
    with key_reader(win, values, device_only=device_only, gamepad_only=gamepad_only,
                    bluetooth_id=bluetooth_id, default_rows=rows, identify=identify) as read:
        return read(title, info=info, key_prompt=key_prompt)


def keyboard_inputs(values, devices):
    """Mirror the sampler's enabled readers during standalone keyboard setup."""
    import controllers
    routes = {controllers.identity(p['path']): p['keys'] if p['enabled'] else None
              for p in values['extra_pads']}
    if values['keypad_device']:
        routes[controllers.identity(values['keypad_device'])] = {}
    if any(calculator.bluetooth_id(path) for path in routes):
        for address, path in calculator.bluetooth_nodes():
            if address.lower() in routes:
                routes[path] = routes[address.lower()]
    fallback = {} if values['all_keyboards'] else None
    return {d: keys for d in devices if (keys := routes.get(d.path, fallback)) is not None}


@contextmanager
def key_reader(win, values, *, device_only=False, gamepad_only=False,
               bluetooth_id=None, default_rows=None, identify=False):
    """Reuse real HID readers across prompts and close them before menu navigation."""
    from terminal_ui import hid_keys, terminal_key
    running = isinstance(win, nav.Window)
    polling = isinstance(win, nav.PollingWindow)
    raw = win.win if polling else win
    path = '' if gamepad_only or identify else values['keypad_device']
    if gamepad_only:
        default_rows = default_rows or ['Press a gamepad button or move the D-pad.', 'Use Bluetooth or USB gamepad mode.']
        if not values.get('bluetooth_enabled', True):
            default_rows = ['USB only. Bluetooth is off.', 'Enable Bluetooth > Bluetooth power and save.', *default_rows[:1]]
        if running and not getattr(win.router.hub.discovery, 'gamepads', False):
            raise ValueError('Enable Gamepad input and restart Sampi or test in sampi-config.')
    pad = calculator.LocalPad(path, values['exclusive_numpad']) if path and not running else None
    discovered = {}
    inherited = {}
    scan = None
    next_scan = 0
    if not running and (identify or gamepad_only or (values.get('all_keyboards') and (not device_only or not path))):
        from local_hid import Discovery, sync_readers
        scan = Discovery([path], values.get('bluetooth_enabled', True),
                         keyboards=not gamepad_only, gamepads=gamepad_only)
    # Both kinds of in-app window must keep polling after Learn, including
    # when only an SSH keyboard is present and there is no local HID router.
    delay = raw.getdelay() if hasattr(raw, 'getdelay') else (10 if polling else -1)
    physical = set()
    session = object()

    def read(title, *, rows=None, info=None, wizard=False, key_prompt=None):
        nonlocal scan, next_scan, inherited
        batch = session if wizard else None
        screen(win, title, rows or default_rows or ['Press a local keyboard, numpad or controller key'],
               message=info or f'Waiting up to {LEARN_TIMEOUT} seconds.', key_prompt=key_prompt,
               footer='HID Esc maps / repeat or SSH Esc pauses' if wizard else
                      'HID Esc OK / SSH Esc cancels' if identify else 'Esc or Q cancel')
        deadline = time.monotonic() + LEARN_TIMEOUT
        typed = None
        while time.monotonic() < deadline:
            key = None
            keyboard = None
            if polling and not win.active():
                raise RuntimeError('Audio stream stopped')
            if running:
                router = win.router
                router.repeat = None
                event = router.hub.poll(learn=True, batch=batch)
                if event:
                    if isinstance(event[0], calculator.KeyUp):
                        router.handle(event, time.monotonic(), nested=True)
                        continue  # Drain the following press before reading its terminal copy.
                    elif bool(event[1].get('gamepad')) == gamepad_only:
                        key = event[0]
                        if identify:
                            keyboard = router.hub.keyboard_for(event[2])
            else:
                if pad:
                    key = pad.poll(learn=True, batch=batch)
                if scan and time.monotonic() >= next_scan:
                    # No sampler thread in standalone sampi-config. Keep existing
                    # readers across scans so a new press cannot fall in a gap.
                    next_scan = time.monotonic() + 1
                    try:
                        scan.scan()
                    except ImportError:
                        if gamepad_only or identify:
                            raise ValueError('Install python3-evdev and retry.')
                        scan = None  # The terminal still works without evdev.
                    except (OSError, ValueError, RuntimeError):
                        pass  # Retry while a device is being attached.
                    else:
                        devices = scan.devices
                        if identify:
                            inherited = keyboard_inputs(values, devices)
                            devices = tuple(inherited)
                        if bluetooth_id:
                            # A press from a second controller must not verify this pairing.
                            paths = {path for address, path in calculator.bluetooth_nodes()
                                     if address.lower() == bluetooth_id.lower()}
                            devices = tuple(d for d in devices if d.bluetooth and d.path in paths)
                        sync_readers(discovered, devices, values)
                for other in discovered.values():
                    if key is not None:
                        break
                    key = other.poll(learn=True, batch=batch)
                    if identify and key is not None and other.keyboard:
                        keyboard = other.keyboard.with_keys(inherited[other.hid])
            if key in calculator.DEFAULTS:
                if wizard:
                    physical.add(key)
                if running and typed is not None and key in hid_keys(typed):
                    router.hub.terminal_echo((key,))
                if identify:
                    if not running:
                        # The same press may still be queued as a local Enter or arrow.
                        import curses
                        from local_hid import via_ssh
                        if not via_ssh():
                            try:
                                curses.flushinp()
                            except curses.error:
                                pass
                    return key, keyboard
                return key
            if typed == chr(27):
                # The local terminal can echo the same Escape we just learned.
                # Always give evdev one poll first. SSH has no local HID echo.
                if running and router.hub.terminal_echo(('Escape',)):
                    typed = None
                    continue
                if not running and 'Escape' in physical:
                    from local_hid import via_ssh
                    if not via_ssh():
                        physical.discard('Escape')
                        typed = None
                        continue
                return PAUSE if wizard and not identify else None
            if identify:
                # SSH can navigate and cancel, but cannot supply device identity.
                typed = terminal_key(raw, True)
                continue
            # A local key can wake getch before the next HID poll. Prefer its
            # exact physical name (e.g. Row 4 versus keypad 4) when available.
            if typed is not None and not gamepad_only and not device_only:
                # A non-isolated keyboard also sends terminal text. Its echo must
                # never turn a learned Row 1 into a second binding for KP1.
                if wizard and not physical.isdisjoint(hid_keys(typed)):
                    typed = None
                    continue
                if wizard and values['pad_layout'] == pad_layout.PIANO and typed in calculator.PIANO_PUNCTUATION:
                    return calculator.PIANO_PUNCTUATION[typed]
                button = calculator.terminal_button(typed)
                if button in calculator.DEFAULTS:
                    return button
                names = hid_keys(typed)
                if len(names) == 1 and names[0] in calculator.DEFAULTS:
                    return names[0]
            typed = terminal_key(raw, True)
            if not wizard and typed in ('q', 'Q'):
                return None
        if identify:
            if scan and scan.error:
                raise ValueError(scan.error)
            raise ValueError('No key. Check Auto-connect local HIDs. For isolated keys use Settings in Sampi.')
        if wizard:
            return None
        if gamepad_only:
            if scan and scan.error:
                raise ValueError(scan.error)
            if not values.get('bluetooth_enabled', True):
                raise ValueError('No USB gamepad input. Enable Bluetooth power and save for wireless play.')
            raise ValueError('No gamepad input. Check Bluetooth, controller mode and input access.')
        raise ValueError(f'No key received. Check {calculator.MENU_TITLE} > Input options > Setup or learn in the running sampler.')

    raw.timeout(40)
    if running:
        win.router.capturing_keys = True
    try:
        yield read
    finally:
        if running:
            win.router.capturing_keys = False
            if identify and win.router.owner:
                win.router.mirror(None)
        raw.timeout(delay)
        if pad:
            pad.close()
        for other in discovered.values():
            other.close()


def learn_navigation(win, values, choose, *, on_change=None):
    """Apply all four bindings together after the user reviews them."""
    if choose(win, 'Learn navigation', ['Start', 'Cancel'],
              message='Four keys for the strip and menus. Esc cancels without changes.') != 0:
        return 'Learning cancelled.'
    learned = {}
    try:
        for action in calculator.NAVIGATE:
            key = capture(win, values, 'Press key for ' + action,
                          info='Esc cancels. Complete all four keys to apply.')
            if key is None:
                return 'Learning cancelled. Mappings unchanged.'
            if key in learned:
                return 'Key used twice. Mappings unchanged.'
            learned[key] = action
    except (ValueError, ImportError, OSError) as exc:
        return str(exc) + ' Mappings unchanged.'
    summary = '  '.join(f'{key_name(key)} {calculator.NAVIGATE[a]}' for key, a in learned.items())
    if choose(win, 'Replace these performance keys?', ['Apply', 'Cancel'], message=summary) != 0:
        return 'Learning cancelled. Mappings unchanged.'
    values.update({calculator.field(key): action for key, action in learned.items()})
    return on_change() if on_change else 'Navigation learned. Press S to save.'
