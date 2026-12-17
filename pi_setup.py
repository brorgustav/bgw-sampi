"""Interactive Pi setup. Planning must work before the virtual environment exists."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import audio_settings
import calculator
import hardware
import preferences

PYTHON = '.venv/bin/python'
BLE = ('off', 'native', 'bridge', 'peripheral', 'all')
STARTUP = ('keep', 'console', 'tui', 'headless')
CHECKS = ('quick', 'full')
ROUTES = ('default', 'all', 'auto', 'usb', 'off')
# Menu keys with the same names as sampler preferences share their validation.
FIELDS = {
    'audio': ('Audio profile', audio_settings.PROFILES),
    'virtual_input': ('Record app audio instead of mic', None),
    'route': ('MIDI input (all includes USB + BLE)', ROUTES),
    'bluetooth': ('Bluetooth MIDI support', BLE),
    'rgb': ('CrowPi2 RGB matrix + helper', None),
    'lcd': ('CrowPi2 LCD (I2C bus 1)', None),
    'gpio': ('GPIO record,play BCM pins', None),
    'calculator': ('Calculator controls', None),
    'keypad_device': ('USB or Bluetooth keypad', None),
    'exclusive_numpad': ('Isolate selected keypad', None),
    'startup': ('Startup mode', STARTUP),
    'tests': ('Installation checks', CHECKS),
    'drivers': ('Standard drivers', ('all', 'selected')),
    'button_matrix': ('CrowPi2 4x4 buttons (enable SPI0)', None),
}
LOCAL = ('bluetooth', 'startup', 'tests', 'drivers')


def parse(argv):
    parser = argparse.ArgumentParser(prog='bash setup-pi.sh', description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--menu', action='store_true', help='show the hardware menu even with flags')
    mode.add_argument('--non-interactive', action='store_true', help='reuse saved settings')
    parser.add_argument('--plan', action='store_true', help='print selections without installing')
    parser.add_argument('--ble', dest='bluetooth', choices=BLE)
    parser.add_argument('--midi', dest='route', choices=ROUTES)
    parser.add_argument('--audio', choices=audio_settings.PROFILES)
    parser.add_argument('--startup', choices=STARTUP)
    parser.add_argument('--tests', choices=CHECKS)
    parser.add_argument('--drivers', choices=FIELDS['drivers'][1])
    for name in ('rgb', 'lcd'):
        parser.add_argument('--'+name, nargs='?', const='crowpi2', choices=('crowpi2','on','off'))
    for name in ('virtual-input', 'calculator', 'exclusive-numpad', 'button-matrix'):
        parser.add_argument('--'+name, action=argparse.BooleanOptionalAction)
    parser.add_argument('--gpio', help='BCM record,play pair, e.g. 17,27 or off')
    parser.add_argument('--numpad', dest='keypad_device', help='USB input path, bt:ADDRESS or off')
    return parser.parse_args(argv)


def options(original, args):
    p = dict(original, startup='keep',
             drivers=audio_settings.read('install-drivers', 'all'),
             bluetooth=audio_settings.read('install-ble', 'off'),
             tests=audio_settings.read('install-tests', 'quick'))
    for key in FIELDS:
        value = getattr(args, key)
        if value is None:
            continue
        if key in ('lcd', 'rgb'):
            value = value != 'off'
        if key in ('gpio', 'keypad_device') and value == 'off':
            value = ''
        p[key] = value
    if args.keypad_device is not None:
        if p['keypad_device'] != original['keypad_device'] and args.exclusive_numpad is None:
            p['exclusive_numpad'] = False
        if p['keypad_device'] and args.calculator is None:
            p['calculator'] = True
    return p


def validate(p):
    for key in LOCAL:
        if p[key] not in FIELDS[key][1]:
            raise ValueError(f'Invalid {key} setting')
    preferences.validate(p)
    has_pad = p['calculator'] and (p['keypad_device'] or any(
        item['enabled'] for item in p['extra_pads']))
    if p['startup'] == 'headless' and p['route'] == 'off' and not (p['gpio'] or p['button_matrix'] or has_pad):
        raise ValueError('Choose a MIDI input or GPIO buttons or a numpad for headless mode')
    if p['lcd'] and p['gpio'] and {2,3}.intersection(map(int, p['gpio'].split(','))):
        raise ValueError('LCD uses GPIO 2 and 3 for I2C. Choose other button pins.')


def summary(p):
    board = hardware.model()
    print(f'\nSampi setup  |  {board}  |  {hardware.bluetooth_profile(board)[0]}')
    print('Core: audio, USB MIDI host, sampler and terminal tools')
    for i, (key, (name, _)) in enumerate(FIELDS.items(), 1):
        value = p[key]
        if isinstance(value, bool):
            value = 'on' if value else 'off'
        print(f'{i:2}. {name:37} {value or "off"}')
    print('Drivers: all includes LCD, GPIO, USB/Bluetooth keypad and app audio. Selected installs only enabled extras.')
    if p['rgb']:
        print('RGB installs a system service for GPIO 12. Close the standalone LED test.')
    if p['lcd'] and not Path('/dev/i2c-1').exists():
        print('Enable I2C in raspi-config before using the LCD.')
    if p['bluetooth'] != 'off':
        print('Setup enables Bluetooth. Pair controllers later with sampi-ble.')
    if p['exclusive_numpad']:
        print('Isolation blocks typing from the entire selected keyboard in calculator mode.')
    if p['startup'] != 'keep':
        print('Changing startup can stop a running sampler. Save recordings first.')
    if p['startup'] == 'headless' and Path('sampi.env').exists():
        print('Existing sampi.env options take priority over saved defaults.')


def pick(items, current):
    for i, item in enumerate(items, 1):
        print(f'{i}. {item or "Terminal keys"}')
    answer = input('Choose a number or press Enter to keep: ').strip()
    if not answer:
        return current
    if not answer.isdecimal() or not 1 <= int(answer) <= len(items):
        raise ValueError('Choose one of the listed numbers')
    return items[int(answer)-1]


def menu(p):
    while True:
        summary(p)
        try:
            answer = input('Number to change | I install | Q cancel: ').strip().lower()
            if answer == 'q':
                return False
            if answer == 'i':
                validate(p)
                return True
            if not answer.isdecimal() or not 1 <= int(answer) <= len(FIELDS):
                continue
            key = list(FIELDS)[int(answer)-1]
            name, choices = FIELDS[key]
            print(name)
            if key == 'keypad_device':
                path = pick([''] + calculator.devices(), p[key])
                if path != p[key]:
                    p['exclusive_numpad'] = False
                p[key] = path
                if path:
                    p['calculator'] = True
            elif key == 'gpio':
                value = input('BCM record,play (e.g. 17,27), off or Enter to keep: ').strip()
                if value:
                    p[key] = '' if value.lower() == 'off' else value
            elif choices:
                if key == 'bluetooth':
                    print('Native BlueZ | bridge adds gatttool check | peripheral adds advertising | all includes both')
                if key == 'startup':
                    print('keep = unchanged, console = off, tui = tty1 login, headless = MIDI service')
                p[key] = pick(choices, p[key])
            else:
                p[key] = not p[key]
        except ValueError as exc:
            print(exc)


def run(*cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def bluetooth_required(p):
    return (p['bluetooth'] != 'off' or calculator.bluetooth_id(p['keypad_device'])
            or any(item['enabled'] and calculator.bluetooth_id(item['path'])
                   for item in p['extra_pads']))


def packages(p):
    apt = 'git python3-venv python3-rtmidi python3-numpy libportaudio2 alsa-utils'.split()
    for key, package in [('gpio', 'python3-gpiozero'), ('button_matrix', 'python3-spidev'), ('keypad_device', 'python3-evdev'),
                         ('virtual_input', 'pulseaudio-utils')]:
        if p['drivers'] == 'all' or p[key] or (key == 'keypad_device' and (p['calculator'] or p['extra_pads'])):
            apt.append(package)
    if bluetooth_required(p) or p['drivers'] == 'all' or p['calculator']:
        apt.append('bluez')
    if p['bluetooth'] in ('peripheral', 'all'):
        apt += ['python3-dbus', 'python3-gi']
    if p['lcd']:
        apt.append('i2c-tools')
    if p['rgb']:
        apt += ['python3-dev', 'build-essential', 'swig']
    return apt


def install(p, original):
    validate(p)
    run('sudo', 'apt-get', 'update')
    run('sudo', 'apt-get', 'install', '-y', *packages(p))
    run('sh', 'prepare-venv.sh')
    pip = ['sounddevice', 'mido']
    if p['drivers'] == 'all' or p['lcd']:
        pip += ['RPLCD', 'smbus2']
    run(PYTHON, '-m', 'pip', 'install', *pip)
    if p['bluetooth'] in ('peripheral','all'):
        run(PYTHON, '-m', 'pip', 'install', '--no-deps', 'bluezero')
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, HOME=home)
        run(PYTHON, '-c', 'import sounddevice, mido, rtmidi, numpy, sampler, bank, terminal_ui, sampi_config', env=env)
        if p['tests'] == 'full':
            run(PYTHON, '-m', 'unittest', '-v', env=env)
    if bluetooth_required(p):
        run('sudo', 'systemctl', 'enable', '--now', 'bluetooth.service')
        if p['bluetooth'] in ('bridge', 'all') and not shutil.which('gatttool'):
            print('Missing gatttool. Native Bluetooth remains available.')
    if p['button_matrix'] and not Path('/dev/spidev0.1').exists():
        run('sudo', 'raspi-config', 'nonint', 'do_spi', '0')
        print('If /dev/spidev0.1 is missing, reboot before starting Sampi.')
    if p['rgb']:
        run('bash', 'install-rgb.sh', '--packages-ready')
    run('sh', 'install-commands.sh')
    preferences.save(p, original)
    audio_settings.save('install-ble', p['bluetooth'])
    audio_settings.save('install-tests', p['tests'])
    audio_settings.save('install-drivers', p['drivers'])
    run('sh', 'diagnose.sh')
    if p['startup'] != 'keep':
        env = dict(os.environ, SAMPI_MIDI_ROUTE=p['route'])
        run('bash', 'enable-startup.sh', p['startup'], env=env)
    print('Setup complete. Run sampi-config for detailed settings.')


def main(argv):
    args = parse(argv)
    original = preferences.read_all()
    p = options(original, args)
    if args.menu or (not argv and sys.stdin.isatty() and not os.getenv('SAMPI_UPDATE')):
        if not menu(p):
            raise SystemExit('Cancelled. No changes made.')
    else:
        summary(p)
    validate(p)
    if not args.plan:
        install(p, original)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt, EOFError):
        sys.exit('Setup cancelled.')
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'Setup failed: {error}')
