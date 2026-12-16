"""Bounded PortAudio telemetry. Only the UI formats messages or writes files."""
from collections import deque
from datetime import datetime
from pathlib import Path
import time


FLAGS = ('input_overflow', 'input_underflow', 'output_underflow', 'output_overflow')
LABELS = ('input overflow', 'input underflow', 'output underflow', 'output overflow')


class StreamStats:
    """One writer per stream. Replace the whole object when resetting."""
    def __init__(self):
        self.total = 0
        self.counts = [0] * len(FLAGS)
        self.priming = 0
        self.unknown = 0
        self.events = deque(maxlen=32)
        self.seconds = deque(maxlen=11)

    def record(self, status, now):
        flags = tuple(i for i, key in enumerate(FLAGS) if getattr(status, key, False))
        if getattr(status, 'priming_output', False):
            self.priming += 1
            if not flags:
                return
        if not flags:
            self.unknown += 1
        for i in flags:
            self.counts[i] += 1
        self.total += 1
        self.events.append((now, flags))
        second = int(now)
        if not self.seconds or self.seconds[-1][0] != second:
            self.seconds.append([second, 0])
        self.seconds[-1][1] += 1

    def recent(self, now):
        return sum(n for t, n in tuple(self.seconds) if int(now)-t < 10)


class WarningMonitor:
    def __init__(self, rate, block):
        self.rate = rate
        self.block = block
        self.streams = [None, None]
        self.reconnecting = ''
        self.names = ['off', 'off']
        self.reset()

    def reset(self):
        self.start = time.monotonic()
        self.stats = (StreamStats(), StreamStats())
        self.refresh = 0
        self.vitals = ""
        self.next_vitals = 0
        self.loads = [0., 0.]
        self.peaks = [0., 0.]

    def attach(self, sd, mic, output):
        self.streams = [mic, output]
        for i, stream in enumerate(self.streams):
            if stream is not None:
                try:
                    name = sd.query_devices(stream.device)['name']
                    self.names[i] = ''.join(c for c in str(name) if c.isprintable())
                except (ValueError, KeyError, AttributeError, OSError, TypeError, IndexError, sd.PortAudioError):
                    self.names[i] = 'unavailable'

    def __iter__(self):
        return iter((self.stats[0].total, self.stats[1].total))

    def record(self, direction, status):
        self.stats[direction].record(status, time.monotonic())

    def sample_load(self, now):
        if now >= self.refresh:
            self.refresh = now + .5
            for i, stream in enumerate(self.streams):
                if stream is not None:
                    self.loads[i] = float(stream.cpu_load)
                    self.peaks[i] = max(self.loads[i], self.peaks[i])

    def lines(self, now=None):
        now = time.monotonic() if now is None else now
        self.sample_load(now)
        if now >= self.next_vitals:
            from performance import vitals
            self.vitals = vitals()
            self.next_vitals = now+3
        a, b = self.stats
        lines = [
            f'{self.rate} Hz | {self.block} frames ({1000*self.block/self.rate:.2f} ms) | {now-self.start:.1f}s elapsed',
            'Stream     Warnings   ~10s    Load / peak    Latency',
        ]
        for i, label in enumerate(('Input', 'Output')):
            stream = self.streams[i]
            stat = self.stats[i]
            if stream is None:
                state = 'off' if self.names[i] == 'off' else 'app audio (PortAudio stats unavailable)'
                if label.lower() in self.reconnecting:
                    state = 'reconnecting'
                lines.append(f'{label:<10} {state}')
            else:
                lines.append(f'{label:<10} {stat.total:8} {stat.recent(now):6}   '
                             f'{self.loads[i]:5.0%} / {self.peaks[i]:4.0%}    {stream.latency*1000:6.1f} ms')
        counts = [x+y for x, y in zip(a.counts, b.counts)]
        lines.extend([
            f'Input overflow {counts[0]}  |  underflow {counts[1]}',
            f'Output underflow {counts[2]}  |  overflow {counts[3]}',
            f'Other {a.unknown+b.unknown}  |  Priming (info) {a.priming+b.priming}',
            'In   ' + self.names[0], 'Out  ' + self.names[1],
        ])
        if self.vitals:
            lines.append(self.vitals)
        events = [(t, side, flags) for side, stat in zip(('IN', 'OUT'), (a,b))
                  for t, flags in tuple(stat.events)]
        if events:
            lines.append('Recent warnings (newest first)')
            for t, side, flags in sorted(events, reverse=True)[:32]:
                text = ', '.join(LABELS[i] for i in flags) or 'other status'
                lines.append(f'{max(0, now-t):6.1f}s ago  {side:3}  {text}')
        else:
            lines.append('No audio warnings since start or reset.')
        return lines

    def export(self, folder=None):
        folder = Path.home() / 'Sampi' if folder is None else Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        path = folder / f'warnings-{stamp}.txt'
        with path.open('x', encoding='utf-8') as report:
            print('Sampi audio warnings', *self.lines(), sep='\n', file=report)
        return path
