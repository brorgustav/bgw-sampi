"""Hardware requirements shared by the Pi installer and the settings editors.

Selecting features is pure. Inspect only relevant hardware, then apply a
reviewed plan outside the audio callbacks. Never run the whole installer on Save.
"""
from dataclasses import dataclass, field
import importlib.metadata
import importlib.util
import re
from pathlib import Path
import shutil
import subprocess
import sys

import audio_settings
import calculator
import hardware
import physical_controls
import speaker_boot

ROOT = Path(__file__).resolve().parent
SERVER = ('pipewire', 'pipewire-pulse', 'wireplumber')
ST7789 = 'st7789==1.0.1'


@dataclass(frozen=True)
class Support:
    title: str
    apt: tuple = ()
    pip: tuple = ()


# A feature can share packages with another one. The final plan installs each once.
FEATURES = {
    'spi': Support('CrowPi2 SPI controls', ('python3-spidev',)),
    'lcd': Support('CrowPi2 LCD', ('i2c-tools',), ('RPLCD', 'smbus2')),
    'oled': Support('SSD1306 OLED', ('i2c-tools', 'python3-pil', 'fonts-dejavu-core'), ('luma.oled',)),
    'pirate_audio': Support('Pirate LCD and buttons', ('python3-spidev', 'python3-libgpiod',
                                                     'python3-pil', 'fonts-dejavu-core'), (ST7789,)),
    'gpio': Support('GPIO controls and LEDs', ('python3-gpiozero',)),
    'rgb': Support('RGB matrix helper', ('python3-venv', 'python3-dev', 'build-essential', 'swig')),
    'hid': Support('Numpads and gamepads', ('python3-evdev',)),
    'midi': Support('MIDI', ('alsa-utils', 'python3-rtmidi'), ('mido',)),
    'alsa': Support('Audio', ('alsa-utils', 'libportaudio2'), ('sounddevice',)),
    'usb': Support('USB audio', ('usbutils',)),
    'radio': Support('Bluetooth power', ('rfkill',)),
    'bluez': Support('Bluetooth', ('bluez', 'python3-dbus', 'rfkill')),
    'peripheral': Support('BLE MIDI advertising', ('python3-gi',), ('bluezero',)),
    'virtual': Support('Application audio', ('pulseaudio-utils',)),
    'server': Support('PipeWire user audio', SERVER),
    'receiver': Support('Bluetooth audio receiver', ('libspa-0.2-bluetooth',)),
    speaker_boot.PIRATE: Support(audio_settings.PROFILE_NAMES[speaker_boot.PIRATE], ('python3-libgpiod',)),
    audio_settings.BONNET: Support(audio_settings.PROFILE_NAMES[audio_settings.BONNET]),
    'pirate_mute': Support('Pirate speaker mute', ('python3-libgpiod',)),
}


def expand(features):
    features = set(features)
    if features.intersection(('usb', *audio_settings.SPEAKER_PROFILES)):
        features.add('alsa')
    if 'peripheral' in features:
        features.update(('bluez', 'midi'))
    if 'receiver' in features:
        features.update(('bluez', 'virtual', 'server'))
    return features


def packages(features, kind='apt'):
    selected = expand(features)
    return list(dict.fromkeys(pkg for key, spec in FEATURES.items() if key in selected
                              for pkg in getattr(spec, kind)))


