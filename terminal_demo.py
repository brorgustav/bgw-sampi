"""One-shot speaker and microphone checks for Sampi."""
import argparse
from pathlib import Path
import sys
import wave

import audio_settings
from sampler import device
from audio_settings import playback_bytes, prepare_audio, output_device


def run(cmd, argv, sd):
    full = cmd == 'sampi-demo-full'
    parser = argparse.ArgumentParser(prog=cmd, description=(
        'Record mono audio in memory, then play it once.' if full else
        'Play the Sampi demo track once. No microphone or MIDI required.'))
    parser.add_argument('--output', type=device, help='PortAudio output index or name')
    if full:
        parser.add_argument('seconds', type=int, nargs='?', default=5,
                            help='recording duration, 1 to 60 seconds (default 5)')
        parser.add_argument('--input', type=device, help='PortAudio input index or name')
        audio_settings.add_format_arguments(parser)
    args = parser.parse_args(argv)
    import hardware
    from audio_settings import read, speaker_mix
    profile = read('audio', 'auto')
    speaker = speaker_mix(4096) if profile == 'pirate-dac' and args.output is None else None
    args.output = output_device(sd, hardware.select(sd, 'output', args.output, profile))
    if full:
        args.input = hardware.select(sd, 'input', args.input, profile)
    if full and not 1 <= args.seconds <= 60:
        parser.error('Choose a duration between 1 and 60 seconds')
    if not full:
        path = Path(__file__).with_name('Sampi-preview.wav')
        with wave.open(str(path), 'rb') as wav:
            with sd.RawOutputStream(device=args.output, samplerate=wav.getframerate(),
                                    channels=wav.getnchannels(), dtype='int16') as out:
                print('Playing Sampi demo...', flush=True)
                while data := wav.readframes(4096):
                    if speaker and wav.getnchannels() == 2:
                        data = bytearray(data)
                        speaker(data)
                    out.write(playback_bytes(data))
        return

    import numpy as np
    # Validate capture and playback before asking the player to perform.
    auto_rate = args.rate in (None, 'auto')
    rate = 48000 if auto_rate else args.rate
    if not audio_settings.RATE_LIMITS[0] <= rate <= audio_settings.RATE_LIMITS[1]:
        parser.error('Choose auto or a rate from 8000 to 192000 Hz')
    devices = {'output': (args.output, 2 if speaker else args.out_channels),
               'input': (args.input, args.in_channels)}
    fmt = audio_settings.choose_format(sd, devices, rate, auto_rate=auto_rate)
    vars(args).update(fmt)
    print(f'{args.rate} Hz | {args.in_channels} in / {args.out_channels} out')
    take = np.empty(args.seconds * args.rate, dtype=np.int16)
    with sd.RawInputStream(device=args.input, samplerate=args.rate,
                           channels=args.in_channels, dtype='int16') as mic:
        duration = '1 second' if args.seconds == 1 else f'{args.seconds} seconds'
        print(f'Recording for {duration}. Speak now!', flush=True)
        for start in range(0, len(take), 4096):
            chunk = take[start:start+4096]
            data, overflow = mic.read(len(chunk))
            if overflow:
                print('Input overflow. Some audio was lost.', file=sys.stderr)
            chunk[:] = np.frombuffer(data, dtype=np.int16)[::args.in_channels]
    print('Playing back...', flush=True)
    with sd.RawOutputStream(device=args.output, samplerate=args.rate,
                            channels=args.out_channels, dtype='int16') as out:
        for start in range(0, len(take), 4096):
            out.write(playback_bytes(take[start:start+4096].repeat(args.out_channels).tobytes()))


if __name__ == '__main__':
    prepare_audio()
    import sounddevice as sd
    try:
        run(sys.argv[1], sys.argv[2:], sd)
    except KeyboardInterrupt:
        sys.exit(130)
    except (sd.PortAudioError, OSError, ValueError, wave.Error) as error:
        sys.exit(f'{error}\nCheck audio devices with bash diagnose.sh in the Sampi folder.')
