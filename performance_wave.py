"""Write the final output to a stereo WAV outside the audio callback."""
from collections import deque
from datetime import datetime
from pathlib import Path
from threading import Thread
import time
import fcntl
import os
import struct
import re
from durable import publish
import wave

import numpy as np


def folder(value):
    return Path(value).expanduser() if value else Path.home() / 'Sampi' / 'Performances'


def announce(bank, message, short=None, controls=None):
    panel = getattr(bank, 'panel', None)
    controls = controls or getattr(panel, 'controls', None)
    if controls:
        controls.say(message)
    if panel and not panel.modal:
        panel.touch()
        panel.notice(short or message)


def toggle(bank, controls=None):
    """One master recorder for the Record menu, mapped keys and HAT buttons."""
    writer = getattr(bank, 'mix_writer', None)
    panel = getattr(bank, 'panel', None)
    if not writer:
        message = 'Mix WAV unavailable'
    elif writer.active:
        # The writer drains the queue and finalizes the header off the UI thread.
        writer.active = False
        message = 'Saving mix WAV'
    elif writer.worker:
        message = 'Saving mix WAV'
    elif 'output' in getattr(getattr(panel, 'monitor', None), 'reconnecting', ''):
        message = 'Audio offline'
    else:
        try:
            writer.start()
            message = 'Recording mix to WAV'
        except (OSError, RuntimeError) as exc:
            message = f'WAV error: {exc}'
    announce(bank, message, controls=controls)


def recover(directory):
    """Repair only our own interrupted stereo PCM files, skipping active writers."""
    for path in directory.glob('mix-*.wav.part'):
        # The export directory may also contain another application's files.
        if path.is_symlink() or not re.fullmatch(r'mix-[0-9]{8}-[0-9]{6}-[0-9]{6}\.wav\.part', path.name):
            continue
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
        self.directory = folder(directory)
        self.active = False
        self.error = ''
        self.worker = None
        self.blocks = deque()

    def start(self):
        if self.worker:
            raise RuntimeError('Finish the current mix WAV first')
        # Freeze the destination before starting. An in-app folder change
        # applies to the next take, even if this one is still being flushed.
        self.path = self.directory / datetime.now().strftime('mix-%Y%m%d-%H%M%S-%f.wav')
        self.error = ''
        self.blocks = deque()
        self.active = True
        self.worker = Thread(target=self.write, name='Sampi mix writer')
        try:
            self.worker.start()
        except RuntimeError:
            self.active = False
            self.worker = None
            raise

    def poll(self, bank):
        """Report completion (including disk failures) once, from the control loop."""
        if self.active or not self.worker or self.worker.is_alive():
            return
        self.close()
        if self.error:
            announce(bank, 'Mix WAV: ' + self.error, 'WAV error'.ljust(16) + self.error)
        else:
            announce(bank, f'Saved {self.path}', 'Mix WAV saved'.ljust(16) + self.path.stem[4:19])
        return self.error or f'Saved {self.path}'

    def capture(self, data, level=100):
        if self.active:
            if len(self.blocks) >= 512:
                self.error = 'Disk too slow. Recording stopped.'
                self.active = False
            else:
                self.blocks.append((bytes(data), level, self.channels))

    def write(self):
        try:
            directory = self.path.parent
            directory.mkdir(parents=True, exist_ok=True)
            recover(directory)
            if self.path.exists():
                raise FileExistsError('Mix filename already exists. Try again.')
            partial = self.path.with_suffix('.wav.part')
            with partial.open('xb') as file, wave.open(file, 'wb') as output:
                fcntl.flock(file, fcntl.LOCK_EX)
                checkpoint = self.rate * 5
                output.setparams((2, 2, self.rate, 0, 'NONE', ''))
                while self.active or self.blocks:
                    if not self.blocks:
                        time.sleep(.005)
                        continue
                    data, level, channels = self.blocks.popleft()
                    if level != 100:
                        # The physical mixer's attenuation isn't in the PCM.
                        # Apply it to the WAV on the writer thread only.
                        from audio_settings import scale
                        data = bytearray(data)
                        scale(data, level)
                    if channels == 1:
                        data = np.frombuffer(data, dtype=np.int16).repeat(2).tobytes()
                    if output.tell() + len(data) // 4 > (2**32-37) // 4:
                        self.active = False
                        self.error = 'WAV size limit reached'
                        break
                    output.writeframesraw(data)
                    if output.tell() >= checkpoint:
                        file.flush()
                        os.fsync(file.fileno())
                        checkpoint += self.rate * 5
                frames = output.tell()
            if not frames:
                partial.unlink()
                self.error = self.error or 'No audio received'
                return
            if self.path.exists():
                raise FileExistsError('Mix filename in use. Kept .wav.part')
            publish(partial, self.path)
        except (OSError, wave.Error, ValueError, struct.error) as exc:
            self.error = str(exc)
        finally:
            self.active = False
            self.blocks.clear()

    def close(self):
        self.active = False
        if self.worker:
            self.worker.join()
            self.worker = None
