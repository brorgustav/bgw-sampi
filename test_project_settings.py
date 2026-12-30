import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
import zipfile

import numpy as np

import audio_settings as audio
from bank import Bank
import chord_presets
from effects import FX
import grid_keys
import midi_transport
import performance_cc
import preferences
import project_settings
import runtime_config
import samples
from sequencer import Hit
import storage
from terminal_ui import Controls


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio, 'ROOT', self.root/'config'))
        self.first = self.root/'001 First.zip'
        self.second = self.root/'002 Second.zip'
        self.rate = 48000
        audio.save('volume', 29)
        b = self.bank = Bank(8000, 128, self.rate)
        b.project = self.first
        b.output_gain = self.gain = audio.OutputLevel()
        self.c = Controls(b, self.gain)
        project_settings.initialize(b)
        for i in (0, 3, 5):
            samples.put(b, i, np.arange(500, dtype='i2'), samples.Pad(name=f'Pad {i}'), 75+i)

    def save_first(self):
        b = self.bank
        b.set_key_layers(3, 5)
        b.layer_balance, b.key_octave = 34, 1
        b.tempo, b.sync, b.muted_choke = 126, True, True
        b.mute.add(4)
        b.solo.add(5)
        b.chords.configure(b, chord_presets.factory('Korg Double'))
        b.seq.metronome, b.seq.swing = True, 21
        b.seq.bars[1][12][0] = Hit(103, 70, -5)
        b.set_effects(FX(reverb=19))
        self.gain.level = 41
        b.seq.start()
        storage.save_current(b, self.rate, self.first)
        self.assertEqual(b.version, b.saved_version)

    def test_project_switch_and_global_scope(self):
        b = self.bank
        self.save_first()
        storage.switch(b, self.rate, self.second, create=True)
        self.assertEqual(self.gain.level, 29)
        self.assertFalse(any(b.lengths) or b.chords.enabled or b.mute or b.solo or b.seq.metronome)
        self.assertIsNone(b.chromatic)
        b.mapping['root'] = 53
        b.gate_ms, b.input_gain = 5000, 162
        b.pad_layout = '4x4'
        b.pending_cc['master'] = 55
        performance_cc.flush(b, self.gain)
        storage.save_current(b, self.rate, self.second)
        storage.switch(b, self.rate, self.first)
        self.gain.poll_volume()
        self.assertEqual((self.gain.level, audio.volume()), (41, 29))
        self.assertEqual((b.mute, b.solo), ({4}, {5}))
        self.assertEqual((b.chromatic, b.layer_slot, b.layer_balance, b.key_octave), (3, 5, 34, 1))
        self.assertEqual((b.tempo, b.bus.fx.reverb, b.seq.swing), (126, 19, 21))
        self.assertTrue(b.sync and b.muted_choke and b.seq.metronome and b.chords.enabled)
        self.assertEqual(b.seq.bars[1][12][0], Hit(103, 70, -5))
        self.assertFalse(b.seq.running or b.seq.overdub or any(b.looping) or b.recording or b.voices)
        self.assertEqual((b.gate_ms, b.input_gain, b.pad_layout, b.mapping['root']), (5000, 162, '4x4', 53))
        storage.switch(b, self.rate, self.second)
        self.assertEqual(self.gain.level, 55)
        b.strip = ('master', 'menu')
        b.strip_index = grid_keys.control_items(b).index('master')
        self.c.press('-')
        self.assertEqual(self.gain.level, 54)
        grid_keys.adjust_strip(self.c, 1, key='master')
        self.assertEqual(self.gain.level, 55)
        self.assertEqual(audio.volume(), 29)
        audio.save('volume', 29)  # A deliberate shell command still takes effect.
        self.gain.poll_volume()
        self.assertEqual(self.gain.level, 29)

    def test_legacy_banks_use_unshifted_korg_and_projects_keep_deliberate_offsets(self):
        b = self.bank
        storage.save(b, self.rate, self.first, include_project=False)
        b.chords.configure(b, dict(chord_melody=12, chord_black=-7))
        storage.save(b, self.rate, self.second)
        for path, expected in ((self.first, (0, 0)), (self.second, (12, -7)),
                               (self.first, (0, 0))):
            storage.load(b, self.rate, path)
            settings = b.chords.settings
            self.assertEqual((settings['chord_melody'], settings['chord_black']), expected)

    def test_legacy_baseline_and_invalid_project_preserve_playing_file(self):
        b = self.bank
        self.save_first()
        with zipfile.ZipFile(self.first) as z:
            meta = json.loads(z.getinfo(storage.name(0)).comment.split(b':', 1)[1])

        def rewrite(new):
            with zipfile.ZipFile(self.first) as src, zipfile.ZipFile(self.second, 'w') as dest:
                dest.comment = src.comment
                for entry in src.infolist():
                    data = src.read(entry)
                    if entry.filename == storage.name(0):
                        entry.comment = b'Sampi-v2:' + json.dumps(new).encode()
                    dest.writestr(entry, data)

        state = meta['project']
        for bad in (dict(master=True), dict(master=101), dict(chords={}), dict(secondary=3),
                    dict(mute=[19]), dict(primary=1), dict(octave=2), dict(sync='Off')):
            with self.subTest(bad=bad):
                rewrite(dict(meta, project=dict(state, **bad)))
                with self.assertRaises(ValueError):
                    storage.switch(b, self.rate, self.second)
                self.assertEqual((b.project, self.gain.level, b.layer_slot), (self.first, 41, 5))
                self.assertTrue(b.seq.running)
        del meta['project']
        rewrite(meta)
        storage.switch(b, self.rate, self.second)
        self.assertEqual((self.gain.level, b.tempo, b.levels[3]), (29, 126, 78))
        self.assertFalse(b.chords.enabled or b.sync or b.mute or b.solo or b.layer_slot)

    def test_project_edits_are_dirty_and_survive_autosave_and_midi(self):
        b = self.bank
        self.save_first()
        storage.switch(b, self.rate, self.second, create=True)
        self.gain.level = 0
        with self.assertRaisesRegex(ValueError, 'Save'):
            storage.switch(b, self.rate, self.first)
        storage.Autosave(b, self.rate, self.second).flush()
        self.assertEqual(b.saved_version, b.version)
        b.bank_program = 'Numbered'
        programs = midi_transport.Programs(b)
        self.addCleanup(programs.close)
        for number, expected in ((0, 41), (1, 0)):
            b.midi(SimpleNamespace(type='program_change', channel=0, program=number))
            programs.poll()
            programs.job.result(2)
            programs.poll()
            self.assertEqual(self.gain.level, expected)

    def test_runtime_keeps_project_edits_out_of_device_defaults(self):
        b = self.bank
        self.save_first()
        runtime = runtime_config.Runtime(self.c, None)
        defaults = preferences.read_all()
        before = runtime.snapshot(defaults)
        write = Mock(side_effect=AssertionError('project setting leaked to device'))
        session = runtime_config.AutoSave(runtime, defaults, before, write)
        values = dict(before, volume=8, sync=False, chord_roll=48, muted_choke=False)
        self.assertIn('project', session.commit(values).lower())
        self.assertEqual((self.gain.level, b.sync, b.chords.settings['chord_roll']), (8, False, 48))
        self.assertNotEqual(b.saved_version, b.version)
        self.assertEqual(preferences.read_all(), defaults)
        self.assertFalse(session.offer_restart)

    def test_song_mix_and_changed_during_save(self):
        b = self.bank
        self.save_first()
        b.seq._initial_mix = b, b.mute, b.solo
        b.mute, b.solo = {8}, set()
        self.assertEqual(project_settings.snapshot(b)['mute'], [4])
        before = self.first.read_bytes()
        validate = project_settings.validate
        def adjust(*args):
            self.gain.level = 16
            return validate(*args)
        with patch.object(project_settings, 'validate', adjust), self.assertRaisesRegex(ValueError, 'changed'):
            storage.save_current(b, self.rate, self.first)
        self.assertEqual(self.first.read_bytes(), before)
        self.assertNotEqual(b.saved_version, b.version)


if __name__ == '__main__':
    unittest.main()
