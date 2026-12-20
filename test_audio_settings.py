import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import numpy as np
import audio_settings as audio


class Settings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(audio, 'ROOT', Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)

    def test_grid_master(self):
        from bank import Bank
        from terminal_ui import Controls
        audio.adjust('v 99')
        c = Controls(Bank(16, 8), MagicMock())
        for key, level in [('-', 98), ('=', 99), ('+', 100), ('+', 100)]:
            c.press(key)
            self.assertEqual((c.gain.level, audio.volume()), (level, level))
        self.assertEqual(c.bank.levels[0], 100)

    def test_gain(self):
        source = np.array([-30000, 0, 10000], dtype=np.int16).tobytes()
        self.assertEqual(audio.adjust('v 30'), 30)
        self.assertEqual(np.frombuffer(audio.playback_bytes(source), dtype=np.int16).tolist(),
                         [-9000, 0, 3000])
        self.assertEqual(audio.adjust('+'), 35)
        self.assertEqual(audio.adjust('-'), 30)
        with self.assertRaises(ValueError):
            audio.adjust('v 101')
        self.assertEqual(audio.volume(), 30)
        audio.adjust('v 0')
        self.assertEqual(audio.playback_bytes(source), bytes(6))

    @patch.dict(os.environ, ALSA_CONFIG_PATH='custom')
    def test_profiles(self):
        sd = MagicMock()
        sd.query_devices.return_value = [{'name':'USB'}, {'name':'vc4-hdmi: audio'},
                                         {'name':'sampihdmi', 'max_output_channels':2}]
        sd.default.device = (0, 1)
        self.assertEqual(audio.output_device(sd, None), 2)
        self.assertEqual(audio.output_device(sd, 0), 0)
        audio.save('audio', 'system')
        self.assertIsNone(audio.output_device(sd, None))
        audio.save('audio', 'hdmi')
        sd.default.device = (0, 0)
        self.assertEqual(audio.output_device(sd, None), 2)
        self.assertEqual(audio.output_device(sd, 'USB'), 'USB')
