"""Portable offline stress test. No physical inputs or application bank."""
import argparse
from dataclasses import replace
from pathlib import Path
import time
from types import SimpleNamespace
import numpy as np

PROFILES = {'economy': (512, 4, 10, 10, 2), 'balanced': (256, 8, 20, 20, 5),
            'performance': (128, 16, 30, 30, 5)}


def tune(args, settings, model):
    profile = args.performance or settings['performance']
    if profile == 'auto':
        profile = 'economy' if 'Zero' in model else 'balanced'
    if profile == 'custom':
        values = (settings['block'], settings['voices'], settings['tui_fps'],
                  settings['rgb_fps'], settings['lcd_fps'])
    else:
        values = PROFILES[profile]
    block, voices, args.tui_fps, args.rgb_fps, args.lcd_fps = values
    if args.block is None:
        args.block = block
    args.voices = args.voices or voices


def vitals():
    result = []
    try:
        fields = Path('/proc/meminfo').read_text().splitlines()
        free = next(int(s.split()[1]) for s in fields if s.startswith('MemAvailable:'))
        total = next(int(s.split()[1]) for s in fields if s.startswith('MemTotal:'))
        result.append(f'RAM {(total-free)//1024}/{total//1024} MiB')
    except (OSError, ValueError, StopIteration, IndexError):
        pass
    try:
        temp = int(Path('/sys/class/thermal/thermal_zone0/temp').read_text())/1000
        result.append(f'CPU {temp:.1f} C')
    except (OSError, ValueError):
        pass
    return ' | '.join(result)


def stress(bank, voices):
    for i in range(1, 16):
        bank.lengths[i] = bank.positions[i] = bank.audio.shape[1]
        bank.toggle_loop(i)
    bank.pads[1] = replace(bank.pads[1], mode='loop')
    bank.chromatic = 1
    bank.max_voices = voices
    for i in range(voices):
        bank.midi(SimpleNamespace(type='note_on', note=48+i, velocity=100))
    bank.record(0)


def benchmark(rate, block, voices, iterations):
    from bank import Bank
    bank = Bank(max(rate*2,block*2), block, rate)
    for i in range(16):
        bank.audio[i] = np.arange(bank.audio.shape[1], dtype=np.int16) % 512
    stress(bank, voices)
    mic = np.full(block, 400, dtype=np.int16)
    out = bytearray(block*4)
    samples = []
    for _ in range(iterations+16):
        start = time.perf_counter_ns()
        bank.capture(mic, 1)
        bank.render(out, 2)
        samples.append((time.perf_counter_ns()-start)/1e6)
        if not bank.recording:
            bank.record(0)
    return np.percentile(samples[16:], [50, 99, 100])


def main():
    import hardware
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voices', type=int, choices=range(1,17), default=8)
    parser.add_argument('--rate', type=int, choices=(44100,48000,96000), default=48000)
    args = parser.parse_args()
    print(hardware.model(), vitals())
    print(f'15 pads + {args.voices} keys + recording, {args.rate} Hz. Offline timing in ms.')
    print('Frames   Median    P99    Worst   Budget   P99 load')
    for block in (64,128,256,512,1024):
        med, tail, worst = benchmark(args.rate, block, args.voices, 600)
        budget = block*1000/args.rate
        print(f'{block:6}  {med:7.3f} {tail:6.3f} {worst:8.3f} {budget:8.3f} {tail/budget:8.1%}')


if __name__ == '__main__':
    main()
