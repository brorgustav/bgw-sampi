"""Interactive BlueZ controller picker for the Sampi terminal commands."""
import curses
from dataclasses import dataclass
import os
import re
import subprocess
import sys
import time

MIDI_UUID = '03b80e5a-ede8-4b33-a751-6ce34ec4c700'
ADDRESS = r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}'
ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')


def clean(text):
    return ''.join(ch for ch in ANSI.sub('', text) if ch.isprintable())


def quiet_output(text):
    lines = (clean(line).strip() for line in text.splitlines())
    return '\n'.join(line for line in lines if line and not re.search(
        r'\[(?:NEW|CHG|DEL)\]\s+Device\s+', line))


def ctl(*args, seconds=6, optional=False):
    import bluetooth_adapter as bt
    wanted = bt.selected()
    if wanted:
        try:
            return bt.command(wanted, *args, seconds=seconds)
        except RuntimeError as exc:
            if optional:
                return str(exc)
            raise
    result = subprocess.run(['bluetoothctl', *args], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors='replace',
                            env=dict(os.environ, LC_ALL='C'), timeout=seconds)
    output = quiet_output(result.stdout) if 'scan' not in args else ANSI.sub('', result.stdout)
    if not optional and (result.returncode or 'No default controller' in output):
        raise RuntimeError(output[-240:] or 'Bluetooth command failed')
    return output


@dataclass(frozen=True)
class Device:
    address: str
    name: str
    midi: bool
    paired: bool
    connected: bool
    seen: bool


def describe(address, fallback, info, seen):
    props = dict(line.split(': ', 1) for line in info.splitlines() if ': ' in line)
    return Device(address, props.get('Name') or props.get('Alias') or fallback,
                  MIDI_UUID in info.lower(), props.get('Paired') == 'yes',
                  props.get('Connected') == 'yes', seen)


def scan():
    from hardware import bluetooth_profile, model
    _, duration = bluetooth_profile(model())
    print(f'Scanning for BLE MIDI controllers ({duration} seconds)...', flush=True)
    events = ctl('--timeout', str(duration), 'scan', 'le', seconds=duration+5)
    if 'Failed to start discovery' in events:
        raise RuntimeError('Cannot start discovery. Check bluetoothctl show and power on.')
    seen = set(re.findall(r'\bDevice (' + ADDRESS + r')\b', events))
    seen = {address.upper() for address in seen}
    devices = {}
    for line in ctl('devices').splitlines():
        match = re.fullmatch(r'Device (' + ADDRESS + r')(?: (.*))?', line)
        if not match:
            continue
        address = match[1].upper()
        info = ctl('info', address, optional=True)
        device = describe(address, match[2] or 'Unnamed', info, address in seen)
        devices[address] = device
    return sorted(devices.values(), key=lambda d: (not d.midi, not d.connected,
                                                   not d.seen, d.name.casefold()))


def choose(win, devices):
    win.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    show_all = not any(d.midi for d in devices)
    index, digits, message = 0, '', ''
    while True:
        rows = [d for d in devices if show_all or d.midi]
        height, width = win.getmaxyx()
        win.erase()

        def line(y, text, attr=0):
            if 0 <= y < height and width > 1:
                try:
                    win.addnstr(y, 0, text, width-1, attr)
                except curses.error:
                    pass

        line(0, 'Sampi  /  Bluetooth MIDI    ' + ('All devices' if show_all else 'MIDI only'), curses.A_BOLD)
        count = max(1, height-6)
        start = max(0, index-count+1)
        for i in range(start, min(start+count, len(rows))):
            d = rows[i]
            state = 'connected' if d.connected else 'paired' if d.paired else 'seen' if d.seen else 'cached'
            line(i-start+2, f'{i+1:2}  {"MIDI" if d.midi else " ?  "}  {state:9}  {d.name}',
                 curses.A_REVERSE if index == i else 0)
        if start <= len(rows) < start+count:
            line(len(rows)-start+2, 'Back', curses.A_REVERSE if index == len(rows) else 0)
        if not rows:
            line(height-4, 'No matches. Enable pairing mode and press R.')
        elif 0 <= index < len(rows):
            line(height-4, f'{rows[index].address}  {rows[index].name}')
        hint = 'Up/down or number   Enter connect   P pair   D disconnect'
        line(height-3, message or ('Number: '+digits if digits else hint))
        line(height-2, 'A filter   R rescan   Q quit   ? = MIDI unconfirmed')
        line(height-1, 'G nanoKEY Studio bridge (no pairing required)')
        win.refresh()
        from sampler_menu import navigation_key
        key = navigation_key(win.getch())
        message = ''
        if key in (ord('q'), ord('Q'), 27):
            return None
        if key in (ord('r'), ord('R')):
            return 'scan', None
        if key in (ord('a'), ord('A')):
            show_all = not show_all
            index, digits = 0, ''
            continue
        if index == len(rows) and key in (10, 13, curses.KEY_ENTER):
            return None
        if not rows:
            continue
        if ord('0') <= key <= ord('9'):
            digits = digits + chr(key)
            if 1 <= int(digits) <= len(rows):
                index = int(digits)-1
            else:
                message = 'Invalid number. Select again.'
                digits = ''
                index = -1
            continue
        digits = ''
        if key in (curses.KEY_UP, curses.KEY_DOWN):
            index = (index + (1 if key == curses.KEY_DOWN else -1)) % (len(rows)+1)
        elif 0 <= index < len(rows):
            if key in (10, 13, curses.KEY_ENTER):
                return 'connect', rows[index]
            if key in (ord('g'), ord('G')):
                return 'bridge', rows[index]
            if key in (ord('p'), ord('P')):
                return 'pair', rows[index]
            if key in (ord('d'), ord('D')):
                return 'disconnect', rows[index]


