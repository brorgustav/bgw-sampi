import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock
import numpy as np
from bank import Bank
from test_audio_recovery import stream, HostError
from audio_recovery import AudioStreams
from warning_monitor import WarningMonitor


class EngineBlocks(unittest.TestCase):
    def test_ring_and_interruption(self):
        b = Bank(128, 16, 1000, preroll_ms=5, trim_db=0)
        b.capture(np.arange(4, dtype='i2'), 1)
        b.capture(np.arange(4,8, dtype='i2'), 1)
        b.record()
        b.release()
        self.assertEqual(b.audio[0,:5].tolist(), [3,4,5,6,7])
        b.record()
        b.capture(np.ones(6, dtype='i2'), 1)
        b.input_changed(False)
        self.assertEqual(b.audio[0,:5].tolist(), [3,4,5,6,7])
        b.record()
        self.assertFalse(b.recording)
        b.input_changed(True)
        b.record()
        self.assertTrue(b.recording)

    def test_background_gain(self):
        b = Bank(12000, 256, 48000)
        b.normalize = True
        with ThreadPoolExecutor(1) as b.processing:
            for i in [0,1]:
                b.record(i)
                b.capture(np.full(11000, 1000, dtype='i2'),1)
                b.release()
        for i in [0,1]:
            self.assertEqual(b.audio[i, 200], 29204)
        self.assertFalse(any(b.pending_take))

    def test_late_gain_cannot_overwrite_undo(self):
        b = Bank(12000, 256, 48000)
        b.normalize = True
        b.processing = MagicMock()
        b.record()
        b.capture(np.full(11000, 1000, dtype='i2'),1)
        b.release()
        fn, slot, token = b.processing.submit.call_args.args
        b.restore()
        version = b.version
        fn(slot,token)
        self.assertEqual(b.lengths[0],0)
        self.assertEqual(version,b.version)

    def test_watchdog_and_renumbering(self):
        sd = MagicMock(PortAudioError=HostError)
        sd.query_devices.side_effect = [{'name':'DAC (hw:1,0)'},
            [dict(name='other',max_output_channels=2),dict(name='DAC (hw:3,0)',max_output_channels=2)]]
        a = AudioStreams(sd, WarningMonitor(48000, 256))
        self.addCleanup(a.close)
        factory = MagicMock(side_effect=[stream(),stream()])
        a.start('output', factory, device=0, callback=lambda *args: None)
        a.heartbeat['output'] -= 4
        a.poll()
        a.pending['output'].result(2)
        a.poll()
        self.assertEqual(factory.call_args.kwargs['device'],1)
        self.assertFalse(a.monitor.reconnecting)