def requested(values, previous=None):
    """Newly enabled features, or all saved choices for an explicit repair."""
    all_enabled = previous is None
    old = previous or {}

    def changed(*keys):
        return all_enabled or any(values[k] != old.get(k) for k in keys)

    def enabled(*keys):
        return any(values[k] and changed(k) for k in keys)

    want = {key for key in ('lcd', 'oled', 'pirate_audio', 'rgb') if enabled(key)}
    if values['pirate_audio'] and changed('pirate_buttons') and values['pirate_buttons'] != 'off':
        want.add('pirate_audio')
    if enabled('joystick', 'button_matrix'):
        want.add('spi')
    pins = physical_controls.active_pins(values)
    old_pins = physical_controls.active_pins(old)
    if any(pins[k] and (all_enabled or pins[k] != old_pins.get(k))
           for k in ('gpio', 'footswitch', *physical_controls.LAYER_PINS, *physical_controls.OUTPUTS,
                     *(k+'_a' for k in physical_controls.ENCODERS))):
        want.add('gpio')
    profile = values['audio']
    if changed('audio') or (changed('output') and audio_settings.uses_speaker(profile, values['output'])):
        # Enable a board independently of playback. Returning to Default
        # rechecks its driver, selecting another output never installs it.
        if profile in audio_settings.SPEAKER_PROFILES or profile == 'usb':
            want.add(profile)
        else:
            want.add('alsa')
    if enabled('alsa_start', 'alsa_link', 'input', 'output'):
        want.add('alsa')
    if profile == audio_settings.BONNET and values['pirate_audio'] and (
            profile in want or changed('pirate_audio')):
        want.add('pirate_mute')
    if ((changed('route') and values['route'] != 'off') or
            enabled('port', 'usb_filter', 'clock_output', 'led_output', 'ble', 'reconnect')):
        want.add('midi')
    existing = {p['path'] for p in old.get('extra_pads', ()) if p['enabled']}
    pads = [p['path'] for p in values['extra_pads'] if p['enabled'] and p['path'] not in existing]
    gamepad = changed('gamepad') and values['gamepad'] == 'on'
    gamepad_auto = changed('gamepad') and values['gamepad'] == 'auto' and values['all_keyboards']
    if (gamepad or gamepad_auto or pads or enabled('calculator', 'all_keyboards', 'isolate_mapped_keys',
                                                  'keypad_device', 'exclusive_numpad')):
        want.add('hid')
    if not values['play_only'] and enabled('virtual_input', 'mixed_input'):
        want.add('virtual')
    on = values['bluetooth_enabled']
    power_change = not all_enabled and changed('bluetooth_enabled')
    if power_change:
        want.add('radio')
    if on:
        if not values['play_only'] and values['bluetooth_audio'] and (
                power_change or changed('bluetooth_audio', 'virtual_input')):
            want.add('receiver')
        if (gamepad or power_change or (not all_enabled and enabled('auto_controllers'))
                or (changed('route') and values['route'] == 'ble')
                or enabled('bluetooth_adapter', 'ble', 'reconnect')
                or (changed('keypad_device') and calculator.bluetooth_id(values['keypad_device']))
                or any(calculator.bluetooth_id(path) for path in pads)):
            want.add('bluez')
    return expand(want)


def installed_features(p):
    """Include optional drivers requested by setup-pi, without enabling devices."""
    features = requested(p)
    if p['drivers'] == 'all':
        features.update(('gpio', 'spi', 'hid', 'virtual', 'bluez', 'lcd'))
    if p['bluetooth'] != 'off' or p['calculator'] or p['gamepad'] == 'on':
        features.add('bluez')
    if p['bluetooth'] in ('peripheral', 'all'):
        features.add('peripheral')
    if p['bluetooth_audio']:
        features.add('receiver')
    if p['extra_pads']:
        features.add('hid')
    return expand(features)


def missing_packages(required):
    if not required:
        return []
    result = subprocess.run(
        ['dpkg-query', '-W', '-f=${Package} ${db:Status-Status}\n', *required],
        capture_output=True, text=True, timeout=10)
    if result.returncode not in (0, 1):
        raise ValueError(result.stderr.strip() or 'Cannot check installed packages')
    installed = set(result.stdout.splitlines())
    return [name for name in required if name + ' installed' not in installed]


def install_python(run, python, packages):
    normal = dict.fromkeys(pkg for pkg in packages if pkg != 'bluezero')
    if normal:
        run(python, '-m', 'pip', 'install', *normal)
    if 'bluezero' in packages:
        # D-Bus and GLib come from Debian. Never build replacements with pip.
        run(python, '-m', 'pip', 'install', '--no-deps', 'bluezero')


# A tool may be used before its device has ever been enabled in preferences.
# Queries for status, diagnostics and calibration reset must stay read-only.
DEVICE_FEATURES = {'keypad_device': 'hid', 'bluetooth_adapter': 'bluez',
                   'clock_output': 'midi', 'led_output': 'midi', 'port': 'midi'}
TOOL_FEATURES = {
    ('joystick.py', '--test'): ('spi',),
    ('joystick.py', '--calibrate'): ('spi',),
    ('button_matrix.py',): ('spi',),
    ('button_matrix.py', '--calibrate'): ('spi',),
    ('rgb_matrix.py',): ('rgb',),
    ('bash', 'install-rgb.sh'): ('rgb',),
    ('lcd_test.py',): ('lcd',),
    ('ble_midi.py', 'scan'): ('bluez', 'midi'),
    ('ble_midi.py', 'advertise'): ('peripheral',),
    ('bluetooth_audio.py', 'pair'): ('receiver',),
    ('bluetooth_audio.py', 'setup'): ('receiver',),
}


