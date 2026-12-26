"""Limit repeated failures of the unattended systemd launcher."""
import os
from pathlib import Path
import sys
import time


def begin(path, now):
    try:
        count, when = path.read_text().split()
        count = int(count) if 0 <= now - float(when) < 120 else 0
    except (FileNotFoundError, ValueError):
        count = 0
    path.write_text(f'{count+1} {now}')
    return count >= 2


def launch():
    if os.environ.get('SAMPI_SERVICE') != '1':
        return None
    marker = Path(os.environ.get('XDG_RUNTIME_DIR') or Path.home()) / '.sampi-attempts'
    try:
        if begin(marker, time.monotonic()):
            print('Sampi safe mode. Using temporary bank and automatic audio. Check sampi-config.',
                  file=sys.stderr)
            sys.argv[1:] = ['--headless', '--bank', '--no-defaults', '--midi', 'all']
            import audio_settings
            audio_settings.safe_mode = True
        return marker
    except OSError as error:
        print(f'Boot guard unavailable: {error}', file=sys.stderr)


def ready(marker):
    if marker:
        try:
            marker.unlink(missing_ok=True)
        except OSError as error:
            print(f'Cannot clear startup counter: {error}', file=sys.stderr)
