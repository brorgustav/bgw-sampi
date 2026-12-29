import curses
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bank import Bank
from samples import Pad
import midi_settings
from terminal_ui import Controls


class KeyMode(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 16)
        self.ui = Controls(self.b, None)
        for i in range(3):
            self.b.audio[i, :16] = (i+1)*100
            self.b.positions[i] = self.b.lengths[i] = 16

    def note(self, source, note, velocity=127):
        self.b.midi(SimpleNamespace(type='note_on', channel=0, note=note, velocity=velocity), source)

    def cc(self, source, cc, value):
        self.b.midi(SimpleNamespace(type='control_change', control=cc, value=value), source)

    def test_played_note_follows_roots_and_transpose_at_note_on(self):
        from dataclasses import replace
        b = self.b
        self.assertEqual([midi_settings.note_name(n) for n in (0, 60, 61, 69, 127)],
                         ['C-1', 'C4', 'C#4', 'A4', 'G9'])
        self.assertEqual(b.key_note, '')
        b.mapping = dict(b.mapping, root=48)
        b.pads[0] = replace(b.pads[0], mode='gate', transpose=1, pitch=7, fine=-20)
        b.key_mode(True)
        self.ui.press('1')
        self.assertEqual(b.key_note, 'C#3')
        self.assertIn('C#3', b.key_status())
        self.ui.press('0')
        self.ui.press('2')
        self.assertEqual(b.key_note, 'D4')
        b.pads[0] = replace(b.pads[0], transpose=-2)
        self.assertEqual(b.key_note, 'D4')
        self.ui.press(curses.KEY_F1)
        self.assertEqual(b.key_note, 'A#2')
        b.device_maps = True
        profile = dict(mapping=dict(b.mapping, root=72), role='Notes only', channel=0)
        b.midi(SimpleNamespace(type='note_on', channel=0, note=73, velocity=100), 'BLE', profile)
        self.assertEqual(b.key_note, 'B4')
        b.disconnect('BLE')
        self.assertEqual(b.key_note, 'A#2')
        b.key_mode(False)
        self.assertFalse(b.key_note)

    def test_display_prefers_last_held_note_over_release_tails(self):
        from dataclasses import replace
        b = self.b
        b.pads[0] = replace(b.pads[0], mode='gate', release=100)
        b.key_mode(True)
        self.note('USB', 60)
        self.note('BLE', 66)
        self.assertEqual(b.key_note, 'F#4')
        self.note('BLE', 66, 0)
        self.assertEqual(len(b.voices), 2)
        self.assertEqual(b.key_note, 'C4')
        b.disconnect('USB')
        self.assertEqual(b.key_note, 'F#4')
        b.render(bytearray(32), 1)
        self.assertEqual(b.key_note, '')

    def test_sustain_retrigger_and_voice_stealing(self):
        from dataclasses import replace
        b = self.b
        b.max_voices = 2
        b.pedal_action = 'Sustain'
        b.pads[0] = replace(b.pads[0], mode='gate')
        b.key_mode(True)
        self.note('USB', 60)
        self.note('USB', 64)
        self.note('USB', 60)
        self.assertEqual(b.key_note, 'C4')
        self.note('USB', 67)
        self.assertEqual(b.key_note, 'G4')
        self.cc('USB', b.mapping['pedal'], 127)
        self.note('USB', 67, 0)
        self.assertEqual(b.key_note, 'G4')
        self.cc('USB', b.mapping['pedal'], 0)
        self.assertEqual(b.key_note, 'C4')
        self.note('USB', 60, 0)
        self.assertEqual(b.key_note, '')

    @patch('bank.time.monotonic', return_value=3)
    def test_short_one_shot_flashes_then_clears(self, clock):
        b = self.b
        b.key_mode(True)
        self.note('BLE', 66)
        b.render(bytearray(32), 1)
        self.assertFalse(b.voices)
        self.assertEqual(b.key_note, 'F#4')
        clock.return_value += .26
        self.assertFalse(b.key_note)
        for stop in (lambda: b.disconnect('BLE'), lambda: b.forget_voices(0), b.stop):
            self.note('BLE', 61)
            self.assertEqual(b.key_note, 'C#4')
            stop()
            self.assertFalse(b.key_note)
        b.slice_count = 4
        self.note('USB', 60)
        self.assertFalse(b.key_note)
        self.assertIn('slices', b.key_status())

    def test_loop_is_suspended_only_on_locked_pad(self):
        from dataclasses import replace
        b = self.b
        b.pads[0] = replace(b.pads[0], mode='loop')
        b.set_sync(True)
        b.toggle_loop(1)
        b.toggle_loop(0)
        b.key_mode(True)
        self.assertEqual(b.looping[:2], [False, True])
        self.assertIsNone(b.starts[0])
        self.assertFalse(b.toggle_loop(0))
        self.note('USB', 60)
        b.render(bytearray(32), 1)
        self.assertFalse(b.voices)
        b.key_mode(False)
        b.trigger(0)
        self.assertTrue(b.looping[0])

    def test_terminal_locks_to_last_midi_pad(self):
        self.note('BLE', 49)
        self.b.stop()
        self.ui.press('c')
        self.assertEqual(self.ui.selected, 1)
        self.note('USB', 48)
        self.note('BLE', 48)
        for port in ('BLE', 'USB'):
            self.assertEqual(self.b.voices[port, 0, 48][:3], (1, 0., .5))
        out = bytearray(8)
        self.b.render(out, 1)
        self.assertEqual(list(memoryview(out).cast('h')), [400]*4)
        self.ui.press('c')
        self.assertFalse(self.b.voices)
        self.assertEqual(self.b.positions[0], 16)

    def test_all_pads_and_edits_share_instrument(self):
        self.ui.select(2)
        self.ui.press('c')
        self.ui.press(curses.KEY_F1)
        self.ui.press('0')
        self.ui.press('1')  # second octave
        self.ui.press(curses.KEY_LEFT)
        self.cc('USB', midi_settings.DEFAULTS['slot'], 0)
        self.cc('USB', midi_settings.DEFAULTS['trim_start'], 64)
        self.assertEqual(self.b.bounds(2), (8, 16))
        self.assertEqual(self.ui.selected, 2)
        self.b.play_selected(('gpio', 'play'))
        self.cc('BLE', 64, 127)
        self.note('BLE', 48)
        self.assertFalse(self.b.recording)
        self.assertEqual(sorted(v[2] for v in self.b.voices.values()), [.5, 1., 1., 2.])
        self.assertEqual({v[0] for v in self.b.voices.values()}, {2})
        self.ui.press('c')
        self.ui.press(curses.KEY_F1)
        self.assertEqual(self.ui.selected, 0)
        self.assertFalse(self.b.voices)

    def test_numpad_octave_and_terminal_gate(self):
        from dataclasses import replace
        self.b.pads[1] = replace(self.b.pads[1], mode='gate')
        self.ui.select(1)
        for key in 'j/1011':
            self.ui.press(key)
        self.assertEqual(len(self.b.voices), 1)
        self.assertEqual(next(iter(self.b.voices.values()))[:3], (1, 0., 2.))
        self.ui.press('1')
        self.assertFalse(self.b.voices)
        self.ui.press('/')
        self.ui.press('3')
        self.assertEqual(self.b.positions[2], 0)

    def test_disconnect_only_drops_that_inputs_notes(self):
        self.ui.press('2')
        self.ui.press('c')
        self.note('BLE', 60)
        self.note('USB', 66)
        self.b.disconnect('BLE')
        self.assertEqual(self.b.chromatic, 1)
        self.assertEqual(list(self.b.voices), [('USB', 0, 66)])
        self.assertFalse(self.b.looping[2])

    def test_any_port_can_toggle_but_not_retarget(self):
        self.cc('USB', midi_settings.DEFAULTS['slot'], 16)
        self.cc('BLE', midi_settings.DEFAULTS['key_mode'], 127)
        self.cc('BLE', midi_settings.DEFAULTS['key_mode'], 0)
        self.note('USB', 49)
        self.assertEqual(self.b.voices['USB', 0, 49][0], 2)
        self.cc('USB', midi_settings.DEFAULTS['slot'], 8)
        self.note('BLE', 72)
        self.assertEqual(self.b.voices['BLE', 0, 72][:3], (2, 0., 2.))
        self.cc('USB', midi_settings.DEFAULTS['key_mode'], 127)
        self.assertTrue(self.b.voices)  # A chord must preserve the sounding notes.
        self.cc('USB', midi_settings.DEFAULTS['key_mode'], 0)
        self.assertFalse(self.b.voices)
        self.assertIsNone(self.b.chromatic)

    def test_last_pad_overrides_cc_selection_for_mixer_and_trim(self):
        self.cc('USB', midi_settings.DEFAULTS['slot'], 16)
        self.note('BLE', 49)
        self.cc('USB', midi_settings.DEFAULTS['trim_start'], 64)
        self.cc('BLE', midi_settings.DEFAULTS['trim_end'], 100)
        self.cc('USB', midi_settings.DEFAULTS['mute'], 127)
        self.assertEqual(self.b.bounds(1), (8, 13))
        self.assertEqual(self.b.bounds(2), (0, 16))
        self.assertEqual(self.b.mute, {1})
        self.ui.select(0)
        self.cc('BLE', midi_settings.DEFAULTS['trim_start'], 32)
        self.assertEqual(self.b.bounds(0), (4, 16))

    def test_repeated_pitched_starts_are_frame_exact(self):
        import numpy as np
        b = self.b
        b.audio[1, :16] = np.arange(100, 116)
        self.ui.select(1)
        self.cc('USB', midi_settings.DEFAULTS['trim_start'], 42)
        self.ui.press('c')
        for offset in range(1, 34):
            self.note('BLE', 60)
            b.render(bytearray(2*offset), 1)
            self.note('BLE', 60)
            out = np.empty(4, 'i2')
            b.render(out, 1)
            self.assertEqual(out.tolist(), [105, 106, 107, 108])

    def test_empty_selection_does_not_capture_input(self):
        self.cc('BLE', midi_settings.DEFAULTS['slot'], 127)
        self.ui.press('c')
        self.assertIsNone(self.b.chromatic)
        self.assertIn('finished sample', self.ui.notice)

    def test_migration_respects_previously_assigned_cc(self):
        old = dict(midi_settings.DEFAULTS, pedal=midi_settings.DEFAULTS['key_mode'])
        del old['key_mode']
        with patch('audio_settings.read', return_value=json.dumps(old)):
            mapping = midi_settings.load()
        self.assertEqual(mapping['pedal'], midi_settings.DEFAULTS['key_mode'])
        self.assertNotEqual(mapping['key_mode'], midi_settings.DEFAULTS['key_mode'])

    def test_controller_retriggers_at_48khz(self):
        import numpy as np
        signal = np.arange(4096, dtype='i2') + 1
        for block in (256, 512):
            for mode in ('pad', 'sync', 'keys'):
                b = self.b = Bank(4096, block, 48000, preroll_ms=0)
                b.pads[0] = Pad()  # Compare raw retrigger offsets without the fade-in.
                b.audio[0, :4096] = signal
                b.lengths[0] = b.positions[0] = 4096
                self.cc('USB', midi_settings.DEFAULTS['trim_start'], 29)
                start = b.bounds(0)[0]
                if mode == 'sync':
                    b.set_sync(True)
                    b.toggle_loop(0)
                elif mode == 'keys':
                    b.key_mode(True)
                for offset in (1, 17, 127, 255, 256, 511, 512, 1093, 3711):
                    b.render(bytearray(2*offset), 1)
                    if mode == 'sync':
                        # An explicit editor preview still restarts a synced
                        # sound. A pad note now turns the loop off.
                        b.preview(0)
                    else:
                        self.note('BLE', 60 if mode == 'keys' else 48)
                    out = np.empty(block, 'i2')
                    b.render(out, 1)
                    # A large retrigger jump blends for 24 frames at 48 kHz.
                    # Compare all subsequent source frames and the exact playhead.
                    pos = b.voices['BLE', 0, 60][1]+start if mode == 'keys' else b.positions[0]
                    self.assertEqual(pos, start+block)
                    np.testing.assert_array_equal(out[24:], signal[start+24:start+block],
                                                  err_msg=str((mode, block, offset)))

    def test_large_jump_is_smoothed_across_short_blocks(self):
        import numpy as np
        b = self.b = Bank(256, 8, 48000)
        b.pads[0] = Pad()  # Isolate the 24-frame retrigger smoothing.
        b.lengths[0] = b.positions[0] = 256
        b.audio[0, :128] = -12000
        b.audio[0, 128:] = 12000
        for keys in (False, True):
            b.stop()
            b.key_mode(keys)
            note = 60 if keys else 48
            self.note('USB', note)
            b.render(bytearray(300), 1)
            self.note('USB', note)
            out = np.empty(32, 'i2')
            b.render(out, 1)
            np.testing.assert_array_equal(out[:24], np.arange(11000, -13000, -1000))
            self.assertTrue(np.all(out[24:] == -12000))
            self.assertEqual(b.voices['USB', 0, note][1] if keys else b.positions[0], 32)

    def test_pinned_retrigger_uses_loop_start(self):
        import numpy as np
        b = self.b
        b.audio[0, :16] = np.arange(16)
        b.trim(0, 'trim_start', 2)
        b.pin_loop(0)
        b.trim(0, 'trim_start', 7)
        b.toggle_loop(0)
        b.render(bytearray(10), 1)
        self.note('USB', 48)
        self.assertFalse(b.looping[0])
        self.note('USB', 48)
        self.assertTrue(b.looping[0])
        self.assertEqual(b.positions[0], 2)
