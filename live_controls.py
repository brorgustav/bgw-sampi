"""Shared session controls for the terminal and MIDI callbacks."""
from dataclasses import dataclass

import numpy as np
from rgb_matrix import MODES


@dataclass(frozen=True)
class Control:
    label: str
    cc: int
    low: int
    high: int
    unit: str = ''

    def decode(self, value):
        if self.low > 0 and value == 0:
            return 0
        if self.high == 0:
            return 0 if not value else self.low + round((value-1)*(-1-self.low)/126)
        offset = int(self.low > 0)
        return self.low + round((value-offset)*(self.high-self.low)/(127-offset))

    def step(self, current, direction):
        if self.high == 0 and not current:
            return self.low if direction > 0 else -1
        if self.low > 0 and not current:
            return 120 if direction > 0 else 0
        value = round(current) + direction
        if value < self.low:
            return 0 if self.low > 0 else self.low
        return min(value, self.high)

    def format(self, value):
        if self.label == 'RGB mode':
            return MODES[value]
        if not value and self.low:
            return 'Free' if self.low > 0 else 'Off'
        if self.high == 1:
            return 'On' if value else 'Off'
        return f'{value}{self.unit}'


CONTROLS = {
    'input_gain': Control('Input gain', 12, 0, 400, '%'),
    'trim_db': Control('Trim', 13, -90, 0, ' dBFS'),
    'preroll_ms': Control('Pre-roll', 14, 0, 250, ' ms'),
    'trigger_db': Control('Trigger', 15, -90, 0, ' dBFS'),
    'normalize': Control('Normalize', 24, 0, 1),
    'rgb_mode': Control('RGB mode', 27, 0, 3),
    'rgb_brightness': Control('RGB light', 28, 0, 20),
    'tempo': Control('Tempo', 26, 30, 300, ' BPM'),
}


def amplitude(db):
    return round(32768 * 10 ** (db / 20)) if db else 0


def apply(bank, key, value):
    """Caller holds bank.lock. Return a short reason when a change is blocked."""
    if key == 'tempo':
        if any(bank.looping):
            return 'Stop loops before changing tempo'
        bank.taps.clear()
        if value:
            bank.sync = True
    elif key == 'normalize':
        value = bool(value)
    elif key in ('trim_db', 'preroll_ms') and not bank.rate:
        return 'Raw mode bypasses trim and pre-roll'
    elif key == 'trim_db':
        bank.threshold = amplitude(value)
    elif key == 'trigger_db':
        bank.trigger_level = amplitude(value)
        if bank.armed and not value:
            bank._begin_take()
    elif key == 'preroll_ms':
        size = min(bank.audio.shape[1] // 4, bank.rate * value // 1000)
        if size != len(bank.history):
            history = np.zeros(size, dtype=np.int16)
            bank.available = min(bank.available, size)
            if bank.available:
                history[-bank.available:] = bank.history[-bank.available:]
            bank.history = history
    setattr(bank, key, value)
    return ''