SPI_RULE = 'dtoverlay=spi0-2cs,no_miso'
SPI_TAG = '# Sampi Pirate Audio Speaker - release GPIO9'
BUS_DEVICE = {'spi': Path('/dev/spidev0.1'), 'i2c': Path('/dev/i2c-1')}


def display_config(path, original, *, pirate):
    """GPIO 9 is D/C on the Pirate LCD and MISO on CrowPi2 SPI controls."""
    text = original.decode()
    newline = '\r\n' if '\r\n' in text else '\n'
    block = newline.join(('[all]', SPI_TAG, SPI_RULE))
    owned = re.search(r'(?m)^' + re.escape(block) + r'(?=\r?$)', text)
    if not pirate and owned:
        text = text[:owned.start()] + text[owned.end():]
    rules = [''.join(line.partition('#')[0].split()).lower() for line in text.splitlines()]
    for rule in rules:
        if not rule.startswith('dtoverlay=spi0-'):
            continue
        if pirate and rule != SPI_RULE:
            raise ValueError('Custom SPI0 overlay in config.txt. Check GPIO 9 before enabling Pirate Audio.')
        if not pirate and ',no_miso' in rule:
            raise ValueError('Custom SPI0 no_miso in config.txt. CrowPi2 needs GPIO 9 readback.')
    if pirate and SPI_RULE not in rules:
        if not (path.parent / 'overlays/spi0-2cs.dtbo').is_file():
            raise ValueError('Missing spi0-2cs overlay. Check Raspberry Pi firmware.')
        text += newline + block + newline
    return text.encode()


def firmware(features):
    path = speaker_boot.CONFIG
    display = 'pirate_audio' in features
    if display and 'spi' in features:
        raise ValueError('Choose the Pirate LCD or CrowPi2 SPI controls. Both need GPIO 9.')
    profile = next((p for p in audio_settings.SPEAKER_PROFILES if p in features), None)
    mute = 'pirate_mute' in features or (profile == audio_settings.BONNET and display)
    if profile:
        original, updated = speaker_boot.prepare(profile, path, mute_pirate=mute)
    elif display or ('spi' in features and path.is_file()):
        original = updated = path.read_bytes()
        if mute:
            updated = speaker_boot.pirate_mute(original.decode(), True).encode()
    else:
        return None
    if display or 'spi' in features:
        updated = display_config(path, updated, pirate=display)
    return (original, updated) if updated != original else None


def on_pi():
    return hardware.model().startswith('Raspberry Pi')


