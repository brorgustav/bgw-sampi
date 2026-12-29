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

    def test_complete_extended_usb_kit(self):
        for n in (17,18,19):
            (self.root/f'{n}.wav').write_bytes((self.root/'01.wav').read_bytes())
        usb_bank.import_bank(self.bank, 48000, self.root, self.path)
        self.assertEqual(self.bank.slot_count, 19)
        self.assertEqual(self.bank.lengths, [4]*19)
        self.assertEqual(self.bank.audio[18,0], 1)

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
