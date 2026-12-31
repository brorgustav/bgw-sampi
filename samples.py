"""Pad editing, bank metadata and PCM interchange."""
from dataclasses import dataclass, replace
import os
from pathlib import Path
import wave

import numpy as np
from sound_layers import pad_number


KEY_VOICES = ('poly', 'mono', 'legato')
MAX_GLIDE = 2000


@dataclass(frozen=True)
class Pad:
    name: str = ''
    mode: str = 'one-shot'
    velocity: bool = False
    attack: int = 0
    release: int = 0
    pan: int = 0
    trim_start: int = 0
    trim_end: int = 0  # Zero follows the end of the recording.

    loop_start: int = 0
    loop_end: int = 0
    transpose: int = 0
    cents: int = 0
    pitch: int = 0
    fine: int = 0
    locked: bool = False
    random_pitch: int = 0
    random_velocity: int = 0
    choke: int = 0
    crossfade: int = 0
    free_loop: bool = False
    key_voice: str = 'poly'
    glide: int = 0
    key_loop: bool = False
    root_note: int = -1  # Use the controller's root until pitch analysis is accepted.
    root_cents: int = 0
    # Empty pads and ordinary samples follow the project's Chord Mode. A
    # loaded slot preset owns an immutable snapshot, including hidden values.
    chord_setup: tuple = ()
    # Relative to the user's library. None allows legacy name matching, while
    # an empty string explicitly unlinks a replaced recording or outside WAV.
    library_file: str | None = None

    @property
    def key_gate(self):
        return self.mode == 'gate' or self.key_loop

    def key_speed(self, offset, note=None):
        if self.root_note >= 0 and note is not None:
            offset = note - self.root_note - self.root_cents/100
        return self.speed * 2**((offset + self.transpose + self.cents/100)/12)

    @property
    def speed(self):
        return 2**((self.pitch + self.fine/100)/12) if self.pitch or self.fine else 1

    def __post_init__(self):
        if self.library_file is not None and not valid_library_file(self.library_file):
            raise ValueError('Invalid sample library reference')
        if not isinstance(self.chord_setup, tuple):
            raise ValueError('Invalid slot chords')
        if (type(self.root_note) is not int or not -1 <= self.root_note <= 127 or
                type(self.root_cents) is not int or abs(self.root_cents) > 50 or
                (self.root_note < 0 and self.root_cents)):
            raise ValueError('Invalid sample root note')
        if self.key_voice not in KEY_VOICES or type(self.key_loop) is not bool:
            raise ValueError('Invalid Key Mode setting')
        if type(self.glide) is not int or not 0 <= self.glide <= MAX_GLIDE:
            raise ValueError(f'Glide must be 0 to {MAX_GLIDE} ms')
        if type(self.free_loop) is not bool:
            raise ValueError('Invalid loop timing')
        if type(self.locked) is not bool:
            raise ValueError('Invalid pad lock')
        if (type(self.loop_start) is not int or type(self.loop_end) is not int
                or self.loop_start < 0 or self.loop_end < 0
                or ((self.loop_start or self.loop_end) and self.loop_end <= self.loop_start)):
            raise ValueError('Invalid loop range')
        if (any(type(x) is not int or x < 0 for x in (self.trim_start, self.trim_end))
                or (self.trim_end and self.trim_end <= self.trim_start)):
            raise ValueError('Invalid playback range')
        if not isinstance(self.name, str) or len(self.name) > 32 or (self.name and not self.name.isprintable()):
            raise ValueError('Use up to 32 printable characters')
        if self.mode not in ('one-shot', 'gate', 'loop') or type(self.velocity) is not bool:
            raise ValueError('Invalid playback mode or velocity setting')
        for field, low, high in [('random_pitch', 0, 100), ('random_velocity', 0, 100), ('choke', 0, 16), ('crossfade', 0, 100), ('pitch', -24, 24), ('fine', -100, 100), ('transpose', -24, 24), ('cents', -100, 100), ('pan', -100, 100), ('attack', 0, 5000), ('release', 0, 5000)]:
            v = getattr(self, field)
            if type(v) is not int or not low <= v <= high:
                raise ValueError(f'{field} must be {low} to {high}')


