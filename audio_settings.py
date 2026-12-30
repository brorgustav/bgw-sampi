"""Per-user audio settings shared by the terminal, desktop and service."""
import argparse
import os
import re
from durable import publish
from pathlib import Path
import tempfile
import threading

ROOT = Path.home() / '.config' / 'sampi'
PRIORITY_LABEL = 'External hardware'
OUTPUT_LABEL = 'Audio output'
BONNET = 'adafruit-bonnet'
SPEAKER_PROFILES = ('pirate-dac', BONNET)
PROFILE_NAMES = {
    'auto': 'Auto (last working)', 'system': 'System defaults', 'hdmi': 'Pi HDMI',
    'usb': 'USB (one match)', 'i2s': 'I2S DAC', 'pirate-dac': 'Pirate Speaker HAT',
    BONNET: 'Adafruit Speaker Bonnet',
}
PROFILES = tuple(PROFILE_NAMES)
RATE_LIMITS = (8000, 192000)
# Keep the normal Pi path short. Reserve the most demanding rates for fallback.
AUTO_RATES = (48000, 44100, 32000, 96000, 88200, 64000, 24000, 22050,
              16000, 12000, 11025, 8000, 128000, 176400, 192000)
CHANNELS = {'input': (1, 2), 'output': (2, 1)}
CHANNEL_KEYS = {'output': 'out_channels', 'input': 'in_channels'}
CHANNEL_NAMES = ('Auto', 'Mono', 'Stereo')


safe_mode = False


def read(key, default):
    if safe_mode and key in ('audio', 'input', 'output', 'working-input', 'working-output', 'block'):
        return default
    try:
        return (ROOT / key).read_text().strip()
    except FileNotFoundError:
        return default


def save(key, value):
    ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=ROOT, mode='w', delete=False) as f:
        f.write(str(value) + '\n')
    publish(f.name, ROOT / key)


def device_name(name):
    """Match the same ALSA device when only its card number changed."""
    return re.sub(r'\(hw:[0-9]+,', '(hw:*,', name)


def saved_device_index(names, saved):
    if saved in names:
        return names.index(saved) if names.count(saved) == 1 else None
    matches = [i for i, name in enumerate(names) if device_name(name) == device_name(saved)]
    return matches[0] if len(matches) == 1 else None


def uses_speaker(profile, output=None):
    """Only Default follows a dedicated board. CLI device zero is explicit."""
    if profile not in SPEAKER_PROFILES:
        return False
    if output is None:
        output = read('output', '')
    return output == ''


def output_label(values):
    profile = values['audio']
    return values.get('output') or PROFILE_NAMES.get(profile, profile)


def speaker_label(values):
    """Short label for the row that opens the full device priority choices."""
    profile = values['audio']
    return 'HDMI' if profile == 'hdmi' else PROFILE_NAMES[profile].split()[0]


def route_hint(key, values):
    profile = values['audio']
    if key == 'output':
        return 'This choice wins. Default follows Hardware > External hardware > Speaker / DAC.'
    if profile in SPEAKER_PROFILES:
        route = ('Audio output still selects ' + values['output'] + '.'
                 if values.get('output') else 'Default output uses this board.')
        return 'Save to check the driver. Reboot if requested. ' + route
    if values.get('output'):
        if profile == 'usb' and not values.get('input'):
            return 'Audio output takes priority. USB still looks for one USB mic in Mic mode.'
        return 'Audio output takes priority. Select Default there to use this rule.'
    return {
        'auto': 'Tries the last working device, then the system default or detected hardware.',
        'system': 'Uses system defaults for unassigned devices. No special Pi HDMI handling.',
        'hdmi': 'Uses the Pi HDMI conversion route. The microphone stays independent.',
        'usb': 'Needs one USB match per unassigned mic or output. For several, pick devices.',
        'i2s': 'Looks for one supported I2S output. The microphone stays independent.',
    }[profile]


def hdmi_route(profile):
    return profile in ('auto', 'hdmi') or read('output', '').lower().startswith(('vc4-hdmi:', 'sampihdmi'))


def prepare_audio():
    profile = read('audio', 'auto')
    if hdmi_route(profile) and Path('/proc/asound/vc4hdmi').exists():
        os.environ.setdefault('ALSA_CONFIG_PATH', str(Path(__file__).resolve().with_name('sampi-alsa.conf')))


def output_device(sd, requested):
    profile = read('audio', 'auto')
    if not hdmi_route(profile) or (profile != 'hdmi' and 'ALSA_CONFIG_PATH' not in os.environ):
        return requested
    devices = sd.query_devices()
    route = next((i for i, d in enumerate(devices)
                  if d['name'] == 'sampihdmi' and d['max_output_channels']), None)
    if profile == 'hdmi' and requested is None:
        if route is None:
            raise SystemExit('Pi HDMI unavailable. Run sampi-audio auto or specify --output.')
        return route
    if route is None:
        return requested
    index = sd.default.device[1] if requested is None else requested
    if isinstance(index, int) and 0 <= index < len(devices):
        if devices[index]['name'].startswith('vc4-hdmi:'):
            return route
    elif isinstance(index, str) and index.lower().startswith('vc4-hdmi:'):
        return route
    return requested


