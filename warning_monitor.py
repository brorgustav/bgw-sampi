"""Bounded PortAudio telemetry. Only the UI formats messages or writes files."""
from collections import deque
from datetime import datetime
from pathlib import Path
import time
from sound_layers import B_OFFSET, has_level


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
        self.last_cpu = self.last_gap = 0.
        self.late_intervals = 0
        self.counts = [0] * len(FLAGS)
        self.priming = 0
        self.unknown = 0
        self.events = deque(maxlen=32)
        self.seconds = deque(maxlen=11)

    def timed(self, elapsed, frames, rate, *, start=None, cpu=0., stream=None):
        self.last_cpu = cpu
        self.last_gap = 0.
        if start is not None and frames:
            if self.last_stream is stream and self.last_start is not None:
                gap = self.last_gap = start - self.last_start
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


def pad_numbers(mask):
    return ','.join(str(i+1) for i in range(mask.bit_length()) if mask & (1 << i)) or 'none'


def render_status(bank):
    # Hold local references. A load can replace the arrays between callback
    # entry and render, and input warnings can see unfolded B bits mid-render.
    levels, lengths, balances = bank.levels, bank.lengths, bank.pad_balances
    size = min(len(levels), len(lengths))
    count = min(bank.slot_count, size, B_OFFSET)
    paired = bank.has_b and size >= B_OFFSET + count
    rendered = bank.rendered_pads & ((1 << count) - 1)
    rests = bank.grid_rests & rendered
    muted = zero = 0
    mask = rendered
    while mask:
        bit = mask & -mask
        mask ^= bit
        slot = bit.bit_length()-1
        if not bank.audible(slot):
            muted |= bit
        elif not has_level(slot, levels, lengths, balances, paired):
            zero |= bit
    return rendered, rests, muted, zero


def queue_totals(bank):
    router = getattr(bank, 'inputs', None)
    if not router:
        return (0, 0, 0, 0)
    mix, listen = router.mix.stats, router.listen.stats
    return mix.dropped, mix.missing, listen.dropped, listen.missing


