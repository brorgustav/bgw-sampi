"""One startup percentage, resolved against the actual playback mixer."""
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread

import audio_settings

PREFERRED = ('Master', 'Speaker', 'Headphone', 'PCM', 'Digital', 'Playback', 'DAC')


def mixer(card, *args):
    result = subprocess.run(['amixer', '-c', card, *args], timeout=3,
                            capture_output=True, text=True, errors='replace',
                            env=dict(os.environ, LC_ALL='C'))
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'Mixer unavailable')
    return result.stdout


def inspect_mixer(name, override=''):
    if name == 'sampihdmi':
        card = 'vc4hdmi'
    else:
        match = re.search(r'(?:plug)?hw:([\w-]+),', name)
        if not match:
            raise ValueError('Choose a hardware output in Audio > Output')
        card = match[1]
        if card.isdigit():
            card = Path('/proc/asound', 'card'+card, 'id').read_text().strip()
    available = re.findall(r"^Simple mixer control '(.+)',0$", mixer(card, 'scontrols'), re.M)
    choices = [override] if override else PREFERRED
    for control in choices:
        if control in available:
            state = mixer(card, 'sget', control)
            if re.search(r'Capabilities:.*\bpvolume\b', state):
                return card, control, state
    raise ValueError('No playback volume control found. Use Sampi master volume.')


def resolve(name, override=''):
    return inspect_mixer(name, override)[:2]


def playback_status(name, override=''):
    """Only read the chosen hardware output. Never change its mixer."""
    try:
        card, control, state = inspect_mixer(name, override)
        channels = []
        for line in state.splitlines():
            match = re.search(r'Playback\s+-?\d+\s+\[(\d+)%\]', line)
            if match:
                channels.append(match[1] + '%' + (' muted' if '[off]' in line else ''))
        return f'{card} {control} ' + (' / '.join(channels) or 'level unavailable')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return 'unavailable · ' + ' '.join(str(error).split())[:100]


class MixerProbe:
    """One bounded, read-only lookup at a time, requested by the diagnostics UI."""
    def __init__(self, override=''):
        self.override = override
        self.result = self.worker = None
        self.refresh = 0

    def _read(self, name):
        self.result = name, playback_status(name, self.override)

    def line(self, name, now):
        if not name or name == 'off':
            return 'Hardware mixer unavailable'
        if name != 'sampihdmi' and 'hw:' not in name:
            return 'Hardware mixer unavailable for this output'
        result = self.result
        same = result and result[0] == name
        if (not same or now >= self.refresh) and (not self.worker or not self.worker.is_alive()):
            self.refresh = now + 5
            self.worker = Thread(target=self._read, args=(name,), daemon=True, name='Sampi mixer status')
            self.worker.start()
        return 'Hardware mixer ' + (result[1] if same else 'checking…')


def remember(card, control):
    try:
        state = mixer(card, 'sget', control)
        levels = re.findall(r'Playback \d+ \[(\d+)%\]', state)
        if not levels:
            raise ValueError('Cannot read hardware volume')
        audio_settings.save('last-hardware-volume', max(map(int, levels)))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print('ALSA volume:', error, file=sys.stderr)


def start(stack, sd, output, settings):
    if not settings['alsa_start']:
        return
    try:
        name = sd.query_devices(output.device, 'output')['name']
        card, control = resolve(name, settings['alsa_mixer'].strip())
        level = settings['alsa_volume']
        if settings['alsa_remember']:
            level = int(audio_settings.read('last-hardware-volume', str(level)))
        if not 0 <= level <= 100:
            raise ValueError('Hardware volume must be 0–100%')
        mixer(card, 'sset', control, f'{level}%')
        if settings['alsa_remember']:
            stack.callback(remember, card, control)
    except (OSError, ValueError, subprocess.SubprocessError, sd.PortAudioError) as error:
        print('ALSA volume:', error, file=sys.stderr)
