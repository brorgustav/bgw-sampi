import tempfile
from pathlib import Path
import unittest

import numpy as np
from bank import Bank
from effects import FX
import grid_keys
import live_controls as live
import samples
import storage
from terminal_ui import Controls


class EditTests(unittest.TestCase):
    def setUp(self):
        self.b = Bank(4000, 40, 1000, preroll_ms=0)
        samples.put(self.b, 0, np.arange(100, dtype=np.int16), samples.Pad(), 100)

    def test_sweeps_trim_level_pan_and_reverse(self):
        b = self.b
        for value in (1,35,90):
            live.apply(b,'level',value)
        b.trim(0,'trim_start',4)
        b.trim(0,'trim_start',12)
        b.trim(0,'trim_end',87)
        live.apply(b,'pan',20)
        self.assertEqual(len(b.undo_stack),3)
        b.edit(0,'reverse')
        for _ in range(5):
            self.assertTrue(b.restore())
        self.assertEqual((b.bounds(0), b.levels[0], b.pads[0].pan), ((0,100),100,0))
        for _ in range(5):
            self.assertTrue(b.redo())
        self.assertEqual((b.bounds(0), b.levels[0], b.pads[0].pan), ((13,88),90,20))
        self.assertEqual(b.audio[0,0],99)

    def test_temporal_order_without_changing_scoped_undo(self):
        b = self.b
        b.change_level(0,-25)
        b.seq.toggle_hit(b,1,0)
        b.change_level(0,-15)
        self.assertIn('Level',b.latest_edit())
        self.assertEqual(b.levels[0],75)
        self.assertIn('SQ',b.latest_edit())
        self.assertFalse(b.seq.bars[0][1])
        self.assertIn('Level',b.latest_edit())
        self.assertEqual(b.levels[0],100)
        for what in ('Level','SQ','Level'):
            self.assertIn(what,b.latest_edit(True))
        self.assertEqual(b.levels[0],60)
        self.assertTrue(b.seq.bars[0][1])
        self.assertTrue(b.restore())
        self.assertTrue(b.restore())
        self.assertEqual(b.levels[0],100)
        self.assertTrue(b.seq.bars[0][1])

    def test_spare_recording_retained_across_metadata_edits(self):
        b = self.b
        for value in (900,1800,2300):
            b.record(0)
            b.capture(np.full(200,value,'i2'),1)
            b.release()
            b.change_level(0,-4)
            b.trim(0, 'trim_start', 10)
        for value in (1800,900,50):
            for _ in range(3):
                self.assertTrue(b.restore())
            self.assertEqual(b.audio[0,50], value)
        for value in (900,1800,2300):
            for _ in range(3):
                self.assertTrue(b.redo())
            self.assertEqual(b.audio[0,50], value)
        self.assertEqual(b.levels[0],88)

    def test_fx_tempo_groups_and_locks(self):
        b = self.b
        b.set_effects(FX(reverb=30))
        b.set_effects(FX(reverb=33))
        b.mute.add(0)
        b.mute_group(0,store=True)
        live.apply(b,'tempo',150)
        for label in ('Tempo','Mute group','Effects'):
            self.assertIn(label, b.latest_edit())
        self.assertIsNone(b.seq.mute_groups[0])
        self.assertEqual((b.tempo,b.bus.fx), (0, FX()))
        for _ in range(3):
            self.assertTrue(b.redo())
        self.assertEqual((b.tempo,b.bus.fx.reverb), (150,33))
        self.assertEqual(b.seq.mute_groups[0][0], {0})
        b.edit(0,'reverse')
        b.toggle_sample_lock(0)
        self.assertFalse(b.restore())
        b.toggle_sample_lock(0)
        self.assertTrue(b.restore())
        b.change_level(0,-10)
        self.assertFalse(b.redo())

    def test_level_history_cannot_restore_an_old_lock(self):
        b = self.b
        b.toggle_sample_lock(0)
        b.change_level(0,-15)
        self.assertFalse(b.restore())
        b.toggle_sample_lock(0)
        self.assertTrue(b.restore())
        self.assertFalse(b.pads[0].locked)
        self.assertEqual(b.levels[0],100)
        self.assertTrue(b.redo())
        self.assertFalse(b.pads[0].locked)

    def test_mapped_keys_and_reload(self):
        b = self.b
        b.change_level(0,10)
        c = Controls(b,None)
        c.keymap = {'1':'Undo latest','2':'Redo latest'}
        c.pad('1')
        self.assertEqual(b.levels[0],100)
        grid_keys.run(c, 'Redo latest')
        self.assertEqual(b.levels[0],110)
        self.assertIn('Level',b.history_rows()[2])
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'bank.zip'
            storage.save(b,1000,path)
            storage.load(b,1000,path)
        self.assertEqual(len(b.history_rows()),2)

    def test_history_depth_and_atomic_copy(self):
        b = self.b
        samples.edit(b, 0, 'copy', 2)
        b.latest_edit()
        self.assertFalse(b.lengths[2])
        b.latest_edit(True)
        self.assertEqual(b.lengths[2],100)
        for _ in range(40):
            b.edit(0,'reverse')
        self.assertEqual(len(b.undo_stack),31)
        self.assertEqual(sum(b.restore() for _ in range(40)),32)
