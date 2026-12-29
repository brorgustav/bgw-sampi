"""Extra performance data for recorded steps. Manually entered hits stay unchanged."""
import json
from struct import Struct, error as StructError
from zlib import crc32
from math import isfinite
from typing import NamedTuple, Optional
from pad_layout import STANDARD_SLOTS, MAX_SLOTS


# Microsteps keep a release within a frame even at 192 kHz and 30 BPM.
UNITS = 1_000_000
MAX_LENGTH = 4096 * UNITS
MAX_CHORD = 16
PAGE = 16
LENGTHS = (16, 32, 48, 64)
MAX_STEPS = LENGTHS[-1]
# MIDI offsets can span 127 semitones, plus 24 each for tuning and bend,
# a semitone of fine tuning and another of variation.
MAX_FACTOR = 2 ** 15


class Note(NamedTuple):
    pitch: Optional[int]  # Key Mode offset. None marks a normal pad.
    velocity: int         # Physical velocity for the step editor.
    amount: int           # Velocity actually heard, including velocity-off and variation.
    factor: float         # Speed relative to slot tuning, frozen at note-on.
    length: int           # Zero plays through. Positive values are gate lengths.
    delay_ms: int = 0     # Strum offset after the step, independent of tempo.


def integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def validate(rows, bars, slot_count=STANDARD_SLOTS):
    if not isinstance(rows, list) or len(rows) > 4*MAX_STEPS*slot_count:
        raise ValueError('Invalid recorded steps')
    result = {}
    for entry in rows:
        if not isinstance(entry, list) or len(entry) != 4:
            raise ValueError('Invalid recorded step')
        pattern, step, slot, raw = entry
        pos = pattern, step, slot
        if not (integer(pattern, 0, 3) and integer(step, 0, MAX_STEPS-1) and integer(slot, 0, slot_count-1)
                and pos not in result and slot in bars[pattern][step]
                and isinstance(raw, list) and 1 <= len(raw) <= MAX_CHORD):
            raise ValueError('Invalid recorded step position or note count')
        chord = {}
        for item in raw:
            if not isinstance(item, list) or len(item) not in (5, 6):
                raise ValueError('Invalid recorded note')
            pitch, velocity, amount, factor, length, delay = note = Note(*item)
            if not ((pitch is None and len(raw) == 1 or integer(pitch, -127, 127))
                    and pitch not in chord and integer(velocity, 1, 127) and integer(amount, 1, 127)
                    and type(factor) in (float, int) and 1/MAX_FACTOR <= factor <= MAX_FACTOR and isfinite(factor)
                    and integer(length, 0, MAX_LENGTH) and integer(delay, 0, 65535)
                    and (not delay or pitch is not None)):
                raise ValueError('Invalid recorded performance')
            chord[pitch] = note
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
    if count > len(archive.infolist())-2:
        raise ValueError('Recorded notes exceed the project comment capacity')
    for i in range(count):
        prefix = PREFIX + f'{i+1}/{count}:'.encode()
        archive.getinfo(name(i+2)).comment = prefix + data[i*CHUNK:(i+1)*CHUNK]


def read_comments(archive, name):
    first = archive.getinfo(name(2)).comment
    if not first.startswith(PREFIX):
        return []
    parts = []
    count = int(first[len(PREFIX):].split(b':',1)[0].split(b'/',1)[-1])
    if not 1 <= count <= len(archive.infolist())-2:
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


# Steps 17–64 use a versioned ZIP extra field. Keep all WAVs and the
# original first-page comments intact. Even 16 notes on every extra step of
# every pad fit (3648 * (8 + 16 * 15) bytes), without relying on compression.
_FIELD = Struct('<2sH')
_HIT = Struct('<BBBBBbbB')  # pattern, step, pad, velocity, chance, pitch, pan, count
_NOTE = Struct('<bBBdI')    # signed pitch, velocity, amount, factor, length
_ABSENT = -128              # outside both the pitch and pan ranges
_EXTRA = b'Sq'


_DELAY = Struct('<H')
_TIMING = b'Sd'


def separate_pages(sequence):
    """Leave legacy note records intact. Older players hear simultaneous attacks."""
    rows = sequence.get('notes', ())
    times = bytearray()
    for row in sorted(rows, key=lambda row: row[:3]):
        chord = row[3]
        for note in chord:
            times.extend(_DELAY.pack(note[5] if len(note) > 5 else 0))
        row[3] = [note[:5] for note in chord]
    fields = _separate_pages(sequence)
    if not any(times):
        return fields
    # At maximum density, 16 slots need 12 page fields + 3 timing fields.
    # With 19 slots the corresponding counts are 15 + 3.
    sequence['chord_times_v1'] = [len(times), crc32(times)]
    return [*fields, *(_FIELD.pack(_TIMING, len(part)) + part
                       for part in (times[j:j+CHUNK] for j in range(0, len(times), CHUNK)))]


