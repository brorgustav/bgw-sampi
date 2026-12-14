"""Portable bank format: 16 mono PCM WAV files, including empty pads."""
import io
import os
from pathlib import Path
import tempfile
import wave
import zipfile

import numpy as np


def name(i):
    return f'pad-{i+1:02}.wav'


def save(bank, rate, path):
    path = Path(path)
    with bank.lock:
        if bank.recording:
            raise ValueError('Finish recording before saving')
        version = bank.version
        lengths = bank.lengths.copy()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with zipfile.ZipFile(temp, 'w') as archive:
            for i, size in enumerate(lengths):
                # Capture is the only writer. Reject concurrent edits below.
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
        return version
    finally:
        temp.unlink(missing_ok=True)


def load(bank, rate, path):
    with bank.lock:
        version = bank.version
        if bank.recording:
            raise ValueError('Finish recording before loading')
    audio = np.zeros_like(bank.audio)
    lengths = []
    with zipfile.ZipFile(path) as archive:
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
                    raise ValueError('Expected mono 16-bit SamplePi WAV')
                audio[i, :n] = np.frombuffer(wav.readframes(n), dtype='<i2').reshape(n)
                lengths.append(n)
    with bank.lock:
        if version != bank.version or bank.recording:
            raise ValueError('Bank changed during load')
        bank.stop()
        bank.previous = bank.raw = None
        bank.available = 0
        bank.audio = audio
        bank.lengths = lengths
        bank.positions = lengths.copy()
        bank.version += 1
