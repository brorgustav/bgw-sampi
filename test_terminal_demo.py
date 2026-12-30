import unittest
from unittest.mock import MagicMock
import numpy as np
from terminal_demo import run


class TerminalDemo(unittest.TestCase):
    def setUp(self):
        self.enterContext(unittest.mock.patch('pirate_speaker.configured', return_value=None))

    @unittest.mock.patch('audio_settings.volume', return_value=100)
    def test_roundtrip(self, _volume):
        for args, duration in [([],5), (['2'],2)]:
            sd = MagicMock()
            mic = sd.RawInputStream.return_value.__enter__.return_value
            mic.read.side_effect = lambda n: (np.full(n,-301,dtype=np.int16).tobytes(), False)
            run('sampi-demo-full', args, sd)
            out = sd.RawOutputStream.return_value.__enter__.return_value
            result = np.frombuffer(b''.join(c.args[0] for c in out.write.call_args_list), dtype=np.int16)
            self.assertEqual(len(result), duration * 48000 * 2)
            self.assertTrue(np.all(result == -301))

    def test_preview(self):
        sd = MagicMock()
        run('sampi-demo', [], sd)
        sd.RawInputStream.assert_not_called()
        self.assertTrue(sd.RawOutputStream.return_value.__enter__.return_value.write.called)
