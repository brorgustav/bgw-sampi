"""Bluetooth HID setup for Sampi. Pairing is deliberately separate from MIDI."""
import curses
import re
import shutil
import subprocess
import time

import calculator
from ble_picker import ADDRESS, clean, ctl
from sampler_menu import CANCEL, navigation_key, screen


def candidates(listing, events, saved):
    # Include previously paired devices even when a sleeping pad didn't advertise.
    found = {}
    seen = set()
    for line in events.splitlines():
        match = re.match(r'\[NEW\]\s+Device (' + ADDRESS + r') (.+)', clean(line).strip())
        if match:
            found[match[1].upper()] = match[2]
    for address in re.findall(r'\bDevice (' + ADDRESS + r')\b', events):
        seen.add(address.upper())
    for line in listing.splitlines():
        match = re.fullmatch(r'Device (' + ADDRESS + r')(?: (.*))?', clean(line).strip())
        if match:
            found[match[1].upper()] = match[2] or 'Unnamed'
    def order(addr):
        name = found[addr].casefold()
        return ('bt:'+addr != saved, addr not in seen,
                not any(word in name for word in ('pad', 'key', 'num')), name, addr)
    return [(addr, found[addr]) for addr in sorted(found, key=order)]


def info(address):
    if not re.fullmatch(ADDRESS, address):
        raise ValueError('Invalid Bluetooth address')
    lines = ctl('info', address).splitlines()
    state = dict(line.strip().split(': ', 1) for line in lines if ': ' in line)
    if state.get('Paired') not in ('yes', 'no'):
        raise RuntimeError('Pairing state unknown. Wake the pad and rescan.')
    return state


def pair(win, address, *, gamepad=False):
    # Hand the terminal to the BlueZ agent so passkeys appear immediately.
    curses.def_prog_mode()
    curses.endwin()
    try:
        print('Pairing', address, flush=True)
        if not gamepad:
            print('Type the displayed passkey on the numpad and press its Enter key.')
        print('Check any confirmation prompt. Ctrl+C cancels.', flush=True)
        import bluetooth_adapter as bt
        wanted = bt.selected()
        if wanted:
            bt.command(wanted, 'pair', address, seconds=60)
        else:
            subprocess.run(['bluetoothctl', '--agent', 'KeyboardDisplay', '--timeout',
                            '60', 'pair', address], timeout=65)
    finally:
        curses.reset_prog_mode()
        win.clear()


def connect(win, address, *, gamepad=False):
    state = info(address)
    if state['Paired'] == 'no':
        if gamepad:
            pair(win, address, gamepad=True)
        else:
            pair(win, address)
        state = info(address)
        if state['Paired'] != 'yes':
            raise RuntimeError('Pairing failed. Put the pad in pairing mode and rescan.')
    if state.get('Trusted') != 'yes':
        ctl('trust', address)
    if state.get('Connected') != 'yes':
        ctl('--timeout', '15', 'connect', address, seconds=18, optional=True)
    state = info(address)
    if state.get('Connected') != 'yes':
        raise RuntimeError('Paired but offline. Wake the pad and retry.')
    return 'bt:' + address


def test_key(win, identity):
    # Do not grab the device or interpret terminal input as a successful test.
    pad = calculator.LocalPad(identity)
    deadline = time.monotonic() + 20
    win.timeout(80)
    try:
        while time.monotonic() < deadline:
            key = pad.poll()
            if key is not None:
                return key
            if pad.status in ('Keypad access denied', 'Install python3-evdev'):
                raise RuntimeError(pad.status + '. Check input access and setup.')
            screen(win, 'Test Bluetooth numpad', [identity, pad.status,
                   'Press 1 on the numpad. Turn Num Lock on if needed.'],
                   message='← or Esc cancels | Stop any other Sampi using isolation.')
            if navigation_key(win.getch()) in CANCEL:
                return None
        raise RuntimeError('No keypad event. Check Num Lock, input access and pairing.')
    finally:
        pad.close()
        win.timeout(-1)


