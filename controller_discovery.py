"""Discover already trusted controllers without scanning, pairing or touching audio."""
import re
import shutil
import subprocess
import threading

import calculator
import gamepad
from ble_picker import ADDRESS, MIDI_UUID, ctl

HID = ('00001812-0000-1000-8000-00805f9b34fb', '00001124-0000-1000-8000-00805f9b34fb')
ERRORS = (OSError, RuntimeError, subprocess.TimeoutExpired)


def candidates():
    return [p for p in calculator.devices()
            if calculator.stable_device(p) and calculator.dedicated(p)]


def offer(win, values, choose, paths=None):
    """Offer one verified keypad without changing a configured controller."""
    if values['keypad_device'] or values['extra_pads']:
        return False
    paths = candidates() if paths is None else paths
    if not paths:
        return False
    if len(paths) > 1:
        index = choose(win, 'Dedicated numpads', paths, message='Choose a keypad or go Back')
        if index is None:
            return False
    else:
        index = 0
    path = paths[index]
    choice = choose(win, 'Use detected numpad?', ['Keep current setup', 'Use and isolate', 'Use shared'],
                    message=path + '  Isolation stops this keypad typing into other apps.')
    if choice not in (1, 2):
        return False
    import controllers
    controllers.select_primary(values, path, isolated=choice == 1)
    return True


def reconnect(stop, midi, keypad, excluded, gamepads=False):
    paired = ctl('devices', 'Paired', seconds=4)
    for address in re.findall(r'^Device (' + ADDRESS + r')\b', paired, re.M):
        if stop.is_set():
            return
        if address.upper() in excluded:
            continue
        try:
            info = ctl('info', address, seconds=4).lower()
            flags = {s.strip() for s in info.splitlines()}
            if not {'paired: yes', 'trusted: yes', 'connected: no'} <= flags:
                continue
            # HID includes mice and full keyboards. Require a keypad-specific name.
            pad = (keypad and any(uuid in info for uuid in HID) and
                   re.search(r'^\s*(?:name|alias):[^\n]*(?:num[ -]?pad|numeric keypad|number pad)', info, re.M))
            controller = (gamepads and any(uuid in info for uuid in HID) and
                          any(gamepad.name_matches(line.partition(':')[2]) for line in flags
                              if line.startswith(('name:', 'alias:'))))
            if (pad or controller or (midi and MIDI_UUID in info)) and not stop.is_set():
                ctl('--timeout', '8', 'connect', address, seconds=10)
        except ERRORS:
            continue  # An asleep device should not prevent trying the next one.


def start_pads(stack, bank, args):
    if not (args.tui or args.headless or args.gui):
        return
    bank.isolate_mapped_keys = args.isolate_mapped_keys
    bank.keyboard_maps = args.keyboard_maps
    bank.gamepad_settings = args.gamepad_settings
    if args.all_keyboards or args.use_gamepad:
        from local_hid import Discovery
        # Reserve even disabled profiles. Re-resolve their aliases each scan.
        paths = [args.numpad, *(p['path'] for p in args.extra_pads)]
        bank.hid_discovery = Discovery(paths, args.hid_bluetooth, keyboards=args.all_keyboards,
                                       gamepads=args.use_gamepad).start(stack)
    elif args.tui and args.calculator and not (args.numpad or args.extra_pads or args.no_defaults):
        stop = threading.Event()
        stack.callback(stop.set)
        threading.Thread(target=watch_pads,args=(bank,stop),name='Sampi numpads',daemon=True).start()


def start(stack, args):
    midi = args.midi in ('all', 'auto') and args.usb_midi is None and not args.reconnect
    keypad = args.all_keyboards or (args.calculator and not args.numpad)
    gamepads = args.use_gamepad and args.hid_bluetooth
    if not (args.auto_controllers and (midi or keypad or gamepads) and shutil.which('bluetoothctl')):
        return
    paths = [args.numpad, *(p['path'] for p in args.extra_pads)]
    excluded = {p[3:].upper() for p in paths if p and calculator.bluetooth_id(p)}
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            try:
                reconnect(stop, midi, keypad, excluded, gamepads)
            except ERRORS:
                pass  # BlueZ may still be starting.
            stop.wait(45)

    stack.callback(stop.set)
    threading.Thread(target=worker, daemon=True, name='Sampi trusted controllers').start()


def watch_pads(bank, stop):
    # Discovery runs independently of the MIDI watcher and the rendering loop.
    while not stop.is_set() and not getattr(bank, 'pad_hub', None):
        try:
            bank.available_pads = tuple(candidates())
        except (OSError, ValueError, ImportError):
            bank.available_pads = ()
        stop.wait(5)
