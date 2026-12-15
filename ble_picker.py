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


def ctl(*args, seconds=6, optional=False):
    result = subprocess.run(['bluetoothctl', *args], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors='replace',
                            env=dict(os.environ, LC_ALL='C'), timeout=seconds)
    output = '\n'.join(clean(line).strip() for line in result.stdout.splitlines())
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
    print('Scanning for BLE MIDI controllers (8 seconds)...', flush=True)
    events = ctl('--timeout', '8', 'scan', 'le', seconds=13)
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
        if not rows:
            line(2, 'No matches. Enable pairing mode and press R.')
        elif index >= 0:
            line(height-4, f'{rows[index].address}  {rows[index].name}')
        hint = 'Up/down or number   Enter connect   P pair   D disconnect'
        line(height-3, message or ('Number: '+digits if digits else hint))
        line(height-2, 'A filter   R rescan   Q quit   ? = MIDI unconfirmed')
        win.refresh()
        key = win.getch()
        message = ''
        if key in (ord('q'), ord('Q'), 27):
            return None
        if key in (ord('r'), ord('R')):
            return 'scan', None
        if key in (ord('a'), ord('A')):
            show_all = not show_all
            index, digits = 0, ''
            continue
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
            index = max(0, min(len(rows)-1, index + (1 if key == curses.KEY_DOWN else -1)))
        elif index >= 0:
            if key in (10, 13, curses.KEY_ENTER):
                return 'connect', rows[index]
            if key in (ord('p'), ord('P')):
                return 'pair', rows[index]
            if key in (ord('d'), ord('D')):
                return 'disconnect', rows[index]


def apply(action, device):
    address = device.address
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
            subprocess.run(['bluetoothctl','--agent','KeyboardDisplay','--timeout','45',
                            'pair',address], check=True, timeout=50)
            current = describe(address, device.name, ctl('info', address), device.seen)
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
                print('Check MIDI inputs with sampi --list, then use sampi --ble "PORT NAME".')
            return True
        time.sleep(.5)
    raise RuntimeError('Bluetooth connection state did not change. Try pairing or rescanning.')


def run():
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
            input('Press Enter to return to the list. P pairs a new controller.')
