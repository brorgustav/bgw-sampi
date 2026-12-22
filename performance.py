"""Portable offline stress test. No physical inputs or application bank."""
import argparse
from dataclasses import replace
from pathlib import Path
import time
from types import SimpleNamespace
import numpy as np

PROFILES = {'economy': (512, 4, 10, 10, 2), 'balanced': (256, 8, 20, 20, 5),
            'performance': (128, 16, 30, 30, 5)}


def recommended(model):
    if 'Zero' in model:
        return 'economy'
    return 'performance' if 'Raspberry Pi 5' in model else 'balanced'


def tune(args, settings, model):
    profile = args.performance or settings['performance']
    if profile == 'auto':
        profile = recommended(model)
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
        ticks = [int(x) for x in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
        total, idle = sum(ticks), sum(ticks[3:5])
        last, rest = getattr(vitals, 'previous', (total, idle))
        vitals.previous = total, idle
        if total > last:
            result.append(f'CPU {1-(idle-rest)/(total-last):.0%}')
    except (OSError, ValueError, IndexError):
        pass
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


def sustained(rate, block, voices, seconds):
    """Run at audio cadence with synthetic PCM, no live devices or user samples."""
    from bank import Bank
    bank = Bank(rate*2, block, rate)
    for i in range(16):
        bank.audio[i] = np.arange(rate*2, dtype=np.int16) % 512
    stress(bank, voices)
    mic = np.full(block, 400, dtype=np.int16)
    out = bytearray(block*4)
    budget = block/rate
    peak = late = total = 0
    start = time.monotonic()
    report = start
    thermal = Path('/sys/class/thermal/thermal_zone0/temp')
    while time.monotonic()-start < seconds:
        now = time.monotonic()
        if now >= report:
            print(f'{now-start:.0f}s {vitals()}', flush=True)
            if thermal.exists() and int(thermal.read_text()) >= 84000:
                raise SystemExit('Stopped at 84 C. Cool the board before retesting.')
            report = now + 5
        if not bank.recording:
            bank.record(0)
        tick = time.monotonic()
        bank.capture(mic, 1)
        bank.render(out, 2)
        elapsed = time.monotonic() - tick
        peak = max(peak, elapsed)
        late += elapsed > budget
        total += 1
        time.sleep(max(0, budget-elapsed))
    print(f'{total} blocks, {late} over {budget*1000:.2f} ms, worst {peak*1000:.2f} ms')


def reverb_probe(rate, block, amount, iterations):
    """Time render after each mapped note. Isolate dry onsets from reverb tails."""
    from bank import Bank
    from effects import FX
    bank = Bank(block*4, block, rate)
    bank.set_effects(FX(reverb=amount))
    for i in range(4):
        bank.audio[i] = 1000
        bank.audio[i, 0] += 4000 + 1000*i
        bank.positions[i] = bank.lengths[i] = block*4
    # Each pad has a unique first-frame step. Sustained voices and FX
    # tails must not mask a missing onset.
    process = bank.bus.process
    onset = None
    def measure(signal):
        nonlocal onset
        onset = signal[0, 0] - signal[1, 0]
        process(signal)
    bank.bus.process = measure
    out = np.empty((block, 2), np.int16)
    timings = np.empty(iterations)
    missed = 0
    for j in range(iterations):
        i = j % 4
        if j % 8 < 4:
            bank.midi(SimpleNamespace(type='note_on', channel=0, note=48+i, velocity=100))
        else:
            bank.trigger(i, key=('GPIO', i))
        start = time.perf_counter_ns()
        bank.render(out, 2)
        timings[j] = (time.perf_counter_ns()-start)/1e6
        missed += int(bank.positions[i] != block or onset != 4000 + 1000*i or not out.any())
    return missed, timings


def main():
    import hardware
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reverb-test', action='store_true', help='Offline A–E trigger and render comparison')
    parser.add_argument('--voices', type=int, choices=range(1,17), default=8)
    parser.add_argument('--rate', type=int, choices=(44100,48000,96000), default=48000)
    parser.add_argument('--seconds', type=int, help='Paced offline test duration')
    parser.add_argument('--block', type=int, choices=(64,128,256,512,1024), default=512)
    args = parser.parse_args()
    print(hardware.model(), vitals())
    if args.reverb_test:
        from doctor import throttle
        print('Offline | frames wet% missed mean p95 p99 max budget(ms) late')
        for block, wet in ((512,0),(512,1),(512,50),(1024,50),(2048,50)):
            thermal = Path('/sys/class/thermal/thermal_zone0/temp')
            if thermal.exists() and int(thermal.read_text()) >= 84000:
                raise SystemExit('Stopped at 84 C. Cool the board before retesting.')
            missed, times = reverb_probe(args.rate, block, wet, 600)
            budget = block*1000/args.rate
            p95, p99 = np.percentile(times, [95,99])
            print(block, wet, missed, *(f'{x:.3f}' for x in
                  (times.mean(), p95, p99, times.max(), budget)), int(sum(times > budget)),
                  vitals(), throttle(), flush=True)
        return
    print(f'15 pads + {args.voices} keys + recording, {args.rate} Hz. Offline timing in ms.')
    if args.seconds is not None:
        if args.seconds < 1:
            parser.error('Use a positive duration')
        return sustained(args.rate, args.block, args.voices, args.seconds)
    print('Frames   Median    P99    Worst   Budget   P99 load')
    for block in (64,128,256,512,1024):
        med, tail, worst = benchmark(args.rate, block, args.voices, 600)
        budget = block*1000/args.rate
        print(f'{block:6}  {med:7.3f} {tail:6.3f} {worst:8.3f} {budget:8.3f} {tail/budget:8.1%}')


if __name__ == '__main__':
    main()