def command_ok(*command):
    return subprocess.run(command, cwd=ROOT, timeout=6, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def service_ready(unit, *, user=False):
    base = ('systemctl', '--user') if user else ('systemctl',)
    return all(command_ok(*base, action, '--quiet', unit) for action in ('is-active', 'is-enabled'))


def module_ready(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ModuleNotFoundError, ImportError, ValueError):
        return False


APT_MODULES = {
    'python3-spidev':'spidev', 'python3-evdev':'evdev', 'python3-gpiozero':'gpiozero',
    'python3-libgpiod':'gpiod', 'python3-pil':'PIL', 'python3-dbus':'dbus',
    'python3-gi':'gi', 'python3-rtmidi':'rtmidi',
}
PIP_MODULES = {ST7789:'st7789', 'RPLCD':'RPLCD', 'smbus2':'smbus2',
               'luma.oled':'luma.oled', 'mido':'mido', 'bluezero':'bluezero', 'sounddevice':'sounddevice'}


def python_ready(package):
    if not module_ready(PIP_MODULES[package]):
        return False
    if package == ST7789:
        try:
            return ('st7789==' + importlib.metadata.version('st7789') == ST7789
                    and module_ready('gpiodevice'))
        except importlib.metadata.PackageNotFoundError:
            return False
    return True


def receiver_ready():
    import bluetooth_audio
    rule = bluetooth_audio.policy()
    if rule.is_symlink():
        raise ValueError('Check the symlink at ' + str(rule))
    if rule.exists():
        text = rule.read_text()
        if not text.startswith('# Managed by Sampi.'):
            raise ValueError('Review the custom WirePlumber rule at ' + str(rule))
        if text == bluetooth_audio.RULE:
            return all(service_ready(unit, user=True) for unit in bluetooth_audio.SERVICES)
    return False


@dataclass(frozen=True)
class Plan:
    features: frozenset
    apt: tuple = ()
    pip: tuple = ()
    buses: tuple = ()
    boot: tuple = field(default=None, repr=False)
    services: tuple = ()
    speaker_issue: speaker_boot.SpeakerIssue = None

    @property
    def ready_message(self):
        return self.speaker_issue.message if self.speaker_issue else 'Support for saved hardware is ready.'

    @property
    def needed(self):
        return bool(self.apt or self.pip or self.buses or self.boot or self.services)

    @property
    def reboot(self):
        return bool(self.boot or (self.speaker_issue and self.speaker_issue.reboot)
                    or any(not BUS_DEVICE[bus].exists() for bus in self.buses))

    @property
    def sudo(self):
        return bool(self.apt or self.buses or self.boot or {'bluez', 'rgb'}.intersection(self.services))

    def details(self):
        rows = ['Install ' + name for name in self.apt]
        rows.extend('Sampi Python · ' + name for name in self.pip)
        if self.boot or self.buses:
            rows.append('Back up the Pi boot configuration')
        if self.boot:
            for profile in audio_settings.SPEAKER_PROFILES:
                if profile in self.features and speaker_boot.RULES[profile][1].encode() not in self.boot[0]:
                    rows.append('Select ' + FEATURES[profile].title + ' on I2S')
            tag = speaker_boot.MUTE_TAG.encode()
            if tag in self.boot[1] and tag not in self.boot[0]:
                rows.append('Mute Pirate speaker on GPIO 25 at boot. Keep LCD and buttons.')
            elif tag in self.boot[0] and tag not in self.boot[1]:
                rows.append('Remove Sampi’s Pirate speaker boot mute on GPIO 25')
            if 'pirate_audio' in self.features:
                rows.append('Use GPIO 9 for the LCD. SPI0 readback off.')
            if 'spi' in self.features:
                rows.append('Restore GPIO 9 for SPI0 readback')
        rows.extend('Enable ' + bus.upper() for bus in self.buses)
        for service in self.services:
            rows.append({
                'rgb': 'Install and start the RGB helper',
                'bluez': 'Enable and start Bluetooth',
                'receiver': 'Set up capture-only A2DP. May restart WirePlumber.',
                'server': 'Enable user PipeWire audio services',
            }[service])
        if self.reboot:
            rows.append('Reboot the Pi after setup')
        return rows

    def summary(self):
        titles = [item.title for k, item in FEATURES.items() if k in self.features
                  and k not in ('server', 'radio')]
        effects = []
        if self.sudo:
            effects.append('sudo')
        if self.boot or self.buses:
            effects.append('boot config backup and update')
        if 'receiver' in self.services:
            effects.append('may disconnect phone audio')
        if self.reboot:
            effects.append('reboot required')
        return ' · '.join([*effects, ', '.join(titles or ['Hardware'])])


def inspect(features):
    """Read-only. On a working setup there is no apt, pip or service change."""
    features = expand(features)
    services = []
    selected = features.copy()
    if 'rgb' in features:
        if 'Raspberry Pi 5' in hardware.model():
            raise ValueError('The GPIO 12 RGB matrix helper does not support Pi 5.')
        if command_ok('bash', 'install-rgb.sh', '--check'):
            selected.remove('rgb')
        else:
            services.append('rgb')
    if 'bluez' in features and not service_ready('bluetooth.service'):
        services.append('bluez')
    if 'receiver' in features:
        if not receiver_ready():
            services.append('receiver')
    elif 'virtual' in features:
        # Keep an existing PulseAudio-compatible server. On a bare image
        # provision a user PipeWire session without replacing ALSA defaults.
        active = shutil.which('pactl') and command_ok('pactl', 'info')
        if not active and not shutil.which('pulseaudio'):
            selected.add('server')
            services.append('server')
    apt = packages(selected)
    missing = missing_packages([pkg for pkg in apt if pkg not in APT_MODULES])
    missing += [pkg for pkg in apt if pkg in APT_MODULES and not module_ready(APT_MODULES[pkg])]
    pip = tuple(pkg for pkg in packages(selected, 'pip') if not python_ready(pkg))
    if 'receiver' in features and 'receiver' not in services and set(missing).intersection(
            ('libspa-0.2-bluetooth', *SERVER)):
        services.append('receiver')
    buses = []
    if {'lcd', 'oled'} & features and not BUS_DEVICE['i2c'].exists():
        buses.append('i2c')
    if {'spi', 'pirate_audio'} & features and not BUS_DEVICE['spi'].exists():
        buses.append('spi')
    if buses and not shutil.which('raspi-config'):
        missing.append('raspi-config')
    boot = firmware(features)
    profile = next((p for p in audio_settings.SPEAKER_PROFILES if p in features), None)
    issue = speaker_boot.diagnose(profile) if profile and not boot else None
    return Plan(frozenset(features), tuple(missing), pip, tuple(buses), boot, tuple(services), issue)


def speaker_features(values):
    """Repair the selected DAC only, including an unchanged saved priority."""
    profile = values['audio']
    if profile not in audio_settings.SPEAKER_PROFILES:
        raise ValueError('Select Pirate or Adafruit in Hardware > External hardware > Speaker / DAC first.')
    if profile == audio_settings.BONNET and values.get('pirate_audio'):
        return {profile, 'pirate_mute'}
    return {profile}


def plan_changes(values, previous=None):
    """Do not probe on unrelated preference edits or try Pi setup on a Mac."""
    features = requested(values, previous)
    if features and on_pi():
        return inspect(features)
    return Plan(frozenset())


def run_command(*cmd, background=False, **kwargs):
    if background:
        if cmd[0] == 'sudo':
            cmd = ('sudo', '-n', *cmd[1:])
        if 'input' not in kwargs:
            kwargs['stdin'] = subprocess.DEVNULL
        kwargs.setdefault('stdout', subprocess.DEVNULL)
        kwargs['stderr'] = subprocess.PIPE
    try:
        subprocess.run(list(cmd), cwd=ROOT, check=True, **kwargs)
    except subprocess.CalledProcessError as exc:
        if background:
            detail = (exc.stderr or b'').decode(errors='replace').strip()
            if 'sudo:' in detail:
                raise ValueError('Needs permission. Enable this option in sampi-config over SSH.') from exc
            raise ValueError(detail[-180:] or f'{cmd[0]} failed. Check sampi-config over SSH.') from exc
        raise


def execute(plan, *, background=False):
    """Apply one confirmed plan. Saving preferences is the caller's final step."""
    if not plan.needed:
        return
    if not on_pi():
        raise ValueError('Install hardware support on the Raspberry Pi.')
    if plan.pip and sys.prefix == sys.base_prefix:
        raise ValueError('Run sampi-config in the Sampi virtual environment.')
    def run(*cmd, **kwargs):
        run_command(*cmd, background=background, **kwargs)

    if plan.buses and not speaker_boot.CONFIG.is_file():
        raise ValueError('Cannot back up the Pi boot configuration. Check ' + str(speaker_boot.CONFIG))
    if plan.boot and speaker_boot.CONFIG.read_bytes() != plan.boot[0]:
        raise ValueError('Boot configuration changed. Review hardware setup again.')
    if 'receiver' in plan.services:
        run(sys.executable, 'bluetooth_audio.py', 'preflight')
    if plan.apt:
        run('sudo', 'apt-get', 'update')
        flags = ('--no-install-recommends',) if 'virtual' in plan.features else ()
        run('sudo', 'apt-get', 'install', '--no-remove', *flags, '-y', *plan.apt)
    if plan.pip:
        install_python(run, sys.executable, plan.pip)
    if plan.apt or plan.pip:
        importlib.invalidate_caches()
        modules = [APT_MODULES[k] for k in plan.apt if k in APT_MODULES]
        modules += [PIP_MODULES[k] for k in plan.pip]
        if ST7789 in plan.pip:
            modules.append('gpiodevice')
        if modules:
            run(sys.executable, '-c', 'import ' + ', '.join(modules))
    if 'bluez' in plan.services:
        run('sudo', 'systemctl', 'enable', '--now', 'bluetooth.service')
    if 'receiver' in plan.services:
        run(sys.executable, 'bluetooth_audio.py', 'setup')
    elif 'server' in plan.services:
        from bluetooth_audio import SERVICES
        run('systemctl', '--user', 'enable', '--now', *SERVICES)
        run('pactl', 'info', stdout=subprocess.DEVNULL)
    if 'rgb' in plan.services:
        args = ('--non-interactive',) if background else ()
        run('bash', 'install-rgb.sh', '--packages-ready', *args)
    config = speaker_boot.CONFIG
    if plan.boot:
        speaker_boot.replace(config, *plan.boot, run)
    elif plan.buses:
        speaker_boot.backup(config, config.read_bytes(), run)
    for bus in plan.buses:
        run('sudo', 'raspi-config', 'nonint', 'do_' + bus, '0')
