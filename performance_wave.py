"""Write the final output to a stereo WAV outside the audio callback."""
from collections import deque
from datetime import datetime
from pathlib import Path
from threading import Thread
import time
import fcntl
import os
import struct
from durable import publish
import wave

import numpy as np


def recover(directory):
    """Repair only our own interrupted stereo PCM files, skipping active writers."""
    for path in directory.glob('mix-*.wav.part'):
        target = path.with_suffix('')
        if target.exists():
            continue
        with path.open('r+b') as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            header = file.read(44)
            if (len(header) != 44 or header[:4] != b'RIFF' or header[8:16] != b'WAVEfmt '
                    or header[36:40] != b'data' or struct.unpack_from('<HH', header, 20) != (1, 2)
                    or struct.unpack_from('<HH', header, 32) != (4, 16)):
                continue
            size = (os.fstat(file.fileno()).st_size - 44) // 4 * 4
            if not 0 < size < 2**32-36:
                continue
            file.truncate(44+size)
            file.seek(4)
            file.write(struct.pack('<I', size+36))
            file.seek(40)
            file.write(struct.pack('<I', size))
            file.flush()
            publish(path, target)


class PerformanceWave:
    def __init__(self, rate, channels, directory=None):
        self.rate = rate
        self.channels = channels
        self.directory = directory or Path.home() / 'Sampi' / 'Performances'
        self.active = False
        self.error = ''
        self.worker = None
        self.blocks = deque()

    def start(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / datetime.now().strftime('mix-%Y%m%d-%H%M%S-%f.wav')
        self.error = ''
        self.blocks = deque()
        self.active = True
        self.worker = Thread(target=self.write, name='Sampi mix writer')
        self.worker.start()

    def capture(self, data, level=100):
        if self.active:
            if len(self.blocks) >= 512:
                self.error = 'Disk too slow. Recording stopped.'
                self.active = False
            else:
                self.blocks.append((bytes(data), level))

    def write(self):
        try:
            recover(self.directory)
            partial = self.path.with_suffix('.wav.part')
            with partial.open('xb') as file, wave.open(file, 'wb') as output:
                fcntl.flock(file, fcntl.LOCK_EX)
                checkpoint = self.rate * 5
                output.setparams((2, 2, self.rate, 0, 'NONE', ''))
                while self.active or self.blocks:
                    if not self.blocks:
                        time.sleep(.005)
                        continue
                    data, level = self.blocks.popleft()
                    if level != 100:
                        # The physical mixer's attenuation isn't in the PCM.
                        # Apply it to the WAV on the writer thread only.
                        from audio_settings import scale
                        data = bytearray(data)
                        scale(data, level)
                    if self.channels == 1:
                        data = np.frombuffer(data, dtype=np.int16).repeat(2).tobytes()
                    output.writeframesraw(data)
                    if output.tell() >= checkpoint:
                        file.flush()
                        os.fsync(file.fileno())
                        checkpoint += self.rate * 5
                    if output.tell() >= 1_070_000_000:
                        self.active = False
                        self.error = 'WAV size limit reached'
            publish(partial, self.path)
        except (OSError, wave.Error) as exc:
            self.error = str(exc)
            self.active = False

    def close(self):
        self.active = False
        if self.worker:
            self.worker.join()
            self.worker = None
