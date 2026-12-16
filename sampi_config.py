"""SSH-friendly settings for the current Sampi user."""
import argparse
import curses
import os
from pathlib import Path
import subprocess
import sys

import audio_settings
import hardware
import calculator
import preferences as prefs
from sampler_menu import screen, prompt, ENTER, CANCEL, NAV, navigate, columns


ROOT = Path(__file__).resolve().parent
TOOLS = {
    'Open sampler for pad settings, FX and MIDI Learn': ('sampler.py', '--tui'),
    'List audio and MIDI devices': ('sampler.py', '--list'),
    'Bluetooth status': ('ble_midi.py', 'status'),
    'Scan and connect Bluetooth MIDI': ('ble_midi.py', 'scan'),
    'Stop nanoKEY bridge': ('ble_midi.py', 'stop-bridge'),
    'Start BLE receiver until Ctrl+C': ('ble_midi.py', 'advertise'),
    'Measure latency (plays a short pulse)': ('sampler.py', '--latency'),
    'Optimize buffer (saves best result)': ('sampler.py', '--optimize'),
    'Check for Sampi updates': ('bash', 'sampi-update', '--check'),
    'Install RGB matrix helper (sudo)': ('bash', 'install-rgb.sh'),
    'Test RGB matrix (close sampler first)': ('rgb_matrix.py',),
    'Test CrowPi2 LCD (close sampler first)': ('lcd_test.py',),
    'Startup mode': ('bash', 'enable-startup.sh'),
}
HINTS = {
    'nav_enabled': 'Isolated Pi pads only. Hold 0 for menus. Tap to turn pages.',
    'nav_hold': 'Use a non-playing key. Hold and press Enter for panic.',
    'nav_double': 'Double tap opens menus. Single tap waits 280 ms.',
    'nav_timeout': 'Return to pads after inactivity outside dialogs. Zero disables.',
    'volume': 'Master playback level. Saving applies volume immediately.',
    'block': 'Smaller buffers reduce delay. Increase if you hear dropouts.',
    'gain': '100% leaves the microphone level unchanged. Reduce if it clips.',
    'normalize': 'Automatically adjust the peak volume of finished takes.',
    'sync': 'Align loops to the first loop or the tapped tempo.',
    'chromatic': 'Choose a starting Key Mode slot from 1 to 16. Use 0 for normal pads.',
    'voices': 'Maximum simultaneous Key Mode notes. Lower to reduce CPU use.',
    'calculator': 'J toggles this mode in the sampler grid.',
    'performance': 'Custom uses saved buffer, voices and FPS. Auto chooses economy on Zero.',
    'keypad_device': 'Choose the dedicated Pi USB or Bluetooth pad. Blank uses terminal keys.',
    'exclusive_numpad': 'Only for a separate pad. Blocks all typing from that device.',
    'audio': 'Saved devices below override automatic routing.',
    'virtual_input': 'Use Sampi-Input for apps. Press O in the grid to route.',
    'input': 'Enter selects hardware. D clears the override.',
    'output': 'Enter selects hardware. D clears the override.',
    'rate': 'Existing banks require their original rate.',
    'preroll_ms': 'Keep 0–250 ms before record. Raw recording bypasses this.',
    'trigger_db': 'Arm until input reaches this level. Try -30 dBFS. 0 starts immediately.',
    'trim_db': 'Higher values cut louder edges. 0 disables trimming. Raw bypasses this.',
    'raw': 'Skip automatic trim, pre-roll and fades.',
    'route': 'Default follows launch mode. BLE alone selects Bluetooth only.',
    'port': 'Choose named mode to use this input.',
    'usb_filter': 'USB mode only. Blank includes all USB keyboards.',
    'ble': 'Blank disables the BLE filter. Can be combined with USB.',
    'reconnect': 'Optional Bluetooth address. Clear to disable.',
    'gpio': 'Verified free BCM numbers only. Clear to disable.',
    'rgb': 'Install RGB matrix helper under Tools and startup first. GPIO 12.',
    'rgb_brightness': '0 dark, 20 maximum (same as the standalone RGB test).',
    'rgb_zigzag': 'Enable if alternate rows run backwards.',
    'lcd': 'Enable I2C. Save with S. Applies on next launch, including startup.',
    'project': 'Bank ZIP path. Blank uses the normal launch path.',
    'play_only': 'Requires a saved bank. Microphone stays closed.',
    'autosave': 'Saves completed edits automatically. Off by default.',
}


