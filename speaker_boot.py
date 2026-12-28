"""Firmware changes for explicitly installed Sampi speaker boards only."""
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import time

from audio_settings import BONNET, PROFILE_NAMES

CONFIG = Path('/boot/firmware/config.txt')
CARDS = Path('/proc/asound/cards')
PIRATE = 'pirate-dac'
AMP = 'gpio=25=op,dh'
DRIVERS = {PIRATE: 'hifiberry-dac', BONNET: 'max98357a'}
RULES = {
    PIRATE: ('# Sampi Pirate Audio Speaker DAC', 'dtoverlay=hifiberry-dac', AMP),
    BONNET: ('# Sampi Adafruit Speaker Bonnet', 'dtoverlay=max98357a,no-sdmode'),
}
# Other overlays such as SPI LCD, VC4 HDMI and the onboard headphone jack can stay.
AUDIO = re.compile(r'(hifiberry|iqaudio|justboom|googlevoicehat|adau|audioinjector|'
                   r'max98357|i2s-dac|allo-|audremap-i2s|dacberry|pifi-|pisound|'
                   r'rpi-dac|rpi-proto|wm8960|wm8731|pimoroni-audio|superaudioboard)')


# Keep the boot diagnosis and PortAudio matching in agreement. These names
# identify loaded drivers, never the physical board attached to the header.
LABEL = {PIRATE: 'Pirate DAC', BONNET: 'Bonnet'}
PATTERNS = {
    PIRATE: re.compile(r'hifiberry[ _-]*dac(?![a-z0-9+])', re.I),
    BONNET: re.compile(r'(?:max98357a(?![a-z0-9])|google[ _-]*voice[ _-]*hat|sndrpigooglevoi\b)', re.I),
}


@dataclass(frozen=True)
class SpeakerIssue:
    title: str      # Both LCD lines also fit the character display.
    hint: str
    message: str
    reboot: bool = False


def diagnose(profile):
    """Distinguish a missing setup from an already staged board switch.

    Never open a stream or infer the speaker from the LCD. An explicit
    --output bypasses the board priority, so callers pass None in that case.
    """
    if profile not in DRIVERS or not CONFIG.is_file():
        return None
    label = LABEL[profile]
    try:
        cards = CARDS.read_text(errors='replace')
    except OSError:
        cards = ''
    # An already registered card can be busy. Retrying it is appropriate.
    if PATTERNS[profile].search(cards):
        return None
    other = next((LABEL[p] for p in PATTERNS if PATTERNS[p].search(cards)), '')
    active = f' {other} driver active.' if other else ''
    try:
        original = CONFIG.read_text()
        changed = plan(profile, original) != original
    except (OSError, ValueError) as exc:
        return SpeakerIssue(label, 'Check boot file', f'{label} offline.{active} {exc}')
    if changed:
        return SpeakerIssue(label + ' setup', 'Audio > Speaker',
                            f'{label} needs setup.{active} Run sampi-audio {profile}.')
    if other:
        return SpeakerIssue(label, 'Reboot the Pi',
                            f'{label} configured.{active} Reboot the Pi to switch drivers.', reboot=True)
    return SpeakerIssue(label, 'Check I2S driver',
                        f'{label} configured but absent from ALSA. Reboot if just installed, then check aplay -l.')


def plan(profile, original):
    """Return the full config, preserving every unrelated line and comment."""
    newline = '\r\n' if '\r\n' in original else '\n'
    rules = RULES[profile]
    other = PIRATE if profile == BONNET else BONNET
    # Only a complete, unedited block written by this installer can be switched.
    block = newline.join(('[all]', *RULES[other]))
    owned = re.search(r'(?m)^' + re.escape(block) + r'(?=\r?$)', original)
    remaining = original if not owned else original[:owned.start()] + original[owned.end():]
    compatible = {DRIVERS[profile]}
    if profile == BONNET:
        compatible.add('googlevoicehat-soundcard')  # Adafruit i2samp installs this driver.
    present = amp = False
    for raw in remaining.splitlines():
        line = ''.join(raw.partition('#')[0].lower().split())
        if line.startswith('dtoverlay='):
            driver = line.split('=', 1)[1].split(',', 1)[0].removesuffix('.dtbo')
            if not AUDIO.match(driver):
                continue
            if owned or present or driver not in compatible:
                raise ValueError(f'Check conflicting I2S overlay in config.txt: {raw.strip()}. '
                                 'Keep only one audio driver. Custom entries are never removed.')
            present = True
        if profile == PIRATE and line.startswith('gpio=25='):
            if line != AMP:
                raise ValueError('GPIO 25 already configured: ' + raw.strip())
            amp = True
    new = [rules[0]]
    if not present:
        new.append(rules[1])
    if profile == PIRATE and not amp:
        new.append(AMP)
    if len(new) == 1:
        return original
    replacement = newline.join(('[all]', *new))
    if owned:
        return original[:owned.start()] + replacement + original[owned.end():]
    return original + newline + replacement + newline


def prepare(profile, path):
    original = path.read_bytes()
    updated = plan(profile, original.decode()).encode()
    if updated != original:
        overlay = path.parent / 'overlays' / (DRIVERS[profile] + '.dtbo')
        if not overlay.is_file():
            raise ValueError(f'Missing {overlay.name}. Check Raspberry Pi firmware.')
        if profile == BONNET and b'no-sdmode' not in overlay.read_bytes():
            raise ValueError('Update Raspberry Pi firmware for MAX98357A no-sdmode support.')
    return original, updated


def configure(profile, run, path=None):
    """Back up the boot file, then stage on its own filesystem before renaming."""
    path = CONFIG if path is None else path
    original, updated = prepare(profile, path)
    if original == updated:
        print(PROFILE_NAMES[profile], 'I2S already configured. Boot settings unchanged.')
        return
    replace(path, original, updated, run)
    print('Reboot to enable the', PROFILE_NAMES[profile] + '.')


def backup(path, original, run):
    """Keep a verified copy on the boot volume before changing the firmware."""
    if path.read_bytes() != original:
        raise ValueError('Boot configuration changed during setup. Review the changes and retry.')
    target = str(path) + '.sampi-dac-' + str(time.time_ns())
    run('sudo', 'cp', str(path), target)
    if Path(target).read_bytes() != original:
        raise ValueError('Unable to verify the boot backup. Check config.txt and available space.')
    print('Boot backup saved to', target)
    return target


def replace(path, original, updated, run):
    temp = Path(backup(path, original, run) + '.tmp')
    try:
        run('sudo', 'tee', str(temp), input=updated, stdout=subprocess.DEVNULL)
        if temp.read_bytes() != updated or path.read_bytes() != original:
            raise ValueError('Boot configuration changed during setup. Check config.txt and retry.')
        run('sudo', 'mv', str(temp), str(path))
    finally:
        if temp.exists():
            run('sudo', 'unlink', str(temp))
