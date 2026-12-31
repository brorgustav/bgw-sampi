import curses
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from bank import Bank
import sampler_menu
import storage


class BankTrash(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bank = Bank(64, 8)
        self.bank.project = self.root / 'current.zip'
        storage.save(self.bank, 48000, self.bank.project)
        self.other = self.root / 'old.zip'
        self.other.write_bytes(self.bank.project.read_bytes())

    def menu(self, *answers):
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        win.getch.side_effect = [curses.KEY_END, ord('D'), *answers, 27]
        sampler_menu.banks(win, MagicMock(bank=self.bank), 48000)

    def test_cancel_confirm_and_repeat(self):
        self.menu(27)
        original = self.other.read_bytes()
        for _ in range(2):
            self.other.write_bytes(original)
            self.menu(-1, ord('y'))
            self.assertFalse(self.other.exists())
        copies = list(self.root.glob('.trash/*/old.zip'))
        self.assertEqual(len(copies), 2)
        for path in copies:
            self.assertEqual(path.read_bytes(), original)
        self.assertTrue(self.bank.project.exists())

    def test_project_actions_only_trash_the_explicitly_chosen_inactive_file(self):
        win = MagicMock()
        win.getmaxyx.return_value = (12, 32)
        down, right, left = curses.KEY_DOWN, curses.KEY_RIGHT, curses.KEY_LEFT
        # Actions > Delete > old.zip. The prompt opens on Cancel.
        open_prompt = [down, right, *([down]*6), right, right]
        win.getch.side_effect = [*open_prompt, right, left]
        sampler_menu.banks(win, MagicMock(bank=self.bank), 48000)
        self.assertTrue(self.other.exists())
        win.getch.side_effect = [*open_prompt, down, right, left]
        sampler_menu.banks(win, MagicMock(bank=self.bank), 48000)
        self.assertFalse(self.other.exists())
        self.assertTrue(self.bank.project.exists())

    def test_save_dirty_bank_from_picker(self):
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        win.getch.side_effect = [ord('s'), 27]
        self.bank.levels[0] = 77
        self.bank.version += 1
        controls = MagicMock(bank=self.bank)
        sampler_menu.banks(win, controls, 48000)
        restored = Bank(64, 8)
        storage.load(restored, 48000, self.bank.project)
        self.assertEqual(restored.levels[0], 77)
        self.assertEqual(self.bank.saved_version, self.bank.version)

    def test_switch_confirmation_and_concurrent_edit(self):
        controls = MagicMock(bank=self.bank)
        self.bank.levels[0] = 77
        self.bank.version += 1
        version = self.bank.version
        with patch('sampi_config.choose', return_value=0):
            self.assertEqual(sampler_menu.confirm_bank_switch(MagicMock(), self.bank, controls, 48000), (False, None))
        with patch('sampi_config.choose', return_value=2):
            proceed, expected = sampler_menu.confirm_bank_switch(MagicMock(), self.bank, controls, 48000)
        self.assertTrue(proceed)
        self.assertEqual(expected, version)
        self.bank.version += 1
        with self.assertRaisesRegex(ValueError, 'changed since'):
            storage.switch(self.bank, 48000, self.other, discard_version=expected)
        self.assertEqual(self.bank.levels[0], 77)
        storage.switch(self.bank, 48000, self.other, discard_version=self.bank.version)
        self.assertEqual(self.bank.project, self.other)
        self.assertEqual(self.bank.levels[0], 100)

    def test_switch_save_and_active_recording(self):
        controls = MagicMock(bank=self.bank)
        self.bank.levels[0] = 77
        self.bank.version += 1
        with patch('sampi_config.choose', return_value=1):
            self.assertEqual(sampler_menu.confirm_bank_switch(MagicMock(), self.bank, controls, 48000), (True, None))
        restored = Bank(64, 8)
        storage.load(restored, 48000, self.bank.project)
        self.assertEqual(restored.levels[0], 77)
        self.bank.record(0)
        with self.assertRaisesRegex(ValueError, 'Finish recording'):
            sampler_menu.confirm_bank_switch(MagicMock(), self.bank, controls, 48000)

    def test_failed_load_keeps_dirty_bank(self):
        self.bank.levels[0] = 77
        self.bank.version += 1
        self.other.write_bytes(b'broken')
        with self.assertRaises(zipfile.BadZipFile):
            storage.switch(self.bank, 48000, self.other, discard_version=self.bank.version)
        self.assertEqual(self.bank.levels[0], 77)
        self.assertNotEqual(self.bank.version, self.bank.saved_version)

    def test_protected_files(self):
        link = self.root / 'alias.zip'
        link.symlink_to(self.other)
        unrelated = self.root / 'other.zip'
        with zipfile.ZipFile(unrelated, 'w') as archive:
            archive.writestr('notes.txt', 'Keep')
        for path in (self.bank.project, link, unrelated):
            with self.assertRaises(ValueError):
                storage.trash_bank(self.bank, path)
            self.assertTrue(path.exists())
        self.bank.readonly = True
        with self.assertRaises(ValueError):
            storage.trash_bank(self.bank, self.other)