TITLES = {
    'Controllers and Bluetooth': 'MIDI inputs & Bluetooth',
    'Controllers': 'Controller manager',
    'Calculator controls': 'Numpad layout & keys',
    'Pi hardware': 'Displays & GPIO',
}
GUIDE = {
    'Numpad navigation': 'Hold 0 on an isolated Pi pad for menus. Configure its navigation layer.',
    'Interface': 'Change colors, pad labels, opening screen and grid layout.',
    'Sound and devices': 'Choose a mic, speakers, app audio, volume and buffer size.',
    'Recording and playback': 'Set gain, trim, trigger, bank location and autosave.',
    'Controllers and Bluetooth': 'Select USB or BLE MIDI inputs and reconnect options.',
    'MIDI assignments': 'Map notes and CC numbers. Use M on the grid for MIDI Learn.',
    'Calculator controls': 'Enable calculator mode, choose a primary pad and map its keys.',
    'Controllers': 'Manage MIDI profiles, test input, pair, isolate and map numpads.',
    'Connect Bluetooth numpad': 'Pair a keypad, test a key and choose whether to isolate it.',
    'Pi hardware': 'Set up the RGB matrix, LCD and physical buttons.',
    'Performance': 'Balance CPU use, Key Mode voices and display refresh rates.',
    'Tools and startup': 'Choose boot mode, test hardware or connect Bluetooth MIDI.',
    'Review changes': 'Compare saved values with pending edits. Esc returns without saving.',
    'Save changes': 'Save all edits. Restart Sampi to apply launch settings.',
    'Reset settings to defaults': 'Restore preferences after confirmation. Banks stay intact.',
    'Exit': 'Return to the terminal.',
}


def changes(original, values):
    return [k for k in prefs.FIELDS if values[k] != original.get(k)]


def home_rows(win, actions, values, pending):
    enabled = sum(p['enabled'] for p in values['extra_pads']) + bool(values['keypad_device'])
    hardware_on = [name for key, name in [('rgb', 'RGB'), ('lcd', 'LCD'), ('gpio', 'GPIO')]
                   if values[key]]
    summaries = {
        'Sound and devices': f"{values['audio']} / {values['volume']}%",
        'Recording and playback': f"{values['seconds']}s / pad",
        'Controllers and Bluetooth': values['route'],
        'Calculator controls': display(values['calculator']),
        'Controllers': f'{enabled} configured',
        'Pi hardware': ' + '.join(hardware_on) or 'Off',
        'Performance': values['performance'],
        'Review changes': str(len(pending)),
    }
    rows = []
    for action in actions:
        fields = prefs.SECTIONS.get(action, ())
        changed = any(k in fields for k in pending) or (action == 'Controllers' and 'extra_pads' in pending)
        label = ('* ' if changed else '') + TITLES.get(action, action)
        rows.append(columns(win, label, summaries.get(action, '')))
    return rows


def review(win, original, values, pending):
    if not pending:
        return 'No pending changes.'
    labels = []
    for key in pending:
        before, after = original.get(key), values[key]
        if key == 'midi_devices':
            labels.extend('MIDI profile  ' + name for name in sorted(set(before or {}) | set(after))
                          if (before or {}).get(name) != after.get(name))
        elif key == 'extra_pads':
            old = {p['path']: p for p in before or []}
            new = {p['path']: p for p in after}
            for path in sorted(old.keys() | new.keys()):
                if old.get(path) != new.get(path):
                    state = 'Added' if path not in old else 'Removed' if path not in new else 'Edited'
                    labels.append(state + ' numpad  ' + path)
        else:
            labels.append(f'{prefs.FIELDS[key].title}   {display(before)} -> {display(after)}')
    choose(win, 'Pending changes', labels, message='Saved -> new   |   Return to the main menu to save.')
    return ''


def find_setting(win):
    query = prompt(win, 'Find a setting', hint='Try volume, trim, Bluetooth, MIDI or LCD')
    if not query:
        return
    matches = []
    for section, fields in prefs.SECTIONS.items():
        name = TITLES.get(section, section)
        for key, field in fields.items():
            text = f'{field.title} {key} {name} {HINTS.get(key, "")}'.casefold()
            if all(word in text for word in query.casefold().split()):
                matches.append((section, key, field.title + '  /  ' + name))
    if not matches:
        return False
    pick = choose(win, 'Search results', [m[2] for m in matches])
    if pick is not None:
        return matches[pick][:2]


