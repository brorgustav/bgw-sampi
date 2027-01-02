"""Play full WAV sample sets as instruments, separate from the Sampi pad sampler."""
import argparse
from contextlib import ExitStack
from importlib.util import find_spec
from pathlib import Path
import signal
import sys
import time

import audio_settings as settings
from instrument_sets import EXTENSION, catalogue, load, pack


def integer(low, high):
    def parse(value):
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f'Choose a value from {low} to {high}')
        return number
    return parse


def arguments(argv):
    parser = argparse.ArgumentParser(prog='sampi-instrument', description=__doc__, allow_abbrev=False,
        epilog='Live playback replaces the previous Sampi session. Save your project first. '
               'Listing, checking and packing never touch the running player.')
    parser.add_argument('instrument', nargs='?', help='program number, name, WAV directory or .sampiinst file')
    parser.add_argument('--library', type=Path, default=Path.home() / 'Sampi' / 'Instruments',
                        help='program directory (default ~/Sampi/Instruments)')
    tasks = parser.add_mutually_exclusive_group()
    tasks.add_argument('--list', action='store_true', help='list available programs without loading sounds')
    tasks.add_argument('--check', action='store_true', help='check the map and all PCM data offline')
    tasks.add_argument('--pack', type=Path, metavar='FILE.sampiinst', help='prepare a portable, fast-loading instrument')
    parser.add_argument('--headless', action='store_true', help='play without terminal controls')
    parser.add_argument('--pirate-audio', action=argparse.BooleanOptionalAction, help='Pirate LCD and buttons')
    parser.add_argument('--hid', action=argparse.BooleanOptionalAction, help='local mapped keyboards')
    midi = parser.add_mutually_exclusive_group()
    midi.add_argument('--midi', metavar='PORT', help='all, auto or exact input port')
    midi.add_argument('--usb-midi', metavar='FILTER', nargs='?', const='', help='USB MIDI inputs only')
    midi.add_argument('--ble', metavar='FILTER', help='BLE MIDI name')
    midi.add_argument('--no-midi', action='store_true', help='play only from local keys')
    parser.add_argument('--channel', type=integer(0, 16), default=0, help='MIDI channel 1–16, default all')
    parser.add_argument('--middle-c', choices=('C2', 'C3', 'C4', 'C5'), default='C4',
                        help='WAV filename for MIDI note 60 (default C4). Packed roots are fixed.')
    parser.add_argument('--transpose', type=integer(-48, 48), default=0, help='semitones for MIDI and keys')
    parser.add_argument('--release', type=integer(0, 5000), default=100, metavar='MS', help='key release in ms')
    parser.add_argument('--volume', type=integer(0, 100), help='session volume percentage')
    parser.add_argument('--voices', type=integer(1, 32), help='maximum voices, 1–32')
    parser.add_argument('--block', type=integer(16, 8192), help='audio callback size in frames')
    parser.add_argument('--rate', type=lambda v: 'auto' if v.lower() == 'auto' else integer(*settings.RATE_LIMITS)(v))
    parser.add_argument('--out-channels', choices=('1','2','auto'))
    parser.add_argument('--output', type=lambda s: int(s) if s.isdecimal() else s, help='output device or index')
    return parser.parse_args(argv)


def choose(library, requested):
    programs = catalogue(library)
    if requested:
        direct = Path(requested).expanduser()
        if direct.is_dir() or direct.is_file():
            direct = direct.absolute()
            if direct not in programs:
                return [direct], 0
            return programs, programs.index(direct)
        if requested.isdecimal() and 1 <= int(requested) <= len(programs):
            return programs, int(requested)-1
        matches = [i for i,p in enumerate(programs) if requested.casefold() in
                   (p.name.casefold(), p.name.removesuffix(EXTENSION).casefold())]
        if len(matches) == 1:
            return programs, matches[0]
        raise ValueError(f'Unknown or ambiguous instrument {requested!r}. Run sampi-instrument --list.')
    if not programs:
        raise ValueError(f'No instruments in {library}. Add a WAV folder or run '
                         'sampi --instrument "/path/to/a/WAV folder".')
    last = settings.read('last-instrument', '')
    return programs, next((i for i,p in enumerate(programs) if str(p) == last), 0)


def midi_route(args, saved):
    if args.no_midi:
        return None
    bt = saved['bluetooth_enabled']
    if args.ble is not None:
        if not bt or not args.ble.strip():
            raise ValueError('Enable Bluetooth and specify a BLE MIDI port name')
        return (args.ble, None, None, None)
    if args.usb_midi is not None:
        return (None, 'all', None, args.usb_midi)
    if args.midi is not None:
        if not args.midi.strip():
            raise ValueError('Specify all, auto or a MIDI port name')
        return (None, args.midi, None, None)
    route = saved['route']
    if route == 'off' or (route == 'ble' and not bt):
        return None
    ble = (saved['ble'] or None) if bt else None
    address = (saved['reconnect'] or None) if ble else None
    midi = {'auto': 'auto', 'named': saved['port'], 'ble': None}.get(route, 'all')
    return (ble, midi, address, saved['usb_filter'] if route == 'usb' else None)


