"""Show the opened route. No device enumeration, probing or callback work."""
import json
from pathlib import Path
import re
import sys
import time

import audio_settings as settings
import speaker_boot
from input_modes import MIXED


def automatic(args, profile):
    """Remember intent before resolving CLI devices, channel counts or rate."""
    flags = set()
    speaker = settings.uses_speaker(profile, args.output)
    for side in ('input', 'output'):
        if (getattr(args, side) is None and not settings.read(side, '')
                and not (side == 'output' and speaker)):
            flags.add(side)
    if args.auto_rate:
        flags.add('rate')
    if args.auto_buffer:
        flags.add('block')
    if not args.in_channels:
        flags.add('mic')
    if not args.out_channels and not speaker:
        flags.add('speakers')
    return flags


def pcm_name(index, proc=Path('/proc')):
    """Resolve an ALSA alias only when this process has one unambiguous PCM."""
    try:
        devices = set()
        for fd in (proc/'self/fd').iterdir():
            try:
                match = re.fullmatch(r'/dev/snd/pcmC(\d+)D(\d+)' + 'cp'[index], str(fd.readlink()))
            except OSError:
                continue
            if match:
                devices.add(match.groups())
        if len(devices) == 1:
            card, device = devices.pop()
            name = (proc/'asound'/('card' + card)/'id').read_text().strip()
            if name:
                return f'{name} (hw:{card},{device})'
    except OSError:
        pass
    return ''


def route(bank, monitor, compact=False):
    """Return just the device and format choices, shared by all status pages."""
    inputs = getattr(bank, 'inputs', None)
    mic, output = getattr(monitor, 'streams', (None, None))
    names = getattr(monitor, 'names', ('off', 'off'))
    mode = getattr(inputs, 'mode', None) or ('Mic' if mic is not None else 'Disabled')
    virtual = mode in ('Apps', 'Bluetooth', *MIXED)
    physical = mode == 'Mic' or mode in MIXED
    auto = getattr(monitor, 'automatic', ())
    aliases = getattr(monitor, 'pcm_names', {})
    def device(index, stream):
        if stream is None:
            return 'Waiting'
        name = names[index]
        if index in aliases:
            return aliases[index] if compact else f'{aliases[index]} via {name}'
        return name

    source = device(0, mic) if physical else 'Off'
    if virtual:
        app = 'Sampi-Input' if not getattr(inputs, 'error', '') else 'Input offline'
        if getattr(inputs, 'error', '') and getattr(inputs, 'auto_retry', False):
            app += ' · Retrying'
        source = source + ' + ' + app if physical else app
    target = device(1, output)
    def mark(key, value):
        if key in auto:
            return str(value) + (' Auto' if compact else ' (Auto)')
        return str(value)

    rate = mark('rate', f'{bank.sample_rate} Hz')
    block = mark('block', f'{monitor.block} fr' if compact else f'{monitor.block} frames')
    if physical:
        source = mark('input', source)
    target = mark('output', target)
    mic_count = mark('mic', settings.stream_channels(mic)) if physical else 'Off'
    out_count = mark('speakers', settings.stream_channels(output))
    if compact:
        rows = [rate, 'Buffer ' + block, 'Input ' + mode, 'In ' + source, 'Out ' + target]
        if physical:
            rows.append('Mic ' + mic_count)
        if virtual:
            rows.append('App capture Mono')
        rows.append('Out ' + out_count)
    else:
        rows = [f'Input mode: {mode}', f'Input: {source}', f'Output: {target}',
                f'Engine: {rate} / {block}']
        if physical:
            rows.append('Mic channels: ' + mic_count)
        if virtual:
            rows.append('App capture: Mono')
        rows.append('Output channels: ' + out_count)
    profile = getattr(monitor, 'audio_profile', '')
    if profile:
        if compact:
            # Leave room for the board on a 16-character display.
            short = {'pirate-dac': 'Pirate', settings.BONNET: 'Bonnet'}
            rows.append('Hardware ' + short.get(profile, profile))
        else:
            rows.append(f'{settings.PRIORITY_LABEL}: {profile}')
    if amp := getattr(monitor, 'pirate_amp', None):
        state = 'On' if amp.enabled else 'Muted'
        if amp.error:
            rows.extend(('Amp unverified', 'Check GPIO 25') if compact else (amp.error,))
        else:
            rows.append('Pirate amp ' + state if compact else 'Pirate speaker (GPIO 25): ' + state)
    perf = getattr(monitor, 'performance', '')
    if perf:
        rows.append(('CPU ' if compact else 'Performance: ') + perf)
    link = getattr(getattr(bank, 'output_gain', None), 'link_status', '')
    if link:
        rows.append(('Vol ' if compact else 'Master volume: ') + link)
    if issue := getattr(monitor, 'speaker_issue', None):
        rows.extend((issue.title, issue.hint) if compact else (issue.message,))
    return rows


def refresh(bank, monitor, save=True):
    """Control loop only. Update on open, recovery or a live input switch."""
    # A running stream never needs a firmware probe. While offline, refresh
    # infrequently so a repair made from a separate SSH session is reflected.
    profile = getattr(monitor, 'speaker_profile', None)
    if profile and monitor.streams[1] is None:
        now = time.monotonic()
        if now >= getattr(monitor, '_speaker_check', 0):
            monitor._speaker_check = now + 8
            monitor.speaker_issue = speaker_boot.diagnose(profile)
    elif getattr(monitor, '_speaker_check', 0):
        monitor._speaker_check = 0
        monitor.speaker_issue = None
    inputs = getattr(bank, 'inputs', None)
    state = (*monitor.streams, *monitor.names, getattr(inputs, 'mode', None),
             bool(getattr(inputs, 'error', '')), getattr(getattr(bank, 'output_gain', None), 'link_status', ''),
             getattr(getattr(monitor, 'pirate_amp', None), 'error', ''))
    if state == getattr(monitor, '_audio_state', None):
        return
    monitor._audio_state = state
    monitor.pcm_names = {}
    for i, name in enumerate(monitor.names):
        if monitor.streams[i] is not None and name in ('default', 'sysdefault', 'sampihdmi', 'dmix'):
            actual = pcm_name(i)
            if actual:
                monitor.pcm_names[i] = actual
    if not save or monitor.streams[1] is None:
        return
    try:
        rows = json.dumps(route(bank, monitor))
        if settings.read('last-audio', '') != rows:
            settings.save('last-audio', rows)
    except OSError as exc:
        print(f'Could not save audio status: {exc}', file=sys.stderr)


def previous():
    """Never claim an old snapshot is live or use it to configure a stream."""
    try:
        rows = json.loads(settings.read('last-audio', '[]'))
        if isinstance(rows, list) and rows and all(isinstance(s, str) for s in rows):
            # Earlier snapshots store the rendered label. Leave the file untouched.
            old = ('Audio profile: ', 'Audio device priority: ')
            rows = [settings.PRIORITY_LABEL + ': ' + row.split(': ', 1)[1] if row.startswith(old) else row
                    for row in rows]
            return ['Last opened by Sampi', *rows]
        older = []
        for side in ('input', 'output'):
            name = settings.read('working-' + side, '')
            if name:
                older.append(f'Last {side}: {name}')
        if older:
            return older
    except (OSError, ValueError):
        pass
    return ['Start Sampi once to see the selected devices and format.']
