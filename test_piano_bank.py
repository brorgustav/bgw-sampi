"""Exercise the extra piano lanes through the same APIs as the sampler."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import numpy as np

from bank import Bank
import calculator
import controllers
import gamepad
import keypad_config
import midi_settings as midi
import pad_layout
import preferences
import samples
import sampi_backup
from sequencer import Hit
from sequence_notes import Note, MAX_LENGTH
import storage
from terminal_ui import Controls
from test_sequence_notes import note, render


class PianoBank(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / 'Piano.zip'
        self.bank = Bank(2048, 64)
        self.bank.pad_layout = 'Piano'

    def test_record_play_edit_clipboard_and_save_on_highest_slot(self):
        b = self.bank
        pcm = np.full(1024, 8000, 'i2')
        b.record(18)
        b.capture(pcm, 1)
        b.release()
        self.assertEqual(b.lengths[18], len(pcm))
        samples.edit(b, 18, 'settings', dict(pitch=-2, name='High'))
        samples.copy_slot(b, 18)
        samples.edit(b, 16, 'paste', None)
        samples.edit(b, 16, 'copy', 17)
        b.change_level(18, -20)
        b.seq.toggle_hit(b, 0, 18)
        b.seq.lengths[0] = 64
        b.seq.toggle_hit(b, 63, 17)
        b.mute.add(18)
        b.mute_group(0, store=True)
        b.mute.clear()
        b.trigger(18)
        self.assertGreater(render(b, 256).max(), 0)
        storage.save(b, 48000, self.path)
        self.assertTrue(sampi_backup.bank_file(self.path))
        other = Bank(2048, 64)
        storage.load(other, 48000, self.path)
        self.assertEqual(other.slot_count, 19)
        self.assertEqual(other.pads, b.pads)
        self.assertEqual(other.levels, b.levels)
        self.assertEqual(other.seq.bars, b.seq.bars)
        self.assertEqual(other.seq.mute_groups, b.seq.mute_groups)
        for i in range(16, 19):
            np.testing.assert_array_equal(other.audio[i, :len(pcm)], pcm)
        other.seq.start()
        self.assertGreater(render(other, 256).max(), 0)
        other.stop()
        other.set_key_layers(18, 17)
        note(other, 60, 127)
        self.assertEqual({voice[0] for voice in other.voices.values()}, {17,18})
        self.assertGreater(render(other, 256).max(), 0)

    def test_legacy_save_and_bank_switch_do_not_lose_or_leak_slots(self):
        b = self.bank
        small = self.root / 'Old.zip'
        samples.put(b, 15, np.full(128, 750, 'i2'), samples.Pad(), 100)
        storage.save(b, 48000, small)
        with zipfile.ZipFile(small) as archive:
            self.assertEqual(storage.archive_slots(archive), 16)
        samples.put(b, 18, np.full(128, 1260, 'i2'), samples.Pad(), 100)
        storage.save(b, 48000, self.path)
        b.pad_layout = '4x4'
        for layout in pad_layout.LAYOUTS:
            b.pad_layout = layout
            grid = pad_layout.grid(b)
            seen = set()
            i = 0
            for _ in range(grid.pages):
                seen.update(grid.slots(i))
                i = grid.turn(i)
            self.assertEqual(seen, set(range(19)), layout)
            self.assertEqual(b.audio[18, 0], 1260)
        b.select_slot(18)
        b.key_mode(True)
        storage.switch(b, 48000, small)
        self.assertEqual(b.slot_count, 19)
        self.assertEqual(b.lengths[15:], [128, 0, 0, 0])
        b.pad_layout = '3x3'
        storage.switch(b, 48000, self.path)
        b.trim_lock = 18
        b.select_slot(18)
        b.key_mode(True)
        storage.switch(b, 48000, small)
        self.assertEqual((b.slot_count, b.selected, b.trim_slot), (16, 0, 0))
        self.assertEqual(b.audio.shape[0], 16)
        self.assertIsNone(b.chromatic)
        self.assertEqual(pad_layout.grid(b).pages, 2)
        b.pad_layout = 'Piano'
        self.assertFalse(any(b.audio[18]))
        self.assertGreater(b.lengths[15], 0)

    def test_extend_while_playing_preserves_current_view_and_gate_release(self):
        b = Bank(256, 64)
        b.audio[2, 20:120] = 700
        view = b.audio.publish(2, 20, 120)
        b.lengths[2] = b.positions[2] = 100
        b.pads[2] = replace(b.pads[2], mode='gate')
        note(b, 50, 127)
        self.assertTrue(render(b, 32).any())
        b.pad_layout = 'Piano'
        self.assertIs(view, b.audio.clips[2])
        self.assertTrue(render(b, 32).any())
        note(b, 50, 0)
        self.assertFalse(render(b, 32).any())

    def test_unrecorded_last_slot_metadata_is_preserved(self):
        for field in ('level', 'pad', 'step', 'group'):
            with self.subTest(field=field):
                b = Bank(64, 16)
                b.pad_layout = 'Piano'
                if field == 'level':
                    b.change_level(18, -20)
                elif field == 'pad':
                    b.pads[18] = replace(b.pads[18], locked=True)
                elif field == 'step':
                    b.seq.toggle_hit(b, 0, 18)
                else:
                    b.solo.add(18)
                    b.mute_group(1, store=True)
                storage.save(b, 48000, self.path)
                other = Bank(64, 16)
                storage.load(other, 48000, self.path)
                self.assertEqual(other.slot_count, 19)
                self.assertEqual(other.levels, b.levels)
                self.assertEqual(other.pads, b.pads)
                self.assertEqual(other.seq.snapshot(other.tempo), b.seq.snapshot(b.tempo))

    def test_damaged_or_incomplete_archive_never_replaces_bank(self):
        b = self.bank
        b.lengths[18] = 44
        for count in (15, 17, 18, 20):
            with zipfile.ZipFile(self.path, 'w') as archive:
                for i in range(count):
                    archive.writestr(storage.name(i), b'')
            self.assertFalse(sampi_backup.bank_file(self.path))
            with self.assertRaisesRegex(ValueError, '16 or 19'):
                storage.load(b, 48000, self.path)
            self.assertEqual(b.lengths[18], 44)

    def test_dense_pattern_roundtrip_across_all_steps_and_pads(self):
        q = self.bank.seq
        chord = tuple(Note(j-12, 100+j, 127, 1.2345678901234567, MAX_LENGTH) for j in range(16))
        for pattern in range(4):
            q.lengths[pattern] = 64
            for step in range(64):
                for slot in range(19):
                    q.bars[pattern][step][slot] = Hit(115,100,3)
                    q.notes[pattern, step, slot] = chord
        storage.save(self.bank, 48000, self.path)
        other = Bank(2048, 64)
        storage.load(other, 48000, self.path)
        self.assertEqual(other.seq.notes, q.notes)
        self.assertEqual(other.seq.bars, q.bars)

    def test_midi_note_ranges_cc_and_activity_use_the_same_slots(self):
        b = self.bank
        with patch.object(b, 'trigger') as play, patch.object(b, 'toggle_loop') as loop:
            for i in range(19):
                note(b, 48+i, 127)
                play.assert_called_with(i, 127, ('USB', 0, 48+i))
                note(b, 67+i, 127)
                loop.assert_called_with(i)
            self.assertEqual((play.call_count, loop.call_count), (19, 19))
        with midi.Editor(b) as editor:
            for number, action in [(66, 'play'), (67, 'loop'), (85, 'loop')]:
                note(b, number, 100)
                self.assertEqual(editor.activity(b.mapping)[0], action)
        slots = set()
        for value in range(128):
            b.midi(SimpleNamespace(type='control_change', channel=0, control=77, value=value))
            slots.add(b.control_slot)
        self.assertEqual(slots, set(range(19)))
        self.assertEqual(b.mapping, midi.DEFAULTS)

    def test_legacy_custom_midi_ranges_fit_even_at_the_edges(self):
        for play, loop in ((0,16), (16,0), (96,112), (112,96), (48,32), (48,80)):
            mapping = midi.validate(dict(midi.DEFAULTS, play=play, loop=loop))
            self.assertEqual(midi.note_ranges(mapping, 16), (play, loop))
            a, b = midi.note_ranges(mapping, 19)
            self.assertEqual(a, min(play,109))
            self.assertGreaterEqual(abs(a-b), 19)
            self.assertTrue(0 <= b <= 109)
            self.assertEqual((mapping['play'], mapping['loop']), (play, loop))

    def test_learned_absolute_bindings_and_gamepad_reach_last_slot(self):
        b = self.bank
        for slot in range(19):
            samples.put(b, slot, np.full(128, 100, 'i2'), samples.Pad(mode='gate'), 100)
        values = dict(preferences.defaults(), pad_layout='Piano')
        wizard = keypad_config.SlotLearner(values)
        names = list(reversed(calculator.PIANO_HID))
        for key in names:
            wizard.press(key)
        values.update(wizard.edits())
        controls = Controls(b, None, keymap={k: values[calculator.field(k)] for k in calculator.DEFAULTS})
        hub = controllers.Hub(controls, '', False, [])
        self.addCleanup(hub.close)
        device = controllers.profile('usb', True)
        for n, key in enumerate(names):
            hub.dispatch((key, device, 'pad:usb'))
            self.assertEqual(b.control_slot, n)
            self.assertTrue(render(b, 8).any())
            hub.dispatch((calculator.KeyUp(key), device, 'pad:usb'))
            self.assertFalse(render(b, 8).any())
        b.pad_layout = '3x3'
        for n in (0, 18, 8, 17, 1):
            hub.dispatch((names[n], device, 'pad:usb'))
            self.assertEqual(b.control_slot, n)
            hub.dispatch((calculator.KeyUp(names[n]), device, 'pad:usb'))
        device.update(gamepad=True, offset=0, keys=gamepad.bindings(values))
        hub.dispatch(('Button THUMBL', device, 'gamepad'))
        self.assertEqual(gamepad.group_label(device,b.slot_count), 'Pads 17-19')
        hub.dispatch(('Button WEST', device, 'gamepad'))
        self.assertEqual(b.control_slot, 18)
        hub.dispatch(('Button NORTH', device, 'gamepad'))
        self.assertEqual(b.control_slot, 18)
        hub.dispatch(('Button TL', device, 'gamepad'))
        self.assertEqual(device['offset'], 0)
