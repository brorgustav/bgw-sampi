"""Pad editing, bank metadata and PCM interchange."""
from dataclasses import dataclass, replace
from pathlib import Path
import wave

import numpy as np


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
    choke: int = 0
    crossfade: int = 0

    @property
    def speed(self):
        return 2**((self.pitch + self.fine/100)/12) if self.pitch or self.fine else 1

    def __post_init__(self):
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
        for field, low, high in [('choke', 0, 16), ('crossfade', 0, 100), ('pitch', -24, 24), ('fine', -100, 100), ('transpose', -24, 24), ('cents', -100, 100), ('pan', -100, 100), ('attack', 0, 5000), ('release', 0, 5000)]:
            v = getattr(self, field)
            if type(v) is not int or not low <= v <= high:
                raise ValueError(f'{field} must be {low} to {high}')


DEFAULT_LIBRARY = '~/Sampi/Samples'


def library_path(bank):
    return Path(bank.sample_dir or DEFAULT_LIBRARY).expanduser()


def library_files(bank):
    root = library_path(bank)
    if not root.exists():
        return []
    return sorted((p for p in root.iterdir() if p.suffix.lower() == '.wav' and p.is_file()),
                  key=lambda p: p.name.casefold())


def save_sample(bank, i, name):
    name = name.strip()
    if name.lower().endswith('.wav'):
        name = name[:-4].strip()
    if not name or not name.isprintable() or name.startswith('.') or '/' in name or chr(92) in name:
        raise ValueError('Enter a filename without folders')
    root = library_path(bank)
    root.mkdir(parents=True, exist_ok=True)
    path = root / (name + '.wav')
    export_wav(bank, i, path)
    return path


def copy_slot(bank, i):
    with bank.lock:
        if not 0 <= i < len(bank.lengths) or bank.target == i or not bank.lengths[i]:
            raise ValueError('Choose a finished sample')
        bank.clipboard = snapshot(bank, i)


def read_wav(path, rate, capacity):
    with wave.open(str(path), 'rb') as f:
        n, hz, width, channels = f.getnframes(), f.getframerate(), f.getsampwidth(), f.getnchannels()
        if channels not in (1, 2) or width not in (1, 2, 3, 4) or not 1 <= hz <= 384000:
            raise ValueError('Use mono or stereo integer PCM WAV')
        size = round(n * rate / hz)
        if not n or size < 1 or size > capacity or n > capacity * 8:
            raise ValueError('Empty or too long for this bank')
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
        start, end = bank.bounds(i)
        data = bank.audio[i, start:end].astype('<i2', copy=False).tobytes()
    with Path(path).expanduser().open('xb') as output:
        with wave.open(output, 'wb') as f:
            f.setparams((1, 2, bank.sample_rate, 0, 'NONE', ''))
            f.writeframes(data)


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
    bank.pads[i], bank.levels[i] = pad, level


def edit(bank, i, action, value):
    """Destructive operations retain one undo, including both ends of a move."""
    if not 0 <= i < 16:
        raise ValueError('Invalid slot')
    with bank.lock:
        version = bank.version
        if bank.readonly or bank.recording:
            raise ValueError('Use a writable bank and finish recording')
    if action == 'import':
        path = Path(value).expanduser()
        data = read_wav(path, bank.sample_rate, bank.audio.shape[1])
    with bank.lock:
        if bank.version != version or bank.recording:
            raise ValueError('Bank changed. Try again')
        size = bank.lengths[i]
        if action in ('paste', 'paste_audio'):
            if bank.clipboard is None:
                raise ValueError('Copy a slot first')
            _, data, pad, level = bank.clipboard
            if action == 'paste_audio':
                end = pad.trim_end or len(data)
                data = data[pad.trim_start:end]
                pad = replace(bank.pads[i], trim_start=0, trim_end=0, loop_start=0, loop_end=0)
                level = bank.levels[i]
            bank.previous = [snapshot(bank, i)]
            put(bank, i, data, pad, level)
        elif action == 'settings':
            pad = replace(bank.pads[i], **value)
            if pad.mode != bank.pads[i].mode:
                bank.forget_voices(i)
                bank._remove_loop(i)
                bank.positions[i] = bank.lengths[i]
            bank.pads[i] = pad
        elif action == 'import':
            pad = Pad(name=path.stem[:32])
            bank.previous = [snapshot(bank, i)]
            put(bank, i, data, pad, 100)
        elif not size:
            raise ValueError('Choose a recorded slot')
        elif action == 'trim':
            start, end = value
            if not 0 <= start < end <= size:
                raise ValueError('Require 0 <= start < end <= sample length')
            original = snapshot(bank, i)
            bank.previous = [original]
            put(bank, i, original[1][start:end], replace(original[2], trim_start=0, trim_end=0, loop_start=0, loop_end=0), original[3])
        elif action in ('copy', 'move'):
            if not 0 <= value < 16 or value == i:
                raise ValueError('Choose a different destination slot')
            if bank.lengths[value]:
                raise ValueError('Destination occupied. Choose an empty slot')
            bank.previous = [snapshot(bank, value)]
            original = snapshot(bank, i)
            put(bank, value, *original[1:])
            if action == 'move':
                bank.previous.append(original)
                put(bank, i, [], Pad(), 100)
        else:
            raise ValueError('Unknown sample edit')
        if action != 'settings':
            bank.raw = None
        bank.version += 1