def choose(win, title, labels, index=0, message=''):
    while True:
        screen(win, title, labels, index, message or labels[index])
        key = win.getch()
        if key in CANCEL:
            return None
        if key in ENTER:
            return index
        if key in NAV:
            index = navigate(win, key, index, len(labels))


def device_names(key):
    if key == 'keypad_device':
        return calculator.devices()
    if key == 'port':
        import mido
        return [v for v in mido.get_input_names() if not v.startswith('Midi Through')]
    audio_settings.prepare_audio()
    import sounddevice as sd
    return [d['name'] for d in sd.query_devices() if d[f'max_{key}_channels']]


def display(value):
    if type(value) is bool:
        return 'On' if value else 'Off'
    return str(value) if value != '' else '(default)'


def edit(win, section, values, focus=None, original=None):
    fields = prefs.SECTIONS[section]
    keys = list(fields)
    row, warning = keys.index(focus) if focus else 0, ''
    if original is None:
        original = values.copy()
    while True:
        key = keys[row]
        field = fields[key]
        rows = [columns(win, ('* ' if values[k] != original.get(k) else '') + f.title,
                        display(values[k])) for k, f in fields.items()]
        hint = HINTS.get(key, '')
        if field.limits:
            hint = hint or f'Range {field.limits[0]} to {field.limits[1]}. Left/Right adjusts by 1.'
        elif field.choices:
            hint = hint or 'Enter opens the list. Left/Right cycles through choices.'
        elif type(values[key]) is bool:
            hint = hint or 'Enter switches this setting on or off.'
        else:
            hint = hint or 'Enter to edit this setting.'
        if key == 'seconds':
            mb = 16 * values['rate'] * values['seconds'] * 2 / 1048576
            hint = f'Full bank uses {mb:.0f} MiB of sample memory.'
        extra = '  B Bluetooth' if section == 'Calculator controls' else ''
        screen(win, TITLES.get(section, section) + extra, rows, row, warning or hint,
               footer='Enter edit  Esc back  S save  D default  Left/Right adjust')
        code = win.getch()
        warning = ''
        if code in CANCEL:
            return
        if code in (ord('s'), ord('S')):
            return 'save'
        if code in NAV:
            row = navigate(win, code, row, len(keys))
            continue
        if section == 'Calculator controls' and code in (ord('b'), ord('B')):
            from numpad_wizard import wizard
            warning = wizard(win, values, choose)
            continue
        if code in (ord('d'), ord('D')):
            values[key] = field.default
            if key == 'keypad_device':
                values['exclusive_numpad'] = False
            continue
        if code not in ENTER and code not in (curses.KEY_LEFT, curses.KEY_RIGHT):
            continue
        old = values[key]
        try:
            if type(old) is bool:
                new = not old
            elif field.choices and code in ENTER:
                index = choose(win, field.title, list(map(display, field.choices)), field.choices.index(old), hint)
                if index is None:
                    continue
                new = field.choices[index]
            elif field.choices:
                choices = field.choices
                offset = 1 if code != curses.KEY_LEFT else -1
                new = choices[(choices.index(old) + offset) % len(choices)]
            elif field.limits and code not in ENTER:
                low, high = field.limits
                new = min(high, max(low, old + (1 if code == curses.KEY_RIGHT else -1)))
            elif code not in ENTER:
                continue
            elif key in ('input', 'output', 'port', 'keypad_device'):
                options = [''] + list(dict.fromkeys(device_names(key)))
                labels = list(map(display, options))
                if key == 'keypad_device':
                    labels = ['Terminal keyboard'] + [Path(path).name for path in options[1:]]
                selected = choose(win, field.title, labels,
                                  options.index(old) if old in options else 0)
                if selected is None:
                    continue
                new = options[selected]
            else:
                help_text = f'Enter a whole number from {field.limits[0]} to {field.limits[1]}' if field.limits else hint
                text = prompt(win, field.title, old, help_text)
                if text is None:
                    continue
                if type(old) is int:
                    try:
                        new = int(text)
                    except ValueError:
                        warning = help_text
                        continue
                else:
                    new = text
            field.check(new)
            if key == 'keypad_device' and new != old:
                values['exclusive_numpad'] = False
            values[key] = new
        except (ValueError, RuntimeError, ImportError, OSError) as exc:
            warning = str(exc)