def pair_device(address):
    # A bond can succeed even if BlueZ subsequently fails to connect a profile.
    try:
        log = ctl('--agent', 'KeyboardDisplay', '--timeout', '45', 'pair', address,
                  seconds=50, optional=True)
    except subprocess.TimeoutExpired:
        log = 'Pair command timed out.'
    for attempt in range(4):
        if attempt:
            time.sleep(.25)
        state = describe(address, address, ctl('info', address, optional=True), True)
        if state.paired:
            return state
    raise RuntimeError('Pairing unconfirmed. For PIN or passkey prompts use bluetoothctl. '
                       + log[-200:])


def apply(action, device):
    address = device.address
    if action == 'bridge':
        from nanokey_bridge import start
        return start(address)
    info = ctl('info', address)
    current = describe(address, device.name, info, device.seen)
    if action == 'pair' and not re.search(r'^Paired: (yes|no)$', info, re.M):
        raise RuntimeError('Cannot verify pairing status. Rescan before pairing.')
    if action == 'pair':
        if current.paired:
            print('Already paired. Using the existing pairing.')
        else:
            answer = input(f'Pair and trust {current.name} ({address})? [y/N] ')
            if answer.strip().lower() not in ('y','yes'):
                return False
            print('Pairing…', flush=True)
            result = pair_device(address)
            print(f'Paired with {current.name}.')
            if not result.connected:
                print(f'To connect, run sampi-ble connect {address}')
            return True
        action = 'connect'
    want = action == 'connect'
    if current.connected != want:
        print(f'{action.capitalize()}: {current.name}', flush=True)
        ctl('--timeout', '20', action, address, seconds=25)
    for _ in range(6):
        current = describe(address, device.name, ctl('info', address), device.seen)
        if current.connected == want:
            print(('Connected to ' if want else 'Disconnected from ') + current.name)
            if want:
                print('Run sampi to play. Check MIDI inputs with sampi --list.')
            return True
        time.sleep(.5)
    raise RuntimeError('Bluetooth connection state did not change. Try pairing or rescanning.')


def run():
    from bluetooth_power import require_enabled
    require_enabled()
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get('TERM','dumb') != 'dumb'
    devices = scan()
    if not interactive:
        for device in devices:
            print(device.address, 'MIDI' if device.midi else '?', device.name)
        return
    while True:
        choice = curses.wrapper(choose, devices)
        if not choice:
            return
        action, device = choice
        if action == 'scan':
            devices = scan()
            continue
        try:
            if apply(action, device):
                return
        except (RuntimeError, subprocess.SubprocessError) as error:
            print(error)
            if action in ('pair','connect') and 'nanokey' in device.name.casefold():
                print('Native connection failed. G tries the nanoKEY Studio bridge without pairing.')
                if input('G for bridge, Enter for list: ').strip().lower() == 'g':
                    try:
                        if apply('bridge', device):
                            return
                    except (RuntimeError, subprocess.SubprocessError) as bridge_error:
                        print(bridge_error)
                        input('Press Enter to return to the list.')
            else:
                input('Press Enter for list. P pairs, G tries the nanoKEY Studio bridge.')
