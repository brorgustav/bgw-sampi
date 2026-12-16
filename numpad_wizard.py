"""Bluetooth HID setup for Sampi. Pairing is deliberately separate from MIDI."""
import curses
import re
import shutil
import subprocess
import time

import calculator
from ble_picker import ADDRESS, clean, ctl
from sampler_menu import CANCEL, screen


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


def pair(win, address):
    # Hand the terminal to the BlueZ agent so passkeys appear immediately.
    curses.def_prog_mode()
    curses.endwin()
    try:
        print('Pairing', address, flush=True)
        print('Type the displayed passkey on the numpad and press its Enter key.')
        print('Check any confirmation prompt. Ctrl+C cancels.', flush=True)
        subprocess.run(['bluetoothctl', '--agent', 'KeyboardDisplay', '--timeout',
                        '60', 'pair', address], timeout=65)
    finally:
        curses.reset_prog_mode()
        win.clear()


def connect(win, address):
    state = info(address)
    if state['Paired'] == 'no':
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
                   message='Esc cancels | Stop any other Sampi using isolation.')
            if win.getch() in CANCEL:
                return None
        raise RuntimeError('No keypad event. Check Num Lock, input access and pairing.')
    finally:
        pad.close()
        win.timeout(-1)


def wizard(win, values, choose):
    if not shutil.which('bluetoothctl'):
        return 'Install bluez and enable the Bluetooth service first.'
    try:
        import evdev  # noqa: F401
    except ImportError:
        return 'Install python3-evdev and restart sampi-config.'
    message = 'Put your numpad in pairing mode first.'
    while True:
        action = choose(win, 'Connect Bluetooth numpad',
                        ['Scan for numpads (10 seconds)', 'Show known devices', 'Back'],
                        message=message)
        if action in (None, 2):
            return 'Keypad settings unchanged.'
        try:
            if not re.search(r'^\s*Powered: yes$', ctl('show'), re.M):
                if choose(win, 'Bluetooth is off', ['Turn Bluetooth on', 'Back']) != 0:
                    continue
                ctl('power', 'on')
            events = ''
            if action == 0:
                screen(win, 'Bluetooth numpad', ['Scanning Bluetooth Classic and LE...'],
                       message='Keep your numpad awake. Ctrl+C cancels.')
                events = ctl('--timeout', '10', 'scan', 'on', seconds=15)
                if 'Failed to start discovery' in events:
                    raise RuntimeError('Scan failed. Check Bluetooth power or try known devices.')
            devices = candidates(ctl('devices'), events, values['keypad_device'])
            if not devices:
                message = 'No devices. Wake the pad, enable pairing and retry.'
                continue
            labels = [addr + '  ' + name for addr, name in devices]
            index = choose(win, 'Select your numpad | All Bluetooth devices', labels,
                           message='Check the name and address. Esc returns to scan.')
            if index is None:
                continue
            address, name = devices[index]
            if choose(win, name[:32] + '  ' + address,
                      ['Pair if needed, trust and connect', 'Back'],
                      message='Bluetooth changes persist even if you cancel settings.') != 0:
                continue
            screen(win, 'Bluetooth numpad', ['Connecting to ' + address])
            identity = connect(win, address)
            key = test_key(win, identity)
            if key is None:
                return 'Test cancelled. Keypad settings unchanged.'
            selected = choose(win, f"Key {key} received | Use this as Sampi's numpad?",
                              [f'Yes - select {address} for pad controls',
                               'No - stay paired and keep current settings'],
                              message='This controls sampler pads. MIDI inputs stay unchanged.')
            if selected != 0:
                return 'Paired. Sampi keypad settings unchanged.'
            mode = choose(win, 'Enable calculator mode?',
                          ['Yes - start Sampi with numpad controls enabled',
                           'No - remember the numpad but leave controls off'],
                          message='Press J on the sampler grid to toggle calculator mode.')
            if mode is None:
                return 'Keypad settings unchanged.'
            isolation = choose(win, 'Isolate this numpad during calculator mode?',
                               ['No - the terminal and other apps also get its keys',
                                'Yes - only Sampi gets keys from this numpad'],
                               message='Other keyboards still work. J on the grid releases it.')
            if isolation is None:
                return 'Keypad settings unchanged.'
            values.update(calculator=mode == 0, keypad_device=identity,
                          exclusive_numpad=isolation == 1)
            return 'Numpad tested. Press S to save, then relaunch Sampi.'
        except KeyboardInterrupt:
            return 'Cancelled. Keypad settings unchanged.'
        except subprocess.TimeoutExpired:
            message = 'Bluetooth timed out. Wake the numpad and retry.'
        except (OSError, RuntimeError, ValueError) as error:
            message = ' '.join(str(error).splitlines()) or 'Bluetooth failed. Retry.'
