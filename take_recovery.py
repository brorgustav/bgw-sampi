"""Keep a failed capture separate from both the original pad and its undo history."""
from dataclasses import dataclass, replace
from pathlib import Path
import os
import tempfile
import time
import wave

from durable import publish_new
import samples


def report(bank, slot, status, partial=False):
    # The TUI and the standalone panel consume this event independently.
    bank.capture_notice = (f'Input lost {slot+1:02}', status, partial)
    bank.live_notice = f'Input lost on pad {slot+1:02}. {status}.'
    if partial:
        bank.live_notice += ' O then V for partial take.'


@dataclass(eq=False)
class InterruptedTake:
    slot: int
    audio: object
    rate: int
    version: int
    path: Path = None
    identity: tuple = None
    error: str = ''
    job: object = None

    @staticmethod
    def _identity(path):
        st = path.lstat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns

    def archive(self, root, bank):
        """Only run on the take worker. A stalled USB drive must not hold the bank."""
        folder = root / 'Recovered'
        path = folder / f'Pad {self.slot+1:02} interrupted {time.time_ns()}.wav'
        try:
            if folder.is_symlink():
                raise OSError('Recovered cannot be a shortcut')
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                draft = Path(temp) / 'capture.wav'
                with draft.open('xb') as f:
                    with wave.open(f, 'wb') as out:
                        out.setparams((1, 2, self.rate, 0, 'NONE', ''))
                        out.writeframes(memoryview(self.audio.astype('<i2', copy=False)))
                    f.flush()
                    os.fsync(f.fileno())
                publish_new(draft, path)
                self.identity = self._identity(path)
                self.path = path
        except (OSError, wave.Error) as exc:
            self.error = str(exc)
            with bank.lock:
                if bank.interrupted is self and self.path is None:
                    report(bank, self.slot, 'Partial in RAM', True)

    def keep(self, bank):
        with bank.lock:
            i = self.slot
            if (bank.interrupted is not self or self.version != bank.version or bank.readonly
                    or bank.recording or bank.pads[i].locked or any(bank.pending_take)):
                raise ValueError('Bank changed or busy. Check Recovered in the library.')
            pad = replace(bank.pads[i], trim_start=0, trim_end=0, loop_start=0, loop_end=0)
            if bank.gate_ms:
                mode = 'gate' if len(self.audio)*1000 >= self.rate*bank.gate_ms else 'one-shot'
                pad = replace(pad, mode=mode)
            bank.remember_edit([samples.snapshot(bank, i)])
            samples.put(bank, i, self.audio, pad, bank.levels[i])
            bank.raw = None
            bank.version += 1
            bank.interrupted = bank.capture_notice = None
            bank.stop_preview(self.audio)

    def discard(self, bank):
        if self.job is not None and not self.job.done():
            raise ValueError('Finishing recovery WAV. Retry shortly.')
        if bank.interrupted is not self:
            raise ValueError('Take changed. Reopen review.')
        if self.path is not None:
            try:
                if self._identity(self.path) != self.identity:
                    raise ValueError('Recovered WAV changed. File preserved.')
                self.path.unlink()
            except FileNotFoundError:
                pass
        with bank.lock:
            if bank.interrupted is self:
                bank.interrupted = bank.capture_notice = None
            bank.stop_preview(self.audio)


def interrupt(bank):
    """Called under the bank lock by device recovery, never by the render callback."""
    i, owner = bank.target, bank.owner
    report(bank, i, 'Take cancelled')
    if bank.armed:
        bank.release(owner)
        return
    original = bank.previous[0][1]
    if not len(original) and bank.lengths[i]:
        bank.release(owner)
        report(bank, i, 'Partial on pad')
        return
    bank.target = bank.owner = None
    # Undo already snapshots the interrupted frames and restores the original
    # published audio row, including pinned loop markers. Own that snapshot here.
    if not bank.restore():
        return
    audio = bank.redo_stack.pop()[0][1]
    if not len(audio):
        return
    take = bank.interrupted = InterruptedTake(i, audio, bank.sample_rate, bank.version)
    report(bank, i, 'Original kept', True)
    if bank.processing is not None:
        take.job = bank.processing.submit(take.archive, samples.library_path(bank), bank)