def tools_menu(win):
    names = list(TOOLS)
    selected = choose(win, 'Tools / startup', names, message='Runs with saved settings')
    if selected is None:
        return
    label = names[selected]
    args = TOOLS[label]
    if label == 'Startup mode':
        modes = ['tui', 'headless', 'console']
        labels = ['Terminal UI on local tty1 login', 'Headless MIDI host at boot',
                  'Normal console (no Sampi)']
        current = subprocess.run((*args, 'status'), cwd=ROOT, capture_output=True,
                                 text=True).stdout.strip()
        index = modes.index(current) if current in modes else 2
        selection = choose(win, 'Startup mode | current: ' + current, labels, index,
                           'TUI needs console autologin for unattended boot')
        if selection is None:
            return
        args = (*args, modes[selection])

        if prompt(win, 'Unsaved recordings may be lost. Type yes to continue') != 'yes':
            return
    if args[0].endswith('.py'):
        args = (sys.executable, *args)
    curses.def_prog_mode()
    curses.endwin()
    try:
        try:
            result = subprocess.run(args, cwd=ROOT)
            if result.returncode:
                print(f'Command exited with status {result.returncode}.')
        except (OSError, KeyboardInterrupt) as exc:
            print(exc)
        input('Press Enter to return to settings.')
    finally:
        curses.reset_prog_mode()
        win.clear()


def edit_pad(win, values, index):
    pads = list(values['extra_pads'])
    pad = dict(pads[index])
    pads[index] = pad
    values['extra_pads'] = pads
    keys = list(calculator.DEFAULTS)
    row = 0
    while True:
        labels = ['Name  ' + (pad['name'] or pad['path']),
                  'Enabled  ' + str(pad['enabled']),
                  'Isolate  ' + str(pad['isolated']),
                  'Independent selection  ' + str(pad['independent']),
                  'Remove controller']
        for k in keys:
            action = pad['keys'].get(k, 'Default (' + values[calculator.field(k)] + ')')
            labels.append(k + '  ' + action)
        row = choose(win, pad['path'], labels, row, 'Enter edits | Esc back | S on main screen saves')
        if row is None:
            return
        if row == 0:
            name = prompt(win, 'Controller name (32 characters)', pad['name'])
            if name is not None and name.isprintable():
                pad['name'] = name[:32]
        elif row == 1:
            pad['enabled'] = not pad['enabled']
        elif row == 2:
            choice = choose(win, 'Isolate this whole device?',
                            ['Shared with other apps', 'Only Sampi receives its keys'],
                            int(pad['isolated']), 'Other keyboards keep working.')
            if choice is not None:
                pad['isolated'] = bool(choice)
        elif row == 3:
            pad['independent'] = not pad['independent']
        elif row == 4:
            if choose(win, 'Forget this mapping?', ['Keep', 'Remove']) == 1:
                pads.pop(index)
                return
        else:
            key = keys[row - 5]
            options = ['Inherit default', *calculator.ACTIONS]
            choice = choose(win, 'Map ' + key, options,
                            options.index(pad['keys'].get(key, options[0])))
            if choice is not None:
                pad['keys'] = pad['keys'].copy()
                if choice:
                    pad['keys'][key] = options[choice]
                else:
                    pad['keys'].pop(key, None)


def controllers_menu(win, values):
    import controllers
    from numpad_wizard import wizard
    message = ''
    while True:
        paths = calculator.devices()
        primary = values['keypad_device']
        pads = values['extra_pads']
        labels = ['Primary and default keys  ' + (primary or 'Terminal'),
                  'Add USB or paired numpad', 'Connect Bluetooth numpad']
        for pad in pads:
            state = 'connected' if pad['path'] in paths else 'offline'
            labels.append((state if pad['enabled'] else 'disabled') + '  ' +
                          (pad['name'] or pad['path']))
        labels.extend(['MIDI devices and profiles', 'Test or map a numpad key'])
        row = choose(win, 'Controllers', labels, message=message or 'Esc back | S on main screen saves')
        message = ''
        if row is None:
            return
        if row >= len(labels)-2:
            import controller_setup
            try:
                tool = controller_setup.learn_pad if row == len(labels)-1 else controller_setup.midi_menu
                message = tool(win, values, choose)
            except (OSError, ValueError, ImportError, RuntimeError) as error:
                message = str(error)
        elif row == 0:
            if edit(win, 'Calculator controls', values) == 'save':
                return 'save'
        elif row == 1:
            used = {controllers.identity(p['path']) for p in pads}
            if primary:
                used.add(controllers.identity(primary))
            available = [p for p in paths if calculator.stable_device(p)
                         and controllers.identity(p) not in used]
            if not available:
                message = 'No unused stable keypad found. Plug in or pair a numpad.'
                continue
            pick = choose(win, 'Add and enable calculator mode', available)
            if pick is not None:
                controllers.remember(values, available[pick], True, False)
                message = 'Added in shared mode. Edit the device to isolate it.'
        elif row == 2:
            message = wizard(win, values, choose)
        else:
            edit_pad(win, values, row - 3)


