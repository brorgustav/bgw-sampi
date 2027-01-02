"""Read multisampled WAV instruments, independent of Sampi projects and pads."""
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import wave

import numpy as np

from durable import publish_new


EXTENSION = '.sampiinst'
MAGIC = b'SampiInstrument\x01'
MAX_REGIONS = 4096
MAX_HEADER = 512 * 1024
ATTACK_BYTES = 32 * 1024**2
PAGE = 16384
NOTE = r'[A-G][#b]?-?\d{1,2}'
# SamplerBox mapping rows are data. Never evaluate patterns as regular expressions.
TOKENS = {'%notename': NOTE, '%midinote': r'\d{1,3}', '%velocity': r'\d{1,3}'}


def bounded(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{label} must be {low}–{high}')
    return value


def note_number(name, middle=4):
    """Default to scientific pitch names. Only named roots follow the octave convention."""
    if name.isdecimal():
        return bounded(int(name), 0, 127, 'MIDI note')
    match = re.fullmatch(r'([A-G])([#b]?)(-?\d{1,2})', name, re.I)
    if not match:
        raise ValueError(f'Unrecognised root note {name!r}')
    key, accidental, octave = match.groups()
    pitch = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
    note = pitch[key.upper()] + {'': 0, '#': 1, 'b': -1}[accidental.lower()]
    return bounded(12 * (int(octave) + 5 - middle) + note, 0, 127, 'MIDI note')


def inferred(stem, middle=4):
    """Accept C#3, Piano_F3_v064, Rhodes-A3-V85, 60 and 60_127."""
    match = re.search(rf'(?:^|[ _.-])({NOTE})(?:[ _.-]*v(?:el)?[ _.-]*(\d+)|[ _.-](\d+))?$', stem, re.I)
    if match is None:
        match = re.fullmatch(r'(\d{1,3})(?:[ _.-]v?(\d{1,3}))?', stem, re.I)
    if match:
        root, *levels = match.groups()
        return note_number(root, middle), bounded(int(next(filter(None, levels), '127')), 1, 127, 'Velocity')


def rule(pattern, params, middle):
    fields = []
    parts = []
    for token in re.split(r'(%notename|%midinote|%velocity|%[a-z]+)', pattern.lower()):
        if token.startswith('%'):
            if token not in TOKENS or token in fields:
                raise ValueError(f'Unsupported mapping token {token}')
            fields.append(token)
            parts.append('(' + TOKENS[token] + ')')
        else:
            parts.append(re.escape(token))
    regex = re.compile(''.join(parts), re.I)

    def match(name):
        found = regex.fullmatch(name)
        if found is None:
            return
        values = {**params, **dict(zip(fields, found.groups()))}
        roots = [values[t] for t in ('%midinote', '%notename') if t in values]
        if len(roots) != 1:
            raise ValueError(f'{name} needs exactly one root note')
        steps = bounded(int(values.get('%velolevs', '127')), 1, 127, 'Velocity levels')
        velocity = bounded(int(values.get('%velocity', steps)), 1, steps, 'Velocity')
        return note_number(roots[0], middle), round(127 * velocity / steps)
    return match


def definitions(path, middle):
    """Support keyboard mappings, without guessing at unsupported playing modes."""
    if path.stat().st_size > MAX_HEADER:
        raise ValueError('definition.txt is too large')
    options, rules, warnings = {}, [], []
    for line_no, row in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        row = row.strip()
        if not row or row.startswith(('#', ';')):
            continue
        if row.startswith('%%'):
            key, _, value = row[2:].partition('=')
            key, value = key.strip().lower(), value.strip().lower()
            if key == 'mode' and value not in ('keyb', 'keyboard'):
                raise ValueError(f'Unsupported instrument mode {value!r} in definition.txt')
            if key in ('velmode', 'gain', 'velolevs'):
                options[key] = value
            elif key not in ('mode', 'voice:1'):
                warnings.append(f'Ignored %%{key} on line {line_no}')
            continue
        pattern, *assignments = [part.strip() for part in row.split(',')]
        params = {}
        if 'velolevs' in options:
            params['%velolevs'] = options['velolevs']
        for field in assignments:
            key, _, val = field.partition('=')
            key = key.strip().lower()
            if key not in (*TOKENS, '%velolevs'):
                raise ValueError(f'Unsupported mapping {key!r} on line {line_no}')
            params[key] = val.strip()
        rules.append(rule(pattern, params, middle))
    return options, rules, warnings


@dataclass(frozen=True, eq=False)
class Region:
    root: int
    velocity: int  # Inclusive top of this strike band.
    rate: int
    channels: int
    frames: int
    path: Path
    width: int = 2
    head: int = 0
    attack_at: int = 0
    tail_at: int = 0

    def __post_init__(self):
        bounded(self.root, 0, 127, 'Root')
        bounded(self.velocity, 1, 127, 'Velocity')
        bounded(self.rate, 8000, 192000, 'Sample rate')
        bounded(self.channels, 1, 2, 'Channels')
        bounded(self.frames, 1, 2**32-1, 'Sample frames')
        bounded(self.width, 1, 4, 'PCM bytes per channel')

    @classmethod
    def from_wav(cls, path, root, velocity):
        try:
            with wave.open(str(path), 'rb') as wav:
                return cls(root, velocity, wav.getframerate(), wav.getnchannels(),
                           wav.getnframes(), path, wav.getsampwidth())
        except (wave.Error, EOFError, ValueError, struct.error) as error:
            raise ValueError(f'{path.name} needs mono or stereo integer PCM WAV ({error})') from error

    def read(self, start, count, packed=None):
        """Non-real-time only. Decode native-rate mono/stereo signed 16-bit PCM."""
        size = count * self.channels * self.width
        if self.attack_at:
            if packed is None:
                with self.path.open('rb') as f:
                    return self.read(start, count, f)
            if start < self.head:
                if start + count > self.head + 1:
                    raise ValueError('Read spans two instrument segments')
                offset = self.attack_at + start * self.channels * 2
            else:
                offset = self.tail_at + (start - self.head) * self.channels * 2
            packed.seek(offset)
            data = packed.read(size)
        else:
            try:
                with wave.open(str(self.path), 'rb') as wav:
                    wav.setpos(start)
                    data = wav.readframes(count)
            except (wave.Error, EOFError, struct.error) as error:
                raise ValueError(f'Could not read {self.path.name}') from error
        if len(data) != size:
            raise ValueError(f'Short audio data in {self.path.name}')
        if self.width == 1:
            pcm = (np.frombuffer(data, np.uint8).astype(np.int16) - 128) << 8
        elif self.width == 2:
            pcm = np.frombuffer(data, '<i2')
        else:
            # The most significant two bytes of each signed 24/32-bit PCM value.
            high = np.frombuffer(data, np.uint8).reshape(-1, self.width)[:, -2:]
            pcm = np.ascontiguousarray(high).view('<i2')
        return pcm.reshape(count, self.channels)

    def span(self, page):
        start = 0 if page == 0 else self.head + (page - 1) * PAGE
        end = self.head if page == 0 else min(start + PAGE, self.frames)
        return start, end

    def page(self, index, packed=None):
        """Include a guard frame for interpolation at each page boundary."""
        start, end = self.span(index)
        data = self.read(start, min(end+1, self.frames) - start, packed)
        if end == self.frames:
            return np.concatenate((data, data[-1:]))
        return data


class Instrument:
    def __init__(self, path, regions, mode='accurate', gain=1., warnings=()):
        if not 1 <= len(regions) <= MAX_REGIONS:
            raise ValueError(f'Expected 1–{MAX_REGIONS} mapped WAVs in {path.name}')
        if mode not in ('accurate', 'sample'):
            raise ValueError(f'Unsupported velocity mode {mode!r}')
        if not 0 < gain <= 16:
            raise ValueError('Instrument gain must be positive and at most 16')
        self.path, self.mode, self.gain, self.warnings = path, mode, gain, tuple(warnings)
        # A normal attack is 160 ms. Bound the total even for very large sets.
        bps = sum(r.rate * r.channels * 2 for r in regions)
        seconds = min(.16, (ATTACK_BYTES - 4*len(regions)) / bps)
        self.regions = []
        self.roots = {}
        for region in sorted(regions, key=lambda r: (r.root, r.velocity)):
            head = region.head or min(region.frames, max(1, int(region.rate*seconds)))
            r = replace(region, head=head)
            layer = self.roots.setdefault(r.root, [])
            if layer and layer[-1].velocity == r.velocity:
                raise ValueError(f'Duplicate MIDI note {r.root}, velocity {r.velocity} in {path.name}')
            layer.append(r)
            self.regions.append(r)
        self.nearest = [self.roots[min(self.roots, key=lambda key: abs(note-key))]
                        for note in range(128)]
        self.attacks = {}
        self.head_bytes = sum((r.head+1)*r.channels*2 for r in self.regions)
        if self.head_bytes > ATTACK_BYTES:
            raise ValueError('Instrument attack table exceeds 32 MiB')

    def choose(self, note, velocity):
        levels = self.nearest[note]
        for region in levels:
            if velocity <= region.velocity:
                return region
        return levels[-1]

    def preload(self, cancelled=lambda: False):
        """Prepare a complete attack table before replacing a live instrument."""
        from contextlib import nullcontext
        source = self.path.open('rb') if self.path.is_file() else nullcontext()
        heads = {}
        with source as packed:
            for region in self.regions:
                if cancelled():
                    return False
                heads[region] = region.page(0, packed)
        self.attacks = heads
        return True

    @property
    def summary(self):
        counts = [len(layer) for layer in self.roots.values()]
        layers = str(max(counts)) if max(counts) == min(counts) else f'{min(counts)}–{max(counts)}'
        return (f'{len(self.regions)} samples · {len(self.roots)} roots · {layers} velocity '
                f'layer{"s" if max(counts) != 1 else ""} · {self.head_bytes/1048576:.1f} MiB attacks')


def scan_folder(folder, cancelled=lambda: False, middle=4):
    files = sorted((p for p in folder.iterdir() if not p.name.startswith('.') and
                    p.is_file() and not p.is_symlink()), key=lambda p:p.name.lower())
    definition = next((p for p in files if p.name.lower() == 'definition.txt'), None)
    options, rules, warnings = definitions(definition, middle) if definition else ({}, [], [])
    regions = []
    skipped = 0
    for path in files:
        if cancelled():
            raise InterruptedError('Cancelled instrument load')
        if path.suffix.lower() != '.wav':
            continue
        if rules:
            hits = [value for match in rules if (value := match(path.name))]
            if len(hits) > 1:
                raise ValueError(f'Ambiguous mapping for {path.name}')
            mapping = hits[0] if hits else None
        else:
            mapping = inferred(path.stem, middle)
        if mapping is None:
            skipped += 1
            continue
        if len(regions) >= MAX_REGIONS:
            raise ValueError(f'Too many samples in {folder.name} (maximum {MAX_REGIONS})')
        regions.append(Region.from_wav(path, *mapping))
    if skipped:
        warnings.append(f'{skipped} unmapped WAVs skipped')
    if not regions:
        raise ValueError(f'No mapped WAVs in {folder}. Choose the folder containing C4.wav, '
                         '60.wav, C4_v064.wav or a supported definition.txt.')
    return Instrument(folder, regions, options.get('velmode', 'accurate'),
                      float(options.get('gain', 1)), warnings)


def pack(instrument, destination):
    """Write all attacks together, then contiguous native-rate tails. No ZIP inflation."""
    if destination.suffix.lower() != EXTENSION:
        raise ValueError(f'Use a {EXTENSION} destination')
    if not instrument.path.is_dir():
        raise ValueError('Pack a WAV folder, not an already prepared instrument')
    if destination.exists():
        raise FileExistsError(f'Already exists: {destination}')
    rows = [[r.root, r.velocity, r.rate, r.channels, r.frames, r.head] for r in instrument.regions]
    header = json.dumps([instrument.mode, instrument.gain, rows], separators=(',', ':')).encode()
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.sampi-') as tmp:
        draft = Path(tmp) / 'instrument'
        with draft.open('xb') as f:
            f.write(MAGIC)
            f.write(struct.pack('<I', len(header)))
            f.write(header)
            for region in instrument.regions:
                # Duplicate the first tail frame for linear interpolation.
                f.write(region.read(0, min(region.head+1, region.frames)).tobytes())
            for region in instrument.regions:
                for start in range(region.head, region.frames, 262144):
                    f.write(region.read(start, min(262144, region.frames-start)).tobytes())
            f.flush()
            os.fsync(f.fileno())
        read_packed(draft)
        publish_new(draft, destination)


def read_packed(path):
    """No executable data, archive paths or offsets from disk. Derive and check all sizes."""
    with path.open('rb') as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise ValueError(f'Unrecognised Sampi instrument in {path.name}')
        size = f.read(4)
        if len(size) != 4:
            raise ValueError('Incomplete instrument header')
        length = bounded(int.from_bytes(size, 'little'), 1, MAX_HEADER, 'Header size')
        try:
            meta = json.loads(f.read(length))
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid instrument metadata') from exc
        first = f.tell()
    if (not isinstance(meta, list) or len(meta) != 3 or type(meta[1]) not in (int, float)
            or not isinstance(meta[2], list) or not 1 <= len(meta[2]) <= MAX_REGIONS):
        raise ValueError('Invalid instrument metadata')
    mode, gain, rows = meta
    regions = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError('Invalid instrument sample')
        region = Region(*row[:5], path, head=row[-1], attack_at=first)
        bounded(region.head, 1, region.frames, 'Attack size')
        first += min(region.head+1, region.frames) * region.channels * 2
        regions.append(region)
    indexed = []
    for region in regions:
        indexed.append(replace(region, tail_at=first))
        first += (region.frames - region.head) * region.channels * 2
    if first != path.stat().st_size:
        raise ValueError(f'Wrong size for {path.name}. Check the instrument copy.')
    return Instrument(path, indexed, mode, gain)


def load(path, cancelled=lambda: False, middle=4):
    path = Path(path)
    if path.is_dir():
        return scan_folder(path, cancelled, middle)
    if path.suffix.lower() == EXTENSION:
        return read_packed(path)
    raise ValueError(f'Choose a WAV directory or {EXTENSION} file')


def catalogue(folder):
    """List programs without opening any WAVs. Projects and sample slots never appear."""
    if not folder.is_dir():
        return []
    def order(p):
        return [int(x) if x.isdecimal() else x for x in re.split(r'(\d+)', p.name.casefold())]

    def is_program(path):
        if path.name.startswith('.'):
            return False
        if not path.is_dir():
            return path.suffix.lower() == EXTENSION and path.is_file()
        # A library can share a drive with unrelated folders. Look at names
        # only and stop as soon as the first eligible sample is found.
        try:
            return any(not f.name.startswith('.') and f.suffix.lower() == '.wav' and
                       not f.is_symlink() and f.is_file() for f in path.iterdir())
        except OSError:
            return False

    return sorted((p for p in folder.iterdir() if is_program(p)), key=order)
