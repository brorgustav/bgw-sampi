import curses
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock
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