def menu(win, running=False):
    win.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    if hasattr(curses, 'set_escdelay'):
        curses.set_escdelay(25)
    model = hardware.model()
    sections = list(prefs.SECTIONS)
    actions = sections + ['Controllers', 'Connect Bluetooth numpad', 'Tools and startup', 'Review changes', 'Save changes', 'Reset settings to defaults', 'Exit']
    if running:
        actions.remove('Tools and startup')
        actions.remove('Connect Bluetooth numpad')
        actions.remove('Controllers')
    row = 0
    message = ''
    try:
        original = prefs.read_all()
        prefs.validate(original)
    except ValueError as exc:
        if prompt(win, f'{exc}. Type reset to prepare defaults') != 'reset':
            return
        original = {}
    values = original.copy() or prefs.defaults()
    while True:
        pending = changes(original, values)
        title = 'Sampi settings' + (f'   * {len(pending)} unsaved' if pending else '')
        if win.getmaxyx()[1] >= len(title) + len(model) + 13:
            title += '   /   ' + model
        screen(win, title, home_rows(win, actions, values, pending), row, message or GUIDE[actions[row]],
               footer='Enter open  / find  S save  Q exit  PgUp/PgDn jump')
        focus = None
        code = win.getch()
        message = ''
        if code in NAV:
            row = navigate(win, code, row, len(actions))
            continue
        if code == ord('/'):
            match = find_setting(win)
            if not match:
                message = 'No settings found. Try a shorter search.' if match is False else ''
                continue
            action, focus = match
            row = actions.index(action)
        elif code in CANCEL:
            action = 'Exit'
        elif code in (ord('s'), ord('S')):
            action = 'Save changes'
        elif code in ENTER:
            action = actions[row]
        else:
            continue
        if action == 'Review changes':
            message = review(win, original, values, pending)
            continue
        if action == 'Controllers':
            if controllers_menu(win, values) != 'save':
                continue
            action = 'Save changes'
        if action in sections:
            if edit(win, action, values, focus, original) != 'save':
                continue
            action = 'Save changes'
        exit_after_save = action == 'Exit'
        if exit_after_save:
            if not pending:
                return
            decision = choose(win, 'Unsaved settings', [
                'Keep editing', 'Save changes and exit', 'Discard changes and exit'],
                message='Saved settings apply the next time you launch Sampi.')
            if decision == 2:
                return
            if decision != 1:
                continue
            action = 'Save changes'
        if action == 'Reset settings to defaults':
            if prompt(win, 'Reset preferences only? Type reset then S to save') == 'reset':
                values = prefs.defaults()
        elif action == 'Connect Bluetooth numpad':
            from numpad_wizard import wizard
            message = wizard(win, values, choose)
        elif action == 'Tools and startup':
            if pending:
                message = 'Save changes with S before running tools.'
                continue
            tools_menu(win)
            original = prefs.read_all()
            values = original.copy()
        elif action == 'Save changes':
            try:
                prefs.save(values, original)
                if exit_after_save:
                    return
                original = prefs.read_all()
                values = original.copy()
                message = 'Saved. Relaunch Sampi to apply.'
            except (ValueError, OSError) as exc:
                message = str(exc)


def main():
    parser = argparse.ArgumentParser(prog='sampi-config', description=__doc__)
    parser.add_argument('--show', action='store_true', help='print current settings without opening devices')
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Run sampi-config as the sampler user without sudo.')
    if args.show:
        try:
            values = prefs.read_all()
            prefs.validate(values)
        except ValueError as error:
            parser.error(str(error))
        for section, fields in prefs.SECTIONS.items():
            print(section)
            for key, field in fields.items():
                print(f'  {field.title:24} {display(values[key])}')
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error('Use an interactive terminal or --show')
    try:
        curses.wrapper(menu)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
