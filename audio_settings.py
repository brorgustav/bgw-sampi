"""Per-user audio settings shared by the terminal, desktop and service."""
import argparse
import os
from durable import publish
from pathlib import Path
import tempfile
import threading

ROOT = Path.home() / '.config' / 'sampi'
PROFILES = ('auto', 'system', 'hdmi', 'usb', 'i2s', 'pirate-dac')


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


def prepare_audio():
    profile = read('audio', 'auto')
    if profile in ('auto', 'hdmi') and Path('/proc/asound/vc4hdmi').exists():
        os.environ.setdefault('ALSA_CONFIG_PATH', str(Path(__file__).resolve().with_name('sampi-alsa.conf')))


def output_device(sd, requested):
    profile = read('audio', 'auto')
    if profile in ('system','usb','i2s','pirate-dac'):
        return requested
    if profile == 'auto' and 'ALSA_CONFIG_PATH' not in os.environ:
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
    def __init__(self):
        import numpy  # Load before starting the audio callback.
        self.level = volume()
        self.done = threading.Event()

    def watch(self):
        while not self.done.wait(.25):
            try:
                self.level = volume()
            except (OSError, ValueError):
                continue

    def start(self):
        threading.Thread(target=self.watch, daemon=True).start()


if __name__ == '__main__':
    import sys
    cmd = sys.argv[1]
    audio = cmd == 'sampi-audio'
    parser = argparse.ArgumentParser(prog=cmd)
    if audio:
        parser.add_argument('profile', choices=PROFILES, nargs='?')
        args = parser.parse_args(sys.argv[2:])
        if args.profile:
            save('audio', args.profile)
        print('Audio profile:', read('audio', 'auto'), '(applies on launch)')
    else:
        parser.add_argument('level', type=int, nargs='?', metavar='0-100')
        args = parser.parse_args(sys.argv[2:])
        if args.level is not None:
            if not 0 <= args.level <= 100:
                parser.error('Choose a volume from 0 to 100')
            save('volume', args.level)
        print(f'Sampi volume: {volume()}%')


def detect_rate(sd, args, resolvers):
    """Probe only active physical endpoints, before allocating the bank."""
    checks = {}
    rates = [48000, 44100, args.rate, 32000, 96000, 88200, 22050, 16000, 8000, 192000]
    for side, channels in [('output', args.out_channels), ('input', args.in_channels)]:
        if side == 'input' and (args.demo or args.play_only or
                               (args.virtual_input and not args.mixed_input)):
            continue
        try:
            device = resolvers[side]() if side in resolvers else getattr(args, side)
        except (OSError, sd.PortAudioError):
            continue  # Let the normal reconnect handler wait for missing hardware.
        check = getattr(sd, f'check_{side}_settings', None)
        if check is None:
            continue
        checks[side] = (check, device, channels)
        try:
            hz = int(sd.query_devices(device, side)['default_samplerate'])
            if 8000 <= hz <= 192000:
                rates.append(hz)
        except (AttributeError, KeyError, TypeError, ValueError, OSError, sd.PortAudioError):
            pass
    for hz in dict.fromkeys(rates):
        try:
            for check, device, channels in checks.values():
                check(device=device, channels=channels, dtype='int16', samplerate=hz)
        except (ValueError, OSError, sd.PortAudioError):
            continue
        return hz
    raise ValueError('No common 16-bit sample rate for the selected devices and channels. '
                     'Try sampi-config --setup or choose a manual rate with --rate.')
