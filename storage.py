"""Portable bank format: 16 mono PCM WAV files, including empty pads."""
import io
import json
from dataclasses import asdict
from samples import Pad
from sequencer import Sequencer
from effects import FX, Bus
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
        if any(bank.pending_take):
            raise ValueError("Finishing recording, retry shortly")
        version = bank.version
        sequence = bank.seq.snapshot(bank.tempo)
        lengths = bank.lengths.copy()
        levels = bytes(bank.levels)
        pads, fx = bank.pads.copy(), bank.bus.fx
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
            # Older builds still see their 16 WAV files and original level comment.
            archive.getinfo(name(1)).comment = b'Sampi-seq-1:' + json.dumps(
                sequence, separators=(',', ':')).encode()
            pad_data = [asdict(pad) for pad in pads]
            loops = [[p.pop('loop_start'), p.pop('loop_end')] for p in pad_data]
            tuning = [[p.pop('transpose'), p.pop('cents')] for p in pad_data]
            slot_pitch = [[p.pop('pitch'), p.pop('fine')] for p in pad_data]
            metadata = dict(slot_pitch=slot_pitch, pads=pad_data, fx=asdict(fx), loop_ranges=loops, tuning=tuning)
            archive.getinfo(name(0)).comment = b'Sampi-v2:' + json.dumps(metadata).encode()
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


def _load(bank, rate, path, switching=False):
    with bank.lock:
        version = bank.version
        if switching and version != bank.saved_version:
            raise ValueError('Save your bank with K before switching')
        if bank.recording:
            raise ValueError('Finish recording before loading')
    from recording import Rows
    audio = Rows(bank.audio.shape[1])
    lengths = []
    with zipfile.ZipFile(path) as archive:
        levels = [100]*16
        if archive.comment.startswith(b'Sampi-levels-1:'):
            levels = list(archive.comment.split(b':',1)[1])
            if len(levels) != 16 or max(levels) > 150:
                raise ValueError('Invalid pad levels')
        if sorted(archive.namelist()) != [name(i) for i in range(16)]:
            raise ValueError('Expected 16 pad files')
        data = archive.getinfo(name(1)).comment
        seq, tempo = Sequencer.load(json.loads(data.split(b':', 1)[1])
                                    if data.startswith(b'Sampi-seq-1:') else None)
        metadata = archive.getinfo(name(0)).comment
        pads, fx = [Pad() for _ in range(16)], FX()
        if metadata.startswith(b'Sampi-v2:'):
            try:
                obj = json.loads(metadata[len(b'Sampi-v2:'):])
                loops = obj.get('loop_ranges', [[0, 0]]*16)
                tuning = obj.get('tuning', [[0, 0]]*16)
                slot_pitch = obj.get('slot_pitch', [[0, 0]]*16)
                if len(slot_pitch) != 16 or len(loops) != 16 or len(obj['pads']) != 16 or len(tuning) != 16:
                    raise ValueError('Expected 16 loop ranges')
                pads = [Pad(**item, loop_start=a, loop_end=b, transpose=t, cents=c, pitch=p, fine=f)
                        for item, (a, b), (t, c), (p, f) in zip(obj['pads'], loops, tuning, slot_pitch)]
                fx = FX(**obj['fx'])
                if len(pads) != 16:
                    raise ValueError('Expected 16 pad settings')
            except (TypeError, KeyError, ValueError, RecursionError) as exc:
                raise ValueError('Invalid sample or effect settings') from exc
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
                if pads[i].loop_end > n or pads[i].trim_end > n or pads[i].trim_start >= max(1, n):
                    raise ValueError('Playback range outside clip')
                lengths.append(n)
    with bank.lock:
        if version != bank.version or bank.recording:
            raise ValueError('Bank changed during load')
        bank.stop()
        bank.previous = bank.raw = None
        bank.available = 0
        bank.pending_take = [None]*16
        for history in bank.trim_history:
            history.clear()
        bank.wave_cache = {}
        bank.trim_flash = None
        bank.seq, bank.tempo = seq, tempo
        bank.taps.clear()
        bank.audio = audio
        bank.sample_rate = rate
        bank.pads, bank.bus = pads, Bus(fx, rate, len(bank.mix))
        bank.selected = 0
        bank.mute.clear()
        bank.solo.clear()
        bank.save_error = ''
        if switching:
            bank.project = Path(path)
            bank.key_mode(False)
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
        if not b.recording and not any(b.pending_take) and b.saved_version != b.version:
            try:
                with b.storage_lock:
                    if b.saved_version != b.version:
                        _save(b, self.rate, Path(b.project or self.path))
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

def switch(bank, rate, path, create=False):
    """Switch only from a clean bank. The autosaver shares this lock."""
    path = Path(path)
    with bank.storage_lock:
        if bank.readonly:
            raise ValueError('Read-only bank')
        if create:
            from bank import Bank
            with bank.lock:
                if bank.recording or bank.version != bank.saved_version:
                    raise ValueError('Finish recording and save with K first')
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as temp:
                empty = Path(temp) / 'empty.zip'
                save(Bank(1, 1), rate, empty)
                os.link(empty, path)
        _load(bank, rate, path, switching=True)


def trash_bank(bank, path):
    """Move a sibling bank out of the picker without overwriting older deletions."""
    path = Path(path)
    with bank.storage_lock:
        current = Path(bank.project)
        if bank.readonly:
            raise ValueError('Read-only bank')
        if (path.parent != current.parent or path.suffix != '.zip'
                or path.is_symlink() or not path.is_file()):
            raise ValueError('Select a bank file in the current folder')
        if path == current or (current.exists() and path.samefile(current)):
            raise ValueError('Open another bank before deleting this one')
        with zipfile.ZipFile(path) as archive:
            if sorted(archive.namelist()) != [name(i) for i in range(16)]:
                raise ValueError('Not a Sampi bank')
        trash = current.parent / '.trash'
        if trash.is_symlink():
            raise ValueError('Trash folder cannot be a shortcut')
        trash.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=trash, prefix='bank-'))
        try:
            return path.rename(folder / path.name)
        except OSError:
            folder.rmdir()
            raise
