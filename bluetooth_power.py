"""Bluetooth radio policy. Only an explicit change to On unblocks the radio."""
from pathlib import Path
import shutil
import subprocess
import sys

OFF = 'Bluetooth is off. Enable Bluetooth power in sampi-config and save.'


def enabled():
    import preferences
    return preferences.load()['bluetooth_enabled']


def require_enabled():
    if not enabled():
        raise ValueError(OFF)


def set_radio(on, interactive=False):
    tool = shutil.which('rfkill')
    if not tool:
        raise ValueError('Install rfkill with sudo apt install rfkill')
    command = [tool, 'unblock' if on else 'block', 'bluetooth']
    # Desktop sessions may already have access to /dev/rfkill.
    result = subprocess.run(command, capture_output=True, text=True, timeout=5)
    if result.returncode:
        # Never pass a user-controlled executable path to sudo.
        command[0] = 'rfkill'
        subprocess.run(['sudo', *([] if interactive else ['-n']), *command],
                       check=True, timeout=60 if interactive else 5)


def apply_launch(args):
    try:
        if enabled():
            return
    except ValueError:
        # Recovery and inspection commands must work with damaged preferences.
        if args.no_defaults or args.list or args.devices or args.midi_config or args.line:
            return
        raise
    import calculator
    args.hid_bluetooth = False
    args.ble = args.reconnect = None
    args.auto_controllers = args.bluetooth_audio = False
    if args.numpad and calculator.bluetooth_id(args.numpad):
        args.numpad = ''
        args.exclusive_numpad = False
    args.extra_pads = [p for p in args.extra_pads if not calculator.bluetooth_id(p['path'])]
    if args.list or args.devices or args.midi_config or getattr(args, 'diagnostic', False):
        return
    # Reapply after boot if the OS did not restore its saved soft block.
    try:
        for radio in Path('/sys/class/rfkill').glob('rfkill*'):
            if ((radio/'type').read_text().strip() == 'bluetooth'
                    and (radio/'soft').read_text().strip() == '0'):
                set_radio(False)
                break
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'Bluetooth disabled in Sampi. Could not confirm radio block: {error}. '
              'Run sudo rfkill block bluetooth.', file=sys.stderr)
