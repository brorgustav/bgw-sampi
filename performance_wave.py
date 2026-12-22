"""Write the final output to a stereo WAV outside the audio callback."""
from collections import deque
from datetime import datetime
from pathlib import Path
from threading import Thread
import time
import wave

import numpy as np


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

    def capture(self, data):
        if self.active:
            if len(self.blocks) >= 512:
                self.error = 'Disk too slow. Recording stopped.'
                self.active = False
            else:
                self.blocks.append(bytes(data))

    def write(self):
        try:
            with self.path.open('xb') as file, wave.open(file, 'wb') as output:
                output.setparams((2, 2, self.rate, 0, 'NONE', ''))
                while self.active or self.blocks:
                    if not self.blocks:
                        time.sleep(.005)
                        continue
                    data = self.blocks.popleft()
                    if self.channels == 1:
                        data = np.frombuffer(data, dtype=np.int16).repeat(2).tobytes()
                    output.writeframesraw(data)
                    if output.tell() >= 1_070_000_000:
                        self.active = False
                        self.error = 'WAV size limit reached'
        except (OSError, wave.Error) as exc:
            self.error = str(exc)
            self.active = False

    def close(self):
        self.active = False
        if self.worker:
            self.worker.join()
            self.worker = None
