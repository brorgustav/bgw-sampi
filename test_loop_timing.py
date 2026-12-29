from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np

from bank import Bank
import grid_keys
import samples
from sequencer import Hit
import storage
from terminal_ui import Controls


def fixture(block=512, **settings):
    bank = Bank(48000, block, 48000)
    for i in (0, 1):
        samples.put(bank, i, np.full(48000, 5000, np.int16), samples.Pad(**settings), 100)
    return bank


def render(bank, count):
    pcm = np.empty((count, 2), np.int16)
    bank.render(pcm, 2)
    return pcm[:, 0]


class Timing(unittest.TestCase):
    def test_strip_mute_silences_a_running_loop_without_stopping_its_clock(self):
        for sync in (False, True):
            for pitch in (0, -5):
                with self.subTest(sync=sync, pitch=pitch):
                    b = fixture(mode='loop', pitch=pitch)
                    b.set_sync(sync)
                    c = Controls(b, SimpleNamespace(level=90))
                    b.trigger(1, key=('hid', 1))
                    b.strip_index = grid_keys.strip_items(b).index('mute')
                    self.assertTrue(render(b, 8192).any())
                    grid_keys.adjust_strip(c, 1)
                    before = b.clock if sync else b.positions[1]
                    self.assertFalse(render(b, 100000).any())
                    self.assertTrue(b.looping[1])
                    self.assertNotEqual(b.clock if sync else b.positions[1], before)
                    grid_keys.adjust_strip(c, -1)
                    self.assertTrue(render(b, 8192).any())

    def test_pitch_and_trim_rest_free_override(self):
        for size in (128, 512, 1024, 2048):
            b = fixture(size, crossfade=2)
            b.set_sync(True)
            b.toggle_loop(0)
            render(b, 48000)
            samples.edit(b, 0, 'settings', {'pitch':-1})
            self.assertEqual(b.loop_label(0), 'Sync · 941 ms rest')
            self.assertEqual(b.loop_rest(0), 96000-b.duration(0, 48000))
            result = render(b, 76000)
            self.assertTrue(np.all(result[100:48000] > 4000))
            self.assertFalse(result[60000:].any())
            samples.edit(b, 0, 'settings', {'free_loop':True})
            self.assertEqual(b.loop_label(0), 'Free · continuous')
            self.assertTrue(np.all(render(b, 96000) > 4000))
            self.assertEqual(b.cycle, 0)
            self.assertTrue(b.restore())
            self.assertTrue(b.looping[0])
            self.assertEqual(b.cycle, b.duration(0, 48000))
            b.trim(0, 'trim_end', 20000)
            self.assertEqual(b.loop_rest(0), b.cycle-b.duration(0, 20000))

    def test_mixed_clock_strip_and_save(self):
        b = fixture()
        b.tempo = 120
        b.set_sync(True)
        b.toggle_loop(0)
        b.toggle_loop(1)
        render(b, 531)
        clock = b.clock, b.cycle, b.starts[0]
        c = Controls(b, SimpleNamespace(level=90))
        grid_keys.set_strip_value(c, 127, key='free_loop')
        self.assertIsNone(b.starts[1])
        self.assertEqual((b.clock, b.cycle, b.starts[0]), clock)
        self.assertEqual(b.positions[1], 531)
        self.assertEqual(grid_keys.strip_parts(c, 'free_loop')[-1], 'On')
        b.toggle_loop(0)
        self.assertEqual(b.cycle, 0)
        self.assertTrue(render(b, 256).all())
        with TemporaryDirectory() as d:
            path = Path(d)/'pad.zip'
            storage.save(b, 48000, path)
            other = fixture()
            storage.load(other, 48000, path)
            self.assertTrue(other.pads[1].free_loop)
            self.assertFalse(other.pads[0].free_loop)

    def test_lcd_marker_edit_keeps_single_grid_voice(self):
        import preferences
        from standalone import Panel
        from warning_monitor import WarningMonitor
        b = fixture()
        panel = Panel(b, SimpleNamespace(level=80), None, preferences.defaults(), WarningMonitor(48000, 512))
        self.addCleanup(panel.close)
        b.set_sync(True)
        b.toggle_loop(1)
        render(b, 512)
        panel.editor = 1
        panel.editor_source = b.audio.clips[1]
        panel.wave_index = panel.editor_items.index('Loop end')
        panel.wave_press('Y')
        self.assertEqual(b.positions[1], b.lengths[1])
        self.assertEqual(b.starts[1], 0)
        self.assertTrue(np.all(render(b, 512) == 5000))
        self.assertIn('Rest', grid_keys.strip_parts(panel, 'loop')[-1])
        panel.home()
        self.assertIn('ms', panel.display[0])
        self.assertLessEqual(len(panel.display[0]), 16)

    def test_choke_is_shared_by_live_and_sequence(self):
        for path in ('direct', 'sequence', 'midi', 'loop'):
            for state in ('mute', 'solo', 'legacy', 'normal'):
                with self.subTest(path=path, state=state):
                    b = fixture(choke=1)
                    b.muted_choke = state == 'legacy'
                    b.toggle_loop(0)
                    if state == 'solo':
                        b.solo.add(0)
                    elif state != 'normal':
                        b.mute.add(1)
                    if path == 'sequence':
                        b.seq.bars[0][0][1] = Hit()
                        b.seq.start()
                    elif path == 'direct':
                        b.trigger(1)
                    elif path == 'midi':
                        b.midi(SimpleNamespace(type='note_on', channel=0, note=b.first_play_note(0)+1, velocity=120))
                    else:
                        b.toggle_loop(1)
                    render(b, 128)
                    self.assertEqual(b.looping[0], state in ('mute', 'solo'))
