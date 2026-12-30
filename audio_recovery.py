"""Reopen stopped PortAudio streams without rebuilding the sampler bank."""
import contextlib
import sys
import time
from audio_settings import device_name
from plug_detect import topology
from concurrent.futures import ThreadPoolExecutor


def transient(error):
    # PortAudio host error, missing device, or temporarily unavailable device.
    return (any(code in error.args for code in (-9999, -9985, -9996))
            or 'Broken pipe' in str(error) or 'Error querying device' in str(error))


class AudioStreams:
    def __init__(self, sd, monitor):
        self.sd = sd
        self.monitor = monitor
        self.monitor.reconnecting = ''
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi audio')
        self.specs = {}
        self.streams = {}
        self.pending = {}
        self.retry = {}
        self.failures = {}
        self.heartbeat = {}
        self.generation = {}
        self.devices = topology()
        self.next_scan = 0
        self.init_failed = False
        self.resolve = {}
        self.first_open = {}
        self.identities = {}
        self.input_changed = None
        self.output_changed = None
        self.amplifier = None

    def _notify_output(self, side, connected):
        if side == 'output':
            identity = self.identities.get(side)
            name = identity[0] if connected and identity else None
            if self.amplifier:
                self.amplifier.bind(name)
            if self.output_changed:
                self.output_changed(name)

    def _open(self, side):
        factory, options = self.specs[side]
        if side == 'output' and self.amplifier:
            self.amplifier.before_open(self.sd, options.get('device'))
        # An absent device could not negotiate channels at launch. Resolve it
        # on the opening thread before the first callback can touch a buffer.
        if side in self.first_open:
            self.first_open[side](options)
        callback = options.get('callback')
        if callback:
            idx = int(side == 'output')
            token = self.generation[side] = object()
            self.heartbeat[side] = time.monotonic()

            def monitored(data, frames, timing, status):
                if self.generation.get(side) is not token:
                    if idx:
                        data[:] = bytes(len(data))
                    return
                stats = self.monitor.stats[idx]
                start = self.heartbeat[side] = time.monotonic()
                cpu = time.thread_time()
                try:
                    return callback(data, frames, timing, status)
                except Exception as exc:
                    stats.exceptions += 1
                    stats.last_error = type(exc).__name__
                    self.monitor.incident(idx,'callback error '+stats.last_error)
                    raise
                finally:
                    used = time.thread_time() - cpu
                    stats.timed(time.monotonic()-start, frames, self.monitor.rate,
                                start=start, cpu=used, stream=token)

            options = dict(options, callback=monitored)
        raw = factory(**options)
        try:
            stream = raw.__enter__()
            self.first_open.pop(side, None)
            # Opening USB hardware can take longer than the watchdog timeout.
            self.heartbeat[side] = time.monotonic()
            return raw, stream
        except BaseException:
            with contextlib.suppress(self.sd.PortAudioError, OSError):
                raw.close()
            raise

    def start(self, side, factory, resolve=None, **options):
        if resolve:
            self.resolve[side] = resolve
        self.specs[side] = factory, options
        for delay in (0, .25, .75, 1.5):
            if delay:
                time.sleep(delay)
            try:
                if resolve:
                    options['device'] = resolve()
                pair = self._open(side)
            except (self.sd.PortAudioError, OSError, ValueError) as exc:
                self.generation.pop(side, None)
                self.monitor.transition(int(side == 'output'), 'open failed', str(exc)[:160])
                if resolve and (isinstance(exc, FileNotFoundError) or
                                (transient(exc) and delay == 1.5)):
                    print(f'Waiting for audio {side}: {exc}', file=sys.stderr)
                    if side == 'input' and self.input_changed:
                        self.input_changed(False)
                    return None
                if not transient(exc) or delay == 1.5:
                    hint = ('Check the USB cable and close other audio apps.' if transient(exc)
                            else 'Check the selected device, sample rate and channel count.')
                    raise SystemExit(f'Cannot open audio {side}. {hint}\n'
                                     'Run sampi-config --setup to test or restore devices.\n'
                                     f'For details, run sampi --devices. Driver reported {exc}') from None
                if delay == 0:
                    print(f'Audio {side} unavailable, retrying...', file=sys.stderr)
                if delay == .25:
                    options['latency'] = 'high'
                    print(f'Trying higher {side} latency for this session.', file=sys.stderr)
            else:
                self.streams[side] = pair
                self._identify(side, pair)
                self._notify_output(side, True)
                return pair[1]

    def _identify(self, side, pair):
        if hasattr(self.sd, 'query_devices'):
            try:
                info = self.sd.query_devices(pair[1].device)
                name = info['name']
                if isinstance(name, str) and name:
                    self.identities[side] = (name, info.get('hostapi'))
            except (self.sd.PortAudioError, AttributeError, LookupError, TypeError, ValueError, OSError):
                pass

    def _replace(self, side, old):
        matched = None
        if old is not None:
            with contextlib.suppress(self.sd.PortAudioError, OSError):
                old[0].close()
        if side in self.resolve and side not in self.identities:
            self.specs[side][1]['device'] = self.resolve[side]()
        elif hasattr(self.sd, 'query_devices'):
            if side not in self.identities:
                raise OSError('Original device unknown. Check audio settings and restart Sampi.')
            name, host = self.identities[side]
            channels = self.specs[side][1].get('channels', 1)
            matches = [(i, d) for i, d in enumerate(self.sd.query_devices())
                       if d.get(f'max_{side}_channels', 0) >= channels
                       and (host is None or d.get('hostapi') == host)
                       and device_name(d.get('name', '')) == device_name(name)]
            if len(matches) != 1:
                raise OSError('Waiting for unique ' + name)
            index, matched = matches[0]
            self.specs[side][1]['device'] = index
        pair = self._open(side)
        if matched is not None:
            # ALSA card numbers can change. Publish the exact match only after
            # opening it, without a second device query in the control loop.
            self.identities[side] = (matched['name'], matched.get('hostapi'))
        return pair

    def refresh_devices(self, now):
        # PortAudio caches the ALSA list at initialization. Never reset it
        # while a worker owns a stream, or for unrelated USB changes.
        if self.pending or now < self.next_scan or len(self.streams) == len(self.specs):
            return
        self.next_scan = now + 1
        current = topology()
        if current is None or current == self.devices:
            return
        if getattr(self.sd, '_initialized', 0) != 1 or not all(
                callable(getattr(self.sd, fn, None)) for fn in ('_initialize','_terminate')):
            return
        if any(side not in self.identities for side in self.streams):
            return
        self.generation.clear()
        for side, (manager, _) in list(self.streams.items()):
            idx = int(side == 'output')
            self.monitor.streams[idx] = None
            self._notify_output(side, False)
            if side == 'input' and self.input_changed:
                self.input_changed(False)
            with contextlib.suppress(self.sd.PortAudioError, OSError):
                manager.close()
            del self.streams[side]
        # If initialization fails, leave a retryable state without calling
        # PortAudio with a terminated library.
        self.sd._terminate()
        try:
            self.sd._initialize()
        except (self.sd.PortAudioError, OSError) as exc:
            self.init_failed = True
            self.monitor.transition(1, 'retry failed', str(exc)[:160])
            return
        self.devices = current
        self.retry.clear()
        self.failures.clear()

    def retry_now(self):
        # The control loop still owns open/close. Never duplicate a pending job
        # or tear down a healthy stream just because a user requested a retry.
        self.next_scan = 0
        for side in self.specs.keys() - self.streams.keys():
            self.retry.pop(side, None)

    def poll(self, allow_refresh=True):
        now = time.monotonic()
        if self.init_failed:
            if now < self.next_scan:
                return
            self.next_scan = now + 2
            try:
                self.sd._initialize()
            except (self.sd.PortAudioError, OSError):
                return
            self.init_failed = False
            self.devices = topology()
            self.retry.clear()
        if allow_refresh:
            self.refresh_devices(now)
            if self.init_failed:
                self.monitor.reconnecting = ', '.join(self.specs)
                return
        for side in self.specs:
            idx = int(side == 'output')
            task = self.pending.get(side)
            if task is not None:
                if not task.done():
                    continue
                del self.pending[side]
                try:
                    pair = task.result()
                except (self.sd.PortAudioError, OSError, ValueError) as exc:
                    self.generation.pop(side, None)
                    self.monitor.transition(idx, 'retry failed', str(exc)[:160])
                    count = self.failures.get(side, 0) + 1
                    self.failures[side] = count
                    self.retry[side] = now + min(8, 2 ** min(count-1, 3))
                    if count == 2 and not isinstance(exc, FileNotFoundError):
                        self.specs[side][1]['latency'] = 'high'
                    continue
                self.streams[side] = pair
                if side not in self.identities:
                    self._identify(side, pair)
                self.monitor.streams[idx] = pair[1]
                if side in self.identities:
                    name = self.identities[side][0]
                    self.monitor.names[idx] = ''.join(c for c in name if c.isprintable())
                if side == 'input' and self.input_changed:
                    self.input_changed(True)
                self._notify_output(side, True)
                self.failures[side] = 0
                self.monitor.transition(idx, 'restored')
            old = self.streams.get(side)
            if old is not None:
                try:
                    spec = self.specs[side][1]
                    limit = max(2., 6 * spec.get('blocksize', 0) / spec.get('samplerate', 48000))
                    active = old[1].active
                    if active and now - self.heartbeat.get(side, now) < limit:
                        continue
                    reason = 'callback stalled' if active else 'inactive'
                except (self.sd.PortAudioError, OSError) as exc:
                    reason = str(exc)[:160]
                self.generation.pop(side, None)
                self.monitor.transition(idx, 'lost', reason)
                del self.streams[side]
                self._notify_output(side, False)
                if side == 'input' and self.input_changed:
                    self.input_changed(False)
                self.monitor.streams[idx] = None
            if now >= self.retry.get(side, 0):
                self.pending[side] = self.worker.submit(self._replace, side, old)
        missing = [side for side in self.specs if side not in self.streams]
        self.monitor.reconnecting = ', '.join(missing)

    def close(self):
        self.worker.shutdown(wait=True)
        if self.amplifier:
            self.amplifier.bind(None)
        self.generation.clear()
        for task in self.pending.values():
            if not task.exception():
                with contextlib.suppress(self.sd.PortAudioError, OSError):
                    task.result()[0].close()
        for manager, _ in self.streams.values():
            with contextlib.suppress(self.sd.PortAudioError, OSError):
                manager.__exit__(None, None, None)
