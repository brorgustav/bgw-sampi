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
    'calculator': ('Terminal numpad mode', None),
    'keypad_device': ('Primary keypad', None),
    'exclusive_numpad': ('Isolate whole primary', None),
    'startup': ('Startup mode', STARTUP),
    'tests': ('Installation checks', CHECKS),
    'drivers': ('Standard drivers', ('all', 'selected')),
    'joystick': ('CrowPi2 joystick (SPI0)', None),
    'button_matrix': ('CrowPi2 4x4 buttons (enable SPI0)', None),
    'bluetooth_audio': ('Bluetooth audio input via Sampi-Input', None),
    'pirate_audio': ('Pirate Audio Speaker LCD (SPI)', None),
    'oled': ('SSD1306 OLED (I2C)', None),
    'all_keyboards': ('Auto-connect local HIDs', None),
    'gamepad': ('Bluetooth / USB gamepad', preferences.FIELDS['gamepad'].choices),
}
LOCAL = ('bluetooth', 'startup', 'tests', 'drivers')


PRESETS = {
    'generic': dict(audio='auto'),
    'pirate-audio': dict(audio='pirate-dac', pirate_audio=True),
    'crowpi2': dict(audio='auto', lcd=True, rgb=True, button_matrix=True, joystick=True),
}


