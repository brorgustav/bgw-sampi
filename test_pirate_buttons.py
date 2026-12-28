import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pirate_buttons import Keys
from pi_setup import pirate_overlay


class Pirate(unittest.TestCase):
    def test_keys(self):
        keys = Keys()
        result = []
        def poll(name, now):
            keys.update(name, now, lambda x,y: result.append((x,y)))
        poll('A', 0)
        poll('A', 1)
        self.assertFalse(result)
        poll('', 2)
        for i, name in enumerate('ABXY', 3):
            poll(name, i)
            poll('', i+.01)
            poll(name, i+.02)
            poll('', i+.1)
            poll('', i+.2)
        self.assertEqual(result, [(-1,0),(1,0),(0,-1),(0,1)])
        poll('X', 8)
        poll('X', 8.44)
        poll('X', 8.46)
        self.assertEqual(len(result), 6)

    def test_overlay(self):
        with tempfile.TemporaryDirectory() as d, patch('pi_setup.speaker_boot.replace') as replace:
            f = Path(d)/'config.txt'
            original = b'dtparam=spi=on'
            f.write_bytes(original)
            (f.parent/'overlays').mkdir()
            (f.parent/'overlays/spi0-2cs.dtbo').touch()
            pirate_overlay(f)
            path, before, after, run = replace.call_args.args
            self.assertEqual((path, before), (f, original))
            self.assertTrue(after.startswith(original))
            self.assertIn(b'dtoverlay=spi0-2cs,no_miso', after)
            f.write_bytes(after)
            pirate_overlay(f)
            replace.assert_called_once()
