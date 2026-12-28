"""MIDI channel split through the real message, recording and render paths."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np

from bank import Bank
import grid_keys
import midi_settings
from samples import Pad, put
import storage


class ChannelSplit(unittest.TestCase):
    def setUp(self):
        self.b = Bank(512, 32, 8000)
        for i, pan in enumerate((-100, 100, 0)):
            put(self.b, i, np.full(512, (i+1)*1000, dtype='i2'), Pad(mode='gate', pan=pan), 100)
        self.b.configure_split(True)

    def note(self, channel, note, velocity=100, source='USB', profile=None, *, off=False):
        msg = SimpleNamespace(type='note_off' if off else 'note_on', channel=channel-1,
                              note=note, velocity=velocity)
        self.b.midi(msg, source, profile)

    def cc(self, channel, control, value):
        self.b.midi(SimpleNamespace(type='control_change', channel=channel-1,
                                    control=control, value=value), 'USB')

    def render(self):
        block = np.empty((32, 2), dtype='i2')
        self.b.render(block, 2)
        return block

    def hit(self, slot):
        self.note(10, 48+slot)
        self.note(10, 48+slot, 0)

    def test_two_instruments_mix_then_release_on_the_original_channel(self):
        b = self.b
        self.hit(0)
        self.note(1, 60)
        left = self.render()
        self.assertTrue(left[:, 0].any())
        self.assertFalse(left[:, 1].any())
        self.hit(1)
        self.note(16, 60)
        both = self.render()
        self.assertTrue(both[:, 0].any() and both[:, 1].any())
        self.assertEqual((b.key_slot, b.key_note, b.active_voices), (1, 'C4', 2))
        self.assertIn('Pad 02 C4', b.key_status())
        self.assertIsNone(b.chromatic)
        self.assertEqual(grid_keys.strip_context(b), 'Control')
        self.note(1, 60, off=True)
        right = self.render()
        self.assertFalse(right[:, 0].any())
        self.assertTrue(right[:, 1].any())
        self.note(16, 60, 0)
        self.assertFalse(self.render().any())
        self.assertFalse(b.key_group.groups)

    def test_pad_keyboard_loop_and_empty_hits(self):
        b = self.b
        self.note(10, 49)
        self.assertEqual(b.gates[1], ('USB', 9, 49))
        self.note(1, 49)
        self.assertEqual(b.voices[('USB', 0, 49)][0], 1)
        self.note(1, 49, 0)
        self.assertIsNotNone(b.gates[1])
        self.note(10, 49, 0)
        self.assertIsNone(b.gates[1])
        self.hit(8)  # Empty pad
        b.select_slot(2)
        self.assertEqual(b.split_slot, 1)
        b.trigger(0, key=('HID', 0))
        self.assertEqual(b.split_slot, 0)
        self.note(10, 66)
        self.assertTrue(b.looping[2])
        self.note(1, 66)
        self.assertEqual(b.voices[('USB', 0, 66)][0], 2)
        self.assertTrue(b.looping[2])
        self.assertEqual(grid_keys.strip_context(b), 'Loop')
        self.hit(1)
        self.note(10, 66)  # Stopping a loop is not a new sound.
        self.assertFalse(b.looping[2])
        self.assertEqual(b.split_slot, 1)

    def test_single_keyboard_channel_keeps_ccs_and_device_filters(self):
        b = self.b
        b.configure_split(True, 3, 10)
        b.device_maps = True
        mapping = dict(b.mapping, play=36, root=72)
        profile = dict(mapping=mapping, channel=3, role='Notes only')
        self.note(3, 37, profile=profile)
        self.assertEqual(b.key_slot, 1)
        self.note(10, 72, profile=profile)
        self.assertFalse(b.voices)
        self.note(10, 60, profile=dict(profile, channel=0))
        self.assertEqual(b.voices[('USB', 9, 60)][:3], (1, 0., .5))
        before = b.trigger_count
        self.note(1, 48)
        self.note(1, 62)
        self.assertEqual(b.trigger_count, before)
        self.assertEqual(b.last_midi_note, ('USB', 1, 62))
        previous = b.sync
        self.cc(1, b.mapping['sync'], 127)
        self.assertEqual(b.sync, not previous)

    def test_sustain_and_same_note_retrigger_follow_device_ownership(self):
        b = self.b
        b.pedal_action = 'Sustain'
        self.note(1, 60, source='BLE')
        self.note(1, 60)
        self.cc(1, b.mapping['pedal'], 127)
        self.note(1, 60, 0)
        self.hit(1)
        self.note(1, 60)
        self.cc(1, b.mapping['pedal'], 0)
        self.assertEqual({k[0]: v[0] for k, v in b.voices.items()}, {'BLE': 0, 'USB': 1})
        self.note(1, 60, 0)
        self.assertEqual(list(b.voices), [('BLE', 0, 60)])
        b.disconnect('BLE')
        self.assertFalse(b.voices or b.deferred_off)

    def test_legato_fallback_and_voice_limit_are_shared_across_pads(self):
        b = self.b
        b.max_voices = 2
        b.pads[0] = replace(b.pads[0], key_voice='legato', key_loop=True)
        self.note(2, 60)
        self.note(2, 64)
        self.render()
        self.hit(1)
        self.note(2, 67)
        self.note(2, 64, 0)
        self.assertEqual({v[0] for v in b.voices.values()}, {0, 1})
        self.assertIn(('USB', 1, 60), b.voices)
        self.hit(2)
        self.note(2, 72)
        self.assertEqual(b.key_voice_steals, 1)
        self.assertEqual({v[0] for v in b.voices.values()}, {1, 2})
        self.assertFalse(b.key_group.held)
        b.stop()
        self.assertFalse(b.voices)

    def test_arm_only_accepts_a_pad_not_a_keyboard_note(self):
        b = self.b
        self.cc(10, b.mapping['pedal'], 127)
        self.note(1, 61)
        self.assertIsNone(b.target)
        self.assertIn(('USB', 0, 61), b.voices)
        self.note(10, 51)
        self.assertEqual(b.target, 3)
        self.note(1, 61, 0)
        self.assertEqual(b.target, 3)
        self.note(10, 51, 0)
        self.assertFalse(b.recording)

    def test_mode_changes_keep_note_off_and_reset_on_loading_another_bank(self):
        b = self.b
        self.hit(1)
        b.key_mode(True)
        self.note(1, 60)
        self.hit(2)
        self.assertIsNone(b.chromatic)
        self.assertEqual(b.split_slot, 2)
        self.assertEqual(b.voices[('USB', 0, 60)][0], 1)
        b.configure_split(True, 1, 2)
        self.note(1, 60, 0)
        self.assertFalse(b.voices)
        self.note(2, 61)
        b.configure_split(False)
        self.note(2, 61, 0)
        self.assertFalse(b.voices)
        self.note(2, 49)
        self.assertEqual(b.control_slot, 1)
        b.configure_split(True)
        with TemporaryDirectory() as root:
            b.project = Path(root)/'first.zip'
            storage.switch(b, 8000, Path(root)/'next.zip', create=True)
            self.assertIsNone(b.last_played_slot)
            self.assertIsNone(b.key_slot)
            self.assertTrue(b.channel_split)
            self.assertIn('Play a pad', b.key_status())

    def test_split_pad_releases_latched_terminal_loops_while_midi_is_held(self):
        from terminal_ui import Controls
        b = self.b
        ui = Controls(b, None)
        b.pads[0] = replace(b.pads[0], key_loop=True)
        for style in ('poly', 'mono', 'legato'):
            with self.subTest(style=style):
                self.hit(0)
                b.pads[0] = replace(b.pads[0], key_voice=style)
                b.key_mode(True)
                self.note(1, 63)
                ui.press('1')
                self.assertGreater(len(b.key_group.held) + len(b.voices), 1)
                self.hit(1)
                for _ in range(20):
                    self.render()
                self.assertEqual(list(b.voices), [('USB', 0, 63)])
                self.note(1, 63, 0)
                self.assertFalse(b.voices or b.key_group.held)

    def test_pitch_wheel_and_sequencer_keep_pad_pitches_separate(self):
        b = self.b
        b.seq.record(True)
        b.midi(SimpleNamespace(type='pitchwheel', channel=0, pitch=8191), 'USB')
        self.note(1, 60)
        self.render()
        self.hit(1)
        self.note(2, 72)
        self.render()
        self.assertGreater(b.voices[('USB', 0, 60)][1], 64)
        self.assertEqual(b.voices[('USB', 1, 72)][1], 64)
        self.note(1, 60, 0)
        self.note(2, 72, 0)
        self.assertFalse(b.seq.pending)
        notes = {(i, note.pitch) for (_, _, i), chord in b.seq.notes.items() for note in chord}
        self.assertIn((0, 0), notes)
        self.assertIn((1, 12), notes)

    def test_learn_describes_routing_without_playing(self):
        b = self.b
        b.configure_split(True, 10, 1)
        editor = b.midi_editor = midi_settings.Editor(b)
        for ch, expected in ((10, 'Pad 01'), (1, 'Key -12'), (9, 'Outside split')):
            self.note(ch, 48)
            self.assertIn(expected, editor.activity(b.mapping)[1])
        self.assertEqual(b.trigger_count, 0)
