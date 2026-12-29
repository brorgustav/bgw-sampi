import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import audio_settings
from bank import Bank
import chord_presets
from preset_menu import SlotPresets
import samples
import slot_presets as slots
import storage
from test_standalone import fixture


class SlotPresetsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root))
        self.source = b = Bank(24000, 128, 12000)
        self.pad = samples.Pad(name='Soft reed', attack=6, release=139, pan=-13,
                               mode='gate', velocity=True, pitch=3, fine=-20,
                               trim_start=30, trim_end=500, loop_start=50, loop_end=400,
                               transpose=-5, cents=13, glide=27, key_voice='legato',
                               key_loop=True, choke=2, random_pitch=4, random_velocity=5,
                               crossfade=23, free_loop=True, root_note=51, root_cents=-5)
        self.pcm = np.arange(-1000, 1000, dtype=np.int16)
        samples.put(b, 0, self.pcm, self.pad, 82)
        self.live = chord_presets.factory('Korg Double')
        b.chords.configure(b, self.live)
        b.tempo = 111
        b.output_gain = SimpleNamespace(level=90)
        slots.save(b, 0, 'Reed')

    def test_self_contained_slot_leaves_mix_and_undo_intact(self):
        b = Bank(48000, 256, 12000)
        b.output_gain = SimpleNamespace(level=19)
        b.tempo = 142
        b.mute.add(4)
        b.solo.add(7)
        old = b.chords.settings.copy()
        samples.put(b, 1, self.pcm[:23], samples.Pad(name='Old'), 55)
        b.clipboard = object()
        clipboard, fx, seq = b.clipboard, b.bus, b.seq
        samples.put(self.source, 0, [], samples.Pad(), 100)
        slots.load(b, 1, 'Reed')
        self.assertEqual((b.control_slot, b.levels[1], b.lengths[1]), (1, 82, len(self.pcm)))
        np.testing.assert_array_equal(b.audio[1, :b.lengths[1]], self.pcm)
        self.assertEqual(replace(b.pads[1], chord_setup=()), self.pad)
        self.assertEqual(b.chords.settings, self.live)
        self.assertEqual((b.tempo, b.output_gain.level, b.mute, b.solo), (142, 19, {4}, {7}))
        self.assertEqual((b.bus, b.seq, b.clipboard), (fx, seq, clipboard))
        self.assertTrue(b.restore())
        self.assertEqual((b.lengths[1], b.pads[1].name, b.levels[1]), (23, 'Old', 55))
        self.assertEqual(b.chords.settings, old)
        self.assertTrue(b.redo())
        self.assertEqual(b.chords.settings, self.live)

    def test_rate_change_bound_chord_edits_reopen_and_detach(self):
        b = Bank(48000, 128, 24000)
        slots.load(b, 3, 'Reed')
        p = b.pads[3]
        self.assertEqual((b.lengths[3], p.trim_start, p.trim_end, p.loop_start, p.loop_end),
                         (4000, 60, 1000, 100, 800))
        b.chords.configure(b, {'chord_roll': 71})
        b.select_slot(0)
        self.assertFalse(b.chords.enabled)
        b.play(3)
        self.assertEqual(b.chords.settings['chord_roll'], 71)
        path = self.root/'Project.zip'
        storage.save(b, 24000, path)
        slots.FILES.delete('Reed')
        fresh = Bank(48000, 128, 24000)
        storage.load(fresh, 24000, path)
        fresh.play(3)
        self.assertEqual(fresh.chords.settings, dict(self.live, chord_roll=71))
        SlotPresets(fresh, 3).detach()
        self.assertFalse(fresh.chords.enabled)
        self.assertTrue(fresh.restore())
        self.assertTrue(fresh.chords.enabled)

    def test_races_capacity_locks_and_bad_file_are_non_destructive(self):
        b = self.source
        for kwargs in (dict(generation=9), dict(expected_version=8)):
            with self.assertRaises(ValueError):
                slots.load(b, 0, 'Reed', **kwargs)
        with self.assertRaises(ValueError):
            slots.read('Reed', b.sample_rate, 20)
        with self.assertRaises(ValueError):
            slots.save(b, 0, 'Reed')
        b.pads[0] = replace(self.pad, locked=True)
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            slots.load(b, 0, 'Reed')
        b.pads[0] = self.pad
        original = slots.read
        def delayed(*args):
            b.version += 1
            return original(*args)
        with patch.object(slots, 'read', delayed), self.assertRaises(ValueError):
            slots.load(b, 0, 'Reed')
        path = slots.FILES.path('Reed')
        with ZipFile(path) as archive:
            data = archive.read('sample.wav')
            settings = json.loads(archive.read('settings.json'))
        self.assertEqual(set(settings), {'version', 'pad', 'level', 'chords'})
        for bad in (dict(level=True), dict(chords={}), dict(pad=dict(settings['pad'], trim_end=4000))):
            with ZipFile(path, 'w') as archive:
                archive.writestr('sample.wav', data)
                archive.writestr('settings.json', json.dumps(dict(settings, **bad)))
            with self.assertRaises(ValueError):
                slots.load(b, 0, 'Reed')
        self.assertEqual(b.pads[0], self.pad)
        self.assertIsNone(b.previous)

    def test_four_buttons_recall_empty_pad_and_optional_confirmation(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.select_slot(7)
        p.midi_menu(True)
        p.group = list(p.groups).index('Pad')
        p.press(3)
        p.row = p.groups['Pad'].index('slot_presets')
        p.press(3)
        self.assertIsInstance(p.tool, SlotPresets)
        p.navigate('B')
        p.navigate('B')
        self.assertFalse(p.modal)
        self.assertEqual(b.pads[7].name, 'Soft reed')
        b.confirm_paste = True
        form = SlotPresets(b, 7)
        form.load('Reed')
        self.assertEqual(form.kind, 'confirm')
        before = b.version
        form.key('B')
        self.assertEqual(b.version, before)


if __name__ == '__main__':
    unittest.main()