def start_output(stack, sd, args, saved, preset):
    import hardware
    import pirate_speaker
    from audio_recovery import AudioStreams
    from instrument_engine import Engine
    from warning_monitor import WarningMonitor
    profile = settings.read('audio', 'auto')
    board = settings.uses_speaker(profile, args.output)

    def resolve():
        try:
            device = settings.output_device(sd, hardware.select(sd, 'output', args.output, profile))
            if device is None and sd.default.device[1] == -1:
                raise FileNotFoundError('No default output')
            return device
        except SystemExit as error:
            raise FileNotFoundError(str(error)) from error

    channels = {'auto': 0, '1': 1, '2': 2}.get(args.out_channels, saved['out_channels'])
    rate = args.rate or ('auto' if saved['auto_rate'] else saved['rate'])
    channels = 2 if board else channels
    try:
        device = resolve()
    except FileNotFoundError:
        device = None
        fmt = dict(rate=48000 if rate == 'auto' else rate, out_channels=channels or 2)
        waiting = True
    else:
        fmt = settings.choose_format(sd, {'output': (device, channels)},
                                     48000 if rate == 'auto' else rate, auto_rate=rate == 'auto')
        waiting = False
    small = 'Zero' in hardware.model()
    block = args.block or int(settings.read('block', '512' if small else '256'))
    if not 16 <= block <= 8192:
        raise ValueError('Use --block 512 to override the saved audio block size')
    engine = Engine(preset, fmt['rate'], block, fmt['out_channels'],
                    voices=args.voices or (8 if small else 16), release=args.release,
                    transpose=args.transpose, bend=saved['bend_range'], channel=args.channel)
    engine.volume = settings.volume() if args.volume is None else args.volume
    monitor = WarningMonitor(engine.rate, block)
    streams = AudioStreams(sd, monitor)
    amp = pirate_speaker.configured(profile, args.pirate_audio)
    if amp:
        stack.callback(amp.close)
        streams.amplifier = amp
        amp.acquire()
    stack.enter_context(engine.tails)
    stack.callback(streams.close)
    mono = settings.speaker_mix(block) if board and profile == 'pirate-dac' else None

    def render(data, frames, timing, status):
        if status:
            monitor.record(1, status)
        engine.render(data)
        if mono:
            mono(data)

    if waiting:
        def negotiate(options):
            # No callback has run yet. Match the first connected device.
            fmt = settings.choose_format(sd, {'output': (options['device'], channels)},
                                         engine.rate, auto_rate=rate == 'auto')
            if fmt['out_channels'] != engine.outputs or fmt['rate'] != engine.rate:
                engine.configure_output(fmt['rate'], fmt['out_channels'])
                monitor.rate = options['samplerate'] = engine.rate
                options['channels'] = engine.outputs
        streams.first_open['output'] = negotiate
    output = streams.start('output', sd.RawOutputStream, device=device, resolve=resolve,
                           dtype='int16', samplerate=engine.rate, blocksize=block,
                           channels=engine.outputs, callback=render, latency='low')
    monitor.attach(sd, None, output)
    return engine, streams


def live(args, programs, index, preset):
    import preferences
    from sampi_quit import replace_session
    from instrument_ui import Player
    saved = preferences.load()
    route = midi_route(args, saved)
    if args.pirate_audio is None:
        args.pirate_audio = saved['pirate_audio']
    if args.hid is None:
        args.hid = saved['all_keyboards'] or saved['calculator']
    elif args.hid:
        saved['all_keyboards'] = True
    args.hid = args.hid and sys.platform.startswith('linux')
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        args.headless = True
    if args.headless and not (route or args.hid):
        raise ValueError('Headless Instrument mode needs MIDI or a local mapped keyboard')
    if find_spec('sounddevice') is None:
        raise ImportError('Install sounddevice with bash setup-pi.sh')
    if route:
        import mido
        from ble_midi import Inputs
    # All offline commands and the initial set validation run before this point.
    replace_session(False)
    # PortAudio caches its device list at import. Release ALSA first, otherwise
    # busy hardware can disappear from the new session's initial scan.
    settings.prepare_audio()
    import sounddevice as sd
    with ExitStack() as stack:
        stopping = False
        def stop(*_):
            nonlocal stopping
            stopping = True
        for sig in (signal.SIGTERM, signal.SIGHUP):
            previous = signal.signal(sig, stop)
            stack.callback(signal.signal, sig, previous)
        try:
            engine, audio = start_output(stack, sd, args, saved, preset)
        except sd.PortAudioError as exc:
            raise RuntimeError(f'Could not open instrument output: {exc}') from exc
        player = Player(engine, audio, programs, index, saved, middle=int(args.middle_c[1]))
        stack.callback(player.close)
        if route:
            player.midi = stack.enter_context(Inputs(mido, engine, *route))
        player.start(stack, args)
        player.run(args.headless, lambda: stopping)


def main(argv=None):
    args = arguments(argv)
    library = args.library.expanduser().absolute()
    try:
        if args.list:
            items = catalogue(library)
            print(f'Instruments in {library}')
            for i, p in enumerate(items):
                print(f'{i+1:3}   PC {i:3}   {p.name}' if i < 128 else f'{i+1:3}            {p.name}')
            if not items:
                print('Add a WAV folder or a .sampiinst file here.')
            return 0
        programs, index = choose(library, args.instrument)
        start = time.monotonic()
        preset = load(programs[index], middle=int(args.middle_c[1]))
        print(f'{preset.path.name} · {preset.summary}', flush=True)
        for note in preset.warnings:
            print('Mapping:', note, file=sys.stderr)
        if args.pack:
            pack(preset, args.pack.expanduser())
            print(f'Prepared {args.pack}. Copy this file to ~/Sampi/Instruments/ on the player.')
            return 0
        preset.preload()
        print(f'Attacks ready in {time.monotonic()-start:.3f} s', flush=True)
        if args.check:
            for region in preset.regions:
                for pos in range(region.head, region.frames, 262144):
                    region.read(pos, min(262144, region.frames-pos))
            print('All sample data readable. No audio devices opened.')
            return 0
        live(args, programs, index, preset)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print(f'Instrument mode: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
