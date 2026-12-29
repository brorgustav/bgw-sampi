"""Resolve startup and optional live master volume on the active ALSA output."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Event, Thread
import time

import audio_settings

PREFERRED = ('Master', 'Speaker', 'Headphone', 'PCM', 'Digital', 'Playback', 'DAC', 'Headphones', 'Line Out')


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
        match = re.search(r'(?:plug)?hw:(?:CARD=)?([\w-]+),', name)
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


def playback_level(state):
    levels = re.findall(r'\bPlayback\s+-?\d+\s+\[(\d+)%\]', state)
    level = max(map(int, levels), default=-1)
    if not 0 <= level <= 100:
        raise ValueError('Cannot read hardware volume')
    return level


def verify_level(state, target):
    """Allow one mixer step of rounding. Some controls silently ignore writes."""
    reported = playback_level(state)
    limits = re.search(r'Limits:\s+Playback\s+(-?\d+)\s+-\s+(-?\d+)', state)
    steps = int(limits[2]) - int(limits[1]) if limits else 100
    tolerance = (100 + steps - 1) // steps if steps > 0 else 0
    if abs(reported - target) > tolerance:
        raise ValueError(f'Mixer returned {reported}% for {target}%')


def startup_level(settings):
    level = settings['alsa_volume']
    if settings['alsa_remember']:
        level = int(audio_settings.read('last-hardware-volume', str(level)))
    if not 0 <= level <= 100:
        raise ValueError('Hardware volume must be 0–100%')
    return level


def remember(card, control):
    try:
        state = mixer(card, 'sget', control)
        audio_settings.save('last-hardware-volume', playback_level(state))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print('ALSA volume:', error, file=sys.stderr)


def start(stack, sd, output, settings):
    if not settings['alsa_start']:
        return
    try:
        name = sd.query_devices(output.device, 'output')['name']
        card, control = resolve(name, settings['alsa_mixer'].strip())
        level = startup_level(settings)
        mixer(card, 'sset', control, 'playback', f'{level}%')
        if settings['alsa_remember']:
            stack.callback(remember, card, control)
    except (OSError, ValueError, subprocess.SubprocessError, sd.PortAudioError) as error:
        print('ALSA volume:', error, file=sys.stderr)


@dataclass
class _Output:
    name: str
    initial: int
    controls: tuple = ()
    applied: int = None
    error: str = ''


class DeviceVolume(audio_settings.OutputLevel):
    """Use the master as a playback mixer target, with a software fallback.

    Only this worker runs amixer. The control loop publishes a fresh output
    on each stream change. A late result for an old card cannot enable bypass
    on its replacement. The audio callback only reads the level and bypass.
    """
    def __init__(self, settings):
        self.settings = settings
        self.wake = Event()
        self.output = None
        self._level = None
        self.startup = settings['alsa_start']
        super().__init__()
        self.worker = Thread(target=self.watch, daemon=True, name='Sampi device volume')

    @property
    def level(self):
        return self._level

    @level.setter
    def level(self, value):
        if self._level != value:
            self._level = value
            self.wake.set()

    @property
    def hardware_active(self):
        output = self.output
        return output is not None and output.applied is not None

    @property
    def link_status(self):
        output = self.output
        if output is None:
            return 'Software (waiting for output)'
        if output.error:
            return 'Software / ' + output.error
        if output.applied is None:
            return 'Software (checking mixer)'
        return 'Device / ' + ' '.join(output.controls)

    def bind(self, name):
        self.output = _Output(name, self.level) if name else None
        self.wake.set()

    def start(self):
        self.worker.start()

    def close(self):
        self.done.set()
        self.wake.set()
        self.worker.join(timeout=3.5)
        if self.hardware_active and self.settings['alsa_start'] and self.settings['alsa_remember']:
            remember(*self.output.controls)

    def sync(self):
        """Apply the newest requested value once, never touch a capture control."""
        output = self.output
        if output is None or output.error or self.done.is_set() or output.applied == self.level:
            return
        try:
            if not output.controls:
                name = output.name
                if name in ('default', 'sysdefault', 'dmix'):
                    from audio_status import pcm_name
                    name = pcm_name(1) or name
                card, control, state = inspect_mixer(name, self.settings['alsa_mixer'].strip())
                current = playback_level(state)
                if self.output is not output or self.done.is_set():
                    return
                output.controls = card, control
                # Never turn up a quiet device just because the default master
                # is 100. An explicit ALSA startup choice supplies the limit.
                limit = startup_level(self.settings) if self.startup else current
                if self.level == output.initial and self.level > limit:
                    # An external sampi-volume command may have arrived during probing.
                    if self.project_active:
                        self.poll_volume()
                        if self.level == output.initial:
                            self.level = limit
                    else:
                        latest = audio_settings.volume()
                        if latest == self.level:
                            audio_settings.save('volume', limit)
                            self.level = limit
                        else:
                            self.level = latest
                if current == self.level:
                    self.startup = False
                    output.applied = current
                    return
            target = self.level
            if self.output is not output or self.done.is_set():
                return
            card, control = output.controls
            state = mixer(card, 'sset', control, 'playback', f'{target}%')
            verify_level(state, target)
            self.startup = False
            output.applied = target
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            output.applied = None
            output.error = ' '.join(str(exc).split())[:100] or 'Mixer unavailable'

    def watch(self):
        # Reuse the normal file watcher for shell changes. A controller wakes
        # it immediately. Coalesce fast CC/encoder bursts to at most 20 writes/s.
        poll = time.monotonic() + .25
        while not self.done.is_set():
            self.wake.wait(max(0, poll - time.monotonic()))
            if self.done.is_set():
                break
            self.wake.clear()
            if time.monotonic() >= poll:
                poll = time.monotonic() + .25
                try:
                    self.poll_volume()
                except (OSError, ValueError):
                    pass
            output = self.output
            if output and not output.error and output.applied != self.level:
                self.sync()
                self.done.wait(.05)
