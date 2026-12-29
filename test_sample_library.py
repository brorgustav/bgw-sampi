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

    def test_terminal_copies_preview_without_replacing_current_pad(self):
        def choose():
            self.assertTrue(self.b.browsing_wavs)
            self.path.write_bytes(b'changed')
            return ord('c')
        self.win.getch.side_effect = choose
        self.assertEqual(sampler_menu.sample_action(self.win, self.b, 0, 'load_sample'), 'Copied Kick')
        self.assertFalse(self.b.browsing_wavs)
        self.assertIsNone(self.b.library_preview)
        self.assertEqual(self.b.version, 0)
        self.assertIsNone(self.b.clipboard[0])
        samples.edit(self.b, 2, 'paste', None)
        self.b.audio[2,0] = 0
        samples.edit(self.b, 3, 'paste', None)
        np.testing.assert_array_equal(self.b.audio[3,:4], self.original)
        self.assertEqual(self.b.pads[3].name, 'Kick')
        self.assertEqual(self.b.levels[3], 100)

    def test_library_on_panel_copies_preview_and_exits(self):
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        p.b.sample_dir = self.b.sample_dir
        p.action('Sample library')
        self.assertEqual(p.tool.index, 1)
        p.navigate('B')
        p.navigate('B')
        heard = p.b.library_preview
        self.assertIsNotNone(heard)
        self.path.unlink()
        p.tool.index = p.tool.rows()[1].index('Copy sound')
        p.navigate('B')
        self.assertFalse(p.modal)
        self.assertIsNone(p.b.library_preview)
        self.assertIs(p.b.clipboard[1], heard)
        self.assertEqual(p.b.clipboard[2].name, 'Kick')

    def test_mapped_copy_uses_highlighted_file_with_navigation_owner(self):
        from test_standalone import fixture
        from terminal_ui import Controls
        import calculator
        import controllers
        from pad_navigation import Router
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.sample_dir = self.b.sample_dir
        samples.save_sample(b, 0, 'Other')
        c = p.controls = Controls(b, p.gain, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled': True}, headless=True)
        pad = controllers.profile('test', True)
        pad['keys'].update({'/':'Sample library', '+':'Copy pad', '-':'Paste pad',
                            '*':'Navigate Down', '9':'Undo'})
        def tap(key):
            for event in (key, calculator.KeyUp(key)):
                router.handle((event, pad, 'pad:a'), 1)
                p.poll()
        before = b.version
        tap('/')
        self.assertTrue(p.library_open)
        tap('*')
        self.assertEqual(router.owner, 'pad:a')
        self.assertEqual(p.tool.index, 2)
        tap('+')
        self.assertFalse(p.modal)
        self.assertFalse(router.owner)
        self.assertEqual(c.notice, 'Copied Kick')
        self.assertEqual(b.version, before)
        def paste(key):
            router.handle(('-', pad, 'pad:a'), 2)
            tap(key)
            router.handle((calculator.KeyUp('-'), pad, 'pad:a'), 2)

        tap('-')
        self.assertEqual(b.version, before)
        paste('2')
        self.assertFalse(p.modal)
        self.assertEqual(b.pads[1].name, 'Kick')
        self.assertFalse(b.trigger_count)
        tap('9')
        self.assertEqual(b.lengths[1], 12000)
        samples.edit(b, 2, 'settings', {'locked':True})
        paste('3')
        self.assertEqual(b.lengths[2], 12000)
        self.assertIn('Unlock', c.notice)
        b.browsing_wavs = True
        self.assertEqual(router.handle(('+', pad, 'pad:a'), 2, nested=True), 25)

    def test_library_owner_retargets_and_returns_to_grid_after_each_paste(self):
        from test_standalone import fixture
        from terminal_ui import Controls
        import calculator
        import controllers
        from pad_navigation import Router
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.sample_dir = self.b.sample_dir
        b.confirm_paste = True  # A separate setting for the pad clipboard.
        samples.copy_slot(b, 0)
        old = b.clipboard
        c = p.controls = Controls(b, p.gain, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        pad = controllers.profile('test', True)
        pad['keys'].update({'/':'Sample library', '-':'Paste pad', '*':'Navigate Down',
                            '8':'Play slot 16', '9':'Navigate Up'})
        def tap(key):
            for event in (key, calculator.KeyUp(key)):
                router.handle((event, pad, 'pad:a'), 1)
                p.poll()
        tap('/')
        tap('*')
        tap('9')
        self.assertEqual(router.owner, 'pad:a')
        tap('4')
        self.assertEqual(b.control_slot, 3)
        self.assertEqual(b.trigger_count, 1)
        self.assertEqual(p.tool.index, 1)
        self.assertIn('Pad 04', p.tool.rows()[0])
        tap('-')
        self.assertFalse(p.modal)
        self.assertIsNone(router.owner)
        self.assertEqual((p.page,b.control_slot), ('Pads',3))
        self.assertEqual(b.pads[3].name, 'Kick')
        tap('/')
        tap('0')
        tap('1')
        self.assertEqual(b.control_slot, 9)
        tap('-')
        self.assertFalse(p.modal)
        tap('/')
        tap('8')
        tap('-')
        self.assertEqual(b.control_slot, 15)
        self.assertEqual(b.pads[9].name, 'Kick')
        self.assertEqual(b.pads[15].name, 'Kick')
        self.assertIs(b.clipboard, old)
        self.assertTrue(b.restore())
        self.assertFalse(b.lengths[15])
        # The panel fixture resamples our four 48 kHz frames to one at 12 kHz.
        self.assertEqual(b.lengths[9], 1)

    def test_terminal_paste_and_enter_exit_and_piano_keys_choose_pads(self):
        b = self.b
        b.pad_layout = 'Piano'
        b.key_mode(True)
        b.confirm_paste = True
        b.pads[0] = samples.Pad(name='Old')
        self.win.getch.side_effect = [ord('z'), ord('V'), ord('v'), ord('V'), curses.KEY_F1+18, 10]
        with patch.object(sampler_menu,'confirm_sample') as confirm:
            for expected in [0,5,18]:
                result = sampler_menu.sample_action(self.win, b, b.control_slot, 'load_sample')
                self.assertEqual(b.control_slot, expected)
                self.assertFalse(b.browsing_wavs)
        confirm.assert_not_called()
        self.assertIn('Loaded pad 19',result)
        self.assertEqual(b.control_slot,18)
        self.assertIsNone(b.chromatic)
        self.assertIsNone(b.library_preview)
        self.assertEqual([b.pads[i].name for i in (0,5,18)], ['Kick']*3)
        self.assertIsNone(b.clipboard)
        for _ in range(3):
            self.assertTrue(b.restore())
        self.assertEqual(b.pads[0].name, 'Old')
        self.assertFalse(b.lengths[5])

    def test_library_paste_rejects_locked_changed_or_armed_destination(self):
        from dataclasses import replace
        b = self.b
        b.pads[0] = replace(b.pads[0], locked=True)
        tool = panel_tools.Tools(b,'library')
        tool.index = 1
        self.addCleanup(tool.close)
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            tool.paste_sound()
        b.select_slot(1)
        b.record_button.press(b, 'test', False)
        with self.assertRaisesRegex(ValueError, 'recording'):
            tool.paste_sound()
        b.record_button.disarm()
        b.version += 1
        with self.assertRaisesRegex(ValueError, 'changed'):
            tool.paste_sound()
        self.assertFalse(b.lengths[1])
        self.assertTrue(b.pads[0].locked)

    def test_bad_library_rows_and_files_leave_clipboard_intact(self):
        from test_standalone import fixture
        from terminal_ui import Controls
        import grid_keys
        p = fixture()
        self.addCleanup(p.close)
        p.b.sample_dir = self.b.sample_dir
        c = p.controls = Controls(p.b, p.gain, True)
        samples.copy_slot(p.b, 0)
        prior = p.b.clipboard
        grid_keys.run(c, 'Sample library')
        p.tool.index = 0
        c.press(chr(25))
        self.assertIs(p.b.clipboard, prior)
        self.assertTrue(p.modal)
        p.tool.index = 1
        self.path.write_bytes(b'bad')
        c.press('c')
        self.assertIs(p.b.clipboard, prior)
        self.assertTrue(p.modal)
        p.navigate('A')
        self.assertFalse(p.modal)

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
        for key in 'YB':
            result = tool.key(key)
        self.assertEqual(result, 'Loaded pad 02')
        np.testing.assert_array_equal(self.b.audio[1, :4], self.original)
        self.assertIsNone(self.b.library_preview)
