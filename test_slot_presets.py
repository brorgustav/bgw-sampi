import curses
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

import numpy as np

import audio_settings
from bank import Bank
import chord_presets
from preset_menu import SlotPresets, terminal
import samples
import slot_presets as slots
import storage
from test_sequence_notes import note, render
from test_standalone import fixture


class SlotPresetsTest(unittest.TestCase):
    def test_pair_clipboard_atomic_undo_locks_and_project_scope(self):
        from sound_layers import B_OFFSET as B
        b = self.source
        b.ensure_b()
        settings = chord_presets.freeze(self.live)
        b.pads[0] = replace(self.pad, chord_setup=settings, locked=True)
        other = replace(self.pad, name='Air', transpose=11, attack=11, release=50)
        samples.put(b, B, -self.pcm, other, 63)
        b.pad_balances[0] = 66.3
        samples.copy_slot(b, B)
        single = b.clipboard
        slots.copy_both(b, 0)
        b.audio[B, 0] = 1
        b.pad_balances[0] = 11
        b.pads[0] = samples.Pad()
        samples.put(b, 1, self.pcm[:500], samples.Pad(name='Old'), 68)
        b.pad_balances[1] = 18
        b.mute.add(1)
        b.seq.toggle_hit(b, 5, 1)
        before = b.seq.snapshot(b.tempo)
        occupied, request = slots.pair_request(b, 1)
        self.assertTrue(occupied)
        for i in (1, 1+B):
            b.pads[i] = replace(b.pads[i], locked=True)
            with self.assertRaisesRegex(ValueError, 'Unlock'):
                slots.paste_both(b, 1, request)
            b.pads[i] = replace(b.pads[i], locked=False)
            self.assertEqual((b.pads[1].name, b.lengths[1+B]), ('Old', 0))
        slots.paste_both(b, 1, request)
        self.assertEqual(b.pads[1], replace(self.pad, chord_setup=settings))
        self.assertEqual((b.pads[1+B], b.levels[1+B], b.pad_balances[1]), (other, 63, 66.3))
        np.testing.assert_array_equal(b.audio[1+B, :len(self.pcm)], -self.pcm)
        self.assertIs(b.clipboard, single)
        self.assertIn('Paste both', b.latest_edit())
        self.assertEqual((b.pads[1].name, b.levels[1], b.lengths[1+B], b.pad_balances[1]),
                         ('Old', 68, 0, 18))
        self.assertTrue(b.redo())
        self.assertEqual((b.pads[1+B], b.pad_balances[1]), (other, 66.3))
        self.assertEqual(before, b.seq.snapshot(b.tempo))
        self.assertEqual((b.tempo, b.output_gain.level, b.mute), (111, 90, {1}))
        with self.assertRaisesRegex(ValueError, 'changed'):
            slots.paste_both(b, 2, request)

    def test_pair_confirmation_on_panel_and_terminal(self):
        from sound_layers import B_OFFSET as B
        from terminal_ui import Controls
        p = fixture(pad_ab=True)
        self.addCleanup(p.close)
        b = p.b
        c = p.controls = Controls(b, p.gain)
        b.ensure_b()
        samples.put(b, B, self.pcm, self.pad, 80)
        b.confirm_paste = True
        p.action('Copy both')
        b.select_slot(2)
        p.action('Paste both')
        p.poll()
        self.assertEqual(p.detail[1][0], 'Paste 03 A+B?')
        p.navigate('A')
        self.assertFalse(b.lengths[2+B])
        c.shortcut('paste_both')
        self.assertEqual(c.mode, 'paste')
        c.press(chr(10))
        self.assertEqual(b.pads[2+B], self.pad)
        c.shortcut('copy_both')
        b.select_slot(3)
        p.action('Paste both')
        p.navigate('B')
        self.assertEqual(b.pads[3+B], self.pad)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root))
        self.source = b = Bank(24000, 128, 12000, pad_ab=True)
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

    def pair(self):
        b = self.source
        b.resize_slots(19)
        chords = chord_presets.freeze(dict(self.live, chord_melody=-7, chord_double=False))
        p = samples.Pad(name='Bass', attack=1, release=0, pan=57, trim_start=5, trim_end=790,
                        transpose=-12, cents=-7, pitch=2, mode='gate', chord_setup=chords)
        samples.put(b, 18, self.pcm[:800][::-1], p, 65)
        b.set_key_layers(0, 18)
        b.layer_balance, b.key_octave = 28, 1
        slots.save(b, 0, 'Duo', second=18)
        return p

    def test_pair_is_portable_and_keeps_each_wav_tuning_and_chords_out_of_the_mix(self):
        other = self.pair()
        self.assertTrue(slots.is_pair('Duo', 24000))
        self.assertFalse(slots.is_pair('Reed', 24000))
        with ZipFile(slots.FILES.path('Duo')) as archive:
            data = json.loads(archive.read('settings.json'))
            self.assertEqual(set(data), {'version','layers','balance','octave'})
            self.assertEqual(data['version'], 2)
            self.assertEqual(len(data['layers']), 2)
        b = Bank(24000, 128, 12000)
        b.output_gain = SimpleNamespace(level=39)
        b.mute.add(6)
        b.tempo = 97
        b.clipboard = object()
        bus, seq, clipboard, shared = b.bus, b.seq, b.clipboard, b.chords.settings.copy()
        slots.load(b, 3, 'Duo', second=1)
        self.assertEqual((b.chromatic,b.layer_slot,b.layer_balance,b.key_octave), (3,1,28,1))
        self.assertEqual((b.output_gain.level, b.tempo, b.mute), (39,97,{6}))
        self.assertEqual((b.bus,b.seq,b.clipboard), (bus,seq,clipboard))
        self.assertEqual(b.chords.project_settings, shared)
        self.assertEqual(b.chords.settings, self.live)
        self.assertEqual((b.levels[3],b.levels[1]), (82,65))
        self.assertEqual(replace(b.pads[3],chord_setup=()),self.pad)
        self.assertEqual(b.pads[1],other)
        np.testing.assert_array_equal(b.audio[3,:b.lengths[3]],self.pcm)
        np.testing.assert_array_equal(b.audio[1,:b.lengths[1]],self.pcm[:800][::-1])
        note(b, 60, 127)
        self.assertEqual(set(b.key_group.groups), {3,1})
        self.assertTrue(render(b,256,2).any())
        note(b, 60, 0)
        path = self.root/'Pair.zip'
        storage.save(b, b.sample_rate, path)
        slots.FILES.delete('Duo')
        fresh = Bank(24000,128,12000)
        storage.load(fresh,12000,path)
        self.assertEqual((fresh.chromatic,fresh.layer_slot,fresh.layer_balance,fresh.key_octave), (3,1,28,1))
        self.assertEqual(fresh.chords.settings, self.live)
        fresh.key_mode(False)
        fresh.select_slot(1)
        self.assertEqual(fresh.chords.settings,dict(other.chord_setup))
        fresh.select_slot(2)
        self.assertEqual(fresh.chords.settings,shared)

    def test_both_pads_resample_and_undo_together_including_the_old_layer_pair(self):
        self.pair()
        b = Bank(48000, 128, 24000)
        for i in (0, 2):
            samples.put(b, i, self.pcm, samples.Pad(name='Old '+str(i)), 42)
        b.set_key_layers(2, 0)
        b.layer_balance = 89
        slots.load(b, 0, 'Duo', second=4)
        self.assertEqual((b.lengths[0], b.lengths[4]), (4000,1600))
        self.assertEqual((b.pads[0].trim_start,b.pads[0].loop_end,b.pads[4].trim_end), (60,800,1580))
        self.assertTrue(b.restore())
        self.assertEqual((b.chromatic,b.layer_slot,b.layer_balance,b.key_octave), (2,0,89,0))
        self.assertEqual((b.pads[0].name,b.levels[0],b.lengths[4]), ('Old 0',42,0))
        np.testing.assert_array_equal(b.audio[0,:b.lengths[0]], self.pcm)
        self.assertFalse(b.chords.enabled)
        self.assertFalse(b.restore())
        self.assertTrue(b.redo())
        self.assertEqual((b.chromatic,b.layer_slot,b.layer_balance,b.key_octave), (0,4,28,1))
        self.assertEqual(b.chords.settings,self.live)
        self.assertEqual(b.pads[4].name,'Bass')

    def test_pair_rejects_bad_destinations_and_mid_decode_edits_before_either_write(self):
        self.pair()
        b = Bank(24000,128,12000)
        samples.put(b, 1, self.pcm, self.pad, 94)
        before = b.pads[:], b.levels[:], b.lengths[:]
        for kwargs in (dict(),dict(second=1),dict(second=19),dict(second=8,generation=77)):
            with self.assertRaises(ValueError):
                slots.load(b, 1, 'Duo', **kwargs)
        with self.assertRaises(ValueError):
            slots.load(b, 1, 'Reed', second=0)
        b.pads[3] = replace(b.pads[3],locked=True)
        with self.assertRaisesRegex(ValueError,'Unlock'):
            slots.load(b, 1, 'Duo', second=3)
        b.pads[3] = replace(b.pads[3],locked=False)
        b.max_voices = 1
        with self.assertRaisesRegex(ValueError,'voices'):
            slots.load(b, 1, 'Duo', second=3)
        b.max_voices = 8
        b.pending_take[3] = object()
        with self.assertRaisesRegex(ValueError,'recording'):
            slots.load(b, 1, 'Duo', second=3)
        b.pending_take[3] = None
        read_pair = slots.read_pair
        def delayed(*args):
            result = read_pair(*args)
            b.version += 1
            return result
        with patch.object(slots,'read_pair',delayed), self.assertRaisesRegex(ValueError,'changed'):
            slots.load(b,1,'Duo',second=3)
        self.assertEqual((b.pads, b.levels, b.lengths),before)
        self.assertIsNone(b.previous)
        self.assertIsNone(b.chromatic)

    def test_damaged_second_wav_and_invalid_metadata_cannot_install_the_first(self):
        self.pair()
        b = Bank(24000,128,12000)
        path = slots.FILES.path('Duo')
        with ZipFile(path) as archive:
            a, second = archive.read('sample.wav'), archive.read('layer-b.wav')
            settings = json.loads(archive.read('settings.json'))
        for updates, wav in ((dict(balance=True),second), (dict(octave=2),second),
                             (dict(balance_tenths=True),second),
                             (dict(balance_tenths=1001),second),
                             (dict(balance_tenths=940),second),
                             (dict(layers=settings['layers'][:1]),second),
                             (dict(layers=[settings['layers'][0],{}]),second), ({},second[:-10])):
            with ZipFile(path,'w') as archive:
                archive.writestr('sample.wav',a)
                archive.writestr('layer-b.wav',wav)
                archive.writestr('settings.json',json.dumps(dict(settings,**updates)))
            with self.assertRaises(ValueError):
                slots.load(b,3,'Duo',second=0)
            self.assertFalse(any(b.lengths))
            self.assertIsNone(b.previous)

    def test_save_pair_on_terminal_and_select_two_empty_pads_on_panel(self):
        self.pair()
        b = self.source
        win = MagicMock()
        win.getmaxyx.return_value = (10, 36)
        down = curses.KEY_DOWN
        win.getch.side_effect = [down,10,down,10,27,27]
        with patch('sampler_menu.prompt', return_value='Custom'):
            terminal(win,SlotPresets(b,0))
        self.assertTrue(slots.is_pair('Custom',24000))
        p = fixture(pad_ab=True)
        self.addCleanup(p.close)
        b = p.b
        b.select_slot(7)
        p.midi_menu(True)
        p.group = list(p.groups).index('Pad')
        p.press(3)
        p.row = p.groups['Pad'].index('Files and presets')
        p.navigate('B')
        p.row = p.groups['Pad'].index('slot_presets')
        p.press(3)
        p.navigate('B')  # Custom
        self.assertNotIn('Replace',p.tool.screen()[1])
        with patch.object(samples,'read_pcm',side_effect=AssertionError('premature WAV read')):
            self.assertEqual(p.tool.screen()[1][0], 'Load A+B here')
            p.navigate('Y')  # Legacy two-pad route.
            p.navigate('B')  # Choose B without decoding either WAV.
            self.assertEqual(p.tool.screen()[1][0],'06  Empty')
            self.assertFalse(any(r.startswith('08  ') for r in p.tool.screen()[1]))
        p.navigate('B')
        self.assertFalse(p.modal)
        self.assertEqual((b.chromatic,b.layer_slot,b.layer_balance),(7,5,28))
        self.assertTrue(b.restore())
        self.assertEqual((b.chromatic,b.layer_slot,b.selected),(None,None,7))
        self.assertEqual(b.lengths[5],0)
        self.assertEqual(b.lengths[7],0)

    def test_pair_requires_confirmation_for_used_pads_and_never_replaces_with_one(self):
        self.pair()
        b = self.source
        b.confirm_paste = False
        form = SlotPresets(b,0)
        self.assertIn('Save both layers',form.screen()[1])
        form.choose_second('Duo')
        self.assertEqual(form.screen()[1][0],'02  Empty')
        form.key('B')
        self.assertEqual(form.kind,'confirm')
        self.assertEqual(form.screen()[0],'Replace 01?')
        form.key('B')  # Cancel is first.
        self.assertFalse(b.lengths[1])
        form.key('B')
        form.key('Y')
        self.assertEqual(form.key('B'),'Loaded layers 01+02')
        self.assertTrue(form.direct)
        b.key_mode(False)
        self.assertNotIn('Save both layers',SlotPresets(b,0).screen()[1])
        with self.assertRaises(ValueError):
            slots.save(b,0,'Duo',second=1,replace=True)
        with self.assertRaisesRegex(ValueError, 'number of layers'):
            slots.save(b,0,'Duo',replace=True)
        self.assertTrue(slots.is_pair('Duo',24000))

    def test_pair_replace_updates_balance_without_touching_project_defaults(self):
        self.pair()
        b = self.source
        shared = b.chords.project_settings.copy()
        b.layer_balance = 0
        b.pads[18] = replace(b.pads[18], transpose=7)
        slots.save(b,0,'Duo',second=18,replace=True)
        with self.assertRaisesRegex(ValueError,'number of layers'):
            slots.save(b,0,'Reed',second=18,replace=True)
        slots.load(b,1,'Duo',second=0)
        self.assertEqual((b.chromatic,b.layer_slot,b.layer_balance,b.pads[0].transpose), (1,0,0,7))
        b.chords.configure(b,dict(chord_melody=2))
        self.assertEqual(b.chords.project_settings,shared)
        self.assertEqual(dict(b.pads[1].chord_setup)['chord_melody'],2)
        SlotPresets(b,1).detach()
        self.assertEqual(b.chords.settings,shared)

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
        p.row = p.groups['Pad'].index('Files and presets')
        p.navigate('B')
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
