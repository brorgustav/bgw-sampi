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
from sampler_menu import screen, prompt, ENTER, CANCEL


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


def choose(win, title, labels, index=0, message=''):
    while True:
        screen(win, title, labels, index, message)
        key = win.getch()
        if key in CANCEL:
            return None
        if key in ENTER:
            return index
        if key in (curses.KEY_UP, curses.KEY_DOWN):
            index = (index + (1 if key == curses.KEY_DOWN else -1)) % len(labels)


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


def edit(win, section, values):
    fields = prefs.SECTIONS[section]
    keys = list(fields)
    row, warning = 0, ''
    while True:
        key = keys[row]
        field = fields[key]
        rows = [f'{f.title:23} {display(values[k])}' for k, f in fields.items()]
        hint = HINTS.get(key, 'Enter edits the selected value.')
        if key == 'seconds':
            mb = 16 * values['rate'] * values['seconds'] * 2 / 1048576
            hint = f'Full bank uses {mb:.0f} MiB of sample memory.'
        extra = '  B Bluetooth' if section == 'Calculator controls' else ''
        screen(win, section + '  |  D default  S save' + extra, rows, row, warning or hint)
        code = win.getch()
        warning = ''
        if code in CANCEL:
            return
        if code in (ord('s'), ord('S')):
            return 'save'
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            row = (row + (1 if code == curses.KEY_DOWN else -1)) % len(keys)
            continue
        if section == 'Calculator controls' and code in (ord('b'), ord('B')):
            from numpad_wizard import wizard
            warning = wizard(win, values, choose)
            continue
        if code in (ord('d'), ord('D')):
            values[key] = field.default
            continue
        if code not in ENTER and code not in (curses.KEY_LEFT, curses.KEY_RIGHT):
            continue
        old = values[key]
        try:
            if type(old) is bool:
                new = not old
            elif key.startswith('keypad_') and field.choices and code in ENTER:
                index = choose(win, field.title + ' / action', field.choices, field.choices.index(old))
                if index is None:
                    continue
                new = field.choices[index]
            elif field.choices:
                choices = field.choices
                offset = 1 if code != curses.KEY_LEFT else -1
                new = choices[(choices.index(old) + offset) % len(choices)]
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
                text = prompt(win, field.title, old)
                if text is None:
                    continue
                new = int(text) if type(old) is int else text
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


def menu(win):
    win.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    if hasattr(curses, 'set_escdelay'):
        curses.set_escdelay(25)
    sections = list(prefs.SECTIONS)
    actions = sections + ['Connect Bluetooth numpad', 'Tools and startup', 'Save changes', 'Reset settings to defaults', 'Exit']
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
        dirty = original != values
        title = 'Sampi configuration' + ('  * unsaved' if dirty else '')
        screen(win, title, actions, row, message or 'S save | Q exit | ' + hardware.model())
        code = win.getch()
        message = ''
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            row = (row + (1 if code == curses.KEY_DOWN else -1)) % len(actions)
            continue
        if code in CANCEL:
            action = 'Exit'
        elif code in (ord('s'), ord('S')):
            action = 'Save changes'
        elif code in ENTER:
            action = actions[row]
        else:
            continue
        if action in sections:
            if edit(win, action, values) != 'save':
                continue
            action = 'Save changes'
        if action == 'Exit':
            if not dirty or prompt(win, 'Discard unsaved changes? Type yes') == 'yes':
                return
        elif action == 'Reset settings to defaults':
            if prompt(win, 'Reset preferences only? Type reset then S to save') == 'reset':
                values = prefs.defaults()
        elif action == 'Connect Bluetooth numpad':
            from numpad_wizard import wizard
            message = wizard(win, values, choose)
        elif action == 'Tools and startup':
            if dirty:
                message = 'Save changes with S before running tools.'
                continue
            tools_menu(win)
            original = prefs.read_all()
            values = original.copy()
        elif action == 'Save changes':
            try:
                prefs.save(values, original)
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
