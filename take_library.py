"""Bounded snapshots for opt-in recording exports. No storage calls from audio."""
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
import time

import numpy as np

from durable import publish_wav
from sound_layers import label
from samples import DEFAULT_LIBRARY, Pad, link_recording


@dataclass(eq=False)
class Draft:
    writer: object
    take_id: int
    slot: int
    root: str
    rate: int
    timestamp: int
    audio: np.ndarray
    pad: Pad

    def queue(self):
        self.writer.jobs.put(self)

    def save(self):
        seconds, ns = divmod(self.timestamp, 1_000_000_000)
        stamp = datetime.fromtimestamp(seconds).strftime('%Y%m%d-%H%M%S')
        name = f'{stamp}-{ns//1000:06} Pad {label(self.slot)}.wav'
        folder = Path(self.root).expanduser() / 'Recordings'
        return publish_wav(folder / name, self.audio, self.rate)


class LibraryWriter:
    def __init__(self, bank):
        self.bank = bank
        capacity = bank.audio.shape[1]
        # One current take plus 1–3 pending writes. Avoid an unbounded queue
        # of long takes on a Zero when removable storage is slow or stalls.
        count = max(2, min(4, (12 * 1024 * 1024) // (2 * capacity)))
        self.free = deque(np.empty(capacity, np.int16) for _ in range(count))
        self.current = self.free.popleft()
        self.spares = len(self.free)
        self.jobs = SimpleQueue()
        self.worker = Thread(target=self._run, name='Sampi library', daemon=True)
        self.worker.start()

    @property
    def busy(self):
        # A draft owns a spare until its WAV has been published, even if the
        # worker has already removed it from the queue.
        return len(self.free) < self.spares

    def prepare(self, slot, start, fade):
        """Under bank.lock. Only the short faded edges changed since capture."""
        b = self.bank
        try:
            spare = self.free.popleft()
        except IndexError:
            self._report(b.take_id, slot, 'Storage busy')
            return None
        n = b.lengths[slot]
        audio = self.current[start:start+n]
        self.current = spare
        if fade >= 2:
            audio[:fade] = b.audio[slot, :fade]
            audio[-fade:] = b.audio[slot, n-fade:n]
        return Draft(self, b.take_id, slot, b.sample_dir or DEFAULT_LIBRARY,
                     b.sample_rate, time.time_ns(), audio, b.pads[slot])

    def _report(self, take_id, slot, error=''):
        b = self.bank
        if error:
            b.library_missed += 1
            b.library_error = f'Pad {label(slot)} · {error}'
        # A late success must not erase a newer storage-busy warning.
        if error or not b.library_notice or take_id >= b.library_notice[0]:
            title = 'WAV not saved' if error else 'WAV saved'
            b.library_notice = (take_id, f'{title} {label(slot)}', error or 'Recordings')

    def _run(self):
        while (job := self.jobs.get()) is not None:
            try:
                path = job.save()
                link_recording(self.bank, job.slot, job.pad, path)
                error = ''
            except Exception as exc:
                # A failed drive must not kill the worker or leak a buffer.
                error = getattr(exc, 'strerror', None) or str(exc) or 'Write failed'
            finally:
                self.free.append(job.audio.base)
            with self.bank.lock:
                self._report(job.take_id, job.slot, error)

    def close(self):
        # The take processor has finished submitting normalized drafts.
        self.jobs.put(None)
        self.worker.join()
