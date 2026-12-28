"""Calculator setup. Keep the saved per-key format for both mapping layers."""
import time

import calculator
import pad_navigation as nav
from sampler_menu import menu_key, screen, columns, prompt, ENTER, NAV, navigate

ACTIONS = ('Back', 'OK', 'Up', 'Down', 'Left', 'Right', 'Home', 'End',
           'Page up', 'Page down', 'Fine', 'Reset', 'Preview', 'Stop', 'Save', 'Tab')
REQUIRED = {'Back', 'OK', 'Up', 'Down'}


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
        index = choose(win, 'Saved keymaps', names, index, 'Performance keys and menu keys')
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


def assigned(values, action):
    return [k for k in nav.DEFAULTS if values[nav.field(k)] == action]


def bind(values, action, old, key):
    """Move one binding, swapping occupied keys without losing other aliases."""
    if old == key:
        return
    displaced = values[nav.field(key)] if key else 'Disabled'
    if not old and displaced in REQUIRED and len(assigned(values, displaced)) == 1:
        raise ValueError(f'Keep a key for {displaced}. Choose another key.')
    if not key and action in REQUIRED and len(assigned(values, action)) == 1:
        raise ValueError(f'Keep a key for {action}. Choose another key.')
    if old:
        values[nav.field(old)] = displaced
    if key:
        values[nav.field(key)] = action


def capture(win, values, title, *, device_only=False, rows=None, info=None):
    """Read the raw key before menu translation, including from a running Hub."""
    from terminal_ui import terminal_key
    running = isinstance(win, nav.Window)
    raw = win.win if running else win
    path = values['keypad_device']
    pad = calculator.LocalPad(path, values['exclusive_numpad']) if path and not running else None
    discovered = {}
    scan = None
    next_scan = 0
    if not running and values.get('all_keyboards') and (not device_only or not path):
        from local_hid import Discovery
        scan = Discovery([path], values.get('bluetooth_enabled', True))
    delay = raw.getdelay() if hasattr(raw, 'getdelay') else (-1 if not running else 10)
    screen(win, title, rows or ['Press a local keyboard, numpad or controller key'], message=info or 'Waiting up to 15 seconds.',
           footer='Esc or Q cancel')
    raw.timeout(40)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            key = None
            if running:
                if not win.active():
                    raise RuntimeError('Audio stream stopped')
                router = win.router
                router.repeat = None
                event = router.hub.poll(learn=True)
                if event:
                    if isinstance(event[0], calculator.KeyUp):
                        router.handle(event, time.monotonic(), nested=True)
                    else:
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
                        scan = None  # The terminal still works without evdev.
                    except (OSError, ValueError, RuntimeError):
                        pass  # Retry while a device is being attached.
                    else:
                        for endpoint in tuple(discovered):
                            if endpoint not in scan.devices:
                                discovered.pop(endpoint).close()
                        for endpoint in scan.devices:
                            if endpoint not in discovered:
                                discovered[endpoint] = calculator.LocalPad(endpoint.path, hid=endpoint)
                for other in discovered.values():
                    if key is not None:
                        break
                    key = other.poll(learn=True)
            if key in calculator.DEFAULTS:
                return key
            typed = terminal_key(raw, True)
            if typed in ('q', 'Q', chr(27)):
                return None
            typed = calculator.terminal_button(typed)
            if not device_only and typed in calculator.DEFAULTS:
                return typed
        raise ValueError('No key received. Check the keypad or use Enter to choose manually.')
    finally:
        raw.timeout(delay)
        if pad:
            pad.close()
        for other in discovered.values():
            other.close()