DEFAULT_LIBRARY = '~/Sampi/Samples'
PREVIEW_SECONDS = 2


def library_path(bank):
    return Path(bank.sample_dir or DEFAULT_LIBRARY).expanduser()


def valid_library_file(name):
    if not isinstance(name, str):
        return False
    if not name:
        return True
    parts = name.split('/')
    return (len(parts) <= 2 and name.lower().endswith('.wav') and
            all(p and p.isprintable() and not p.startswith('.') and chr(92) not in p
                for p in parts))


def library_file(bank, path):
    """Keep only an indexed-style WAV name, never an absolute import path."""
    try:
        name = path.absolute().relative_to(library_path(bank).absolute()).as_posix()
    except ValueError:
        return ''
    return name if valid_library_file(name) else ''


def link_recording(bank, i, pad, path):
    """Only attach a finished export to the take that actually produced it."""
    with bank.lock:
        if (bank.readonly or not bank.valid_sound(i) or bank.pads[i] is not pad
                or pad.library_file != '' or not path):
            return
        ref = library_file(bank, path)
        if ref:
            bank.pads[i] = replace(pad, library_file=ref)
            bank.version += 1


def library_files(bank):
    """Include the library root and one level of category folders."""
    root = library_path(bank)
    loose, grouped, folders = [], [], []

    def scan(directory, files, *, categories=False):
        try:
            entries = os.scandir(directory)
        except FileNotFoundError:
            return  # Empty library or a folder removed while browsing.
        with entries:
            for entry in entries:
                name = entry.name
                if name.startswith('.') or not name.isprintable() or entry.is_symlink():
                    continue
                if categories and entry.is_dir(follow_symlinks=False):
                    folders.append(entry.path)
                elif name.lower().endswith('.wav') and entry.is_file(follow_symlinks=False):
                    files.append(entry.path)

    # DirEntry normally knows the file type without a separate stat per WAV.
    # Keep root files first, followed by the same case-insensitive folder order.
    scan(root, loose, categories=True)
    for folder in folders:
        scan(folder, grouped)
    return [Path(p) for paths in (loose, grouped) for p in sorted(paths, key=str.casefold)]


def save_sample(bank, i, name, *, category=None):
    name = name.strip()
    if name.lower().endswith('.wav'):
        name = name[:-4].strip()
    if category is None and '/' in name:
        category, name = (part.strip() for part in name.split('/', 1))
    root = library_path(bank)
    for part in ([name] if category is None else [category, name]):
        if not part or not part.isprintable() or part.startswith('.') or '/' in part or chr(92) in part:
            raise ValueError('Enter a filename or one folder and filename, e.g. Drums/Kick')
    if category is not None:
        root = root / category
        if root.is_symlink():
            raise ValueError('Choose a folder inside the sample library')
    root.mkdir(parents=True, exist_ok=True)
    path = root / (name + '.wav')
    pad = export_wav(bank, i, path)
    link_recording(bank, i, pad, path)
    return path


def copy_slot(bank, i):
    with bank.lock:
        if not bank.valid_sound(i) or bank.target == i or not bank.lengths[i]:
            raise ValueError('Choose a finished sample')
        bank.clipboard = snapshot(bank, i)
        bank.clipboard_location = None


