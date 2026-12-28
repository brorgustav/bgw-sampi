"""Extra performance data for recorded steps. Manually entered hits stay unchanged."""
import json
from math import isfinite
from typing import NamedTuple, Optional


# Microsteps keep a release within a frame even at 192 kHz and 30 BPM.
UNITS = 1_000_000
MAX_LENGTH = 4096 * UNITS
MAX_CHORD = 16
# MIDI offsets can span 127 semitones, plus 24 each for tuning and bend,
# a semitone of fine tuning and another of variation.
MAX_FACTOR = 2 ** 15


class Note(NamedTuple):
    pitch: Optional[int]  # Key Mode offset. None marks a normal pad.
    velocity: int         # Physical velocity for the step editor.
    amount: int           # Velocity actually heard, including velocity-off and variation.
    factor: float         # Speed relative to slot tuning, frozen at note-on.
    length: int           # Zero plays through. Positive values are gate lengths.


def integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def validate(rows, bars):
    if not isinstance(rows, list) or len(rows) > 1024:
        raise ValueError('Invalid recorded steps')
    result = {}
    for entry in rows:
        if not isinstance(entry, list) or len(entry) != 4:
            raise ValueError('Invalid recorded step')
        pattern, step, slot, raw = entry
        pos = pattern, step, slot
        if not (integer(pattern, 0, 3) and integer(step, 0, 15) and integer(slot, 0, 15)
                and pos not in result and slot in bars[pattern][step]
                and isinstance(raw, list) and 1 <= len(raw) <= MAX_CHORD):
            raise ValueError('Invalid recorded step position or note count')
        chord = {}
        for item in raw:
            if not isinstance(item, list) or len(item) != 5:
                raise ValueError('Invalid recorded note')
            pitch, velocity, amount, factor, length = item
            if not ((pitch is None and len(raw) == 1 or integer(pitch, -127, 127))
                    and pitch not in chord and integer(velocity, 1, 127) and integer(amount, 1, 127)
                    and type(factor) in (float, int) and 1/MAX_FACTOR <= factor <= MAX_FACTOR and isfinite(factor)
                    and integer(length, 0, MAX_LENGTH)):
                raise ValueError('Invalid recorded performance')
            chord[pitch] = Note(*item)
        result[pos] = tuple(chord.values())
    return result


# Each ZIP member comment is limited to 65535 bytes. Keep the two existing
# comments and the exact 16 WAV member names readable by earlier builds.
PREFIX = b'Sampi-notes-1:'
CHUNK = 64000


def write_comments(archive, name, notes):
    if not notes:
        return
    data = json.dumps(notes, separators=(',', ':'), allow_nan=False).encode()
    count = (len(data)+CHUNK-1)//CHUNK
    if count > 14:
        raise ValueError('Recorded notes exceed the bank comment capacity')
    for i in range(count):
        prefix = PREFIX + f'{i+1}/{count}:'.encode()
        archive.getinfo(name(i+2)).comment = prefix + data[i*CHUNK:(i+1)*CHUNK]


def read_comments(archive, name):
    first = archive.getinfo(name(2)).comment
    if not first.startswith(PREFIX):
        return []
    parts = []
    count = int(first[len(PREFIX):].split(b':',1)[0].split(b'/',1)[-1])
    if not 1 <= count <= 14:
        raise ValueError('Invalid recorded note metadata')
    for i in range(count):
        raw = archive.getinfo(name(i+2)).comment
        prefix = PREFIX + f'{i+1}/{count}:'.encode()
        if not raw.startswith(prefix):
            raise ValueError('Missing recorded notes')
        parts.append(raw[len(prefix):])
    try:
        rows = json.loads(b''.join(parts))
        if not isinstance(rows, list) or not rows:
            raise ValueError('Missing recorded notes')
        return rows
    except (ValueError, RecursionError) as exc:
        raise ValueError('Invalid recorded notes') from exc