class WarningMonitor:
    def __init__(self, rate, block):
        self.rate = rate
        self.block = block
        self.streams = [None, None]
        self.reconnecting = ''
        self.speaker_issue = None
        self.names = ['off', 'off']
        self.mixer = None
        self.calibration = self.last_report = ''
        self.reset()

    def reset(self):
        self.start = time.monotonic()
        self.stats = (StreamStats(), StreamStats())
        self.losses = [0, 0]
        self.restored = [0, 0]
        self.zero_frames = self.silent_runs = 0
        self.expected_frames = self.trace_frames = 0
        self.queue_base = queue_totals(getattr(self, 'bank', None))
        self.timeline = deque(maxlen=32)
        self.incident_window = ()
        self.capture_until = None
        self.dropouts = deque(maxlen=32)
        self.recovery = deque(maxlen=32)
        self.refresh = 0
        self.vitals = ""
        self.next_vitals = 0
        self.loads = [0., 0.]
        self.peaks = [0., 0.]

    def attach(self, sd, mic, output):
        self.attach_stream(sd, 0, mic)
        self.attach_stream(sd, 1, output)

    def attach_stream(self, sd, index, stream):
        self.streams[index] = stream
        if stream is None:
            self.names[index] = 'off'
            return
        try:
            name = sd.query_devices(stream.device)['name']
            self.names[index] = ''.join(c for c in str(name) if c.isprintable())
        except (ValueError, KeyError, AttributeError, OSError, TypeError, IndexError, sd.PortAudioError):
            self.names[index] = 'unavailable'

    def __iter__(self):
        return iter((self.stats[0].total, self.stats[1].total))

    def output_detail(self, *, metered=False):
        """Explain the latest output flag on the control thread, even without a report."""
        events = self.stats[1].events
        if not events:
            return ''
        when, flags = events[-1]
        label = ', '.join(LABELS[i] for i in flags) or 'other output status'
        if 2 not in flags:
            return label
        for event in reversed(tuple(self.dropouts)):
            stamp, side, *_context, elapsed, reason, gap, cpu, budget, extra = event
            if side == 1 and reason == 'underflow' and stamp == when - self.start and budget:
                # The meter belongs to the completed block, before the gap.
                # A headless launch without a screen or report can skip it.
                level = ''
                if metered and extra:
                    *_state, peak, _master, _queues = extra
                    level = f' | prior PCM peak {peak}/32768'
                return (f'{label} | interval {gap*1000:.2f} ms | prior callback {elapsed*1000:.2f} ms'
                        f' (CPU {cpu*1000:.2f} ms) | deadline {budget*1000:.2f} ms{level}')
        return label

    def record(self, direction, status):
        now = time.monotonic()
        stats = self.stats[direction]
        stats.record(status, now)
        if getattr(status, 'input_overflow', False) or getattr(status, 'output_underflow', False):
            self.incident(direction, 'overflow' if not direction else 'underflow', now)

    def incident(self, direction, reason, now=None):
        # A bounded, in-memory marker only. Snapshot and disk work happen later.
        bank = getattr(self, 'bank', None)
        stats = self.stats[direction]
        context = (bank.control_slot+1, bank.trigger_count, bank.rejected, bank.key_group.count,
                   bank.bus.fx.reverb) if bank is not None else (0, 0, 0, 0, 0)
        when = time.monotonic() if now is None else now
        gap = (when-stats.last_start if reason in ('underflow', 'overflow')
               and stats.last_start is not None else stats.last_gap)
        extra = None
        if bank is not None:
            slot, pads = bank.edit_slot, bank.pads
            pitch = pads[slot].pitch if 0 <= slot < len(pads) else 0
            extra = (*render_status(bank), bank.clock, bank.cycle,
                     bank.last_source, pitch, bank.out_peak,
                     getattr(getattr(bank, 'output_gain', None), 'level', 100),
                     queue_totals(bank))
        # Keep recording a little after the latest event. Freeze just one
        # window when the burst ends, regardless of the number of flags.
        self.capture_until = when + 1.
        self.dropouts.append((when-self.start, direction, *context,
                              stats.durations[-1] if stats.durations else 0, reason,
                              gap, stats.last_cpu, stats.last_period, extra))

    def observe_output(self, frames, peak):
        bank = getattr(self, 'bank', None)
        if bank is None:
            return
        self.trace_frames += frames
        if self.trace_frames >= self.rate // 10:
            self.trace_frames = 0
            now = time.monotonic()
            self.timeline.append((now-self.start, bank.rendered_pads, bank.grid_rests,
                                  bank.trigger_count, peak, bank.clock, bank.cycle))
            until = self.capture_until
            if until is not None and now >= until:
                self.incident_window = tuple(self.timeline)
                if self.capture_until == until:
                    self.capture_until = None
        if peak or not bank.active_voices:
            self.zero_frames = 0
            return
        rendered, rests, muted, zero = render_status(bank)
        if (not getattr(getattr(bank, 'output_gain', None), 'level', 100)
                or (rendered and not rendered & ~(muted | zero | rests))):
            self.expected_frames += frames
            self.zero_frames = 0
            return
        self.zero_frames += frames
        if self.zero_frames-frames < self.rate <= self.zero_frames:
            self.silent_runs += 1
            self.incident(1,'zero output with active voices (may be intentional)')

    def diagnostics(self, bank, now):
        result = []
        _, rests, muted, zero = render_status(bank)
        gain = getattr(getattr(bank, 'output_gain', None), 'level', 100)
        for label, mask in (('Grid wait', rests), ('Muted or solo excluded', muted),
                            ('Pad level zero', zero)):
            if mask:
                result.append(f'{label} | pads {pad_numbers(mask)}')
        if self.expected_frames:
            result.append(f'Intentional silence {self.expected_frames/self.rate:.2f}s (grid, mute or zero level)')
        result.append('Out  ' + self.names[1])
        result.append(f'Output buffer peak {bank.out_peak} | master {gain}%')
        if link := getattr(getattr(bank, 'output_gain', None), 'link_status', ''):
            result.append('Master volume: ' + link)
        if reduction := bank.gain_label(now=now):
            result.append(f'Automatic gain reduction | {reduction}')
        if self.speaker_issue:
            result.append(self.speaker_issue.message)
        elif self.reconnecting:
            result.append('Reconnecting ' + self.reconnecting)
        if self.mixer and self.streams[1] is not None:
            result.append(self.mixer.line(self.names[1], now))
        if not gain:
            result.append('Master muted')
        elif bank.out_peak:
            result.append('Meter active but silent? Check output device and hardware volume.')
        router = getattr(bank, 'inputs', None)
        if router:
            import input_modes
            result.append('Capture ' + input_modes.label(router.mode) + ' | monitor ' + router.monitor_label)
            if router.error:
                result.append('Virtual input offline | ' + router.error)
            elif router.stale:
                result.append('Virtual input waiting for PCM | O then Enter retries')
            totals = queue_totals(bank)
            for name, pos, q in (('Mix', 0, router.mix), ('Monitor', 2, router.listen)):
                lost = totals[pos] - self.queue_base[pos]
                missing = totals[pos+1] - self.queue_base[pos+1]
                row = f'{name} frames | dropped {lost} | zero-filled {missing}'
                if (lost or missing) and q.stats.last_gap is not None:
                    row += f' | last gap {max(0, now-q.stats.last_gap):.1f}s ago'
                result.append(row)
        return result

    def transition(self, idx, state, detail=''):
        if state == 'lost':
            self.losses[idx] += 1
            self.incident(idx,'stream lost')
        elif state == 'restored':
            self.restored[idx] += 1
        self.recovery.append((time.monotonic(), idx, state, detail))

    def sample_load(self, now):
        if now >= self.refresh:
            self.refresh = now + .5
            for i, stream in enumerate(self.streams):
                if stream is not None:
                    try:
                        self.loads[i] = float(stream.cpu_load)
                    except (OSError,ValueError,RuntimeError,AttributeError):
                        continue
                    self.peaks[i] = max(self.loads[i], self.peaks[i])

    def sample_vitals(self, now):
        if now >= self.next_vitals:
            from performance import vitals
            self.next_vitals = now+3
            self.vitals = vitals()

    def lines(self, now=None):
        now = time.monotonic() if now is None else now
        self.sample_load(now)
        self.sample_vitals(now)
        a, b = self.stats
        summary = []
        if a.counts[0]:
            summary.append('Input losing audio')
        if b.counts[2]:
            summary.append('Output playback gaps')
        bank = getattr(self, 'bank', None)
        if queue_totals(bank) != self.queue_base:
            summary.append('Mix or monitor gaps')
        if self.silent_runs:
            summary.append('Unexpected silence')
        router = getattr(bank, 'inputs', None)
        if router and (router.error or bank.input_offline):
            summary.append('Input offline')
        elif router and router.stale:
            summary.append('Waiting for virtual PCM')
        if self.speaker_issue:
            summary.append(self.speaker_issue.title + ' / ' + self.speaker_issue.hint)
        elif self.reconnecting:
            summary.append('Reconnecting ' + self.reconnecting)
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
        counts = [x+y for x, y in zip(a.counts, b.counts)]
        lines.extend([f'Input overflow {counts[0]}  |  underflow {counts[1]}',
                      f'Output underflow {counts[2]}  |  overflow {counts[3]}'])
        if bank is not None:
            lines.extend(self.diagnostics(bank, now))
        else:
            lines.append('Out  ' + self.names[1])
        lines.extend([
            f'Unexplained zero output for 1s: {self.silent_runs}',
            f'Worst callback ms  In {a.longest*1000:.3f}  Out {b.longest*1000:.3f}',
            f'Over budget In {a.over_budget}/{a.callbacks}  Out {b.over_budget}/{b.callbacks}',
            f'Recovered/lost In {self.restored[0]}/{self.losses[0]}  Out {self.restored[1]}/{self.losses[1]}',
        ])
        lines.extend([
            f'Other {a.unknown+b.unknown}  |  Priming (info) {a.priming+b.priming}',
            'In   ' + self.names[0],
        ])
        lines.extend([b.timing_line('Out'), a.timing_line('In'),
                      f'Callback errors In {a.exceptions} {a.last_error} Out {b.exceptions} {b.last_error}'])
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
        if getattr(bank, 'power', None):
            lines.extend(bank.power.reading.lines)
        for label, stat in (('In', a), ('Out', b)):
            if stat.last_start is not None:
                lines.append(f'{label} max gap {stat.max_gap*1000:.1f} ms | >1.5 blocks {stat.late_intervals}')
                lines.append(f'{label} worst {stat.longest_frames} frames | CPU {stat.longest_cpu*1000:.2f} ms'
                             f' | late/wait {stat.waiting_over_budget}')
        lines.extend(text for text in (self.calibration, self.last_report) if text)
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
        elif not summary:
            lines.append('No audio warnings since start or reset.')
        else:
            lines.append('No recent PortAudio flags.')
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
        for event in tuple(self.dropouts):
            stamp, side, pad, hits, rejected, voices, reverb, elapsed, reason, gap, cpu, budget, extra = event
            direction = 'out' if side else 'in'
            lines.append(f'Dropout {stamp:.3f}s {direction} {reason} | pad {pad} triggers {hits} rejected {rejected} '
                         f'pitched voices {voices} reverb {reverb}% prior callback {elapsed*1000:.2f}ms')
            lines.append(f'  Interval {gap*1000:.2f} ms | prior CPU {cpu*1000:.2f} ms | deadline {budget*1000:.2f} ms')
            if extra:
                active, rests, muted, zero, clock, cycle, source, pitch, peak, gain, queues = extra
                source = ''.join(c for c in source if c.isprintable())[:72] or 'unknown'
                lines.append(f'  Pads {pad_numbers(active)} | grid {pad_numbers(rests)} | muted {pad_numbers(muted)} '
                             f'| zero level {pad_numbers(zero)} | phase {clock % (cycle or 1)}/{cycle}')
                lines.append(f'  Last trigger {source} | selected pitch {pitch:+} st | peak {peak} | master {gain}% '
                             f'| session dropped/zero-filled frames Mix {queues[0]}/{queues[1]} Monitor {queues[2]}/{queues[3]}')
        recent = tuple(self.timeline)
        for label, window in (('Incident', self.incident_window), ('Recent', recent)):
            if not window or (label == 'Incident' and window == recent):
                continue
            lines.append(label + ' output snapshots (seconds since reset)')
            for stamp, active, rests, hits, peak, clock, cycle in window:
                lines.append(f'{stamp:.3f}s pads {pad_numbers(active)} | grid {pad_numbers(rests)} '
                             f'| triggers {hits} | peak {peak} | phase {clock % (cycle or 1)}/{cycle}')
        if self.recovery:
            lines.append('Stream recovery history (seconds since reset)')
            for stamp, idx, state, detail in self.recovery:
                side = ('input','output')[idx]
                lines.append(f'{stamp-self.start:.2f}s {side} {state} {detail}'.rstrip())
        return lines

    def export(self, folder=None):
        return write_report(self.report(), folder)


