"""Identify Linux USB-host MIDI inputs without guessing from product names."""
import os
from pathlib import Path
import re
import subprocess


def usb_clients(listing, proc=Path('/proc/asound'), sysfs=Path('/sys/class/sound')):
    clients = set()
    for line in listing.splitlines():
        # aconnect -i prints a card number for kernel sequencer clients.
        match = re.match(r"^client (\d+): .*\[type=kernel(?:,UMP-MIDI[12])?,card=(\d+)(?:,.*)?\]\s*$", line)
        if not match:
            continue
        client, card = match.groups()
        device = (sysfs / f'card{card}' / 'device').resolve()
        if (proc / f'card{card}' / 'usbid').exists() or any(
                re.fullmatch(r'usb\d+', part) for part in device.parts):
            clients.add(client)
    return clients


def inputs(names, fragment=''):
    """Rediscover card/client assignments after USB hotplug."""
    if not names:
        return []
    try:
        return _select(names, fragment)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError('ALSA MIDI discovery timed out') from error


def _select(names, fragment):
    result = subprocess.run(['aconnect', '-i'], env=dict(os.environ, LC_ALL='C'),
                            capture_output=True, timeout=2, text=True, errors='replace')
    if result.returncode:
        raise RuntimeError('Cannot list ALSA MIDI inputs')
    clients = usb_clients(result.stdout)
    selected = []
    for name in names:
        address = re.search(r' (\d+):\d+$', name)
        if address and address[1] in clients and fragment.casefold() in name.casefold():
            selected.append(name)
    return selected
