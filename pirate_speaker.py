"""Own only the Pirate Speaker amplifier enable, outside the audio callbacks."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sys

import audio_settings as settings
import speaker_boot as boot


PIN = 25
ERRORS = (OSError, RuntimeError, ValueError, ImportError, AttributeError)


def request_line():
    """Request BCM 25 exclusively, already LOW. The header chip moves on Pi 5."""
    import gpiod
    from gpiod.line import Direction, Value
    for path in sorted(Path('/dev').glob('gpiochip*')):
        with gpiod.Chip(str(path)) as chip:
            if chip.get_info().label not in ('pinctrl-bcm2835', 'pinctrl-bcm2711', 'pinctrl-rp1'):
                continue
            info = chip.get_line_info(PIN)
            if info.name != 'GPIO25':
                continue
            if info.used:
                raise ValueError(f'line busy ({info.consumer or "another driver"})')
            low = gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE)
            return chip.request_lines(consumer='sampi-pirate-amp', config={PIN: low}), Value
    raise ValueError('Pi header GPIO25 not found')


def pirate_output(name):
    """Require a native HiFiBerry DAC PCM. Never enable on an unknown alias."""
    if not isinstance(name, str) or not name or 'usb' in name.lower():
        return False
    if name in ('default', 'sysdefault', 'dmix'):
        from audio_status import pcm_name
        name = pcm_name(1)
        # ALSA truncates the id. Verify the full driver on that card.
        match = re.fullmatch(r'sndrpihifiberry \(hw:(\d+),\d+\)', name)
        if match:
            try:
                cards = boot.CARDS.read_text(errors='replace')
            except OSError:
                return False
            name = next((line for line in cards.splitlines() if
                         re.match(r'\s*' + match[1] + r'\s+\[sndrpihifiberry\s*\]', line)), '')
            return bool(boot.PATTERNS[boot.PIRATE].search(name))
    return bool(re.search(r'\(hw:\d+,\d+\)', name) and boot.PATTERNS[boot.PIRATE].search(name))


class Amplifier:
    """Hold the line across notes, input retries, and output disconnects."""
    def __init__(self, conflict='', *, boot_muted=False):
        self.line = None
        self.enabled = False
        self.error = ''
        self.conflict = conflict
        self.boot_muted = boot_muted

    def failed(self, reason):
        error = f'Pirate amp GPIO 25: {reason}. Check Hardware > External hardware > Speaker setup.'
        if self.error != error:
            print(error, file=sys.stderr, flush=True)
        self.error = error

    def acquire(self):
        if self.conflict:
            self.failed(self.conflict)
            return
        try:
            self.line, self.values = request_line()
            self.verify(False)
            self.error = ''
        except ERRORS as exc:
            self.failed(exc)

    def verify(self, enabled):
        if self.line.get_value(PIN) != (self.values.ACTIVE if enabled else self.values.INACTIVE):
            raise ValueError('enable level did not match request')

    def before_open(self, sd, device):
        """Block a potentially shared bus when muting failed. USB and HDMI still work."""
        if not self.error:
            return
        if self.line is None and not self.conflict:
            self.acquire()
            if not self.error:
                return
        name = sd.query_devices(device, 'output')['name'].lower()
        if not any(key in name for key in ('usb', 'hdmi', 'bcm2835 headphones')):
            raise FileNotFoundError(self.error)

    def bind(self, name):
        if self.line is None:
            return
        enable = not self.error and pirate_output(name)
        try:
            if enable != self.enabled or self.error:
                self.line.set_value(PIN, self.values.ACTIVE if enable else self.values.INACTIVE)
            self.verify(enable)
            self.enabled = enable
        except ERRORS as exc:
            self.failed(exc)
            # A failed enable or readback must never leave a requested HIGH.
            try:
                self.line.set_value(PIN, self.values.INACTIVE)
                self.verify(False)
                self.enabled = False
            except ERRORS as mute_error:
                self.failed(f'cannot confirm mute ({mute_error})')

    def close(self):
        if self.line is not None:
            try:
                self.bind(None)
            finally:
                self.line.release()
                self.line = None


def configured(profile, pirate_lcd=False):
    """An ordinary Bonnet or an SPI display alone never claims GPIO 25."""
    if settings.safe_mode or not boot.CONFIG.is_file():
        return None
    if not pirate_lcd:
        # Turning off the screen for a session does not remove a fitted HAT.
        try:
            saved = json.loads(settings.read('defaults.json', '{}'))
        except (OSError, ValueError):
            saved = {}
        pirate_lcd = isinstance(saved, dict) and saved.get('pirate_audio') is True
    if not (pirate_lcd or profile == boot.PIRATE or (settings.ROOT / 'audio').is_file()):
        return None
    text = boot.CONFIG.read_text()
    tagged_dac = boot.managed_block(text, boot.RULES[boot.PIRATE][0])
    muted = bool(boot.managed_block(text, boot.MUTE_TAG, boot.MUTE))
    known = profile == boot.PIRATE or tagged_dac or muted
    if not known and pirate_lcd:
        known = profile == settings.BONNET or boot.managed_block(text, *boot.RULES[settings.BONNET])
        if not known and boot.CARDS.is_file():
            cards = boot.CARDS.read_text(errors='replace')
            known = any(pattern.search(cards) for pattern in boot.PATTERNS.values())
    if not known:
        return None
    rules = list(boot.amp_rules(text))
    expected = [boot.AMP] if tagged_dac or profile == boot.PIRATE else []
    if muted:
        expected = [boot.MUTE]
    if (boot.MUTE_TAG in text and not muted) or (rules and rules != expected):
        return Amplifier('conflicting boot pin assignment')
    return Amplifier(boot_muted=muted)


def describe(profile):
    """Report the next launch policy without requesting a GPIO line."""
    amp = configured(profile)
    if not amp:
        return ''
    if amp.conflict:
        return 'Pirate amp GPIO 25: ' + amp.conflict
    if amp.boot_muted:
        return 'Pirate amp: boot mute configured. Follows the active output in Sampi (GPIO 25).'
    if profile == settings.BONNET:
        return 'Pirate amp: runtime mute. Run sampi-audio adafruit-bonnet to add the boot mute.'
    return 'Pirate amp: follows the active output in Sampi (GPIO 25).'


@contextmanager
def output_stream(sd, **options):
    """Give demos and audio checks the same routing as the sampler."""
    amp = configured(settings.read('audio', 'auto'))
    try:
        if amp:
            amp.acquire()
            amp.before_open(sd, options.get('device'))
        with sd.RawOutputStream(**options) as stream:
            if amp:
                amp.bind(sd.query_devices(stream.device, 'output')['name'])
            yield stream
    finally:
        if amp:
            amp.close()