def parse(argv):
    parser = argparse.ArgumentParser(prog='bash setup-pi.sh', description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--wizard', action='store_true', help='walk through hardware choices')
    mode.add_argument('--menu', action='store_true', help='show the hardware menu even with flags')
    mode.add_argument('--non-interactive', action='store_true', help='reuse saved settings')
    parser.add_argument('--preset', choices=(*PRESETS, "auto"))
    parser.add_argument('--plan', action='store_true', help='print selections without installing')
    parser.add_argument('--ble', dest='bluetooth', choices=BLE)
    parser.add_argument('--midi', dest='route', choices=ROUTES)
    output = parser.add_mutually_exclusive_group()
    output.add_argument('--audio', choices=audio_settings.PROFILES)
    output.add_argument('--pirate-dac', dest='audio', action='store_const', const='pirate-dac',
                        help='Enable Pirate Audio Speaker I2S and amplifier independently of the LCD')
    parser.add_argument('--startup', choices=STARTUP)
    parser.add_argument('--tests', choices=CHECKS)
    parser.add_argument('--drivers', choices=FIELDS['drivers'][1])
    for name in ('rgb', 'lcd'):
        parser.add_argument('--'+name, nargs='?', const='crowpi2', choices=('crowpi2','on','off'))
    for name in ('virtual-input', 'bluetooth-audio', 'calculator', 'exclusive-numpad', 'button-matrix', 'joystick', 'pirate-audio', 'oled'):
        parser.add_argument('--'+name, action=argparse.BooleanOptionalAction)
    parser.add_argument('--gpio', help='BCM record,play pair, e.g. 17,27 or off')
    parser.add_argument('--gamepad', action='store_const', const='on')
    parser.add_argument('--no-gamepad', dest='gamepad', action='store_const', const='off')
    parser.add_argument('--auto-hid', dest='all_keyboards', action=argparse.BooleanOptionalAction)
    parser.add_argument('--numpad', dest='keypad_device', help='USB input path, bt:ADDRESS or off')
    return parser.parse_args(argv)


def options(original, args):
    p = dict(original, startup='keep',
             drivers=audio_settings.read('install-drivers', 'all'),
             bluetooth=audio_settings.read('install-ble', 'off'),
             tests=audio_settings.read('install-tests', 'quick'))
    if args.preset == 'auto' or (not args.preset and args.wizard and
                                 not any(original.get(k) for k in ('lcd','rgb','joystick','button_matrix','pirate_audio','oled'))):
        from plug_detect import preset
        args.preset = preset()
        print('Detected preset:', args.preset or 'unknown, keeping current choices')
    if args.preset:
        p.update(dict.fromkeys(('lcd','rgb','button_matrix','joystick','pirate_audio','oled'), False))
        p.update(PRESETS[args.preset])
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
    has_pad = p['gamepad'] == 'on' or p['all_keyboards'] or (p['calculator'] and (p['keypad_device'] or any(
        item['enabled'] for item in p['extra_pads'])))
    import physical_controls
    if p['startup'] == 'headless' and p['route'] == 'off' and not (physical_controls.controls(p) or p['gpio'] or p['button_matrix'] or p['joystick'] or (p['pirate_audio'] and p['pirate_buttons'] != 'off') or has_pad):
        raise ValueError('Choose MIDI, GPIO buttons, a numpad or a gamepad for headless mode')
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
    print('Drivers: all includes LCD, SPI, GPIO, USB/Bluetooth controllers and app audio. Selected installs only enabled extras.')
    if p['button_matrix']:
        print('Button matrix enables SPI0. Test with sampi-buttons-test.')
    if p['rgb']:
        print('RGB installs a system service for GPIO 12. Close the standalone LED test.')
    if p['lcd'] and not Path('/dev/i2c-1').exists():
        print('Enable I2C in raspi-config before using the LCD.')
    if p['bluetooth_audio']:
        print('Explicit receiver setup installs PipeWire and applies a user capture rule. Disconnect phones first.')
    if p['bluetooth'] != 'off':
        print('Setup enables Bluetooth. Pair controllers later with sampi-ble.')
    if p['gamepad'] == 'on':
        if p['bluetooth_enabled']:
            print('Gamepad enabled. Pair in sampi-config > Bluetooth > Pair device > Gamepad / 8BitDo.')
        else:
            print('USB gamepads enabled. For wireless play, enable Bluetooth power in sampi-config.')
    if p['all_keyboards']:
        print('Auto-connect follows local HID keys. Dedicated numpads are isolated. Full keyboards stay shared by default.')
    if p['exclusive_numpad']:
        print('Isolation blocks typing from the entire selected keyboard while it is in use.')
    if p['startup'] != 'keep':
        print('Changing startup can stop a running sampler. Save recordings first.')
    if p['startup'] == 'headless' and Path('sampi.env').exists():
        print('Existing sampi.env options take priority over saved defaults.')


def pick(items, current):
    for i, item in enumerate(items, 1):
        print(f'{i}. {item or "No primary keypad"}')
    answer = input('Choose a number or press Enter to keep: ').strip()
    if not answer:
        return current
    if not answer.isdecimal() or not 1 <= int(answer) <= len(items):
        raise ValueError('Choose one of the listed numbers')
    return items[int(answer)-1]


STEPS = (
    ('Audio', ('audio', 'virtual_input', 'bluetooth_audio')),
    ('MIDI and Bluetooth', ('route', 'bluetooth')),
    ('CrowPi2 and GPIO', ('button_matrix', 'joystick', 'rgb', 'lcd', 'pirate_audio', 'oled', 'gpio')),
    ('Numpad and gamepad', ('all_keyboards', 'calculator', 'keypad_device', 'exclusive_numpad', 'gamepad')),
    ('Startup and installation', ('startup', 'drivers', 'tests')),
)

HELP = {
    'audio': 'pirate-dac enables Speaker HAT I2S and GPIO 25. Reboot after installation.',
    'bluetooth_audio': 'Receive phone audio via Sampi-Input? Requires a running PipeWire user session.',
    'virtual_input': 'Record audio from other apps instead of the microphone?',
    'route': 'Default follows launch mode. All listens to every keyboard. Auto uses the first.',
    'bluetooth': 'Native for BLE MIDI keyboards, bridge for legacy devices, peripheral to receive as a BLE device.',
    'joystick': 'Navigate menus with the CrowPi2 joystick? Uses SPI0.',
    'button_matrix': 'Use the 16 sample buttons? Enables SPI0 and reserves GPIO 7-11.',
    'rgb': 'Show pad states, meters and waveforms? Installs the GPIO 12 service.',
    'pirate_audio': 'Enable LCD and buttons. Frees GPIO 9 by disabling SPI0 MISO (readback).',
    'oled': 'Install SSD1306 128x64 support and enable I2C. Set address in sampi-config.',
    'lcd': 'Use the 16x2 LCD menu? Requires I2C bus 1.',
    'gpio': 'External record and play buttons. Enter two BCM pins such as 17,27 or clear to disable.',
    'calculator': 'Use the numpad layout in the terminal or select a primary device?',
    'gamepad': 'Auto follows local HID discovery. On works independently. Pair in sampi-config > Bluetooth.',
    'all_keyboards': 'Use local HID keys as controllers, including devices connected later. SSH stays separate.',
    'keypad_device': 'Select a dedicated keypad or use terminal keys. Pair new Bluetooth devices later in sampi-config.',
    'exclusive_numpad': 'Stop only this keypad from typing into other applications?',
    'startup': 'Keep existing startup, boot to console, launch the TUI or run without a screen.',
    'drivers': 'Selected installs drivers for your choices. All includes spare drivers for later.',
    'tests': 'Quick checks imports. Full runs the complete test suite before setup finishes.',
}


def wizard(p, plan=False):
    import curses
    from install_dialog import run_dialog
    return curses.wrapper(run_dialog, p, STEPS, FIELDS, HELP, validate, plan)


def menu(p, plan=False):
    while True:
        summary(p)
        try:
            action = 'P finish preview' if plan else 'I install'
            answer = input(f'Number to change | {action} | Q cancel: ').strip().lower()
            if answer == 'q':
                return False
            if answer == ('p' if plan else 'i'):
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
    return (p['gamepad'] == 'on' or p['bluetooth_audio'] or p['bluetooth'] != 'off' or calculator.bluetooth_id(p['keypad_device'])
            or any(item['enabled'] and calculator.bluetooth_id(item['path'])
                   for item in p['extra_pads']))


def packages(p):
    apt = 'git python3-venv python3-rtmidi python3-numpy libportaudio2 alsa-utils usbutils rfkill udisks2'.split()
    for key, package in [('gpio', 'python3-gpiozero'), ('button_matrix', 'python3-spidev'), ('keypad_device', 'python3-evdev'),
                         ('virtual_input', 'pulseaudio-utils')]:
        if p['drivers'] == 'all' or p[key] or (key == 'button_matrix' and p['joystick']) or (key == 'keypad_device' and (p['gamepad'] == 'on' or p['all_keyboards'] or p['calculator'] or p['extra_pads'])):
            apt.append(package)
    import physical_controls
    if physical_controls.enabled(p) and 'python3-gpiozero' not in apt:
        apt.append('python3-gpiozero')
    if p['bluetooth_audio']:
        apt.append('libspa-0.2-bluetooth')
        if 'pulseaudio-utils' not in apt:
            apt.append('pulseaudio-utils')
    if bluetooth_required(p) or p['drivers'] == 'all' or p['calculator']:
        apt.append('bluez')
    # Also used by the live Bluetooth dashboard when no BLE role is installed.
    apt.append('python3-dbus')
    if p['bluetooth'] in ('peripheral', 'all'):
        apt.append('python3-gi')
    if p['oled'] or p['pirate_audio']:
        apt += ['python3-pil', 'fonts-dejavu-core']
    if p['pirate_audio']:
        apt += ['python3-libgpiod']
        if 'python3-spidev' not in apt:
            apt.append('python3-spidev')
    if p['lcd'] or p['oled']:
        apt.append('i2c-tools')
    if p['rgb']:
        apt += ['python3-dev', 'build-essential', 'swig']
    return apt


def pirate_overlay(path=Path('/boot/firmware/config.txt')):
    """Release the display D/C line only on explicit Pirate Audio setup."""
    import time
    rule = 'dtoverlay=spi0-2cs,no_miso'
    if any(line.partition('#')[0].strip() == rule for line in path.read_text().splitlines()):
        return
    if not (path.parent / 'overlays/spi0-2cs.dtbo').exists():
        raise ValueError('Missing spi0-2cs overlay. Check Raspberry Pi firmware.')
    backup = str(path) + '.sampi-' + time.strftime('%Y%m%d-%H%M%S')
    run('sudo', 'cp', str(path), backup)
    print('Boot backup:', backup)
    text = '\n[all]\n# Sampi Pirate Audio Speaker - release GPIO9\n' + rule + '\n'
    run('sudo', 'tee', '-a', str(path), input=text, text=True)
    print('Reboot before use. SPI0 readback disabled for Pirate Audio.')


def pirate_dac_overlay(path=Path('/boot/firmware/config.txt')):
    import time
    import re
    lines = [line.partition('#')[0].strip() for line in path.read_text().splitlines()]
    overlay = 'dtoverlay=hifiberry-dac'
    amp = 'gpio=25=op,dh'
    for line in lines:
        if line.startswith(overlay + ','):
            continue
        if line != overlay and re.match(r'dtoverlay=(hifiberry|iqaudio|justboom|googlevoicehat|adau|audioinjector|max98357|i2s-dac)', line):
            raise ValueError('Check conflicting I2S overlay before enabling Pirate DAC: ' + line)
        if line.startswith('gpio=25=') and line != amp:
            raise ValueError('GPIO 25 already configured: ' + line)
    missing = [rule for rule in (overlay, amp) if rule not in lines and not (
        rule == overlay and any(line.startswith(overlay + ',') for line in lines))]
    if not missing:
        return
    if not (path.parent / 'overlays/hifiberry-dac.dtbo').exists():
        raise ValueError('Missing hifiberry-dac overlay. Check Raspberry Pi firmware.')
    backup = str(path) + '.sampi-dac-' + time.strftime('%Y%m%d-%H%M%S')
    run('sudo', 'cp', str(path), backup)
    print('Boot backup:', backup)
    text = '\n[all]\n# Sampi Pirate Audio Speaker DAC\n' + '\n'.join(missing) + '\n'
    run('sudo', 'tee', '-a', str(path), input=text, text=True)
    print('Reboot to enable the Pirate Audio Speaker DAC and amplifier.')


def install(p, original, receiver=False, configure_hat=False, configure_dac=False):
    validate(p)
    if receiver:
        run('python3', 'bluetooth_audio.py', 'preflight')
    required = packages(p)
    if os.getenv('SAMPI_UPDATE') == 'development' and not receiver:
        print('Development update: skipping apt-get update.')
        result = subprocess.run(
            ['dpkg-query', '-W', '-f=${Package} ${db:Status-Status}\n', *required],
            capture_output=True, text=True)
        if result.returncode not in (0, 1):
            raise ValueError(result.stderr.strip() or 'Cannot check installed packages')
        installed = set(result.stdout.splitlines())
        required = [name for name in required if name + ' installed' not in installed]
    else:
        run('sudo', 'apt-get', 'update')
    if receiver:
        run('sudo', 'apt-get', 'install', '--no-remove', '--no-install-recommends', '-y',
            *required, 'pipewire', 'pipewire-pulse', 'wireplumber')
    elif required:
        run('sudo', 'apt-get', 'install', '-y', *required)
    run('sh', 'prepare-venv.sh')
    pip = ['sounddevice', 'mido']
    if p['pirate_audio']:
        pip.append('st7789==1.0.1')
    if p['oled']:
        pip.append('luma.oled')
    if p['drivers'] == 'all' or p['lcd']:
        pip += ['RPLCD', 'smbus2']
    run(PYTHON, '-m', 'pip', 'install', *pip)
    if p['bluetooth'] in ('peripheral','all'):
        run(PYTHON, '-m', 'pip', 'install', '--no-deps', 'bluezero')
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, HOME=home)
        env.pop("SAMPI_UPDATE", None)
        run(PYTHON, '-c', 'import sounddevice, mido, rtmidi, numpy, sampler, bank, terminal_ui, sampi_config', env=env)
        if p['tests'] == 'full':
            run(PYTHON, '-m', 'unittest', '-v', env=env)
    if p['bluetooth_enabled'] and bluetooth_required(p):
        run('sudo', 'systemctl', 'enable', '--now', 'bluetooth.service')
        if p['bluetooth'] in ('bridge', 'all') and not shutil.which('gatttool'):
            print('Missing gatttool. Native Bluetooth remains available.')
    if receiver:
        run(PYTHON, 'bluetooth_audio.py', 'setup')
    if configure_dac:
        pirate_dac_overlay()
    if configure_hat:
        pirate_overlay()
    if (p['oled'] or p['lcd']) and not Path('/dev/i2c-1').exists():
        run('sudo', 'raspi-config', 'nonint', 'do_i2c', '0')
    if (p['button_matrix'] or p['joystick'] or p['pirate_audio']) and not Path('/dev/spidev0.1').exists():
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
    if not argv and sys.stdin.isatty() and not os.getenv('SAMPI_UPDATE'):
        args.wizard = True
    original = preferences.read_all()
    p = options(original, args)
    guided = args.wizard or (not argv and sys.stdin.isatty() and not os.getenv('SAMPI_UPDATE'))
    if guided or args.menu:
        if not (wizard if guided else menu)(p, args.plan):
            raise SystemExit('Cancelled. No changes made.')
    if args.virtual_input is not None or not p['virtual_input']:
        p['mixed_input'] = False
    if not args.menu:
        summary(p)
    validate(p)
    if not args.plan:
        # An update should never switch the user's audio session or restart WirePlumber.
        receiver = p['bluetooth_audio'] and (args.bluetooth_audio or not original['bluetooth_audio'])
        configure_hat = p['pirate_audio'] and (args.preset == "pirate-audio" or args.pirate_audio or not original['pirate_audio'])
        configure_dac = p['audio'] == 'pirate-dac' and (
            args.preset == 'pirate-audio' or args.audio == 'pirate-dac' or original['audio'] != 'pirate-dac')
        install(p, original, receiver=receiver, configure_hat=configure_hat, configure_dac=configure_dac)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (KeyboardInterrupt, EOFError):
        sys.exit('Setup cancelled.')
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'Setup failed: {error}')