def _separate_pages(sequence):
    """Split a private snapshot into first-page JSON and bounded ZIP fields."""
    if 'lengths' not in sequence:
        return ()
    notes = sequence.get('notes', ())
    chords = {(p,s,i): chord for p,s,i,chord in notes if s >= PAGE}
    raw = bytearray()
    for p, s, i, v, chance, pitch, pan in sequence['events']:
        if s < PAGE:
            continue
        chord = chords.get((p,s,i), ())
        raw.extend(_HIT.pack(p,s,i,v,chance,pitch,_ABSENT if pan is None else pan,len(chord)))
        for key, velocity, amount, factor, length in chord:
            raw.extend(_NOTE.pack(_ABSENT if key is None else key,velocity,amount,factor,length))
    if not raw:
        return ()
    if len(raw) > MAX_SLOTS*CHUNK:
        raise ValueError('Pattern data exceeds project capacity')
    sequence['extra_pages_v1'] = [len(raw), crc32(raw)]
    sequence['events'] = [row for row in sequence['events'] if row[1] < PAGE]
    sequence['notes'] = [row for row in notes if row[1] < PAGE]
    return [_FIELD.pack(_EXTRA, len(part)) + part
            for part in (raw[j:j+CHUNK] for j in range(0,len(raw),CHUNK))]


def read_pages(archive, name, sequence):
    """Restore optional delays after reconstructing the legacy recorded notes."""
    _read_pages(archive, name, sequence)
    if not isinstance(sequence, dict) or 'chord_times_v1' not in sequence:
        return
    info = sequence.pop('chord_times_v1')
    if (not isinstance(info, list) or len(info) != 2 or not integer(info[0], 2, MAX_SLOTS*MAX_STEPS*4*MAX_CHORD*2)
            or not integer(info[1], 0, 0xffffffff)):
        raise ValueError('Invalid chord timing metadata')
    raw = bytearray()
    for i in range(len(archive.infolist())):
        block = archive.getinfo(name(i)).extra
        if block.startswith(_TIMING) and len(block) >= _FIELD.size:
            size = _FIELD.unpack_from(block)[1]
            raw.extend(block[_FIELD.size:_FIELD.size+size])
    if len(raw) != info[0] or crc32(raw) != info[1] or len(raw) % _DELAY.size:
        raise ValueError('Missing or damaged chord timing')
    # Use validated cell coordinates when matching the delay stream.
    sequence['_chord_times'] = bytes(raw)


def apply_timing(notes, raw):
    if not isinstance(raw, bytes) or len(raw) != sum(map(len, notes.values())) * _DELAY.size:
        raise ValueError('Invalid chord timing count')
    times = _DELAY.iter_unpack(raw)
    for position in sorted(notes):
        chord = []
        for note in notes[position]:
            delay, = next(times)
            if note.delay_ms or (delay and note.pitch is None):
                raise ValueError('Invalid timed chord')
            chord.append(note._replace(delay_ms=delay))
        notes[position] = tuple(chord)


def _read_pages(archive, name, sequence):
    """Reassemble before Sequencer.load validates every hit and note."""
    if not isinstance(sequence, dict) or 'extra_pages_v1' not in sequence:
        return
    info = sequence['extra_pages_v1']
    if (not isinstance(info, list) or len(info) != 2 or not integer(info[0], 1, len(archive.infolist())*CHUNK)
            or not integer(info[1], 0, 0xffffffff) or 'lengths' not in sequence
            or not isinstance(sequence.get('events'), list)
            or not isinstance(sequence.setdefault('notes', []), list)):
        raise ValueError('Invalid pattern page metadata')
    size, checksum = info
    raw = bytearray()
    for i in range((size+CHUNK-1)//CHUNK):
        extra = archive.getinfo(name(i)).extra
        offset = 0
        while offset+_FIELD.size <= len(extra):
            tag, n = _FIELD.unpack_from(extra, offset)
            offset += _FIELD.size
            if tag == _EXTRA:
                raw.extend(extra[offset:offset+n])
                break
            offset += n
    if len(raw) != size or crc32(raw) != checksum:
        raise ValueError('Missing or damaged pattern pages')
    offset = 0
    try:
        while offset < size:
            p, s, i, v, chance, pitch, pan, count = _HIT.unpack_from(raw, offset)
            offset += _HIT.size
            if s < PAGE or count > MAX_CHORD or len(sequence['events']) >= 4*MAX_STEPS*len(archive.infolist()):
                raise ValueError('Invalid pattern page')
            sequence['events'].append([p,s,i,v,chance,pitch,None if pan == _ABSENT else pan])
            if count:
                chord = []
                for _ in range(count):
                    key, vel, amount, factor, length = _NOTE.unpack_from(raw, offset)
                    offset += _NOTE.size
                    chord.append([None if key == _ABSENT else key,vel,amount,factor,length])
                sequence['notes'].append([p,s,i,chord])
    except StructError as exc:
        raise ValueError('Incomplete pattern page') from exc
