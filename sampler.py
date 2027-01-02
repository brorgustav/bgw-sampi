"""RAM sampler, separate capture and playback devices."""
import argparse
import contextlib
from pathlib import Path
import threading
import time


import audio_settings
import session_restore
from pad_layout import MAX_SLOTS
from audio_settings import OutputLevel, adjust_master, output_device, prepare_audio, scale


class Sampler:
    def __init__(self, capacity):
        self.data = memoryview(bytearray(capacity * 2)).cast('h')
        self.lock = threading.Lock()
        self.length = self.position = 0
        self.recording = False

    def record(self):
        with self.lock:
            self.length = self.position = 0
            self.recording = True

    def release(self):
        with self.lock:
            self.recording = False

    def play(self):
        with self.lock:
            if not self.recording:
                self.position = 0

    def stop(self):
        with self.lock:
            self.position = self.length
            self.recording = False

    def capture(self, block, channels):
        with self.lock:
            if not self.recording:
                return
            source = memoryview(block).cast('B').cast('h')[::channels]
            count = min(len(source), len(self.data) - self.length)
            end = self.length + count
            self.data[self.length:end] = source[:count]
            self.length = self.position = end
            if end == len(self.data):
                self.recording = False

    def render(self, block, channels, silence):
        out = memoryview(block).cast('B').cast('h')
        out[:] = silence[:len(out)]
        with self.lock:
            count = min(len(out) // channels, self.length - self.position)
            if count and not self.recording:
                source = self.data[self.position:self.position + count]
                for channel in range(channels):
                    out[channel:channels * count:channels] = source
                self.position += count


def device(value):
    return int(value) if value.isdecimal() else value


def startup_bank():
    saved = audio_settings.read('last-bank', '')
    if saved and Path(saved).is_file():
        return Path(saved)
    return Path.home() / 'Sampi' / 'bank.zip'


def remember_bank(bank, initial):
    path = Path(bank.project or initial).absolute()
    try:
        session_restore.save_session(bank, path)
    except OSError as error:
        print(f'Could not remember project {path}: {error}', flush=True)


def main(boot_marker=None, startup_ui=None):
    parser = argparse.ArgumentParser(
        description=__doc__, epilog='For the separate multisample player run sampi --instrument --help.')
    from version import VERSION
    parser.add_argument('--version', action='version', version='Sampi ' + VERSION)
    parser.add_argument('--replace-session', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--simulate', action='store_true', help='run an offline pad and LCD demo')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--input', type=device)
    parser.add_argument('--bluetooth-audio', action=argparse.BooleanOptionalAction,
                        help='route incoming Bluetooth audio into Sampi-Input')
    parser.add_argument('--virtual-input', action=argparse.BooleanOptionalAction,
                        help='record the Sampi-Input PipeWire/PulseAudio app output instead of the mic')
    parser.add_argument('--output', type=device)
    audio_settings.add_format_arguments(parser)
    import audio_settings as settings
    import hardware
    import midi_settings
    parser.add_argument('--block', type=int)
    parser.add_argument('--audio-latency', choices=('low', 'high'), default='low',
                        help='PortAudio buffering preference for this session')
    parser.add_argument('--performance', choices=('custom','auto','economy','balanced','performance'))
    parser.add_argument('--voices', type=int, choices=range(1,17))
    parser.add_argument('--devices', action='store_true', help='choose and remember audio devices')
    parser.add_argument('--midi-config', action='store_true', help='configure MIDI note ranges and CCs')
    parser.add_argument('--optimize', action='store_true', help='test silent streams and remember the fastest stable block')
    parser.add_argument('--latency', action='store_true', help='play a quiet pulse and measure the acoustic return')
    from rgb_matrix import MODES
    parser.add_argument('--rgb', action=argparse.BooleanOptionalAction, help='CrowPi2 RGB matrix')
    parser.add_argument('--rgb-mode', choices=MODES)
    parser.add_argument('--rgb-brightness', type=int, choices=range(21))
    parser.add_argument('--rgb-rotation', type=int, choices=(0, 90, 180, 270))
    parser.add_argument('--rgb-zigzag', action=argparse.BooleanOptionalAction)
    parser.add_argument('--pirate-buttons', choices=('standard', 'legacy', 'off'))
    parser.add_argument('--pirate-audio', action=argparse.BooleanOptionalAction)
    parser.add_argument('--oled', action=argparse.BooleanOptionalAction)
    parser.add_argument('--oled-address', choices=('0x3c', '0x3d'))
    parser.add_argument('--lcd', action=argparse.BooleanOptionalAction, help='CrowPi2 16x2 LCD')
    parser.add_argument('--lcd-view', choices=('matrix', 'text'),
                        help='override the saved LCD view for this session')
    parser.add_argument('--cc-mode', choices=('toggle', 'value'),
                        help='toggle switches on press or follow controller values')
    parser.add_argument('--channel-split', action=argparse.BooleanOptionalAction,
                        help='route pad and pitched keyboard notes by MIDI channel')
    parser.add_argument('--pad-channel', type=int, metavar='1-16',
                        help='MIDI pad channel in split mode (default 10)')
    parser.add_argument('--keyboard-channel', type=int, metavar='0-16',
                        help='MIDI keyboard channel in split mode (0 = all others)')
    parser.add_argument('--normalize', action=argparse.BooleanOptionalAction)
    parser.add_argument('--autosave', action=argparse.BooleanOptionalAction)
    parser.add_argument('--sample-autosave', action=argparse.BooleanOptionalAction,
                        help='save finished takes as WAVs in the sample library (default off)')
    parser.add_argument('--gain', type=int, default=None, help='software input gain 0-400 percent')
    parser.add_argument('--key-mode', dest='chromatic', type=int, metavar='SLOT',
                        help='start Key Mode on slot 1-37 for all controllers')
    parser.add_argument('--chromatic', type=int, help=argparse.SUPPRESS)
    parser.add_argument('--chords', dest='chord_enabled', action=argparse.BooleanOptionalAction,
                        help='enable BGWxChords in Key Mode or on the split keyboard for this run')
    parser.add_argument('--reconnect', help='Bluetooth address to reconnect with --ble')
    parser.add_argument('--seconds', type=int, default=None)
    parser.add_argument('--joystick', action=argparse.BooleanOptionalAction, help='CrowPi2 joystick navigation')
    parser.add_argument('--button-matrix', action=argparse.BooleanOptionalAction, help='CrowPi2 4x4 sample pads')
    parser.add_argument('--gpio', type=int, nargs=2, metavar=('REC', 'PLAY'))
    parser.add_argument('--ble', help='follow a unique Bluetooth MIDI port name fragment')
    midi_option = parser.add_mutually_exclusive_group()
    midi_option.add_argument('--usb-midi', nargs='?', const='', metavar='NAME',
                             help='Linux USB host inputs, optionally filtered by name')
    parser.add_argument('--play-only', action=argparse.BooleanOptionalAction,
                        help='load a saved project read-only without opening a microphone')
    midi_option.add_argument('--no-midi', action='store_true', help='disable automatic MIDI in the TUI or headless sampler')
    midi_option.add_argument('--midi', help='exact MIDI input name, auto for first external port, or all')
    parser.add_argument('--audio-report', action=argparse.BooleanOptionalAction,
                        help='save audio statistics at 30 minutes or earlier on exit')
    parser.add_argument('--headless', action='store_true', help='run without a screen in the foreground (Ctrl+C to exit)')
    parser.add_argument('--calculator', action=argparse.BooleanOptionalAction,
                        help='use numpad shortcuts in the terminal grid. --no-calculator also disables automatic keyboard input')
    parser.add_argument('--gamepad', dest='gamepad', action='store_const', const='on',
                        help='follow local Bluetooth and USB gamepads even with --no-auto-hid')
    parser.add_argument('--no-gamepad', dest='gamepad', action='store_const', const='off',
                        help='ignore gamepads for this session')
    parser.add_argument('--auto-hid', dest='all_keyboards', action=argparse.BooleanOptionalAction,
                        help='follow local USB and Bluetooth HID keys, including devices connected later')
    parser.add_argument('--exclusive-numpad', action=argparse.BooleanOptionalAction,
                        help='isolate the entire primary keypad while in use')
    parser.add_argument('--numpad', metavar='DEVICE', help='use a specific local keypad. Add --auto-hid to follow other devices too')
    parser.add_argument('--tui', action='store_true', help='interactive sampler terminal')
    parser.add_argument('--startup', action='store_true', help='open device checks and recovery on the panel')
    parser.add_argument('--recovery', action='store_true', help='show the terminal recovery menu before starting audio')
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument('--safe-mode', action='store_true', help='recovery with a temporary project and automatic audio')
    recovery.add_argument('--safemode', dest='diagnostic', action='store_true',
                          help='diagnose audio with MIDI/HID only, no screens or saves. Ctrl+C prints timing')
    parser.add_argument('--line', action='store_true', help='use the original line prompt')
    parser.add_argument('--gui', action='store_true', help='sampler desktop interface')
    parser.add_argument('--bank', action='store_true', help='multi-pad MIDI mode')
    parser.add_argument('--project', help='Sampi project ZIP to restore at startup')
    parser.add_argument('--preroll-ms', type=int, help='keep 0-250 ms before recording')
    parser.add_argument('--trigger-db', type=int, help='wait for sound in dBFS (-90 to -1, 0 starts immediately)')
    parser.add_argument('--gate-ms', type=int, help='gate new takes at this duration in ms (0 keeps slot mode)')
    parser.add_argument('--silence-ms', type=int, help='finish after 0-10000 ms below the trim threshold (0 off)')
    parser.add_argument('--trim-db', type=int, help='edge threshold in dBFS (-90 to -1, 0 disables)')
    parser.add_argument('--raw', action=argparse.BooleanOptionalAction, help='disable project pre-roll, trim and fades')
    parser.add_argument('--demo', action='store_true', help='play generated pads without opening a microphone')
    parser.add_argument('--sync', action=argparse.BooleanOptionalAction, help='sync project loops to the first loop')
    parser.add_argument('--resume-settings', default='', help=argparse.SUPPRESS)
    parser.add_argument('--no-defaults', action='store_true', help='ignore saved launch defaults')
    args = parser.parse_args()
    if startup_ui is not None:
        startup_ui.parsed = True
        def startup_error(message):
            raise ValueError(message)
        parser.error = startup_error
    if args.diagnostic:
        if (args.line or args.gui or args.recovery or args.startup or args.devices or
                args.midi_config or args.simulate or args.optimize or args.latency):
            parser.error('Run --safemode separately from setup, other interfaces and audio probes')
        # sampi-launch supplies --tui. Do not initialize a terminal or panel.
        args.tui = False
        args.headless = args.bank = True
    if args.safe_mode and not (args.simulate or args.list or args.devices or args.midi_config or args.latency or args.optimize):
        settings.safe_mode = True
        mode = '--headless' if args.headless else '--gui' if args.gui else '--tui'
        keep = ['--replace-session'] if args.replace_session else []
        args = parser.parse_args([mode, '--bank', '--no-defaults', '--midi', 'all', *keep])
    if args.startup and not (args.gui or args.headless or args.line):
        args.tui = True
    if args.simulate:
        from simulation import run
        run(['r', '1', 'r', '1', 'right', 'up'])
        return
    import preferences
    requested_sync, requested_keys = args.sync, args.chromatic
    try:
        preferences.apply(args)
        if args.diagnostic:
            import audio_diagnostic
            audio_diagnostic.configure(args)
        import bluetooth_power
        bluetooth_power.apply_launch(args)
        import graphic_display
        graphic_display.validate(args.pirate_audio, args.oled, args.button_matrix, args.joystick, args.gpio)
        import physical_controls
        physical_controls.validate(args.physical, gpio=args.gpio, pirate=args.pirate_audio,
                                   profile=settings.read('audio', 'auto'),
                                   spi=args.joystick or args.button_matrix, i2c=args.oled or args.lcd, rgb=args.rgb)
        external = physical_controls.enabled(args.physical)
        physical_keys = physical_controls.controls(args.physical)
        hat_keys = args.pirate_audio and args.pirate_buttons != 'off'
        graphics = args.pirate_audio or args.oled
    except ValueError as exc:
        parser.error(f'{exc}. Use sampi-config to repair saved defaults.')
    if (args.button_matrix or args.joystick) and args.gpio and set(args.gpio).intersection(range(7, 12)):
        parser.error('CrowPi2 buttons use SPI0. Keep GPIO 7-11 free.')
    if args.rgb and args.gpio and 12 in args.gpio:
        parser.error('GPIO 12 is reserved for the RGB matrix')
    if args.bluetooth_audio and not args.virtual_input:
        parser.error('--bluetooth-audio conflicts with --no-virtual-input')
    if args.virtual_input and (args.demo or args.play_only or args.input is not None
                               or args.latency or args.optimize):
        parser.error('--virtual-input requires recording mode without a mic device or audio probe')
    if args.midi_config:
        import mido
        try:
            return midi_settings.configure(mido)
        except ValueError as exc:
            parser.error(str(exc))
    if args.chromatic is not None and not 1 <= args.chromatic <= MAX_SLOTS:
        parser.error(f'Choose slot 1 to {MAX_SLOTS}')
    if not 0 <= args.gate_ms <= 60000:
        parser.error('--gate-ms must be 0 to 60000')
    if not 0 <= args.silence_ms <= 10000:
        parser.error('--silence-ms must be 0 to 10000')
    if not -90 <= args.trigger_db <= 0:
        parser.error('Choose trigger from -90 to 0 dBFS')
    if not 0 <= args.preroll_ms <= 250 or not -90 <= args.trim_db <= 0:
        parser.error('Choose pre-roll 0 to 250 ms and trim -90 to 0 dBFS')
    if not 0 <= args.gain <= 400:
        parser.error('Gain must be 0 to 400')
    if args.reconnect and not args.ble:
        parser.error('--reconnect requires --ble')
    if args.usb_midi is not None:
        args.midi = 'all'
    if args.play_only:
        if args.demo or args.input is not None or args.autosave or args.latency or args.optimize:
            parser.error('--play-only needs a saved project and no recording options')
        args.bank = True
    if args.autosave and args.demo:
        parser.error('Cannot save a demo')
    if args.ble is not None:
        if not args.ble.strip():
            parser.error('Supply a BLE MIDI port name')
        args.bank = True
    # sampi-launch supplies --tui. Keep its bank and MIDI defaults when
    # testing standalone controls without opening the terminal grid.
    standalone = args.tui and args.headless
    args.tui = args.tui and not (args.headless or args.gui or args.line)
    if args.no_midi and args.ble:
        parser.error('--no-midi cannot be combined with --ble')
    if (args.tui or args.headless) and not (args.no_midi or args.midi or args.ble):
        args.midi = 'all'
    if args.demo:
        if args.project or args.input is not None:
            parser.error('Demo uses generated sounds only')
        args.gui = not (args.headless or args.tui)
    configured_pads = args.headless and args.calculator and bool(
        args.numpad or any(p['enabled'] for p in args.extra_pads))
    headless_pads = args.headless and (configured_pads or args.all_keyboards or args.use_gamepad)
    if external or standalone or headless_pads or hat_keys or args.button_matrix or args.joystick or args.gpio:
        args.bank = True
    if args.gui and args.headless:
        parser.error('Choose GUI or headless')
    if min(args.rate, args.block, args.seconds) <= 0:
        parser.error('Rate, block and seconds must be positive')
    if args.replace_session and not (args.list or args.devices or args.optimize or args.latency):
        from sampi_quit import replace_session
        try:
            replace_session(args.virtual_input)
        except RuntimeError as exc:
            parser.error(str(exc))
    service_bank = args.headless and args.bank and not args.no_defaults and not args.project
    if settings.safe_mode:
        args.project = None
    elif args.project:
        args.bank = True
        args.project = Path(args.project).expanduser()
    elif (service_bank or physical_keys or standalone or headless_pads or hat_keys or args.button_matrix or args.joystick or args.gui or args.tui or args.autosave or args.play_only) and not args.demo:
        args.project = startup_bank()
    monitor_start = args.monitor_default != 'Off' and not (args.demo or args.play_only)
    args.bank = args.bank or args.channel_split or args.sample_autosave or monitor_start or args.gate_ms != 1000 or bool(args.silence_ms) or args.mixed_input or args.rgb or bool(args.trigger_db) or args.preroll_ms != 50 or args.trim_db != -42 or args.midi == 'all' or args.autosave or args.normalize or args.chromatic or args.gain != 100 or graphics or args.lcd or args.gui or args.tui or args.demo or args.sync
    prepare_audio()
    import sounddevice as sd
    if args.devices:
        return hardware.devices(sd)
    if args.list:
        print(hardware.model())
        print(sd.query_devices())
        try:
            import mido
            names = mido.get_input_names()
            print('MIDI inputs:', names)
            if args.usb_midi is not None:
                import usb_midi
                print('USB host inputs:', usb_midi.inputs(names, args.usb_midi))
        except (ImportError, OSError, RuntimeError) as error:
            print('MIDI unavailable:', error)
        return
    profile = settings.read('audio','auto')
    import pirate_speaker
    try:
        amp = None if args.diagnostic else pirate_speaker.configured(profile, args.pirate_audio)
        if amp:
            physical_controls.check_amplifier(args.physical, args.gpio)
    except (OSError, ValueError) as exc:
        parser.error(f'Pirate speaker: {exc}')
    import audio_status
    automatic = audio_status.automatic(args, profile) if args.bank else ()
    resolvers = {}
    if args.bank and not (args.optimize or args.latency or args.demo):
        def resolve(side):
            try:
                index = hardware.select(sd, side, None, profile)
                if side == 'output':
                    index = output_device(sd, index)
            except SystemExit as exc:
                raise FileNotFoundError(str(exc)) from exc
            if index is None and sd.default.device[int(side == 'output')] == -1:
                raise FileNotFoundError('No default ' + side)
            return index
        for side in ('input', 'output'):
            if side == 'input' and args.virtual_input and not args.mixed_input:
                continue
            if getattr(args, side) is None:
                resolvers[side] = lambda side=side: resolve(side)
    if 'input' not in resolvers and not args.demo and not args.play_only and not args.virtual_input:
        args.input = hardware.select(sd,'input',args.input,profile)
    # Keep Auto in both settings editors. Only streams and DSP use resolved counts.
    channel_modes = dict(in_channels=args.in_channels, out_channels=args.out_channels)
    speaker = None
    board_output = settings.uses_speaker(profile, args.output)
    if board_output:
        args.out_channels = 2  # I2S stereo bus, independent of the stored USB preference.
    if 'output' not in resolvers:
        args.output = output_device(sd, hardware.select(sd,'output',args.output,profile))
    if args.auto_rate or not args.in_channels or not args.out_channels:
        try:
            fmt = settings.detect_format(sd, args, resolvers, auto_rate=args.auto_rate)
        except ValueError as exc:
            parser.error(str(exc))
        vars(args).update(fmt)
    mic_active = not (args.demo or args.play_only or (args.virtual_input and not args.mixed_input))
    mic_label = settings.CHANNEL_NAMES[args.in_channels] if mic_active else 'Off'
    print(f"Engine sample rate {args.rate} Hz ({'auto' if args.auto_rate else 'manual'}) "
          f"| Mic {mic_label} | Output {settings.CHANNEL_NAMES[args.out_channels]}")
    # Allocate safe initial buffers even when the device is absent at boot.
    pending_input, pending_output = not args.in_channels, not args.out_channels
    args.in_channels = args.in_channels or 1
    args.out_channels = args.out_channels or 2
    if args.optimize:
        return hardware.optimize(sd,args)
    if args.latency:
        try:
            return hardware.measure(sd,args)
        except ValueError as exc:
            parser.error(str(exc))
    if args.headless and not args.diagnostic and not (physical_keys or headless_pads or hat_keys or args.button_matrix or args.joystick or args.gpio or args.midi or args.ble):
        parser.error('Headless mode needs a GPIO controller, numpad, --gamepad, --joystick, --button-matrix, --midi or --ble')

    calibration = None
    if args.auto_buffer and args.bank:
        from buffer_calibration import Calibration, identify
        identity = identify(sd, args, resolvers)
        if identity:
            key, waiting = identity
            calibration = Calibration(key, args.block, waiting_for_mic=waiting)
            args.block = calibration.block
            print(f'Auto buffer: {args.block} frames')
            if args.diagnostic:
                calibration = None  # Compare the same block without learning a new default.
    if board_output and profile == 'pirate-dac':
        speaker = settings.speaker_mix(args.block)
    if args.demo:
        from demo import kit
        sampler = kit(args.rate, args.block, pad_ab=args.pad_ab)
    elif args.bank:
        from bank import Bank
        sampler = Bank(args.rate * args.seconds, args.block, 0 if args.raw else args.rate,
                       preroll_ms=args.preroll_ms, trim_db=args.trim_db, trigger_db=args.trigger_db,
                       silence_ms=args.silence_ms, pad_ab=args.pad_ab)
    else:
        sampler = Sampler(args.rate * args.seconds)
    if args.bank:
        if args.play_only:
            sampler.readonly = True
        import launch_flags
        sampler.launch_flags = launch_flags.active()
        # Display effective CLI values without writing them back on unrelated saves.
        sampler.launch_settings = {k:getattr(args, k) for k in (
            'auto_rate','rate','seconds','in_channels','out_channels','raw','autosave','lcd','rgb',
            'pirate_audio','pirate_buttons','oled','oled_address',
            'button_matrix','joystick','joystick_threshold','lcd_hold_ms','audio_report','rgb_rotation','rgb_zigzag','calculator',
            'all_keyboards','isolate_mapped_keys')}
        sampler.launch_settings.update(args.gamepad_settings)
        sampler.launch_settings.update(channel_modes)
        sampler.launch_settings['performance'] = args.effective_profile
        if args.effective_profile == 'custom':
            sampler.launch_settings.update(block=args.block, voices=args.voices)
        sampler.midi_devices = args.midi_devices
        sampler.pedal_action = args.pedal_action
        sampler.bend_range = args.bend_range
        sampler.knob_pickup = args.knob_pickup
        sampler.bank_program = args.bank_program
        sampler.project = args.project
        sampler.device_maps = args.device_maps
        sampler.configure_split(args.channel_split, args.pad_channel, args.keyboard_channel)
        sampler.chords.configure(sampler, args.chords)
        sampler.max_voices = args.voices
        sampler.pad_slots = args.interface.get('pad_slots', 0)
        sampler.pad_layout = args.interface['pad_layout']
        sampler.pad_origin = args.interface.get('pad_origin', 'Bottom left')
        sampler.piano_start = args.interface.get('piano_start', sampler.piano_start)
        sampler.piano_transposed = args.interface.get('piano_transposed', False)
        sampler.strip = args.strip
        sampler.pad_colors = args.pad_colors
        sampler.lcd_view = args.lcd_view
        sampler.rgb_mode = MODES.index(args.rgb_mode)
        sampler.rgb_brightness = args.rgb_brightness
        sampler.tui_fps, sampler.rgb_fps, sampler.lcd_fps = args.tui_fps, args.rgb_fps, args.lcd_fps
        sampler.input_gain = args.gain
        sampler.cc_mode = args.cc_mode
        sampler.normalize = args.normalize
        sampler.sample_rate = args.rate
        sampler.gate_ms = args.gate_ms
        sampler.sample_dir = args.sample_dir
        sampler.sample_preview = args.sample_preview
        try:
            sampler.mapping = midi_settings.DEFAULTS.copy() if settings.safe_mode else midi_settings.load()
        except ValueError as exc:
            parser.error(f'{exc}. Run sampi --midi-config to repair the mapping.')
        sampler.edge_frames = args.rate // 1000
        sampler.set_sync(args.sync)
        sampler.muted_choke = args.muted_choke
        sampler.confirm_paste = args.confirm_paste
        sampler.tempo_steps = args.tempo_steps
    silence = memoryview(bytes(args.block * args.out_channels * 2)).cast('h')
    from warning_monitor import WarningMonitor
    glitches = WarningMonitor(args.rate, args.block)
    if args.bank:
        glitches.bank = sampler
        glitches.automatic = automatic
        glitches.audio_profile = profile
        glitches.speaker_profile = profile if board_output else None
        glitches.performance = args.effective_profile
        if args.effective_profile == 'auto':
            from performance import recommended
            glitches.performance = recommended(hardware.model()) + ' (Auto)'
    from performance_wave import PerformanceWave
    mix_writer = PerformanceWave(args.rate, args.out_channels, args.mix_dir)
    if args.bank:
        sampler.mix_writer = mix_writer
    linked = args.alsa_settings.get('alsa_link', False) and not (args.diagnostic or settings.safe_mode)
    if linked:
        from hardware_volume import DeviceVolume
        gain = DeviceVolume(args.alsa_settings)
    else:
        gain = OutputLevel()
    if args.bank:
        import project_settings
        sampler.output_gain = gain
        # Set up the mixer, launch defaults and MIDI mapping before opening a
        # project. Otherwise startup would overwrite its sound after loading.
        project_settings.initialize(sampler)
        if args.project and not args.demo:
            import storage
            if args.project.exists():
                try:
                    storage.load(sampler, args.rate, args.project)
                except Exception as error:
                    parser.error(f'Cannot load {args.project}: {error}')
                print('Restored', args.project)
            elif args.play_only or not (service_bank or physical_keys or standalone or headless_pads or hat_keys or args.button_matrix or args.joystick or args.gui or args.tui or args.autosave):
                parser.error(f'Project missing: {args.project}')
            else:
                print('New project', args.project)
        keys = requested_keys if getattr(sampler, 'has_project_settings', False) else args.chromatic
        project_settings.launch(sampler, keys, requested_sync, args.chord_enabled)

    from startup_status import Status
    sampler.safe_mode = settings.safe_mode
    startup = Status(sampler, quiet=args.diagnostic)
    startup.progress(1, 'Displays')
    inputs = None
    lcd_menu = None
    stick = None
    if args.joystick:
        from joystick import Stick
        stick = sampler.joystick = startup.attempt('Joystick', lambda: Stick(args.joystick_threshold))
    sampler.lcd_hold_ms = args.lcd_hold_ms
    panel = None
    if not args.diagnostic and (external or args.lcd or graphics or stick
                                or (args.bank and (args.tui or args.headless or args.gui))):
        from standalone import Panel
        panel = sampler.panel = Panel(sampler,gain,args.project,args.panel_options,glitches)
        panel.interface = args.interface
        if physical_keys or args.lcd or graphics or stick:
            lcd_menu = sampler.lcd_menu = panel

    if args.bank and args.project and not args.no_defaults:
        session_restore.restore(sampler, args.project, panel)
    strip_menu = panel
    if args.bank and strip_menu is None and not args.diagnostic:
        from lcd_menu import Menu
        strip_menu = Menu(sampler, gain, args.project)

    def capture(data, frames, timing, status):
        if status:
            glitches.record(0, status)
        if inputs:
            inputs.feed(0, data, args.in_channels)
        else:
            sampler.capture(data, args.in_channels)

    output_meter = args.tui or args.gui or args.lcd or graphics or args.audio_report or args.dropout_report or any(
        args.physical[k] and args.physical[k+'_role'] == 'Clip' for k in physical_controls.OUTPUTS)
    if output_meter:
        import numpy as np

    if panel:
        import numpy as np
        panel.meter_block = np.zeros((args.block,args.out_channels),np.int16)
    def render(data, frames, timing, status):
        if status:
            glitches.record(1, status)
        sampler.render(data, args.out_channels, silence)
        level = gain.level
        # A linked mixer already attenuates these samples. Digital silence
        # still guarantees an immediate mute, including during a mixer write.
        hardware_gain = gain.hardware_active and level > 0
        if not hardware_gain:
            scale(data, level)
        if panel and panel.page == 'Mixer' and not panel.sleeping and frames:
            count = min(frames,args.block)
            panel.meter_block[:count] = np.frombuffer(data,dtype=np.int16,
                count=count*args.out_channels).reshape(count,args.out_channels)
            panel.meter_count = count
        if mix_writer.active:
            mix_writer.capture(data, level if hardware_gain else 100)
        if speaker:
            speaker(data)
        if output_meter and frames:
            pcm = np.frombuffer(data, dtype=np.int16)
            sampler.out_peak = max(int(pcm.max()), -int(pcm.min()))
            if sampler.out_peak >= 32767:
                sampler.output_clip_until = time.monotonic()+1.5
            glitches.observe_output(frames, sampler.out_peak)

    def midi(message):
        if message.type == 'note_on' and message.velocity:
            sampler.play()
        elif message.type == 'control_change' and message.control == 64:
            if message.value >= midi_settings.CC_PRESS_MIN:
                if not sampler.recording:
                    sampler.record()
            else:
                sampler.release()

    options = dict(samplerate=args.rate, blocksize=args.block, dtype='int16', latency=args.audio_latency)
    with contextlib.ExitStack() as stack:
        stopping = False
        dynamic_inputs = (args.diagnostic or args.tui or lcd_menu is not None or monitor_start) and not (args.demo or args.play_only)
        if args.headless or args.virtual_input or dynamic_inputs:
            import signal

            def request_stop(signum, frame):
                nonlocal stopping
                if args.virtual_input or dynamic_inputs:
                    raise KeyboardInterrupt
                stopping = True

            signals = [signal.SIGTERM]
            if (args.virtual_input or dynamic_inputs) and hasattr(signal, 'SIGHUP'):
                signals.append(signal.SIGHUP)
            for sig in signals:
                previous_handler = signal.signal(sig, request_stop)
                stack.callback(signal.signal, sig, previous_handler)
        if args.bank and args.project and not (args.play_only or args.demo or args.diagnostic):
            # Runs after audio, take processing and normal autosave have closed.
            def recover_on_exit(kind, exc, traceback):
                if stopping or kind is KeyboardInterrupt:
                    from sampi_quit import recover_interrupted
                    recover_interrupted(sampler, args.rate)
            stack.push(recover_on_exit)
        if args.autosave:
            import storage
            stack.enter_context(storage.Autosave(sampler, args.rate, args.project))
        if args.bank:
            from concurrent.futures import ThreadPoolExecutor
            # ExitStack closes streams, then normalization, then the WAV writer.
            def close_library():
                sampler.close_library()
                if sampler.library_missed:
                    import sys
                    print(f'Library WAVs not saved: {sampler.library_missed}. Last error: {sampler.library_error}',
                          file=sys.stderr)
            stack.callback(close_library)
            if args.sample_autosave:
                startup.attempt('WAV auto-save', lambda: sampler.set_sample_autosave(True))
            sampler.processing = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi take'))
            stack.callback(setattr, sampler, 'processing', None)
        if panel:
            stack.callback(panel.close)
        hat_poll = None
        if hat_keys:
            def start_buttons():
                from pirate_buttons import buttons
                return stack.enter_context(buttons(args.pirate_buttons, panel))
            hat_poll = startup.attempt('Pirate buttons', start_buttons)

        mirrors = []
        if args.pirate_audio:
            from display_worker import pirate_screen
            show = startup.attempt('Pirate LCD', lambda: stack.enter_context(pirate_screen(panel.options)))
            if show:
                mirrors.append(show)
        if args.oled:
            show = startup.attempt('OLED', lambda: stack.enter_context(graphic_display.outputs(
                False, True, args.oled_address, panel.options)))
            if show:
                mirrors.append(show)

        def mirror(*params, **kwargs):
            for show in tuple(mirrors):
                try:
                    show(*params, **kwargs)
                except Exception as exc:
                    mirrors.remove(show)
                    startup.failed('Display', exc)

        if mirrors:
            mirror(startup.lines(time.monotonic()))
        if args.lcd or mirrors:
            def start_screen(character):
                return stack.enter_context(hardware.LCD(sampler, gain, mirror=mirror if mirrors else None,
                                                        character=character))
            if args.lcd:
                screen = startup.attempt('CrowPi LCD', lambda: start_screen(True))
            if mirrors and (not args.lcd or screen is None):
                startup.attempt('Screen refresh', lambda: start_screen(False))
        if args.rgb:
            from rgb_matrix import Matrix
            sampler.rgb_status = 'starting'
            startup.attempt('RGB driver', lambda: stack.enter_context(Matrix(sampler, args.rgb_rotation, args.rgb_zigzag)))
        startup.progress(2, 'Audio output')
        if not args.diagnostic:
            gain.start()
            stack.callback(gain.close if linked else gain.done.set)
        from audio_recovery import AudioStreams
        audio = AudioStreams(sd, glitches)
        if amp:
            stack.callback(amp.close)
            audio.amplifier = glitches.pirate_amp = amp
            amp.acquire()
        if linked:
            audio.output_changed = gain.bind

        # The bank now owns the engine rate. Late devices may negotiate a
        # channel count at that rate before their first stream starts.
        def first_input(options):
            fmt = settings.choose_format(sd, {'input': (options['device'], 0)}, args.rate, auto_rate=False)
            options['channels'] = args.in_channels = fmt['in_channels']

        def first_output(options):
            fmt = settings.choose_format(sd, {'output': (options['device'], 0)}, args.rate, auto_rate=False)
            options['channels'] = args.out_channels = mix_writer.channels = fmt['out_channels']
            if panel:
                panel.meter_block = np.zeros((args.block, args.out_channels), np.int16)

        if pending_input:
            audio.first_open['input'] = first_input
        if pending_output:
            audio.first_open['output'] = first_output
        stack.callback(mix_writer.close)
        if args.diagnostic:
            stack.callback(audio_diagnostic.summary, glitches, sampler)
        elif profile == 'auto' and not args.no_defaults:
            stack.callback(session_restore.remember_audio, audio, [side for side in resolvers if side in automatic])
        stack.callback(audio.close)
        if args.bank:
            audio.input_changed = sampler.input_changed
        output = audio.start('output', sd.RawOutputStream, device=args.output,
            resolve=resolvers.get('output'),
            channels=args.out_channels, callback=render, **options)
        if not args.diagnostic:
            import hardware_volume
            glitches.mixer = hardware_volume.MixerProbe(args.alsa_settings.get('alsa_mixer', '').strip())
            if output is not None and not linked:
                hardware_volume.start(stack, sd, output, args.alsa_settings)
        mic = virtual = None

        def open_mic():
            try:
                if audio.init_failed:
                    raise RuntimeError('Audio is restarting')
                if 'input' in audio.specs and 'input' not in audio.streams:
                    return None
                device = args.input
                if args.virtual_input and 'input' not in resolvers:
                    device = hardware.select(sd, 'input', None, profile)
                stream = audio.start('input', sd.RawInputStream, device=device,
                                     resolve=resolvers.get('input'),
                                     channels=args.in_channels, callback=capture, **options)
            except (SystemExit, ValueError, OSError, sd.PortAudioError) as exc:
                audio.specs.pop('input', None)
                if inputs is None or not args.virtual_input:
                    raise
                raise RuntimeError(str(exc).splitlines()[0]) from exc
            if inputs:
                # The output may have reconnected or disappeared since launch.
                glitches.attach_stream(sd, 0, stream)
            return stream

        startup.progress(3, 'Audio input')
        apps_stack = stack.enter_context(contextlib.ExitStack())

        def open_apps(bluetooth):
            from virtual_input import VirtualInput
            apps_stack.close()
            return apps_stack.enter_context(VirtualInput(inputs or sampler, args.rate, args.block,
                                                    bluetooth=bluetooth))

        # A MIDI-only bank can use virtual capture without a terminal, LCD
        # or monitoring. It needs the same loss handling as an interactive bank.
        if dynamic_inputs or args.mixed_input or (args.bank and args.virtual_input):
            from input_router import Inputs
            from input_modes import route
            mode = route(args.virtual_input, args.bluetooth_audio, args.mixed_input)
            inputs = Inputs(sampler, args.block, mode, open_mic, open_apps)
            sampler.inputs = inputs
            inputs.auto_retry = args.bank and not args.diagnostic
            if inputs.auto_retry:
                # ExitStack joins this worker before closing the virtual sink.
                from concurrent.futures import ThreadPoolExecutor
                inputs.retry_executor = stack.enter_context(
                    ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi input retry'))
            audio.input_changed = inputs.changed
        if args.virtual_input:
            try:
                virtual = open_apps(args.bluetooth_audio)
                if args.mixed_input:
                    mic = open_mic()
            except (RuntimeError, OSError) as exc:
                if inputs is None or not inputs.auto_retry:
                    parser.error(f'Virtual input failed: {exc}')
                inputs.unavailable(str(exc))
                print(f'Input offline · Retrying ({exc})', flush=True)
            else:
                print('Route an application to Sampi-Input (sampi_input).', flush=True)
        elif not args.demo and not args.play_only:
            mic = open_mic()
        if inputs:
            inputs.mic, inputs.virtual = mic, virtual
            if monitor_start:
                inputs.set_monitor(args.monitor_level, args.monitor_default == 'Record only')

        report = None
        if args.bank or panel or args.tui or args.audio_report or args.dropout_report or calibration or args.diagnostic:
            glitches.attach(sd, mic, output)
            if virtual and mic is None:
                glitches.names[0] = virtual.virtual_name
        save_status = not (args.diagnostic or args.demo or args.no_defaults or settings.safe_mode)
        if args.bank:
            audio_status.refresh(sampler, glitches, save_status)
        if args.audio_report or args.dropout_report:
            from warning_monitor import SessionReport
            report = SessionReport(glitches, session=args.audio_report, capture=args.dropout_report)
            stack.callback(report.close)

        programs = None
        if args.bank and args.bank_program != 'Off':
            from midi_transport import Programs
            programs = Programs(sampler)
            stack.callback(programs.close)
        if args.bank and args.clock_output:
            from midi_transport import Clock
            sampler.clock_out = Clock(sampler, args.clock_output).start()
            stack.callback(sampler.clock_out.close)
        if (args.bank and args.pad_lights['led_output'] and
                not (args.demo or args.diagnostic or settings.safe_mode)):
            from midi_feedback import Feedback
            sampler.pad_lights = Feedback(sampler, args.pad_lights).start()
            stack.callback(sampler.pad_lights.close)
        last_menu = None
        accessories = None
        if args.power_mode != 'Off':
            from power_monitor import Monitor
            sampler.power = startup.attempt('Power monitor', lambda: stack.enter_context(
                Monitor(args.power_mode, args.battery_low)))

        next_mix_check = 0.
        def active():
            nonlocal last_menu, output, next_mix_check
            if mix_writer.worker and not mix_writer.active:
                result = mix_writer.poll(sampler)
                if result and args.headless:
                    print('Mix WAV | ' + result, flush=True)
            playing = 'output' in audio.streams and getattr(sampler, 'active_voices', 0)
            audio.poll(allow_refresh=not (sampler.recording or getattr(sampler, 'loop_pass', None) or mix_writer.active or playing))
            if not args.diagnostic:
                startup.poll(audio)
            if output is None and 'output' in audio.streams:
                output = audio.streams['output'][1]
                if not args.diagnostic and not linked:
                    hardware_volume.start(stack, sd, output, args.alsa_settings)
            if inputs and 'input' in audio.streams:
                inputs.mic = audio.streams['input'][1]
            if args.bank:
                audio_status.refresh(sampler, glitches, save_status)
                if sampler.project and time.monotonic() >= next_mix_check:
                    project_settings.observe(sampler)
                    next_mix_check = time.monotonic() + .1
            if programs:
                programs.poll()
            if accessories:
                accessories.poll()
            if strip_menu or args.diagnostic:
                import performance_cc
                sampler.poll_navigation(strip_menu)
                performance_cc.flush(sampler, gain, persist_volume=not args.diagnostic)
            if lcd_menu:
                if hat_poll and not sampler.dialog_open:
                    hat_poll(lcd_menu.move)
                if stick and not sampler.dialog_open:
                    stick.lcd(lcd_menu)
            if panel:
                panel.poll()
                # A foreground headless test can have just a USB numpad,
                # with no GPIO buttons or physical display attached.
                if ((lcd_menu or (standalone and headless_pads)) and
                        not (graphics or args.lcd or args.gui or args.tui) and panel.display != last_menu):
                    last_menu = panel.display
                    print(' | '.join(last_menu), flush=True)
            if calibration:
                calibration.poll(glitches)
            if report:
                report.poll()
            if inputs:
                inputs.poll()
                if sampler.virtual_source is not inputs.virtual:
                    sampler.virtual_source = inputs.virtual
                    if not inputs.mic:
                        glitches.names[0] = inputs.virtual.virtual_name if inputs.virtual else 'off'
                    if panel:
                        panel.virtual_source = inputs.virtual
                return True
            return virtual is None or virtual.active
        startup.progress(4, 'Controllers')
        if args.button_matrix or stick:
            def start_spi():
                from button_matrix import Buttons
                return stack.enter_context(Buttons(sampler) if args.button_matrix else Buttons(sampler, matrix=False))
            if startup.attempt('CrowPi SPI', start_spi) is None:
                stick = sampler.joystick = None
        def start_gpio():
            from gpiozero import Button
            with contextlib.ExitStack() as pins:
                rec, play = [pins.enter_context(Button(pin, bounce_time=0.01)) for pin in args.gpio]
                if args.bank and (configured_pads or args.button_matrix or args.tui):
                    rec.when_pressed = lambda: sampler.record_button.press(sampler, 'gpio')
                    rec.when_released = lambda: sampler.record_button.release(sampler, 'gpio')
                else:
                    rec.when_pressed = lambda: sampler.record()
                    rec.when_released = lambda: sampler.release()
                if args.bank:
                    gpio_key = ('gpio', 'play')
                    if configured_pads or args.button_matrix or args.tui:
                        play.when_pressed = lambda: sampler.play_selected(gpio_key)
                    else:
                        play.when_pressed = lambda: sampler.trigger(0, key=gpio_key)
                    play.when_released = lambda: sampler.release_gate(gpio_key)
                else:
                    play.when_pressed = lambda: sampler.play()
                stack.callback(pins.pop_all().close)
        if args.gpio:
            startup.attempt('GPIO buttons', start_gpio)
        if external:
            accessories = physical_controls.Controls(sampler, panel, args.physical).start(stack, startup)
        name = None
        if args.ble or (args.bank and args.midi):
            def start_midi():
                import mido
                from ble_midi import Inputs
                return stack.enter_context(Inputs(mido, sampler, args.ble, args.midi, args.reconnect, args.usb_midi))
            name = startup.attempt('MIDI host', start_midi)
        elif args.midi:
            import mido
            name = args.midi
            if name == 'auto':
                name = next((n for n in mido.get_input_names()
                             if not n.startswith('Midi Through')), None)
                if name is None:
                    raise RuntimeError('No MIDI input detected')
            stack.enter_context(mido.open_input(name, callback=sampler.midi if args.bank else midi))
            print('MIDI', name)
        sampler.midi_host = name
        if args.bank:
            import controller_discovery
            controller_discovery.start(stack, args)
            controller_discovery.start_pads(stack,sampler,args)
        sampler.virtual_source = virtual
        if panel:
            panel.midi_host = name
            panel.virtual_source = virtual
        if args.project and args.bank and not (args.demo or args.diagnostic):
            stack.callback(remember_bank, sampler, args.project)
        startup.ready(audio)
        if startup_ui is not None:
            startup_ui.ready = True
        if panel and (args.startup or args.interface.get('startup_view') == 'startup'
                      or ((args.tui or args.gui) and (settings.safe_mode or startup.faults or startup.missing()))):
            panel.open_startup()
        if boot_marker and args.tui:
            sampler.boot_marker = boot_marker
        elif boot_marker:
            import boot_guard
            boot_guard.ready(boot_marker)
        print('Ready. Reported input/output latency (ms)',
              round(mic.latency * 1000, 1) if mic is not None else ('app' if virtual else 'off'), round(output.latency * 1000, 1) if output is not None else 'waiting', flush=True)
        if standalone:
            print('Standalone test | Ctrl+C to exit | Project', args.project or 'Demo', flush=True)
            if lcd_menu and (stick or args.button_matrix):
                print('Control strip: left/right browse, up/down adjust' if stick else f'LCD menu: hold button 16 for {args.lcd_hold_ms} ms', flush=True)
        if args.tui:
            from terminal_ui import run
            return run(sampler, args.rate, active, glitches, args.project, gain,
                       name, virtual=virtual, calculator_mode=args.calculator, keymap=args.keymap, device=args.numpad, exclusive=args.exclusive_numpad,
                       extras=args.extra_pads, interface_settings=args.interface)
        if args.diagnostic:
            return audio_diagnostic.run(stack, active, lambda: stopping, sampler, gain, glitches,
                                        args, headless_pads)
        pad_router = None
        if headless_pads or (args.gui and (args.all_keyboards or args.calculator or args.use_gamepad)):
            from controllers import Hub
            from terminal_ui import Controls
            from pad_navigation import Router
            controls = panel.controls = Controls(sampler, gain, args.calculator, args.keymap)
            controls.nav_options = args.interface
            pads = Hub(controls, args.numpad, args.exclusive_numpad, args.extra_pads, desktop=args.gui)
            pad_router = Router(pads, args.interface, headless=True)
            stack.callback(pads.close)
        if args.gui:
            from desktop import run
            return run(sampler, args.rate, active, glitches, args.project, pad_router=pad_router)
        if not args.headless:
            print('Enter a command and press Return. r record, s finish/stop, p play, q quit')
            print(f'Volume {gain.level}%  |  + / - adjust, v shows volume, v 30 sets 30%')
            import sys
            import select
        if headless_pads:
            from concurrent.futures import ThreadPoolExecutor
            import storage
            sampler.project = args.project
            writer = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            pending = None
        previous = library_notice = None
        while active():
            if stopping:
                return
            if panel and panel.restart_request and not (headless_pads and pending):
                request = panel.take_restart()
                if request:
                    return request
            if args.bank:
                state = 'Recording' if sampler.recording else 'Project ready'
            else:
                state = ('Recording' if sampler.recording else
                     'Playing' if sampler.position < sampler.length else
                     'Ready' if sampler.length else 'Empty')
            if mix_writer.active:
                state += ' | WAV REC'
            if glitches.speaker_issue:
                state += ' | ' + glitches.speaker_issue.message
            elif glitches.reconnecting:
                state += ' | Reconnecting audio ' + glitches.reconnecting
            if inputs and inputs.error:
                state += ' | Input offline · ' + inputs.error
                if inputs.auto_retry:
                    state += ' · retrying'
            if args.bank and sampler.library_notice is not library_notice:
                library_notice = sampler.library_notice
                print(' | '.join(library_notice[1:]), flush=True)
            if args.bank and sampler.input_offline and sampler.capture_notice:
                state += ' | ' + ' '.join(sampler.capture_notice[:2])
            if headless_pads:
                state += ' | ' + pads.status()
                if group := pads.gamepad_label():
                    state += ' | ' + group
            status = (state, *glitches, str(name))
            if status != previous:
                detail = ()
                if args.headless and status[2] and (previous is None or status[2] != previous[2]):
                    detail = ('|', glitches.output_detail(metered=output_meter))
                print(state, name or '', 'audio warnings (in/out)', *status[1:3], *detail, flush=True)
                previous = status
            if headless_pads:
                if pending and pending.done():
                    if pending.exception():
                        print('Save failed', pending.exception(), flush=True)
                    pending = None
                event = pads.poll()
                action = pad_router.handle(event, time.monotonic())
                if event or action:
                    if action == 'save' and not pending and sampler.project:
                        pending = writer.submit(storage.save_current, sampler, args.rate, sampler.project)
                else:
                    time.sleep(0.01)
            elif args.headless:
                time.sleep(.01 if lcd_menu or args.rgb or accessories else .1)
            elif select.select([sys.stdin], [], [], .01 if lcd_menu or args.rgb else .1)[0]:
                line = sys.stdin.readline()
                if not line or line.strip() == 'q':
                    return
                cmd = line.strip()
                if cmd in ('+', '-', 'v') or cmd.startswith('v '):
                    try:
                        gain.level = adjust_master(gain, cmd)
                        print(f'Volume {gain.level}%')
                    except ValueError:
                        print('Use v followed by 0 to 100')
                    continue
                action = {'r': sampler.record, 's': sampler.stop, 'p': sampler.play}.get(line.strip())
                if action:
                    action()
        raise RuntimeError('Audio stream stopped')


if __name__ == '__main__':
    import sys
    if sys.argv[1:2] == ['--instrument']:
        from instrument import main as play_instrument
        sys.exit(play_instrument(sys.argv[2:]))
    try:
        import startup_recovery
        request = startup_recovery.launch(main)
        # The ExitStack has now closed audio streams, MIDI, GPIO and virtual routes.
        if request is not None:
            from runtime_config import Restart, relaunch
            if isinstance(request, Restart):
                relaunch(request)
    except KeyboardInterrupt:
        pass
