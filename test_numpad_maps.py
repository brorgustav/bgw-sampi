"""Saved maps are portable user data independent of the current bank and devices."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audio_settings
import calculator
import numpad_maps as maps
import preferences


class Keymaps(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        settings = patch.object(audio_settings, 'ROOT', self.root/'.config'/'sampi')
        settings.start()
        self.addCleanup(settings.stop)
        self.values = preferences.defaults()
        self.values[calculator.field('+')] = 'Navigate Up'
        self.values[calculator.field('F1')] = 'Undo'
        self.values['nav_hold'] = '8'

    def test_round_trip_only_shared_keys_and_backup(self):
        import sampi_backup
        self.values.update(keypad_device='/dev/input/event8', volume=20, exclusive_numpad=True)
        maps.save('Live set', self.values)
        self.assertEqual(maps.names(), ['Live set'])
        defaults = preferences.defaults()
        edits = maps.differences('Live set', defaults)
        self.assertEqual(edits, {calculator.field('+'):'Navigate Up', calculator.field('F1'):'Undo',
                                 'nav_hold':'8'})
        restored = defaults | edits
        preferences.validate(restored)
        self.assertEqual(maps.differences('Live set', restored), {})
        self.assertFalse((audio_settings.ROOT/'defaults.json').exists())
        with patch.object(Path, 'home', return_value=self.root):
            files = sampi_backup.Inventory().files
            self.assertIn(Path('settings/keymaps/Live set.json'), files.values())
            self.assertNotIn('/dev/input', next(iter(files)).read_text())
            archive = self.root/'portable.zip'
            sampi_backup.backup(archive)
        other = self.root/'second-user'
        other.mkdir()
        with patch.object(Path, 'home', return_value=other), \
                patch.object(audio_settings, 'ROOT', other/'.config'/'sampi'):
            self.assertFalse(maps.names())
            sampi_backup.restore(archive)
            self.assertEqual(maps.differences('Live set', defaults), edits)

    def test_new_hid_keys_keep_their_bindings_when_loading_an_older_map(self):
        maps.save('Kit', self.values)
        path = audio_settings.ROOT/'keymaps'/'Kit.json'
        data = json.loads(path.read_text())
        self.assertEqual(data['version'], 2)
        self.assertNotIn('menu', data)
        data['performance'].pop('F1')
        data['version'] = 1
        data['menu'] = {key: 'Disabled' for key in data['performance']}
        data['menu']['+'] = 'Back'
        path.write_text(json.dumps(data))
        edits = maps.differences('Kit', preferences.defaults())
        self.assertNotIn(calculator.field('F1'), edits)
        self.assertFalse(any(key.startswith('nav_keypad_') for key in edits))
        self.assertEqual(edits[calculator.field('+')], 'Navigate Up')

    def test_explicit_replace_and_delete_only_the_named_copy(self):
        maps.save(maps.suggestion(), self.values)
        maps.save(maps.suggestion(), self.values)
        self.assertEqual(maps.names(), ['Map 1', 'Map 2'])
        current = preferences.defaults()
        with self.assertRaisesRegex(ValueError, 'Name in use'):
            maps.save('Map 1', current)
        self.assertTrue(maps.differences('Map 1', current))
        maps.save('Map 1', current, replace=True)
        self.assertFalse(maps.differences('Map 1', current))
        maps.delete('Map 1')
        self.assertEqual(maps.names(), ['Map 2'])
        self.assertFalse(maps.differences('Map 2', self.values))
        self.assertEqual(maps.suggestion(), 'Map 1')

    def test_reject_invalid_performance_bindings(self):
        maps.save('Original', self.values)
        path = audio_settings.ROOT/'keymaps'/'Original.json'
        data = json.loads(path.read_text())
        unchanged = self.values.copy()
        for bad in (dict(data, version=9), dict(data, performance={}),
                    dict(data, menu_hold='/dev/input/event1'),
                    dict(data, performance=data['performance'] | {'+':'unknown'}),
                    dict(data, performance=data['performance'] | {'0':[]}), []):
            path.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                maps.load('Original', self.values)
        path.write_text('{')
        with self.assertRaisesRegex(ValueError, 'Unreadable'):
            maps.load('Original', self.values)
        self.assertEqual(self.values, unchanged)

    def test_names_and_symlinks_stay_inside_keymaps(self):
        for name in ('', '../oops', 'x/y', 'bad\nname', '.'*12, 'x'*33):
            with self.assertRaises(ValueError):
                maps.save(name, self.values)
        target = self.root/'outside'
        target.write_text('keep')
        folder = audio_settings.ROOT/'keymaps'
        folder.mkdir(parents=True)
        (folder/'Link.json').symlink_to(target)
        self.assertFalse(maps.names())
        for action in (maps.delete, lambda n: maps.save(n, self.values, replace=True)):
            with self.assertRaises(ValueError):
                action('Link')
        self.assertEqual(target.read_text(), 'keep')

    def test_failed_write_preserves_previous_file(self):
        maps.save('Studio', self.values)
        with patch('numpad_maps.publish', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                maps.save('Studio', preferences.defaults(), replace=True)
        self.assertFalse(maps.differences('Studio', self.values))
