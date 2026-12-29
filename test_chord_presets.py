import curses
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import audio_settings
import bgwxchords as chords
import chord_presets as presets
import grid_keys
import key_strip
import preferences
from preset_menu import ChordPresets, terminal
from test_standalone import fixture


class ChordFiles(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root))

    def test_round_trip_only_chords_even_for_hidden_controls(self):
        v = dict(preferences.defaults(), chord_roll=93, chord_humanize_timing=9, chord_scale='Dorian',
                 chord_enabled=True, chord_timing='Roll', chord_sync='1/16T', chord_double=True)
        presets.save('Two octaves', v)
        expected = {key:v[key] for key in chords.OPTIONS}
        self.assertEqual(presets.load('Two octaves'), expected)
        data = json.loads(presets.FILES.path('Two octaves').read_text())
        self.assertEqual(data['settings'], expected)
        self.assertIn('1/16T', presets.summary(expected))
        with self.assertRaises(ValueError):
            presets.save('Two octaves', chords.DEFAULTS)
        self.assertEqual(presets.load('Two octaves'), expected)
        presets.save('Two octaves', chords.DEFAULTS, replace=True)
        self.assertEqual(presets.load('Two octaves'), chords.DEFAULTS)
        for name in presets.FACTORY:
            self.assertTrue(presets.factory(name)['chord_enabled'])
            self.assertTrue(presets.summary(presets.factory(name)))

    def test_old_22_control_file_keeps_its_sound(self):
        old = dict(chords.DEFAULTS, chord_enabled=True, chord_roll=93, chord_timing='Roll',
                   chord_humanize=12, chord_humanize_base=50)
        del old['chord_sync'], old['chord_humanize_timing']
        path = presets.FILES.path('Old roll')
        path.parent.mkdir()
        path.write_text(json.dumps(dict(version=1, settings=old)))
        now = presets.load('Old roll')
        self.assertEqual(now['chord_humanize_timing'], 47)
        self.assertEqual(chords.timing(now, 4, 1, tempo=90), (0, 93, 186, 279))
        self.assertEqual(json.loads(path.read_text())['settings'], old)

    def test_guard_invalid_values_names_and_incomplete_writes(self):
        for name in ('', '../up', 'a/b', '.hidden', 'A'*33):
            with self.assertRaises(ValueError):
                presets.save(name, chords.DEFAULTS)
        presets.save('Keep', chords.DEFAULTS)
        with self.assertRaises(OSError), patch('preset_files.publish', side_effect=OSError('full')):
            presets.save('Keep', presets.factory('Minor Roll'), replace=True)
        self.assertEqual(presets.load('Keep'), chords.DEFAULTS)
        with self.assertRaises(ValueError):
            presets.save('Invalid', dict(chords.DEFAULTS, chord_sync='one'))
        link = presets.FILES.path('Shortcut')
        link.symlink_to(presets.FILES.path('Keep'))
        with self.assertRaises(ValueError):
            presets.load('Shortcut')
        self.assertEqual(presets.names(), ['Keep'])

    def test_default_survives_replacement_and_invalid_files_fall_back(self):
        presets.save('Keys', chords.DEFAULTS)
        presets.set_default('Keys')
        self.assertEqual(presets.default(), ('Keys', False))
        with self.assertRaises(ValueError):
            presets.delete('Keys')
        presets.save('Keys', presets.factory('Korg Double'), replace=True)
        self.assertTrue(presets.startup(chords.DEFAULTS)['chord_double'])
        presets.FILES.path('Keys').write_text('{}')
        with patch('sys.stderr') as err:
            self.assertEqual(presets.startup(chords.DEFAULTS), chords.DEFAULTS)
            self.assertTrue(err.write.called)
        presets.set_default('Korg Classic', True)
        presets.delete('Keys')
        self.assertEqual(presets.default(), ('Korg Classic', True))
        presets.set_default()
        self.assertIsNone(presets.default())

    def test_four_buttons_save_live_values_and_load_from_strip(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.key_mode(True)
        b.chord_strip = True
        b.strip_index = grid_keys.control_items(b).index(key_strip.PRESETS)
        grid_keys.set_strip_value(p, 127)
        self.assertFalse(p.modal)
        p.move(0, -1)
        self.assertIsInstance(p.tool, ChordPresets)
        p.navigate('B')  # Save current
        live = presets.factory('Korg Double')
        b.chords.configure(b, live)  # Simulate a CC received after opening the browser.
        p.navigate('B')
        name, = presets.names()
        self.assertEqual(presets.load(name), live)
        p.navigate('A')
        b.chords.configure(b, chords.DEFAULTS)
        p.navigate('Y')
        p.navigate('Y')
        p.navigate('B')
        p.navigate('B')
        self.assertFalse(p.modal)
        self.assertEqual(b.chords.settings, live)
        self.assertIsNone(presets.default())
        self.assertFalse(preferences.load()['chord_enabled'])

    def test_offline_terminal_save_name_choose_global_and_clear(self):
        v = preferences.defaults()
        win = MagicMock()
        win.getmaxyx.return_value = (10, 36)
        down = curses.KEY_DOWN
        win.getch.side_effect = [10, down, 10, 27, down, down, 10, down, 10, 27, 27]
        with patch('sampler_menu.prompt', return_value='Custom'):
            terminal(win, ChordPresets(values=v))
        self.assertEqual(presets.default(), ('Custom', False))
        self.assertEqual(presets.load('Custom'), chords.DEFAULTS)
        win.getch.side_effect = [down, 10, 27, 27]
        terminal(win, ChordPresets(values=v))
        self.assertIsNone(presets.default())
