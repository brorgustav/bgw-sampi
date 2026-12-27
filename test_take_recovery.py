"""Record loss must not turn a partial take into the new saved pad."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np

from bank import Bank
from input_router import Inputs
import samples
import storage
from terminal_ui import Controls


class Recovery(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.b = b = Bank(24000, 256, 48000, preroll_ms=0, trim_db=0)
        b.project = self.root / 'set.zip'
        b.sample_dir = str(self.root / 'Samples')
        samples.put(b, 0, np.full(12000, 1111, np.int16), samples.Pad(name='Kit', trim_start=5), 85)
        samples.put(b, 1, np.full(2048, 77, np.int16), samples.Pad(), 100)
        b.toggle_loop(1)
        storage.save(b, 48000, b.project)
        self.c = Controls(b, SimpleNamespace(level=70))

    def lose_input(self, mode='Bluetooth', slot=0, *, capture=True):
        b = self.b
        router = b.inputs = Inputs(b, 256, mode, None, None)
        router.virtual = SimpleNamespace(active=False, bluetooth=False)
        b.input_changed(True)
        b.record(slot)
        if capture:
            for side in ([1, 0] if mode in ('Mix', 'Mix + BT') else [int(mode != 'Mic')]):
                router.feed(side, np.full(256, 2222, np.int16), 1)
        if mode == 'Mic':
            router.changed(False)
        else:
            router.poll()

    def test_loss_across_modes_and_reload(self):
        b = self.b
        for mode in Inputs.modes:
            with self.subTest(mode=mode):
                self.lose_input(mode)
                self.assertTrue(b.looping[1])
                self.assertFalse(b.recording)
                self.assertEqual(b.lengths[0], 12000)
                self.assertEqual(b.pads[0].trim_start, 5)
                self.assertTrue(np.all(b.interrupted.audio == 2222))
                self.assertFalse(b.redo())
                storage.Autosave(b, 48000, b.project).flush()
                fresh = Bank(24000, 256, 48000)
                storage.load(fresh, 48000, b.project)
                self.assertEqual(fresh.lengths[0], 12000)
                self.assertEqual(fresh.audio[0, 500], 1111)

    def test_armed_empty_and_resample(self):
        b = self.b
        b.trigger_level = 3000
        self.lose_input()
        self.assertIsNone(b.interrupted)
        b.trigger_level = 0
        self.lose_input(slot=3)
        self.assertEqual(b.lengths[3], 256)
        self.assertIsNone(b.interrupted)
        b.record_empty('resample', 3)
        b.input_changed(False)
        self.assertTrue(b.recording)

    def test_preview_cancel_accept_and_undo(self):
        b = self.b
        self.lose_input()
        for key in 'ovp':
            self.c.press(key)
        self.assertIs(b.library_preview, b.interrupted.audio)
        self.c.press('k')
        self.assertEqual(b.lengths[0], 12000)
        self.c.press('Enter')
        self.assertIsNone(b.library_preview)
        for key in 'vkk':
            self.c.press(key)
        self.assertIsNone(b.interrupted)
        self.assertEqual(b.lengths[0], 256)
        self.assertEqual(b.pads[0].trim_start, 0)
        self.assertTrue(b.restore())
        self.assertEqual(b.lengths[0], 12000)

    def test_recovery_file_and_confirmed_discard(self):
        with ThreadPoolExecutor(1) as self.b.processing:
            self.lose_input()
        take = self.b.interrupted
        with wave.open(str(take.path)) as f:
            self.assertEqual((f.getframerate(), f.getnframes()), (48000, 256))
        self.assertIn(take.path, samples.library_files(self.b))
        for key in 'ovd':
            self.c.press(key)
        self.assertTrue(take.path.exists())
        self.c.press('d')
        self.assertFalse(take.path.exists())
        self.assertIsNone(self.b.interrupted)

    def test_capture_loss_wins_over_finished_notice_on_both_displays(self):
        import interface
        import preferences
        from standalone import Panel
        from warning_monitor import WarningMonitor
        from terminal_ui import draw
        from test_ui_simplicity import Screen
        b, c = self.b, self.c
        c.letters['o'], c.letters['v'] = c.letters['v'], c.letters['o']
        panel = Panel(b, c.gain, b.project, preferences.defaults(), WarningMonitor(48000, 256))
        self.addCleanup(panel.close)
        panel.poll()
        c.take, c.capturing = 0, True
        self.lose_input()
        interface.update(c, None)
        self.assertIn('Original kept', c.notice)
        self.assertIn('V then V', c.notice)
        panel.poll()
        self.assertEqual([s.rstrip() for s in panel.display], ['Input lost 01', 'Original kept'])
        for size in ((25,8), (32,10), (40,12), (80,24)):
            win = Screen(*size)
            draw(win, c, 48000, (0,0), '', False)
            rows = ' '.join(win.rows)
            self.assertNotIn('Take finished', rows)
            self.assertIn('V V take 01' if size[0] < 60 else 'V then V', rows)

    def test_archive_failure_keeps_memory_and_does_not_publish_partial_file(self):
        b = self.b
        with patch('take_recovery.os.fsync', side_effect=OSError('full drive')), \
                ThreadPoolExecutor(1) as b.processing:
            self.lose_input()
        take = b.interrupted
        self.assertIn('full drive', take.error)
        self.assertIsNone(take.path)
        self.assertFalse(list((Path(b.sample_dir) / 'Recovered').iterdir()))
        self.assertEqual(b.capture_notice[1], 'Partial in RAM')
        self.assertEqual(b.lengths[0], 12000)
        take.keep(b)
        self.assertEqual(b.lengths[0], 256)

    def test_reject_stale_snapshot_and_replaced_file(self):
        b = self.b
        with ThreadPoolExecutor(1) as b.processing:
            self.lose_input()
        take = b.interrupted
        b.version += 1
        with self.assertRaises(ValueError):
            take.keep(b)
        take.path.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            take.discard(b)
        self.assertEqual(take.path.read_bytes(), b'changed')
