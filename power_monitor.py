"""Read system batteries and driver-reported power sensors outside audio threads."""
from dataclasses import dataclass
from pathlib import Path
import threading

MODES = ('Off', 'Auto', 'Battery', 'INA sensor')
SENSORS = {'ina219', 'ina220', 'ina226', 'ina230', 'ina231', 'ina260', 'ina3221'}


@dataclass(frozen=True)
class Reading:
    lines: tuple
    badge: str = ''
    low: bool = False


def read(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return ''


def number(path):
    try:
        return int(read(path))
    except ValueError:
        return None


def quantities(folder, files):
    result = []
    for key, scale, unit in files:
        n = number(folder/key)
        if n is not None:
            result.append(f'{n/scale:.3f} {unit}')
    return result


def measure(mode, threshold, root=Path('/sys/class')):
    if mode == 'Off':
        return Reading(('Power monitoring off',))
    rows, capacities, watts = [], [], []
    if mode in ('Auto', 'Battery'):
        for supply in sorted((root/'power_supply').glob('*')):
            if read(supply/'scope') == 'Device' or number(supply/'present') == 0:
                continue  # Exclude peripheral batteries, including Bluetooth keypads.
            kind = read(supply/'type')
            if kind not in ('Battery', 'UPS'):
                continue
            percent = number(supply/'capacity')
            label = supply.name + ' ' + read(supply/'status')
            if percent is not None and 0 <= percent <= 100:
                capacities.append(percent)
                label += f' {percent}%'
            metrics = quantities(supply, (('voltage_now', 1e6, 'V'), ('current_now', 1e6, 'A'),
                                          ('power_now', 1e6, 'W')))
            rows.append(' '.join([label.strip(), *metrics]))
    if mode in ('Auto', 'INA sensor'):
        for sensor in sorted((root/'hwmon').glob('hwmon*')):
            chip = read(sensor/'name').lower()
            if chip not in SENSORS:
                continue
            # Driver channel numbering varies. Keep the ID and any driver label.
            for prefix, scale, unit in (('in', 1000, 'V'), ('curr', 1000, 'A'), ('power', 1e6, 'W')):
                for path in sorted(sensor.glob(prefix+'[0-9]*_input')):
                    value = number(path)
                    if value is None:
                        continue
                    key = path.name.split('_')[0]
                    label = read(sensor/(key+'_label')) or key
                    rows.append(f'{chip} {label} {value/scale:.3f} {unit}')
                    if unit == 'W':
                        watts.append(value/scale)
    if capacities:
        pct = min(capacities)
        low = bool(threshold and pct <= threshold)
        return Reading(tuple(rows), ('LOW ' if low else 'BAT ') + f'{pct}%', low)
    badge = f'{watts[0]:.2f} W' if len(watts) == 1 else ''
    return Reading(tuple(rows) or ('No compatible power sensor',), badge)


class Monitor:
    def __init__(self, mode, threshold):
        self.mode, self.threshold = mode, threshold
        self.reading = Reading(('Checking power...',))
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.worker, daemon=True, name='Sampi power monitor')

    @property
    def low(self):
        return self.reading.low

    def worker(self):
        while not self.done.is_set():
            try:
                self.reading = measure(self.mode, self.threshold)
            except OSError as exc:
                self.reading = Reading((f'Power unavailable: {exc}',))
            if self.done.wait(5):
                return

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.done.set()
        self.thread.join(timeout=.5)


def lines(bank):
    power = getattr(bank, 'power', None)
    if power is None:
        return ('Power monitor off', 'Hardware > Battery and power')
    return power.reading.lines