def wizard(win, values, choose, *, gamepad=False):
    from bluetooth_power import require_enabled
    require_enabled()
    from sampi_config import ensure_features
    if not ensure_features(win, 'hid', 'bluez'):
        return 'Pairing cancelled.'
    if not shutil.which('bluetoothctl'):
        return 'Install bluez and enable the Bluetooth service first.'
    try:
        import evdev  # noqa: F401
    except ImportError:
        return 'Install python3-evdev and restart sampi-config.'
    kind = 'gamepad' if gamepad else 'numpad'
    message = f'Put your {kind} in pairing mode first.'
    if gamepad:
        message = 'SN30 Pro: power on with B + Start, then hold Pair 3 seconds.'
    while True:
        action = choose(win, 'Connect Bluetooth ' + kind,
                        [f'Scan for {kind}s (10 seconds)', 'Show known devices'],
                        message=message)
        if action in (None, 2):
            return 'Gamepad settings unchanged.' if gamepad else 'Keypad settings unchanged.'
        try:
            if not re.search(r'^\s*Powered: yes$', ctl('show'), re.M):
                if choose(win, 'Bluetooth is off', ['Turn Bluetooth on']) != 0:
                    continue
                ctl('power', 'on')
            events = ''
            if action == 0:
                screen(win, 'Bluetooth ' + kind, ['Scanning Bluetooth Classic and LE...'],
                       message=f'Keep your {kind} awake. Ctrl+C cancels.')
                events = ctl('--timeout', '10', 'scan', 'on', seconds=15)
                if 'Failed to start discovery' in events:
                    raise RuntimeError('Scan failed. Check Bluetooth power or try known devices.')
            devices = candidates(ctl('devices'), events, '' if gamepad else values['keypad_device'])
            if gamepad:
                from gamepad import name_matches
                devices.sort(key=lambda pair: not name_matches(pair[1]))
            if not devices:
                message = 'No devices. Wake the pad, enable pairing and retry.'
                continue
            labels = [addr + '  ' + name for addr, name in devices]
            index = choose(win, f'Select your {kind} | All Bluetooth devices', labels,
                           message='Check the name and address. Esc returns to scan.')
            if index is None:
                continue
            address, name = devices[index]
            if choose(win, name[:32] + '  ' + address,
                      ['Pair if needed, trust and connect'],
                      message='Bluetooth changes persist even if you cancel settings.') != 0:
                continue
            screen(win, 'Bluetooth ' + kind, ['Connecting to ' + address])
            if gamepad:
                from gamepad import label
                from keypad_config import capture
                identity = connect(win, address, gamepad=True)
                try:
                    key = capture(win, values, 'Test ' + name, gamepad_only=True, bluetooth_id=identity,
                                  rows=['Press a face button on the selected gamepad.',
                                        'On SN30 Pro, try the bottom button (B).'])
                except ValueError as exc:
                    return 'Connected. ' + str(exc)
                if key is None:
                    return 'Connected. Test cancelled. Gamepad settings unchanged.'
                values['gamepad'] = 'on'
                return f'{label(key)} received. S saves Gamepad On. Relaunch Sampi.'
            identity = connect(win, address)
            key = test_key(win, identity)
            if key is None:
                return 'Test cancelled. Keypad settings unchanged.'
            import controllers
            choices = ['Primary input - isolated', 'Keep current settings',
                       'Primary input - shared']
            primary = values['keypad_device']
            if primary and controllers.identity(primary) != controllers.identity(identity):
                choices.extend(['Additional input - isolated', 'Additional input - shared'])
            promoting = any(controllers.identity(p['path']) == controllers.identity(identity)
                            for p in values['extra_pads'])
            hint = ('Primary replaces this extra profile and its mappings.' if promoting else
                    'Isolated sends keys only to Sampi in calculator mode.')
            selected = choose(win, f'Key {key} received | {address}', choices, message=hint)
            if selected in (None, 1):
                return 'Paired. Sampi keypad settings unchanged.'
            if selected in (0, 2):
                controllers.select_primary(values, identity, isolated=selected == 0)
            else:
                controllers.remember(values, identity, True, selected == 3)
            return 'Numpad tested. Press S to save, then relaunch Sampi.'
        except KeyboardInterrupt:
            return 'Cancelled. Controller settings unchanged.'
        except subprocess.TimeoutExpired:
            message = f'Bluetooth timed out. Wake the {kind} and retry.'
        except (OSError, RuntimeError, ValueError) as error:
            message = ' '.join(str(error).splitlines()) or 'Bluetooth failed. Retry.'
