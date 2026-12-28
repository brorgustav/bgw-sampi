"""Shared numpad bindings for performance and four-way menu navigation."""
import time

import calculator
import pad_navigation as nav
from sampler_menu import screen, prompt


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
    from terminal_ui import terminal_key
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
    screen(win, title, rows or ['Press a local keyboard, numpad or controller key'], message=info or 'Waiting up to 15 seconds.',
           footer='Esc or Q cancel')
    raw.timeout(40)
    try:
        deadline = time.monotonic() + 15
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
                return key
            typed = terminal_key(raw, True)
            if typed in ('q', 'Q', chr(27)):
                return None
            typed = calculator.terminal_button(typed)
            if not gamepad_only and not device_only and typed in calculator.DEFAULTS:
                return typed
        if gamepad_only:
            if scan and scan.error:
                raise ValueError(scan.error)
            if not values.get('bluetooth_enabled', True):
                raise ValueError('No USB gamepad input. Enable Bluetooth power and save for wireless play.')
            raise ValueError('No gamepad input. Check Bluetooth, controller mode and input access.')
        raise ValueError('No key received. Check the keypad or use Enter to choose manually.')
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