def volume():
    try:
        level = int(read('volume', '100'))
        if not 0 <= level <= 100:
            raise ValueError('Volume must be 0 to 100')
        return level
    except (OSError,ValueError):
        if safe_mode:
            return 25
        raise


def adjust(line, *, step=5):
    if line in ('+', '-'):
        level = max(0, min(100, volume() + (step if line == '+' else -step)))
    elif line == 'v':
        return volume()
    else:
        level = int(line.split(maxsplit=1)[1])
    if not 0 <= level <= 100:
        raise ValueError
    save('volume', level)
    return level


def adjust_master(gain, line, *, step=5):
    """Keep live project movements local. The shell can still set a new default."""
    if getattr(gain, 'project_active', False) is not True:
        return adjust(line, step=step) if line in ('+', '-') else adjust(line)
    if line in ('+', '-'):
        return max(0, min(100, gain.level + (step if line == '+' else -step)))
    if line == 'v':
        return gain.level
    value = int(line.split(maxsplit=1)[1])
    if not 0 <= value <= 100:
        raise ValueError('Volume must be 0 to 100')
    return value


def scale(block, level):
    if level != 100:
        import numpy as np
        samples = np.frombuffer(block, dtype=np.int16)
        np.multiply(samples, level / 100, out=samples, casting='unsafe')


def speaker_mix(block_size):
    """Send both sides of the stereo mix to the mono amplifier without int16 overflow."""
    import numpy as np
    scratch = np.empty(block_size, dtype=np.int32)

    def mix(data):
        stereo = np.frombuffer(data, dtype=np.int16).reshape(-1, 2)
        for start in range(0, len(stereo), block_size):
            chunk = stereo[start:start+block_size]
            mono = scratch[:len(chunk)]
            np.add(chunk[:, 0], chunk[:, 1], dtype=np.int32, out=mono)
            mono >>= 1
            chunk[:] = mono[:, None]
    return mix


def playback_bytes(data):
    level = volume()
    if level == 100:
        return data
    block = bytearray(data)
    scale(block, level)
    return bytes(block)


class OutputLevel:
    hardware_active = False
    link_status = ''
    project_active = False

    def __init__(self):
        import numpy  # Load before starting the audio callback.
        self._volume_file = self.volume_file()
        self.level = volume()
        self.done = threading.Event()

    @staticmethod
    def volume_file():
        try:
            stat = (ROOT / 'volume').stat()
            return stat.st_ino, stat.st_mtime_ns
        except FileNotFoundError:
            return None

    def poll_volume(self):
        # A project may have its own master. Reapply the global file only
        # after a genuine external write, even if it repeated the same value.
        previous = self.level
        token = self.volume_file()
        if self.project_active and token == self._volume_file:
            return
        latest = volume()
        self._volume_file = token
        if self.level == previous:
            self.level = latest

    def watch(self):
        while not self.done.wait(.25):
            try:
                self.poll_volume()
            except (OSError, ValueError):
                continue

    def start(self):
        threading.Thread(target=self.watch, daemon=True).start()


def stream_channels(stream):
    if stream is None:
        return 'Off'
    count = getattr(stream, 'channels', None)
    return CHANNEL_NAMES[count] if count in (1, 2) else 'Unknown'


def add_format_arguments(parser):
    def channels(value):
        if value.lower() == 'auto':
            return 0
        if value in ('1', '2'):
            return int(value)
        raise argparse.ArgumentTypeError('Choose auto, 1 (mono) or 2 (stereo)')

    parser.add_argument('--rate', type=lambda v: 'auto' if v.lower() == 'auto' else int(v),
                        help='auto or a fixed sample rate in Hz')
    for direction in ('in', 'out'):
        parser.add_argument(f'--{direction}-channels', metavar='{auto,1,2}',
                            type=channels, help='auto, 1 (mono) or 2 (stereo)')


def _rates(sd, devices, rate, auto_rate, allow_alternatives):
    """Yield each candidate once. Consult device metadata only if needed."""
    if not auto_rate and not allow_alternatives:
        yield rate
        return
    preferred = (*AUTO_RATES[:2], rate) if auto_rate else (rate,)
    tried = set()
    for hz in (*preferred, *AUTO_RATES):
        if hz not in tried and RATE_LIMITS[0] <= hz <= RATE_LIMITS[1]:
            tried.add(hz)
            yield hz
    for side, (device, _) in devices.items():
        try:
            hz = float(sd.query_devices(device, side)['default_samplerate'])
        except (AttributeError, LookupError, TypeError, ValueError, OverflowError, OSError, sd.PortAudioError):
            continue
        if hz.is_integer() and RATE_LIMITS[0] <= hz <= RATE_LIMITS[1] and hz not in tried:
            tried.add(int(hz))
            yield int(hz)


