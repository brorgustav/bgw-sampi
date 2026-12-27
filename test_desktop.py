from importlib.util import find_spec
import os
import tempfile
from pathlib import Path
import storage
import unittest
from unittest.mock import patch
from bank import Bank


@unittest.skipUnless(find_spec("pygame"), "optional GUI")
class DesktopTest(unittest.TestCase):
    def test_key_cycle(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            pg = desktop.pg
            bank = Bank(48000, 256, 48000)
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            path = Path(tmp.name) / 'test.zip'
            frames = iter(range(5))

            def active():
                frame = next(frames)
                if frame == 0:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_LSHIFT))
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_v))
                elif frame == 1:
                    self.assertEqual(bank.target, 15)
                    bank.capture(bytes([12,3])*1024, 1)
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_v))
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_LSHIFT))
                elif frame == 2:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_v))
                elif frame == 3:
                    self.assertEqual(bank.positions[15], 0)
                    self.assertEqual(bank.lengths[15], 1024)
                    self.assertEqual(bank.audio[15, 0], 0)
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_u, mod=pg.KMOD_GUI))
                elif frame == 4:
                    self.assertEqual(bank.audio[15, 0], 780)
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_s, mod=pg.KMOD_GUI))
                    pg.event.post(pg.event.Event(pg.QUIT))

                return True

            desktop.run(bank, 48000, active, [0,0], path)
            restored = Bank(48000, 256)
            storage.load(restored, 48000, path)
            self.assertEqual(restored.lengths[15], 1024)

    def test_demo_loop_controls(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            from demo import kit
            pg = desktop.pg
            bank = kit(48000)
            bank.pad_layout = "4x4"
            frames = iter(range(3))

            def active():
                frame = next(frames)
                if frame == 0:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_t))
                    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, button=3,
                                                 pos=dict(desktop.pad_rects(bank))[12].center))
                elif frame == 1:
                    self.assertTrue(bank.sync)
                    self.assertTrue(bank.looping[12])
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_l))
                else:
                    self.assertFalse(bank.looping[12])
                    pg.event.post(pg.event.Event(pg.QUIT))
                return True

            desktop.run(bank, 48000, active, [0,0])