@dataclass(frozen=True, eq=False)
class WavPreview:
    """Bind the filename to the decoded audio the player actually heard."""
    path: Path
    audio: np.ndarray
    rate: int
    # Only an excerpt needs a later disk read for Load or Copy.
    full_frames: int = 0
    source_id: tuple = ()

    @classmethod
    def read(cls, bank, path):
        path = Path(path).expanduser()
        rate = bank.sample_rate
        audio = read_wav(path, rate, bank.audio.shape[1])
        audio.flags.writeable = False
        return cls(path, audio, rate)

    @classmethod
    def browse(cls, bank, path):
        """Bound decoding, even for files much longer than a pad can hold."""
        path = Path(path).expanduser()
        rate = bank.sample_rate
        with path.open('rb') as stream, wave.open(stream, 'rb') as wav:
            stamp = _identity(os.fstat(stream.fileno()))
            audio = read_pcm(wav, rate, rate * PREVIEW_SECONDS, excerpt=True)
            frames = max(1, round(wav.getnframes() * rate / wav.getframerate()))
        if frames > len(audio):
            _fade_excerpt(audio, rate)
        audio.flags.writeable = False
        return (cls(path, audio, rate, frames, stamp) if frames > len(audio)
                else cls(path, audio, rate))

    def cue(self):
        """Preview an already decoded WAV without fading the pad's own audio."""
        limit = self.rate * PREVIEW_SECONDS
        if len(self.audio) <= limit:
            return self.audio
        audio = self.audio[:limit].copy()
        _fade_excerpt(audio, self.rate)
        audio.flags.writeable = False
        return audio

    def complete(self, bank):
        """Never put a shortened audition, or a replacement file, on a pad."""
        if (self.full_frames or len(self.audio)) > bank.audio.shape[1]:
            raise ValueError('WAV too long for this project. Increase Seconds per pad.')
        if not self.full_frames:
            return self
        changed = 'WAV changed. Select it again.'
        if self.source_id != _identity(self.path.stat()) or self.rate != bank.sample_rate:
            raise ValueError(changed)
        wav = WavPreview.read(bank, self.path)
        if len(wav.audio) != self.full_frames or self.source_id != _identity(self.path.stat()):
            raise ValueError(changed)
        return wav


