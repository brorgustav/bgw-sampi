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
        self.callbacks = self.exceptions = 0
        self.last_error = ''
        self.durations = deque(maxlen=1024)
        self.elapsed = 0.
        self.longest = 0.
        self.longest_frames = 0
        self.over_budget = self.waiting_over_budget = 0
        self.last_stream = self.last_start = None
        self.last_period = self.max_gap = self.longest_cpu = 0.
        self.late_intervals = 0
        self.counts = [0] * len(FLAGS)
        self.priming = 0
        self.unknown = 0
        self.events = deque(maxlen=32)
        self.seconds = deque(maxlen=11)

    def timed(self, elapsed, frames, rate, *, start=None, cpu=0., stream=None):
        if start is not None and frames:
            if self.last_stream is stream and self.last_start is not None:
                gap = start - self.last_start
                self.max_gap = max(self.max_gap, gap)
                if gap > 1.5 * self.last_period:
                    self.late_intervals += 1
            self.last_stream = stream
            self.last_start = start
            self.last_period = frames / rate
        self.callbacks += 1
        self.elapsed += elapsed
        self.durations.append(elapsed)
        if elapsed > self.longest:
            self.longest = elapsed
            self.longest_cpu = cpu
            self.longest_frames = frames
        if frames and elapsed * rate > frames:
            self.over_budget += 1
            if start is not None and cpu < elapsed * .4:
                self.waiting_over_budget += 1

    def timing_line(self, label):
        # Copy under the GIL, then sort only in the reporting thread.
        recent = tuple(self.durations)
        if not recent:
            return f'{label} timing unavailable'
        ordered = sorted(recent)
        p95 = ordered[(95*len(ordered)-1)//100]
        p99 = ordered[(99*len(ordered)-1)//100]
        return (f'{label} ms now {recent[-1]*1000:.3f} avg {1000*self.elapsed/self.callbacks:.3f}'
                f' p95 {1000*p95:.3f} p99 {1000*p99:.3f}')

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
        self.losses = [0, 0]
        self.restored = [0, 0]
        self.zero_frames = self.silent_runs = 0
        self.dropouts = deque(maxlen=32)
        self.recovery = deque(maxlen=32)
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
        now = time.monotonic()
        stats = self.stats[direction]
        stats.record(status, now)
        bank = getattr(self, 'bank', None)
        if direction and getattr(status, 'output_underflow', False) and bank is not None:
            self.dropouts.append((now-self.start, bank.control_slot+1, bank.trigger_count,
                                  bank.rejected, len(bank.voices), bank.bus.fx.reverb,
                                  stats.durations[-1] if stats.durations else 0))

    def observe_output(self, frames, peak):
        bank = getattr(self, 'bank', None)
        if peak or bank is None or not bank.active_voices:
            self.zero_frames = 0
            return
        self.zero_frames += frames
        if self.zero_frames-frames < self.rate <= self.zero_frames:
            self.silent_runs += 1

    def transition(self, idx, state, detail=''):
        if state == 'lost':
            self.losses[idx] += 1
        elif state == 'restored':
            self.restored[idx] += 1
        self.recovery.append((time.monotonic(), idx, state, detail))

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
        summary = []
        if a.counts[0]:
            summary.append('Input losing audio')
        if b.counts[2]:
            summary.append('Output playback gaps')
        lines = [
            ' | '.join(summary) if summary else 'Audio: no reported gaps',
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
        lines.extend([
            f'Active voices with zero output for 1s: {self.silent_runs}',
            f'Worst callback ms  In {a.longest*1000:.3f}  Out {b.longest*1000:.3f}',
            f'Over budget In {a.over_budget}/{a.callbacks}  Out {b.over_budget}/{b.callbacks}',
            f'Recovered/lost In {self.restored[0]}/{self.losses[0]}  Out {self.restored[1]}/{self.losses[1]}',
        ])
        counts = [x+y for x, y in zip(a.counts, b.counts)]
        lines.extend([
            f'Input overflow {counts[0]}  |  underflow {counts[1]}',
            f'Output underflow {counts[2]}  |  overflow {counts[3]}',
            f'Other {a.unknown+b.unknown}  |  Priming (info) {a.priming+b.priming}',
            'In   ' + self.names[0], 'Out  ' + self.names[1],
        ])
        lines.extend([b.timing_line('Out'), a.timing_line('In'),
                      f'Callback errors In {a.exceptions} {a.last_error} Out {b.exceptions} {b.last_error}'])
        bank = getattr(self, 'bank', None)
        if bank is not None:
            total, rejected = bank.trigger_count, bank.rejected
            lines.extend([
                f'Direct pad events {total} | rejected {rejected} | active voices {bank.active_voices}',
                f'Muted/solo-suppressed {bank.inaudible_triggers} | loop stops {bank.loop_stop_events}',
                f'Pad level zero {bank.zero_level_triggers} | Key Mode voice steals {bank.key_voice_steals}',
                f'Session max ms lock wait {bank.max_wait*1000:.3f} FX {bank.max_fx*1000:.3f}',
            ])
        if self.vitals:
            lines.append(self.vitals)
        for label, stat in (('In', a), ('Out', b)):
            if stat.last_start is not None:
                lines.append(f'{label} max gap {stat.max_gap*1000:.1f} ms | >1.5 blocks {stat.late_intervals}')
                lines.append(f'{label} worst {stat.longest_frames} frames | CPU {stat.longest_cpu*1000:.2f} ms'
                             f' | late/wait {stat.waiting_over_budget}')
        notes = self.advice()
        if notes:
            lines.append('Suggested checks')
            lines.extend(notes)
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

    def advice(self):
        """Describe observed warning counts without attributing a root cause."""
        incoming, outgoing = self.stats
        notes = []
        if incoming.counts[0]:
            notes.append('Input overflow: check the microphone, USB connection and system load.')
        if outgoing.counts[2]:
            notes.append('Output gaps: compare high audio latency or a larger buffer.')
        if incoming.counts[0] and outgoing.counts[2] and all(self.streams):
            notes.append('Compare playback-only to check whether capture contributes.')
        if any(stat.waiting_over_budget for stat in self.stats):
            notes.append('A long callback spent much of its time waiting or descheduled.')
        return notes

    def report(self):
        from hardware import model
        lines = ['Sampi audio warnings', model(), *self.lines()]
        for stamp, pad, hits, rejected, voices, reverb, elapsed in tuple(self.dropouts):
            lines.append(f'Dropout {stamp:.3f}s pad {pad} triggers {hits} rejected {rejected} '
                         f'pitched voices {voices} reverb {reverb}% prior callback {elapsed*1000:.2f}ms')
        if self.recovery:
            lines.append('Stream recovery history (seconds since reset)')
            for stamp, idx, state, detail in self.recovery:
                side = ('input','output')[idx]
                lines.append(f'{stamp-self.start:.2f}s {side} {state} {detail}'.rstrip())
        return lines

    def export(self, folder=None):
        return write_report(self.report(), folder)


def write_report(lines, folder=None):
    folder = Path.home() / 'Sampi' if folder is None else Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    path = folder / f'warnings-{stamp}.txt'
    with path.open('x', encoding='utf-8') as report:
        print(*lines, sep='\n', file=report)
    return path


class SessionReport:
    """Snapshot on the control thread, write on a worker, never stop playback."""
    def __init__(self, monitor, folder=None):
        from concurrent.futures import ThreadPoolExecutor
        self.monitor = monitor
        self.folder = folder
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi report')
        self.last_capture = -60
        self.pending = None
        self.error = None

    def poll(self):
        now = time.monotonic()
        self.monitor.sample_load(now)
        events = self.monitor.dropouts
        event = events[-1][0] if events else None
        capture = event is not None and event >= self.last_capture+60
        if capture and self.pending and self.pending.done():
            self.pending = None
        if self.pending is None and not self.error and (capture or now-self.monitor.start >= 1800):
            if capture:
                self.last_capture = event
            try:
                self.pending = self.worker.submit(write_report, self.monitor.report(), self.folder)
            except (OSError, RuntimeError, ValueError) as error:
                self.error = error

    def close(self):
        import sys
        self.worker.shutdown(wait=True)
        try:
            if self.pending and not self.pending.exception():
                path = self.pending.result()
            else:
                path = self.monitor.export(self.folder)
            print('Audio report saved', path, file=sys.stderr)
        except (OSError, RuntimeError, ValueError) as error:
            print('Audio report failed', error, file=sys.stderr)
