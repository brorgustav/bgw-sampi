import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import wave

from bank import Bank
import sampler_menu
import usb_bank


class UsbBank(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bank = Bank(128, 16, 48000)
        self.bank.project = self.root / 'original.zip'
        self.path = self.root / 'USB.zip'
        for i in range(1, 17):
            with wave.open(str(self.root / f'{i:02}.wav'), 'wb') as wav:
                wav.setparams((2, 2, 24000, 2, 'NONE', ''))
                wav.writeframes(bytes([i, 0])*4)

    def test_menu(self):
        (self.root/'01.wav').rename(self.root/'1.WAV')
        win, controls = MagicMock(), MagicMock(bank=self.bank)
        win.getch.side_effect = [ord('u')]
        with patch.object(usb_bank, 'volumes', return_value=[self.root]), \
             patch.object(sampler_menu, 'screen'), patch.object(sampler_menu, 'prompt', return_value='USB'):
            sampler_menu.banks(win, controls, 48000)
        self.assertEqual(self.bank.project, self.path)
        self.assertEqual(self.bank.lengths, [4]*16)
        self.assertEqual([self.bank.audio[i, 0] for i in range(16)], list(range(1,17)))
        self.assertTrue(self.path.exists())

    def test_panel_import_requires_confirmation_and_preserves_original(self):
        from test_standalone import fixture
        from panel_controls import confirming
        import storage
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.project = self.bank.project
        storage.save(b, b.sample_rate, b.project)
        original = b.project.read_bytes()
        p.set_quick({'quick_browse':1})
        p.open_quick()
        p.row = p.shortcuts.index('browse')
        p.navigate('B')
        tool = p.tool
        tool.index = tool.rows()[1].index('Import USB WAVs')
        with patch.object(usb_bank, 'volumes', return_value=[self.root]) as drives:
            p.navigate('B')
            tool.job.result(timeout=2)
            p.poll()
            drives.assert_called_once_with(False)
        self.assertEqual(tool.kind,'usb_projects')
        p.navigate('B')
        self.assertTrue(confirming(p))
        p.navigate('A')
        self.assertEqual(b.project, self.bank.project)
        self.assertEqual(tool.kind,'usb_projects')
        for key in 'BYB':
            p.navigate(key)
        self.assertFalse(p.modal)
        self.assertEqual(b.project.name, 'Project 01.zip')
        self.assertEqual(self.bank.project.read_bytes(), original)
        self.assertEqual([b.audio[i,0] for i in range(16)], list(range(1,17)))

    def test_missing_usb_returns_to_import_row(self):
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.project = self.bank.project
        b.saved_version = b.version
        p.set_quick({'quick_browse':1})
        p.open_quick()
        p.row = p.shortcuts.index('browse')
        p.navigate('B')
        tool = p.tool
        tool.index = index = tool.rows()[1].index('Import USB WAVs')
        with patch.object(usb_bank,'volumes',return_value=[]):
            p.navigate('B')
            tool.job.result(timeout=2)
            p.poll()
        self.assertEqual((tool.kind,tool.index),('browse', index))
        self.assertEqual(b.project,self.bank.project)

    def test_complete_extended_usb_kit(self):
        for n in (17,18,19):
            (self.root/f'{n}.wav').write_bytes((self.root/'01.wav').read_bytes())
        usb_bank.import_bank(self.bank, 48000, self.root, self.path)
        self.assertEqual(self.bank.slot_count, 19)
        self.assertEqual(self.bank.lengths, [4]*19)
        self.assertEqual(self.bank.audio[18,0], 1)

    def test_larger_usb_kits_preserve_highest_pad(self):
        for n in range(17, 38):
            (self.root/f'{n}.wav').write_bytes((self.root/'01.wav').read_bytes())
            if n in (25, 32, 37):
                usb_bank.import_bank(self.bank, 48000, self.root, self.root/f'Kit{n}.zip')
                self.assertEqual(self.bank.slot_count, n)
                self.assertEqual(self.bank.audio[n-1,0], 1)

    def test_incomplete_or_invalid(self):
        last = self.root/'16.wav'
        last.unlink()
        for bad in (False, True):
            if bad:
                last.write_bytes(b'bad')
            with self.assertRaisesRegex(ValueError, '16.wav'):
                usb_bank.import_bank(self.bank, 48000, self.root, self.path)
            self.assertFalse(self.path.exists())
            self.assertEqual(self.bank.project.name, 'original.zip')

    def test_no_overwrite(self):
        self.path.write_bytes(b'keep')
        with self.assertRaises(ValueError):
            usb_bank.import_bank(self.bank, 48000, self.root, self.path)
        self.assertEqual(self.path.read_bytes(), b'keep')

    def test_usb_partition(self):
        disks = [dict(tran='usb', children=[dict(mountpoints=['/media/kit'])]),
                 dict(tran='sata', mountpoints=['/media/ignore'])]
        with patch('usb_bank.subprocess.run') as run:
            run.return_value.stdout = json.dumps(dict(blockdevices=disks))
            self.assertEqual(usb_bank.volumes(), [Path('/media/kit')])