def supported_channels(sd, side, device, requested, hz):
    """Zero means Auto. A requested channel count is a hard constraint."""
    check = getattr(sd, f'check_{side}_settings', None)
    candidates = (requested,) if requested else CHANNELS[side]
    for count in candidates:
        if check is not None:
            try:
                check(device=device, channels=count, dtype='int16', samplerate=hz)
            except (ValueError, OSError, sd.PortAudioError):
                continue
        return count


def choose_format(sd, devices, rate=48000, *, auto_rate=True, allow_alternatives=False):
    """Negotiate one engine rate, with independent input and output channel counts.

    devices maps each active direction to (PortAudio device, requested channels).
    Only the setup wizard may offer alternatives to a manual rate.
    """
    for hz in _rates(sd, devices, rate, auto_rate, allow_alternatives):
        fmt = {'rate': hz}
        for side, (device, requested) in devices.items():
            count = supported_channels(sd, side, device, requested, hz)
            if count is None:
                break
            fmt[CHANNEL_KEYS[side]] = count
        else:
            return fmt
    raise ValueError('No common 16-bit sample rate for the selected devices and channels. '
                     'Try Auto for rate and channels or run sampi-config --setup.')


def detect_format(sd, args, resolvers, *, auto_rate=True):
    """Probe active physical devices once before allocating the bank or buffers."""
    devices = {}
    for side, key in CHANNEL_KEYS.items():
        if side == 'input' and (args.demo or args.play_only or
                               (args.virtual_input and not args.mixed_input)):
            continue
        try:
            device = resolvers[side]() if side in resolvers else getattr(args, side)
        except (OSError, sd.PortAudioError):
            continue  # Let the normal reconnect handler wait for missing hardware.
        devices[side] = (device, getattr(args, key))
    # Leave absent directions unresolved until they actually connect.
    return choose_format(sd, devices, args.rate, auto_rate=auto_rate)


def detect_rate(sd, args, resolvers):
    """Rate-only API for callers that already supply channel counts."""
    return detect_format(sd, args, resolvers)['rate']


def select_priority(profile):
    """Verify an explicitly selected Pi speaker before changing the priority."""
    if profile in SPEAKER_PROFILES:
        import hardware_setup as support
        if support.on_pi():
            import preferences
            if os.geteuid() == 0:
                raise ValueError('Run sampi-audio as the sampler user without sudo.')
            saved = preferences.read_all()
            draft = dict(saved, audio=profile)
            preferences.validate(draft)
            plan = support.inspect(support.speaker_features(draft))
            if plan.needed:
                print(plan.summary())
                for line in plan.details():
                    print(' -', line)
                answer = input('Install speaker support and save this hardware choice? [y/N] ')
                if answer.strip().lower() not in ('y', 'yes'):
                    raise SystemExit('Cancelled. External hardware unchanged.')
                if preferences.read_all() != saved:
                    raise ValueError('Settings changed during setup. Review and retry.')
                support.execute(plan)
            if plan.boot:
                print('Speaker boot settings updated. Reboot the Pi to apply them.')
    save('audio', profile)


def main(cmd, argv):
    parser = argparse.ArgumentParser(prog=cmd)
    if cmd == 'sampi-audio':
        import subprocess
        import speaker_boot
        import pirate_speaker
        parser.add_argument('priority', choices=PROFILES, nargs='?', help=PRIORITY_LABEL + ' for the next launch')
        args = parser.parse_args(argv)
        if args.priority:
            try:
                select_priority(args.priority)
            except (KeyboardInterrupt, EOFError):
                raise SystemExit('Speaker setup cancelled.')
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                parser.error(str(error))
        profile = read('audio', 'auto')
        print(PRIORITY_LABEL + ':', profile, '(applies on launch)')
        output = read('output', '')
        print(OUTPUT_LABEL + ':', output_label(dict(audio=profile, output=output)))
        print('Microphone (when used):', read('input', '') or 'Default')
        if output:
            print('Set Audio > Output > Audio output to Default to follow External hardware.')
        elif issue := speaker_boot.diagnose(profile):
            print(issue.message)
        if amp := pirate_speaker.describe(profile):
            print(amp)
    else:
        parser.add_argument('level', type=int, nargs='?', metavar='0-100')
        args = parser.parse_args(argv)
        if args.level is not None:
            if not 0 <= args.level <= 100:
                parser.error('Choose a volume from 0 to 100')
            save('volume', args.level)
        print(f'Sampi volume: {volume()}%')


if __name__ == '__main__':
    import sys
    main(sys.argv[1], sys.argv[2:])
