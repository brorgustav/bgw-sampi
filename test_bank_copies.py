import curses
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zipfile

import numpy as np
from bank import Bank
import midi_transport
from panel_tools import Tools
import sampler_menu
import samples
import storage


class Copies(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.b = Bank(128, 16, 48000)
        self.current = self.b.project = self.root / '001 Kit.zip'
        storage.save(self.b, 48000, self.current)
        self.original = self.current.read_bytes()
        samples.put(self.b, 1, [400, 200, -200], samples.Pad(name='Tom', pitch=-5), 77)
        self.b.version += 1
        self.b.save_error = 'Previous save incomplete'

    def copy(self, **kwargs):
        return storage.copy_bank(self.b, 48000, self.current, **kwargs)

    def verify_copy(self, path):
        other = Bank(128, 16, 48000)
        storage.load(other, 48000, path)
        self.assertEqual(other.pads[1].pitch, -5)
        self.assertEqual(other.levels[1], 77)
        np.testing.assert_array_equal(other.audio[1, :3], [400, 200, -200])
        self.assertEqual(self.b.project, self.current)
        self.assertEqual(self.b.saved_version, 0)
        self.assertEqual(self.b.save_error, 'Previous save incomplete')
        self.assertEqual(self.current.read_bytes(), self.original)

    def test_duplicates_include_unsaved_edits_without_switching(self):
        path = self.copy()
        self.verify_copy(path)
        self.assertEqual(self.copy().stem, 'Copy of 001 Kit 2')
        self.assertEqual(midi_transport.resolve_bank(self.root, 'Numbered', 0), self.current)
        for title in ('../bank', 'A/B', '.hidden', '001 Kit.zip', path.name, ''):
            with self.assertRaises(ValueError):
                self.copy(title=title)
        self.verify_copy(path)

    def test_unsaved_project_name_stays_reserved(self):
        self.b.project = self.current = self.root / 'Fresh.zip'
        with self.assertRaisesRegex(ValueError, 'Name already taken'):
            self.copy(title='Fresh')
        self.assertFalse(self.current.exists())

    def test_template_is_independent_and_outside_the_program_list(self):
        template = self.copy(template=True, title='Starter')
        self.assertEqual(storage.templates(self.current), [template])
        self.assertEqual(list(self.root.glob('*.zip')), [self.current])
        self.b.levels[1] = 45
        self.b.version += 1
        path = self.copy(source=template, title='Test')
        self.verify_copy(path)
        self.assertFalse(template.samefile(path))
        self.assertEqual(path.read_bytes(), template.read_bytes())
        with self.assertRaises(ValueError):
            self.copy(source=self.current)

    def test_do_not_follow_shortcuts_or_publish_invalid_templates(self):
        root = self.root / 'Templates'
        root.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.copy(template=True)
        root.unlink()
        root.mkdir()
        (root/'shortcut.zip').symlink_to(self.current)
        self.assertFalse(storage.templates(self.current))
        bad = root/'bad.zip'
        with zipfile.ZipFile(bad, 'w'):
            pass
        with self.assertRaises(ValueError):
            self.copy(source=bad)
        self.assertEqual(list(self.root.glob('*.zip')), [self.current])

    def test_no_copy_when_busy_or_bank_changed(self):
        self.b.readonly = True
        with self.assertRaises(ValueError):
            self.copy()
        self.b.readonly = False
        self.b.pending_take[1] = object()
        with self.assertRaises(ValueError):
            self.copy()
        self.b.pending_take[1] = None
        self.b.project = self.current.with_name('new.zip')
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(list(self.root.glob('*.zip')), [self.current])

    def test_terminal_copy_save_template_and_create(self):
        win = Mock()
        win.getmaxyx.return_value = (24, 80)
        win.getch.side_effect = [ord('c'), 10, ord('t'), 10, 10,
                                 ord('t'), curses.KEY_DOWN, 10, 10, 27]
        with patch('sampi_config.next_key', lambda w: w.getch()):
            sampler_menu.banks(win, Mock(bank=self.b), 48000)
        self.assertEqual(len(storage.templates(self.current)), 1)
        self.verify_copy(self.root/'Copy of 001 Kit.zip')
        self.verify_copy(self.root/'New 001 Kit.zip')

    def test_panel_requires_confirmation_and_preserves_playback_bank(self):
        def run(action, cancel=False):
            tool = Tools(self.b, 'browse')
            self.addCleanup(tool.close)
            for label in action:
                tool.index = tool.rows()[1].index(label)
                tool.key('B')
            self.assertEqual(tool.kind, 'confirm')
            if cancel:
                tool.key('B')
                self.assertIsNone(tool.job)
                return
            tool.key('Y')
            tool.key('B')
            self.assertIn('Created', tool.job.result(timeout=3))
            tool.screen()
            self.assertEqual(tool.kind, 'result')

        run(['Copy current'], cancel=True)
        self.assertEqual(list(self.root.glob('*.zip')), [self.current])
        run(['Copy current'])
        run(['Templates', 'Save template'])
        run(['Templates', '001 Kit'])
        self.verify_copy(self.root/'Copy of 001 Kit.zip')
        self.verify_copy(self.root/'New 001 Kit.zip')