def learn_navigation(win, values, choose, *, strip=False, on_change=None):
    """Learn common navigation actions, staging changes until all keys succeed."""
    draft = dict(values)
    actions = tuple(calculator.NAVIGATE) if strip else ('Left', 'Right', 'Up', 'Down', 'OK', 'Back')
    title = 'Learn control strip keys' if strip else 'Learn menu keys'
    if choose(win, title, ['Start', 'Cancel'],
              message='Press a key for each action. Esc cancels without changes.') != 0:
        return 'Learning cancelled.'
    seen = set()
    learned = {}
    try:
        for action in actions:
            key = capture(win, draft, 'Press key for ' + action,
                          info='Esc cancels. Complete all keys to apply.')
            if key is None:
                return 'Learning cancelled. Mappings unchanged.'
            if key in seen:
                return 'Key used twice. Mappings unchanged.'
            seen.add(key)
            if not strip:
                old = assigned(draft, action)
                bind(draft, action, old[0] if old else None, key)
            learned[action] = key
    except (ValueError, ImportError, OSError) as exc:
        return str(exc) + ' Mappings unchanged.'
    if strip:
        summary = '  '.join(f'{key} {calculator.NAVIGATE[a]}' for a, key in learned.items())
        if choose(win, 'Replace these performance keys?', ['Apply', 'Cancel'], message=summary) != 0:
            return 'Learning cancelled. Mappings unchanged.'
        values.update({calculator.field(key): action for action, key in learned.items()})
        return on_change() if on_change else 'Control strip keys learned. Press S to save.'
    if any(draft[nav.field(key)] != action for action, key in learned.items()):
        return 'These keys conflict with existing mappings. Mappings unchanged.'
    for key in nav.DEFAULTS:
        values[nav.field(key)] = draft[nav.field(key)]
    return on_change() if on_change else 'Navigation learned. Press S to save.'


def menu_keys(win, values, original, choose, focus=None, on_change=None):
    row = ACTIONS.index(values[focus]) if focus and values[focus] in ACTIONS else 0
    warning = ''
    while True:
        action = ACTIONS[row]
        rows = [columns(win, ('* ' if assigned(values,a) != assigned(original,a) else '')
                        + 'Menu key ' + a, ', '.join(assigned(values,a)) or 'Off')
                for a in ACTIONS]
        code = menu_key(win, 'Numpad / Menu keys', rows, row,
               warning or 'Select an action. L learns a press. Enter lists keys. Occupied keys swap.',
               footer='L learn  G guided  Enter choose  Esc back  '+('Auto-save' if on_change else 'S save'))
        warning = ''
        if code in (27, ord('q'), ord('Q')):
            return
        if code in (ord('s'), ord('S')):
            return 'save'
        if code in NAV:
            row = navigate(win, code, row, len(rows))
            continue
        if code in (ord('g'), ord('G')):
            warning = learn_navigation(win, values, choose, on_change=on_change)
            continue
        if code in (ord('r'), ord('R')):
            for k in nav.DEFAULTS:
                values[nav.field(k)] = original[nav.field(k)]
            continue
        if code in (ord('d'), ord('D')):
            if choose(win, 'Restore all menu keys?', ['Cancel','Restore defaults']) == 1:
                values.update({nav.field(k): a for k,a in nav.DEFAULTS.items()})
                if on_change:
                    warning = on_change()
            continue
        if code not in (*ENTER, ord('l'), ord('L')):
            continue
        current = assigned(values, action)
        old = current[0] if current else None
        if len(current) > 1 and code in ENTER:
            pick = choose(win, 'Replace which ' + action + ' key?', current)
            if pick is None:
                continue
            old = current[pick]
        try:
            pick = 0
            if code in ENTER:
                keys = list(nav.DEFAULTS) + [None]
                labels = ['Learn key'] + [k + '  ' + values[nav.field(k)] for k in nav.DEFAULTS] + ['Unassign']
                pick = choose(win, 'Menu key ' + action, labels)
                if pick is None:
                    continue
                if pick:
                    new = keys[pick-1]
            if not pick:
                new = capture(win, values, 'Learn menu key ' + action)
                if new is None:
                    continue
            if new in current:
                warning = f'{new} already controls {action}.'
                continue
            bind(values, action, old, new)
            warning = on_change() if on_change else f'{action} = {new or "Off"}. S saves.'
        except (ValueError, ImportError, OSError) as exc:
            warning = str(exc)
