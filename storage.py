"""Portable bank format: 16 mono PCM WAV files, including empty pads."""
import io
import threading
import sys
import os
from pathlib import Path
import tempfile
import wave
import zipfile

import numpy as np


def name(i):
    return f'pad-{i+1:02}.wav'


def save(bank, rate, path):
    # Serialize manual and automatic saves without blocking playback on disk I/O.
    with bank.storage_lock:
        return _save(bank, rate, Path(path))


def _save(bank, rate, path):
    with bank.lock:
        if bank.recording:
            raise ValueError('Finish recording before saving')
        version = bank.version
        lengths = bank.lengths.copy()
        levels = bytes(bank.levels)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with zipfile.ZipFile(temp, 'w') as archive:
            # Keep all 16 WAV files compatible with older releases.
            archive.comment = b'Sampi-levels-1:' + levels
            for i, size in enumerate(lengths):
                # Any edit invalidates this snapshot before publication.
                raw = bank.audio[i, :size].astype('<i2', copy=False).tobytes()
                buffer = io.BytesIO()
                with wave.open(buffer, 'wb') as wav:
                    wav.setparams((1, 2, rate, size, 'NONE', ''))
                    wav.writeframes(raw)
                archive.writestr(name(i), buffer.getvalue())
        with bank.lock:
            if bank.version != version:
                raise ValueError('Bank changed during save. Try again')
        os.replace(temp, path)
        with bank.lock:
            # Edits during replacement remain dirty for the next save.
            bank.saved_version = version
            bank.save_error = ''
        return version
    finally:
        temp.unlink(missing_ok=True)


def load(bank, rate, path):
    with bank.storage_lock:
        return _load(bank, rate, path)


def _load(bank, rate, path):
    with bank.lock:
        version = bank.version
        if bank.recording:
            raise ValueError('Finish recording before loading')
    audio = np.zeros_like(bank.audio)
    lengths = []
    with zipfile.ZipFile(path) as archive:
        levels = [100]*16
        if archive.comment.startswith(b'Sampi-levels-1:'):
            levels = list(archive.comment.split(b':',1)[1])
            if len(levels) != 16 or max(levels) > 150:
                raise ValueError('Invalid pad levels')
        if sorted(archive.namelist()) != [name(i) for i in range(16)]:
            raise ValueError('Expected 16 pad files')
        for i in range(16):
            entry = archive.getinfo(name(i))
            if entry.file_size > audio.shape[1]*2 + 44:
                raise ValueError(f'{entry.filename} exceeds recording capacity')
            with wave.open(io.BytesIO(archive.read(entry)), 'rb') as wav:
                if wav.getframerate() != rate:
                    raise ValueError(f'Bank requires --rate {wav.getframerate()}')
                n = wav.getnframes()
                if (wav.getnchannels(), wav.getsampwidth()) != (1, 2) or entry.file_size != 44+2*n:
                    raise ValueError('Expected mono 16-bit Sampi WAV')
                audio[i, :n] = np.frombuffer(wav.readframes(n), dtype='<i2').reshape(n)
                lengths.append(n)
    with bank.lock:
        if version != bank.version or bank.recording:
            raise ValueError('Bank changed during load')
        bank.stop()
        bank.previous = bank.raw = None
        bank.available = 0
        bank.audio = audio
        bank.levels = levels
        bank.lengths = lengths
        bank.positions = lengths.copy()
        bank.version += 1
        bank.saved_version = bank.version


class Autosave:
    """Save completed edits away from the real-time audio callbacks."""
    def __init__(self, bank, rate, path):
        self.bank, self.rate, self.path = bank, rate, path
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)

    def flush(self):
        b = self.bank
        if not b.recording and b.saved_version != b.version:
            try:
                save(b, self.rate, self.path)
                b.save_error = ''
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                if isinstance(exc, ValueError) and (b.recording or 'changed' in str(exc)):
                    return
                if b.save_error != str(exc):
                    print(f'Autosave failed: {exc}', file=sys.stderr)
                b.save_error = str(exc)

    def watch(self):
        while not self.stop.wait(2):
            self.flush()

    def __enter__(self):
        self.bank.autosave = True
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.bank.autosave = False
        self.stop.set()
        self.thread.join()
        self.bank.stop()
        self.flush()
        if self.bank.save_error and not exc[0]:
            raise OSError(self.bank.save_error)
