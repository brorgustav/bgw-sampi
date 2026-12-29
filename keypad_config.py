"""Shared numpad bindings for performance and four-way menu navigation."""
import time

import calculator
import pad_navigation as nav
from sampler_menu import CANCEL, ENTER, NAV, menu_key, navigate, screen, prompt


LEARN_TIMEOUT = 15
# Keep the four strip/menu directions together and reuse the exact saved names.
LEARN_ACTIONS = tuple(dict.fromkeys((*calculator.NAVIGATE, *calculator.ACTIONS)))


def learn_rows(values):
    """Show every function, including ones no physical key currently reaches."""
    bindings = {a: [] for a in LEARN_ACTIONS}
    for key in calculator.DEFAULTS:
        action = values[calculator.field(key)]
        if action != 'Disabled':
            bindings[action].append(f'[{key}]')
    return [f'{action}  ' + (' '.join(keys) or 'Unassigned')
            if action != 'Disabled' else 'Disabled  Unmap a key'
            for action, keys in bindings.items()]


def learn_by_action(win, values, choose, on_change=None):
    """Stay on the selected action so several keys can be learned in one visit."""
    from config_schema import set_value
    row, message = 0, ''
    footer = 'Enter learn  Esc back  ' + ('Auto-save' if on_change else 'S save')
    while True:
        hint = ('Hold this key and press a pad on the same controller.'
                if LEARN_ACTIONS[row] in calculator.CLIPBOARD_ACTIONS
                else 'Choose a function. [Keys] show the shared bindings.')
        code = menu_key(win, 'Numpad / Learn by action', learn_rows(values), row,
                        message or hint,
                        footer=footer, browse=True)
        if code in CANCEL:
            return
        if code in (ord('s'), ord('S')):
            return 'save'
        if code in NAV:
            row = navigate(win, code, row, len(LEARN_ACTIONS))
            message = ''
        if code not in ENTER:
            continue
        action = LEARN_ACTIONS[row]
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
        if previous == action:
            message = f'{key} is already set to {action}.'
            continue
        if previous != 'Disabled' and choose(
                win, f'Replace mapping for {key}?', ['Cancel', 'Replace'],
                message=f'{previous} -> {action}') != 1:
            message = f'Kept {key} on {previous}.'
            continue
        set_value(values, field, action)
        status = on_change() if on_change else 'Press S to save.'
        message = status if status.startswith('Not saved') else f'{key} -> {action}. {status}'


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
            gamepad_only=False, bluetooth_id=None):
    """Read the raw key before menu translation, including from a running Hub."""
    from terminal_ui import hid_keys, terminal_key
    running = isinstance(win, nav.Window)
    polling = isinstance(win, nav.PollingWindow)
    raw = win.win if polling else win
    path = '' if gamepad_only else values['keypad_device']
    if gamepad_only:
        rows = rows or ['Press a gamepad button or move the D-pad.', 'Use Bluetooth or USB gamepad mode.']
        if not values.get('bluetooth_enabled', True):
            rows = ['USB only. Bluetooth is off.', 'Enable Bluetooth > Bluetooth power and save.', *rows[:1]]
        if running and not getattr(win.router.hub.discovery, 'gamepads', False):
            raise ValueError('Enable Gamepad input and restart Sampi or test in sampi-config.')
    pad = calculator.LocalPad(path, values['exclusive_numpad']) if path and not running else None
    discovered = {}
    scan = None
    next_scan = 0
    if not running and (gamepad_only or (values.get('all_keyboards') and (not device_only or not path))):
        from local_hid import Discovery, sync_readers
        scan = Discovery([path], values.get('bluetooth_enabled', True),
                         keyboards=not gamepad_only, gamepads=gamepad_only)
    delay = raw.getdelay() if hasattr(raw, 'getdelay') else (-1 if not running else 10)
    screen(win, title, rows or ['Press a local keyboard, numpad or controller key'],
           message=info or f'Waiting up to {LEARN_TIMEOUT} seconds.', footer='Esc or Q cancel')
    raw.timeout(40)
    try:
        deadline = time.monotonic() + LEARN_TIMEOUT
        typed = None
        while time.monotonic() < deadline:
            key = None
            if polling and not win.active():
                raise RuntimeError('Audio stream stopped')
            if running:
                router = win.router
                router.repeat = None
                event = router.hub.poll(learn=True)
                if event:
                    if isinstance(event[0], calculator.KeyUp):
                        router.handle(event, time.monotonic(), nested=True)
                        continue  # Drain the following press before reading its terminal copy.
                    elif bool(event[1].get('gamepad')) == gamepad_only:
                        key = event[0]
            else:
                if pad:
                    key = pad.poll(learn=True)
                if scan and time.monotonic() >= next_scan:
                    # No sampler thread in standalone sampi-config. Keep existing
                    # readers across scans so a new press cannot fall in a gap.
                    next_scan = time.monotonic() + 1
                    try:
                        scan.scan()
                    except ImportError:
                        if gamepad_only:
                            raise ValueError('Install python3-evdev and retry.')
                        scan = None  # The terminal still works without evdev.
                    except (OSError, ValueError, RuntimeError):
                        pass  # Retry while a device is being attached.
                    else:
                        devices = scan.devices
                        if bluetooth_id:
                            # A press from a second controller must not verify this pairing.
                            paths = {path for address, path in calculator.bluetooth_nodes()
                                     if address.lower() == bluetooth_id.lower()}
                            devices = tuple(d for d in devices if d.bluetooth and d.path in paths)
                        sync_readers(discovered, devices, values)
                for other in discovered.values():
                    if key is not None:
                        break
                    key = other.poll(learn=True)
            if key in calculator.DEFAULTS:
                if running and typed is not None and key in hid_keys(typed):
                    router.hub.terminal_echo((key,))
                return key
            # A local key can wake getch before the next HID poll. Prefer its
            # exact physical name (e.g. Row 4 versus keypad 4) when available.
            if typed is not None and not gamepad_only and not device_only:
                button = calculator.terminal_button(typed)
                if button in calculator.DEFAULTS:
                    return button
                names = hid_keys(typed)
                if len(names) == 1 and names[0] in calculator.DEFAULTS:
                    return names[0]
            typed = terminal_key(raw, True)
            if typed in ('q', 'Q', chr(27)):
                return None
        if gamepad_only:
            if scan and scan.error:
                raise ValueError(scan.error)
            if not values.get('bluetooth_enabled', True):
                raise ValueError('No USB gamepad input. Enable Bluetooth power and save for wireless play.')
            raise ValueError('No gamepad input. Check Bluetooth, controller mode and input access.')
        raise ValueError('No key received. Check Numpad > Setup or learn in the running sampler.')
    finally:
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
    summary = '  '.join(f'{key} {calculator.NAVIGATE[a]}' for key, a in learned.items())
    if choose(win, 'Replace these performance keys?', ['Apply', 'Cancel'], message=summary) != 0:
        return 'Learning cancelled. Mappings unchanged.'
    values.update({calculator.field(key): action for key, action in learned.items()})
    return on_change() if on_change else 'Navigation learned. Press S to save.'
