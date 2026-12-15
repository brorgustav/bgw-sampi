"""RAM sampler, separate capture and playback devices."""
import argparse
import contextlib
from pathlib import Path
import threading
import time


from audio_settings import OutputLevel, adjust, output_device, prepare_audio, scale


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--input', type=device)
    parser.add_argument('--output', type=device)
    parser.add_argument('--rate', type=int, default=48000)
    parser.add_argument('--block', type=int, default=256)
    parser.add_argument('--seconds', type=int, default=30)
    parser.add_argument('--in-channels', type=int, choices=[1, 2], default=1)
    parser.add_argument('--out-channels', type=int, choices=[1, 2], default=2)
    parser.add_argument('--gpio', type=int, nargs=2, metavar=('REC', 'PLAY'))
    parser.add_argument('--ble', help='follow a unique Bluetooth MIDI port name fragment')
    midi_option = parser.add_mutually_exclusive_group()
    midi_option.add_argument('--usb-midi', nargs='?', const='', metavar='NAME',
                             help='Linux USB host inputs, optionally filtered by name')
    parser.add_argument('--play-only', action='store_true',
                        help='load a saved bank read-only without opening a microphone')
    midi_option.add_argument('--no-midi', action='store_true', help='disable automatic MIDI in the TUI')
    midi_option.add_argument('--midi', help='exact MIDI input name, auto for first external port, or all')
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--tui', action='store_true', help='interactive 16-pad terminal')
    parser.add_argument('--line', action='store_true', help='use the original line prompt')
    parser.add_argument('--gui', action='store_true', help='16-pad desktop interface')
    parser.add_argument('--bank', action='store_true', help='16-pad MIDI mode')
    parser.add_argument('--project', help='Sampi bank ZIP to restore at startup')
    parser.add_argument('--raw', action='store_true', help='disable bank pre-roll, trim and fades')
    parser.add_argument('--demo', action='store_true', help='play generated pads without opening a microphone')
    parser.add_argument('--sync', action='store_true', help='sync bank loops to the first loop')
    args = parser.parse_args()
    if args.usb_midi is not None:
        args.midi = 'all'
    if args.play_only:
        if args.demo or args.input is not None:
            parser.error('--play-only needs a saved bank and no recording options')
        args.bank = True
    if args.ble is not None:
        if not args.ble.strip():
            parser.error('Supply a BLE MIDI port name')
        args.bank = True
    args.tui = args.tui and not (args.headless or args.gui or args.line)
    if args.no_midi and args.ble:
        parser.error('--no-midi cannot be combined with --ble')
    if args.tui and not (args.no_midi or args.midi or args.ble):
        args.midi = 'all'
    if args.demo:
        if args.project or args.input is not None:
            parser.error('Demo uses generated sounds only')
        args.gui = not (args.headless or args.tui)
    if args.project:
        args.bank = True
        args.project = Path(args.project).expanduser()
    elif (args.gui or args.tui or args.play_only) and not args.demo:
        args.project = Path.home() / 'Sampi' / 'bank.zip'
    if args.gui and args.headless:
        parser.error('Choose GUI or headless')
    args.bank = args.bank or args.midi == 'all' or args.gui or args.tui or args.demo or args.sync
    prepare_audio()
    import sounddevice as sd
    args.output = output_device(sd, args.output)
    if args.list:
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
    if min(args.rate, args.block, args.seconds) <= 0:
        parser.error('Rate, block and seconds must be positive')
    if args.headless and not (args.gpio or args.midi or args.ble):
        parser.error('Headless mode needs --gpio, --midi or --ble')

    if args.demo:
        from demo import kit
        sampler = kit(args.rate, args.block)
    elif args.bank:
        from bank import Bank
        sampler = Bank(args.rate * args.seconds, args.block, 0 if args.raw else args.rate)
        if args.project:
            import storage
            if args.project.exists():
                try:
                    storage.load(sampler, args.rate, args.project)
                except Exception as error:
                    parser.error(f'Cannot load {args.project}: {error}')
                print('Restored', args.project)
            elif args.play_only or not (args.gui or args.tui):
                parser.error(f'Bank missing: {args.project}')
            else:
                print('New bank', args.project)
    else:
        sampler = Sampler(args.rate * args.seconds)
    if args.bank:
        if args.play_only:
            sampler.readonly = True
        sampler.edge_frames = args.rate // 1000
        sampler.set_sync(args.sync)
    silence = memoryview(bytes(args.block * args.out_channels * 2)).cast('h')
    glitches = [0, 0]
    gain = OutputLevel()

    def capture(data, frames, timing, status):
        if status:
            glitches[0] += 1
        sampler.capture(data, args.in_channels)

    def render(data, frames, timing, status):
        if status:
            glitches[1] += 1
        sampler.render(data, args.out_channels, silence)
        scale(data, gain.level)

    def midi(message):
        if message.type == 'note_on' and message.velocity:
            sampler.play()
        elif message.type == 'control_change' and message.control == 64:
            if message.value >= 64:
                if not sampler.recording:
                    sampler.record()
            else:
                sampler.release()

    options = dict(samplerate=args.rate, blocksize=args.block, dtype='int16', latency='low')
    with contextlib.ExitStack() as stack:
        gain.start()
        stack.callback(gain.done.set)
        output = stack.enter_context(sd.RawOutputStream(device=args.output,
            channels=args.out_channels, callback=render, **options))
        mic = None
        if not args.demo and not args.play_only:
            mic = stack.enter_context(sd.RawInputStream(device=args.input,
                channels=args.in_channels, callback=capture, **options))

        def active():
            return output.active and (mic is None or mic.active)
        if args.gpio:
            from gpiozero import Button
            rec, play = [stack.enter_context(Button(pin, bounce_time=0.01)) for pin in args.gpio]
            rec.when_pressed = lambda: sampler.record()
            rec.when_released = lambda: sampler.release()
            play.when_pressed = lambda: sampler.play()
        name = None
        if args.ble or args.midi == 'all':
            import mido
            from ble_midi import Inputs
            name = stack.enter_context(Inputs(mido, sampler, args.ble, args.midi, args.usb_midi))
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
        print('Ready. Reported input/output latency (ms)',
              round(mic.latency * 1000, 1) if mic is not None else 'off', round(output.latency * 1000, 1), flush=True)
        if args.tui:
            from terminal_ui import run
            return run(sampler, args.rate, active, glitches, args.project, gain,
                       name)
        if args.gui:
            from desktop import run
            return run(sampler, args.rate, active, glitches, args.project)
        if not args.headless:
            print('Enter a command and press Return. r record, s finish/stop, p play, q quit')
            print(f'Volume {gain.level}%  |  + / - adjust, v shows volume, v 30 sets 30%')
            import sys
            import select
        previous = None
        while active():
            if args.bank:
                state = 'Recording' if sampler.recording else 'Bank ready'
            else:
                state = ('Recording' if sampler.recording else
                     'Playing' if sampler.position < sampler.length else
                     'Ready' if sampler.length else 'Empty')
            status = (state, *glitches, str(name))
            if status != previous:
                print(state, name or '', 'audio warnings (in/out)', *glitches, flush=True)
                previous = status
            if args.headless:
                time.sleep(0.1)
            elif select.select([sys.stdin], [], [], 0.1)[0]:
                line = sys.stdin.readline()
                if not line or line.strip() == 'q':
                    return
                cmd = line.strip()
                if cmd in ('+', '-', 'v') or cmd.startswith('v '):
                    try:
                        gain.level = adjust(cmd)
                        print(f'Volume {gain.level}%')
                    except ValueError:
                        print('Use v followed by 0 to 100')
                    continue
                action = {'r': sampler.record, 's': sampler.stop, 'p': sampler.play}.get(line.strip())
                if action:
                    action()
        raise RuntimeError('Audio stream stopped')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
