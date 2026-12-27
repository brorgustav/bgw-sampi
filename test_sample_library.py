import curses
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np
import audio_settings
from bank import Bank
import panel_tools
from sample_library import Library, STARS
import sampler_menu
import samples


class Browser(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        settings = patch.object(audio_settings, 'ROOT', self.root / 'config')
        settings.start()
        self.addCleanup(settings.stop)
        self.b = Bank(128, 16, 48000)
        self.b.sample_dir = str(self.root / 'samples')
        self.original = np.array([100, 200, 300, 400], dtype=np.int16)
        samples.put(self.b, 0, self.original, samples.Pad(name='Kick'), 100)
        self.path = samples.save_sample(self.b, 0, 'Drums/Kick')
        self.win = Mock()
        self.win.getmaxyx.return_value = (16, 60)

    def test_one_level_categories_and_favorites(self):
        root = samples.library_path(self.b)
        plain = samples.save_sample(self.b, 0, 'Kick')
        other = samples.save_sample(self.b, 0, 'Hat', category='Drums')
        (root / 'Link').symlink_to(self.path.parent)
        (root / 'Outside.wav').symlink_to(other)
        for name in ('/tmp/a', 'Kit//kick', 'Kit/../a', 'Kit/.bad', '../kick', 'Link/Kick2'):
            with self.assertRaises(ValueError):
                samples.save_sample(self.b, 0, name)
        lib = Library(self.b)
        self.assertEqual(lib.filters, ['All samples', 'Favorites', 'Drums'])
        self.assertEqual(lib.files, [plain, other, self.path])
        lib.toggle(self.path)
        lib = Library(self.b)
        lib.select(1)
        self.assertEqual(lib.files, [self.path])
        self.assertEqual(lib.labels, ['* Drums/Kick'])
        lib.select(2)
        self.assertEqual(lib.labels, ['Hat', '* Kick'])
        self.assertFalse(lib.toggle(self.path))
        lib.select(1)
        self.assertFalse(lib.files)
        self.assertTrue(self.path.is_file())

    def test_bad_settings_do_not_block_browsing_or_overwrite_preferences(self):
        audio_settings.save(STARS, 'damaged')
        library = Library(self.b)
        self.assertEqual(library.files, [self.path])
        with self.assertRaises(ValueError):
            library.toggle(self.path)
        self.assertEqual(audio_settings.read(STARS, ''), 'damaged')

    def test_filter_empty_favorites_and_cancel(self):
        self.win.getch.side_effect = [9, 9, ord('f'), 9, 9, ord('f'), 27]
        self.assertIsNone(sampler_menu.pick_sample(self.win, self.b))
        self.assertFalse(Library(self.b).favorites)
        self.assertIsNone(self.b.library_preview)
        self.assertEqual(self.b.version, 0)

    def test_cancelling_or_accepting_path_import(self):
        b = self.b
        with patch.object(sampler_menu, 'prompt', return_value=str(self.path)):
            self.win.getch.side_effect = [ord('p'), ord('s'), 10]
            self.assertEqual(sampler_menu.sample_action(self.win, b, 0, 'import'), 'Cancelled')
            self.assertEqual(b.version, 0)
            self.assertIsNone(b.library_preview)
            samples.put(b, 0, -self.original, samples.Pad(name='Old'), 50)
            keys = iter([curses.KEY_DOWN, 10])

            def choose():
                np.testing.assert_array_equal(b.library_preview, self.original)
                self.path.write_bytes(b'changed on disk')
                return next(keys)

            self.win.getch.side_effect = choose
            sampler_menu.sample_action(self.win, b, 0, 'import')
            np.testing.assert_array_equal(b.audio[0, :4], self.original)
            self.assertIsNone(b.library_preview)
            self.assertTrue(b.restore())
            np.testing.assert_array_equal(b.audio[0, :4], -self.original)

    def test_changed_bank_cannot_be_overwritten(self):
        b = self.b
        def choose():
            b.version += 1
            return 10
        self.win.getch.side_effect = choose
        with self.assertRaisesRegex(ValueError, 'changed'):
            sampler_menu.sample_action(self.win, b, 1, 'load_sample')
        self.assertEqual(b.lengths[1], 0)
        self.assertIsNone(b.library_preview)

    def test_older_preview_cannot_stop_a_newer_one(self):
        newer = np.ones(8, np.int16)
        def cancel():
            self.b.start_preview(newer)
            return 27
        self.win.getch.side_effect = cancel
        sampler_menu.pick_sample(self.win, self.b)
        self.assertIs(self.b.library_preview, newer)

    def test_panel_star_filter_and_load_exact_preview(self):
        self.b.select_slot(1)
        tool = panel_tools.Tools(self.b, 'library')
        self.addCleanup(tool.close)
        for key in 'YBYYBA':
            tool.key(key)
        self.assertTrue(Library(self.b).starred(self.path))
        for key in 'YBYB':
            tool.key(key)
        self.assertEqual(tool.library.index, 1)
        self.assertIn('* Drums/Kick', tool.rows()[1])
        tool.key('B')
        tool.key('B')
        self.path.unlink()
        for key in 'YBYB':
            result = tool.key(key)
        self.assertEqual(result, 'Sample loaded')
        np.testing.assert_array_equal(self.b.audio[1, :4], self.original)
        self.assertIsNone(self.b.library_preview)