def _fade_excerpt(audio, rate):
    n = max(1, rate // 200)
    audio[-n:] = np.rint(audio[-n:] * np.linspace(1., 0., n))


def _identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def new_sound_mode(bank, pad, frames):
    """Classify a completed take or imported WAV by its final frame count."""
    if not bank.gate_ms:
        return pad
    gate = frames * 1000 >= bank.gate_ms * bank.sample_rate
    return replace(pad, mode='gate' if gate else 'one-shot')


def wav_slot(bank, wav):
    if wav.full_frames or wav.rate != bank.sample_rate or not 0 < len(wav.audio) <= bank.audio.shape[1]:
        raise ValueError('Sample format changed. Preview the file again.')
    pad = replace(bank.default_pad, name=wav.path.stem[:32], library_file=library_file(bank, wav.path))
    return wav.audio, new_sound_mode(bank, pad, len(wav.audio)), 100


def copy_wav(bank, wav, *, location=None):
    # WavPreview owns immutable PCM. Retain the sound that was auditioned,
    # even if the library file is later edited or removed.
    with bank.lock:
        bank.clipboard = (None, *wav_slot(bank, wav))
        bank.clipboard_location = location
    return 'Copied ' + wav.path.stem


def read_wav(path, rate, capacity):
    with wave.open(str(path), 'rb') as f:
        return read_pcm(f, rate, capacity)


def read_pcm(f, rate, capacity, *, excerpt=False):
    n, hz, width, channels = f.getnframes(), f.getframerate(), f.getsampwidth(), f.getnchannels()
    if channels not in (1, 2) or width not in (1, 2, 3, 4) or not 1 <= hz <= 384000:
        raise ValueError('Use mono or stereo integer PCM WAV')
    size = max(1, round(n * rate / hz))
    if not n or (not excerpt and (size > capacity or n > capacity * 24)):
        raise ValueError('Empty or too long for this project')
    if excerpt:
        size = min(size, capacity)
    if hz == rate and width == 2 and channels == 1:
        # Native library recordings need no resampling or float conversion.
        result = np.empty(size, dtype=np.int16)
        f.setpos(0)
        for start in range(0, size, 65536):
            count = min(65536, size-start)
            raw = f.readframes(count)
            if len(raw) != count * 2:
                raise ValueError('Truncated WAV')
            result[start:start+count] = np.frombuffer(raw, '<i2')
        return result
    # Decode only the input window needed for each output chunk. Use
    # absolute frame coordinates and one look-ahead frame at the join.
    result = np.empty(size, dtype=np.int16)
    for start in range(0, size, 4096):
        end = min(start + 4096, size)
        first = start * hz // rate
        stop = min(n, (end - 1) * hz // rate + 2)
        f.setpos(first)
        raw = f.readframes(stop - first)
        if len(raw) != (stop - first) * width * channels:
            raise ValueError('Truncated WAV')
        data = _decode_pcm(raw, width, channels)
        if hz != rate:
            points = np.arange(start, end) * (hz / rate) - first
            data = np.interp(points, np.arange(len(data)), data)
        result[start:end] = np.clip(np.rint(data[:end-start]), -32768, 32767)
    return result


def _decode_pcm(raw, width, channels):
    if width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        data = ((b[:, 2] << 24) | (b[:, 1] << 16) | (b[:, 0] << 8)) / 65536
    elif width == 1:
        data = (np.frombuffer(raw, np.uint8).astype(float) - 128) * 256
    else:
        data = np.frombuffer(raw, '<i' + str(width)).astype(float) / (1 if width == 2 else 65536)
    if channels == 2:
        data = data.reshape(-1, 2).mean(axis=1)
    return data


def export_wav(bank, i, path):
    with bank.lock:
        if bank.target == i or not bank.lengths[i]:
            raise ValueError('Choose a finished sample')
        pad = bank.pads[i]
        start, end = bank.bounds(i)
        data = bank.audio[i, start:end].astype('<i2', copy=False).tobytes()
    with Path(path).expanduser().open('xb') as output:
        with wave.open(output, 'wb') as f:
            f.setparams((1, 2, bank.sample_rate, 0, 'NONE', ''))
            f.writeframes(data)
    return pad


def snapshot(bank, i):
    return i, bank.audio[i, :bank.lengths[i]].copy(), bank.pads[i], bank.levels[i]


def put(bank, i, data, pad, level):
    bank.forget_voices(i)
    bank._remove_loop(i)
    bank.pending_take[i] = None
    bank.trim_history[i].clear()
    if isinstance(data, np.ndarray) and data.base is bank.spare:
        # A recording retained its predecessor as a view of the spare row.
        # Swap ownership back without copying a long clip under the audio lock.
        bank.audio.rows[i], bank.spare = bank.spare, bank.audio.rows[i]
        bank.audio.clips[i] = data
    else:
        bank.audio.publish(i)
        bank.audio[i, :len(data)] = data
    bank.lengths[i] = bank.positions[i] = len(data)
    bank.variation[i] = 1.0
    bank.pads[i], bank.levels[i] = pad, level
    bank.sound_replaced(i)


def time_stretch(data, rate, length):
    """Overlap waveform-matched grains without resampling their contents."""
    if length == len(data):
        return data.copy()
    hop = min(rate // 50, len(data) // 4, length // 4)
    if hop < 16:
        raise ValueError('Sample too short to stretch')
    source = data.astype(np.float32)
    result = np.empty(length, np.float32)
    result[:2*hop] = source[:2*hop]
    fade = np.linspace(0, 1, hop, dtype=np.float32)
    for pos in range(hop, length-hop, hop):
        count = min(2*hop, length-pos)
        center = round(pos * (len(data)-count) / (length-count))
        first = max(0, center-hop//2)
        last = min(len(data)-count, center+hop//2)
        tail = result[pos:pos+hop]
        window = source[first:last+hop]
        correlation = np.correlate(window, tail, 'valid')
        power = np.cumsum(np.r_[0., window*window], dtype=np.float64)
        offset = first + int(np.argmax(correlation / np.sqrt(1+power[hop:]-power[:-hop])))
        grain = source[offset:offset+count]
        tail += fade * (grain[:hop]-tail)
        result[pos+hop:pos+count] = grain[hop:]
    return np.rint(result).astype(np.int16)


def edit(bank, i, action, value, expected_version=None):
    """Destructive operations retain undo history, including both ends of a move."""
    location = None
    with bank.lock:
        if not bank.valid_sound(i):
            raise ValueError('Invalid slot')
        version = bank.version
        if expected_version is not None and version != expected_version:
            raise ValueError("Project changed. Retry the edit.")
        if bank.readonly or bank.recording:
            raise ValueError('Use a writable project and finish recording')
        if action == 'stretch':
            if bank.pads[i].locked or not bank.lengths[i] or not 50 <= value <= 200:
                raise ValueError('Choose an unlocked sample and 50–200% duration')
            start, end = bank.bounds(i)
            length = round((end-start)*value/100)
            if length > bank.audio.shape[1]:
                raise ValueError('Result exceeds pad capacity')
            source = bank.audio[i, start:end].copy()
    if action == 'stretch':
        stretched = time_stretch(source, bank.sample_rate, length)
    if action == 'import':
        wav = value if isinstance(value, WavPreview) else WavPreview.read(bank, value)
    with bank.lock:
        if (expected_version is not None and action in ('paste', 'paste_audio', 'import')
                and i != bank.sound_slot(pad_number(i))):
            raise ValueError('Layer changed. Try again.')
        if bank.version != version or bank.recording:
            raise ValueError('Project changed. Try again')
        if bank.pads[i].locked and action != 'settings':
            raise ValueError('Unlock in Shortcuts')
        if action in ('copy', 'move') and bank.valid_sound(value) and bank.pads[value].locked:
            raise ValueError('Destination pad locked')
        size = bank.lengths[i]
        if action == 'stretch':
            bank.remember_edit([snapshot(bank, i)], action.capitalize())
            pad = replace(bank.pads[i], trim_start=0, trim_end=0, loop_start=0, loop_end=0)
            put(bank, i, stretched, pad, bank.levels[i])
        elif action in ('paste', 'paste_audio'):
            if bank.clipboard is None:
                raise ValueError('Copy a slot first')
            _, data, pad, level = bank.clipboard
            location = bank.clipboard_location
            if action == 'paste_audio':
                end = pad.trim_end or len(data)
                data = data[pad.trim_start:end]
                pad = replace(bank.pads[i], trim_start=0, trim_end=0, loop_start=0, loop_end=0,
                              library_file=pad.library_file)
                level = bank.levels[i]
            bank.remember_edit([snapshot(bank, i)], action.capitalize())
            put(bank, i, data, replace(pad, locked=False), level)
        elif action == 'settings':
            if len(value) == 1:
                field, setting = next(iter(value.items()))
                if bank.set_linked(i, field, setting):
                    return
            pad = replace(bank.pads[i], **value)
            if pad == bank.pads[i]:
                return
            if 'locked' not in value and not bank.pads[i].locked:
                key = next(iter(value)) if len(value) == 1 else 'settings'
                bank.remember_pad(i, key, merge=type(value.get(key)) is int)
            if pad.mode != bank.pads[i].mode:
                bank.forget_voices(i)
                bank._remove_loop(i)
                bank.positions[i] = bank.lengths[i]
            bank.apply_pad_settings(i, pad)
        elif action == 'slot_preset':
            if bank.pending_take[i] is not None:
                raise ValueError('Wait for the recording to finish')
            bank.remember_edit([snapshot(bank, i)], 'Slot preset')
            put(bank, i, *value)
        elif action == 'import':
            data, pad, level = wav_slot(bank, wav)
            bank.remember_edit([snapshot(bank, i)], action.capitalize())
            put(bank, i, data, pad, level)
        elif not size:
            raise ValueError('Choose a recorded slot')
        elif action == 'trim':
            start, end = value
            if not 0 <= start < end <= size:
                raise ValueError('Require 0 <= start < end <= sample length')
            original = snapshot(bank, i)
            bank.remember_edit([original], 'Trim')
            put(bank, i, original[1][start:end], replace(original[2], trim_start=0, trim_end=0, loop_start=0, loop_end=0), original[3])
        elif action in ('copy', 'move'):
            if not bank.valid_sound(value) or value == i:
                raise ValueError('Choose a different destination slot')
            if bank.lengths[value]:
                raise ValueError('Destination occupied. Choose an empty slot')
            bank.remember_edit([snapshot(bank, value)], action.capitalize())
            original = snapshot(bank, i)
            put(bank, value, *original[1:])
            if action == 'move':
                bank.previous.append(original)
                put(bank, i, [], bank.default_pad, 100)
        else:
            raise ValueError('Unknown sample edit')
        if action != 'settings':
            bank.raw = None
        bank.version += 1
    if location:
        from sample_library import remember
        remember(bank, location)