def write_report(lines, folder=None, prefix='warnings'):
    folder = Path.home() / 'Sampi' if folder is None else Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    path = folder / f'{prefix}-{stamp}.txt'
    with path.open('x', encoding='utf-8') as report:
        print(*lines, sep='\n', file=report)
    return path


def write_dropout(lines, folder=None):
    path = write_report(lines, folder, 'dropout')
    # Prune only this writer's timestamped files. Never remove manual reports.
    import re
    reports = sorted(p for p in path.parent.glob('dropout-*.txt')
                     if re.fullmatch(r'dropout-[0-9]{8}-[0-9]{6}-[0-9]{6}[.]txt', p.name))
    for old in reports[:-8]:
        old.unlink(missing_ok=True)
    return path


class SessionReport:
    """Snapshot on the control thread, write on a worker, never stop playback."""
    def __init__(self, monitor, folder=None, *, session=True, capture=False):
        from concurrent.futures import ThreadPoolExecutor
        self.monitor = monitor
        self.folder = folder
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi report')
        self.session = session
        self.capture = capture
        self.last_capture = float('-inf')
        self.pending = self.incident = None
        self.error = None

    def _finish(self):
        if self.incident and self.incident.done():
            try:
                self.monitor.last_report = 'Saved ' + self.incident.result().name
            except (OSError, RuntimeError, ValueError) as error:
                self.monitor.last_report = f'Dropout report failed: {error}'
            self.incident = None

    def poll(self):
        now = time.monotonic()
        m = self.monitor
        m.sample_load(now)
        self._finish()
        events = m.dropouts
        # The older session option also captures output dropouts.
        if events and not self.incident and now >= self.last_capture+60:
            event = next((e for e in reversed(tuple(events)) if self.capture or e[1]), None)
            if event and m.start+event[0] >= self.last_capture+60:
                self.last_capture = now
                try:
                    self.incident = self.worker.submit(write_dropout, m.report(), self.folder)
                except (OSError, RuntimeError, ValueError) as error:
                    m.last_report = f'Dropout report failed: {error}'
        if self.session and self.pending is None and not self.error and now-m.start >= 1800:
            try:
                self.pending = self.worker.submit(write_report, m.report(), self.folder)
            except (OSError, RuntimeError, ValueError) as error:
                self.error = error

    def close(self):
        import sys
        self.poll()
        self.worker.shutdown(wait=True)
        self._finish()
        if self.monitor.last_report:
            print(self.monitor.last_report, file=sys.stderr)
        if not self.session:
            return
        try:
            if self.pending and not self.pending.exception():
                path = self.pending.result()
            else:
                path = self.monitor.export(self.folder)
            print('Audio report saved', path, file=sys.stderr)
        except (OSError, RuntimeError, ValueError) as error:
            print('Audio report failed', error, file=sys.stderr)
