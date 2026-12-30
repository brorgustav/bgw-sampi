"""Learn a conservative next-launch buffer from actual stream deadlines."""
from collections import deque
import json
import time
import audio_settings

SIZES = (64, 128, 256, 512, 1024, 2048)
CACHE = 'buffer-calibration.json'
WINDOW = 10
HISTORY = 180


def identify(sd, args, resolvers):
    """Return a cache key and whether only output can be measured at launch."""
    devices = []
    waiting = False
    for side in ('input', 'output'):
        if side == 'input' and (args.play_only or (args.virtual_input and not args.mixed_input)):
            devices.append('apps' if args.virtual_input else 'off')
            continue
        try:
            device = resolvers[side]() if side in resolvers else getattr(args, side)
            info = sd.query_devices(device, side)
            devices.append([audio_settings.device_name(info['name']), info.get('hostapi')])
        except FileNotFoundError:
            if side != 'input' or side not in resolvers:
                return None
            # A missing microphone needn't disable learning for a working DAC.
            # Never reuse these measurements for a full-duplex launch.
            waiting = True
            devices.append(['waiting for mic', audio_settings.device_name(audio_settings.read('input', ''))])
        except (sd.PortAudioError, OSError, ValueError, LookupError, TypeError):
            return None
    key = json.dumps([devices, args.rate, args.in_channels, args.out_channels,
                      args.mixed_input, args.audio_latency, args.block, args.voices])
    return key, waiting


def read():
    try:
        table = json.loads(audio_settings.read(CACHE, '{}'))
        if isinstance(table, dict):
            return {k:v for k,v in table.items() if type(v) is int and v in SIZES}
    except (OSError, ValueError):
        pass
    return {}


class Calibration:
    """Compare complete windows and discard startup noise and stream changes."""
    def __init__(self, key, base, *, waiting_for_mic=False):
        self.key = key
        self.waiting_for_mic = waiting_for_mic
        self.block = max(base, read().get(key, base))
        self.start = None
        self.done = False
        self.strikes = 0
        self.output_gaps = deque(maxlen=HISTORY // WINDOW)

    def poll(self, monitor):
        if self.done:
            return
        if self.waiting_for_mic and monitor.streams[0] is not None:
            self.done = True
            monitor.calibration = 'Auto buffer: mic connected, recheck on next launch'
            return
        now = time.monotonic()
        if self.start is not None and now < self.start + WINDOW:
            return
        stats = monitor.stats[1:] if self.waiting_for_mic else monitor.stats
        counts = [(s.callbacks, s.over_budget, s.counts[0]+s.counts[2]) for s in stats]
        identity = (monitor.start, tuple(s.last_stream for s in stats), tuple(monitor.losses))
        retry = monitor.reconnecting
        if self.waiting_for_mic and retry == 'input':
            retry = ''
        if self.start is None or identity != self.identity or retry or now - self.start >= 2 * WINDOW:
            self.strikes = 0
            self.output_gaps.clear()
            monitor.calibration = ('Auto buffer: watching output while mic is offline'
                                   if self.waiting_for_mic else 'Auto buffer: observing stream timing')
        else:
            stressed = False
            for (calls, late, lost), (prev, slow, gaps) in zip(counts, self.counts):
                n = calls-prev
                if n >= 64 and (lost-gaps >= 3 or (late-slow >= 3 and late-slow >= .02*n)):
                    stressed = True
            self.strikes = self.strikes+1 if stressed else 0
            # Spaced-out output underruns can be audible even when most
            # callbacks run quickly. Ignore a single burst and isolated blips.
            calls, _, gaps = counts[-1]
            prev, _, old = self.counts[-1]
            while self.output_gaps and self.output_gaps[0][0] <= now - HISTORY:
                self.output_gaps.popleft()
            if calls-prev >= 64 and gaps > old:
                self.output_gaps.append((now, gaps-old))
            recurring = len(self.output_gaps) >= 3 and sum(n for _, n in self.output_gaps) >= 6
            if self.strikes >= 2 or recurring:
                self.done = True
                target = next((n for n in SIZES if n > self.block), None)
                if target is None:
                    monitor.calibration = 'Auto buffer: at limit. Check devices and load.'
                else:
                    table = read()
                    table.pop(self.key, None)
                    table[self.key] = target
                    try:
                        audio_settings.save(CACHE, json.dumps(dict(list(table.items())[-16:])))
                        monitor.calibration = f'Auto buffer: {target} frames on next launch'
                    except OSError as error:
                        monitor.calibration = f'Auto buffer save failed: {error}'
        self.start, self.identity, self.counts = now, identity, counts
