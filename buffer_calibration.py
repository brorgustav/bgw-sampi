"""Learn a conservative next-launch buffer from actual stream deadlines."""
import json
import re
import time
import audio_settings

SIZES = (64, 128, 256, 512, 1024, 2048)
CACHE = 'buffer-calibration.json'


def identify(sd, args, resolvers):
    devices = []
    for side in ('input', 'output'):
        if side == 'input' and (args.play_only or (args.virtual_input and not args.mixed_input)):
            devices.append('apps' if args.virtual_input else 'off')
            continue
        try:
            device = resolvers[side]() if side in resolvers else getattr(args, side)
            info = sd.query_devices(device, side)
            devices.append([re.sub(r'[(]hw:[0-9]+,', '(hw:*,', info['name']), info.get('hostapi')])
        except (sd.PortAudioError, OSError, ValueError, LookupError, TypeError):
            return None
    return json.dumps([devices, args.rate, args.in_channels, args.out_channels,
                       args.mixed_input, args.audio_latency, args.block, args.voices])


def read():
    try:
        table = json.loads(audio_settings.read(CACHE, '{}'))
        if isinstance(table, dict):
            return {k:v for k,v in table.items() if type(v) is int and v in SIZES}
    except (OSError, ValueError):
        pass
    return {}


class Calibration:
    """Compare two complete windows, discard startup noise and stream changes."""
    def __init__(self, key, base):
        self.key = key
        self.block = max(base, read().get(key, base))
        self.start = None
        self.done = False
        self.strikes = 0

    def poll(self, monitor):
        if self.done:
            return
        now = time.monotonic()
        if self.start is not None and now < self.start + 10:
            return
        stats = monitor.stats
        counts = [(s.callbacks, s.over_budget, s.counts[0]+s.counts[2]) for s in stats]
        identity = (monitor.start, tuple(s.last_stream for s in stats), tuple(monitor.losses))
        if self.start is None or identity != self.identity or monitor.reconnecting:
            self.strikes = 0
            monitor.calibration = 'Auto buffer: observing stream timing'
        else:
            stressed = False
            for (calls, late, lost), (prev, slow, gaps) in zip(counts, self.counts):
                n = calls-prev
                if n >= 64 and (lost-gaps >= 3 or (late-slow >= 3 and late-slow >= .02*n)):
                    stressed = True
            self.strikes = self.strikes+1 if stressed else 0
            if self.strikes >= 2:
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
