import sys
import unittest
from unittest.mock import patch, MagicMock

import numpy as np
from demo import kit
import sampler


class DemoTest(unittest.TestCase):
    def test_pads(self):
        b = kit(44100, 512)
        for i in range(16):
            b.stop()
            b.play(i)
            block = np.zeros(512, dtype=np.int16)
            b.render(block, 1)
            self.assertTrue(block.any(), i)
            b.record(i)
            self.assertFalse(b.recording)
        self.assertEqual(b.version, 0)

    def test_no_input_or_project(self):
        sd, ui = MagicMock(), MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .005
        with patch.dict(sys.modules, sounddevice=sd, desktop=ui), patch.object(
                sys, 'argv', ['sampler.py', '--demo']), patch('storage.load') as load:
            sampler.main()
        sd.RawOutputStream.assert_called_once()
        sd.RawInputStream.assert_not_called()
        load.assert_not_called()
        ui.run.assert_called_once()
        self.assertIsNone(ui.run.call_args.args[-1])
