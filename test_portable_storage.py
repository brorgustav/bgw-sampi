"""Recovery and removable storage with two isolated homes and a simulated USB drive."""
import errno
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import numpy as np

import audio_settings
from bank import Bank
import durable
from sample_library import Library, STARS
import samples
import sampi_backup
import storage


class Portable(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.old, self.new, self.drive = root/'home', root/'new', root/'drive'
        self.archive = root/'backup.zip'
        for folder in (self.old, self.new, self.drive):
            folder.mkdir()
        self.settings = self.old/'.config'/'sampi'
        self.settings.mkdir(parents=True)
        self.b = b = Bank(8000, 100, 8000)
        b.project = self.drive/'Set.zip'
        b.sample_dir = str(self.drive/'Library')
        samples.put(b, 0, np.full(1200, 777, np.int16), samples.Pad(), 100)
        storage.save(b, 8000, b.project)

    def test_external_inventory_and_cross_home_restoration(self):
        b = self.b
        with patch.object(Path, 'home', return_value=self.old), patch.object(audio_settings, 'ROOT', self.settings):
            wav = samples.save_sample(b, 0, 'Drums/Kick')
            audio_settings.save(STARS, json.dumps([str(wav)]))  # Legacy absolute favorite
            self.assertTrue(Library(b).starred(wav))
            duplicate = storage.copy_bank(b, 8000, b.project)
            storage.copy_bank(b, 8000, b.project, template=True)
            with zipfile.ZipFile(self.drive/'unrelated.zip', 'w') as archive:
                archive.writestr('other', 'skip')
            (self.drive/'shortcut.zip').symlink_to(b.project)
            audio_settings.save('defaults.json', json.dumps(
                dict(project=str(b.project), sample_dir=b.sample_dir, future=1)))
            audio_settings.save('last-bank', str(duplicate))
            audio_settings.save('last-session', json.dumps(dict(bank=str(duplicate), slot=7)))
            self.assertEqual(sampi_backup.Inventory().omitted, 2)
            inventory = sampi_backup.Inventory(True)
            self.assertIn('Projects 2 | Templates 1 | WAVs 1 | Matched favorites 1', inventory.summary())
            inventory.write(self.archive)
            with zipfile.ZipFile(self.archive) as z:
                self.assertEqual(json.loads(z.read('settings/'+STARS)), ['Drums/Kick.wav'])
                self.assertNotIn('project/unrelated.zip', z.namelist())
                self.assertNotIn('project/shortcut.zip', z.namelist())
        self.drive.rename(self.drive.with_name('offline'))
        with patch.object(Path, 'home', return_value=self.new), patch.object(
                audio_settings, 'ROOT', self.new/'.config'/'sampi'):
            sampi_backup.restore(self.archive)
            prefs = json.loads(audio_settings.read('defaults.json', ''))
            b.project = Path(prefs['project'])
            self.assertEqual(prefs['future'], 1)
            b.sample_dir = prefs['sample_dir']
            bank = Path(audio_settings.read('last-bank', ''))
            self.assertTrue(bank.is_file())
            self.assertEqual(bank.parent, b.project.parent)
            self.assertTrue(bank.is_relative_to(self.new))
            self.assertEqual(json.loads(audio_settings.read('last-session',''))['bank'], str(bank))
            storage.load(b, 8000, bank)
            self.assertEqual(b.audio[0, 20], 777)
            library = Library(b)
            library.select(1)
            self.assertEqual(library.files, [Path(b.sample_dir)/'Drums'/'Kick.wav'])
            template, = storage.templates(b.project)
            self.assertTrue(storage.copy_bank(b, 8000, b.project, source=template).is_file())

    def test_old_archive_migrates_external_stars_and_bank(self):
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr('sampi-backup.json', '{"version": 1}')
            z.writestr('settings/defaults.json', '{"sample_dir":"/old/lib","project":"/old/Set.zip"}')
            z.writestr('settings/'+STARS, '["/old/lib/Pad.wav"]')
            z.writestr('settings/last-bank', '/old/Set.zip')
            z.writestr('sample_dir/Pad.wav', b'data')
            z.write(self.b.project, 'project/Set.zip')
        with patch.object(Path, 'home', return_value=self.new):
            sampi_backup.restore(self.archive)
            settings = self.new/'.config'/'sampi'
            self.assertEqual(json.loads((settings/STARS).read_text()), ['Pad.wav'])
            self.assertTrue(Path((settings/'last-bank').read_text()).exists())

    def test_version_one_default_library_and_last_bank_move_to_new_home(self):
        old = '/old/home/Sampi/Set.zip'
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('sampi-backup.json', '{"version": 1}')
            archive.writestr('settings/defaults.json', '{}')
            archive.writestr('settings/' + STARS, '["/old/home/Sampi/Samples/Pads/Bell.wav"]')
            archive.writestr('settings/last-bank', old)
            archive.writestr('settings/last-session', json.dumps(dict(bank=old, slot=4)))
            archive.writestr('Sampi/Samples/Pads/Bell.wav', b'data')
            archive.write(self.b.project, 'Sampi/Set.zip')
        with patch.object(Path, 'home', return_value=self.new):
            sampi_backup.restore(self.archive)
            root = self.new/'.config'/'sampi'
            self.assertEqual(json.loads((root/STARS).read_text()), ['Pads/Bell.wav'])
            path = str(self.new/'Sampi'/'Set.zip')
            self.assertEqual((root/'last-bank').read_text(), path)
            self.assertEqual(json.loads((root/'last-session').read_text()), dict(bank=path, slot=4))
            (self.new/'Sampi'/'unrelated.zip').write_bytes(b'other')
            self.assertIn('Projects 1 | Templates 0', sampi_backup.Inventory().summary())

    def test_missing_manifest_target_never_writes_outside_staging(self):
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr('sampi-backup.json', '{"version":2,"paths":{"project":"project/../../escape"}}')
            z.writestr('settings/defaults.json', '{}')
        with patch.object(Path, 'home', return_value=self.new), self.assertRaises(ValueError):
            sampi_backup.restore(self.archive)
        self.assertFalse((self.new/'.config').exists())

    def test_no_hardlinks_new_copy_save_as_history_and_collision(self):
        b = self.b
        with patch('os.link', side_effect=OSError(errno.EOPNOTSUPP, 'no links')):
            old = b.project
            storage.save(b, 8000, old)
            self.assertEqual(storage.history(old)[0].read_bytes(), old.read_bytes())
            duplicate = storage.copy_bank(b, 8000, old)
            self.assertTrue(duplicate.exists())
            self.assertTrue(storage.copy_bank(b, 8000, old, template=True).exists())
            prior = duplicate.read_bytes()
            b.version += 1
            b.save_error = 'Not saved'
            with self.assertRaises(FileExistsError):
                storage.save_as(b, 8000, duplicate)
            self.assertEqual(duplicate.read_bytes(), prior)
            self.assertEqual(b.project, old)
            self.assertEqual(b.save_error, 'Not saved')
            self.assertNotEqual(b.version, b.saved_version)
            storage.save_as(b, 8000, self.drive/'Saved.zip')
            self.assertEqual(b.save_error, '')
            storage.switch(b, 8000, self.drive/'Empty.zip', create=True)
            self.assertFalse(any(b.lengths))

    def test_failed_copy_removes_only_the_incomplete_destination(self):
        failed = self.drive/'Failed.zip'
        def exhausted(src, dst):
            dst.write(b'partial')
            dst.flush()
            raise OSError(errno.ENOSPC, 'full')
        with patch('os.link', side_effect=OSError(errno.EPERM, 'no links')), patch(
                'durable.shutil.copyfileobj', side_effect=exhausted):
            with self.assertRaises(OSError):
                durable.publish_new(self.b.project, failed)
            self.assertFalse(failed.exists())
            self.assertTrue(self.b.project.is_file())

    def test_failed_create_rolls_back_without_links(self):
        failed = self.drive/'Failed.zip'
        with patch('os.link', side_effect=OSError(errno.EOPNOTSUPP, 'no links')), patch(
                'storage._load', side_effect=ValueError('load failed')), self.assertRaises(ValueError):
            storage.switch(self.b, 8000, failed, create=True)
        self.assertFalse(failed.exists())
