"""Trim playback and edge previews using the real mixer, without audio hardware."""
import curses
from dataclasses import replace
from types import SimpleNamespace
import unittest

import numpy as np

from bank import Bank
import grid_keys
import lcd_menu
from panel_view import playhead
import samples
from sequencer import Hit
from terminal_ui import Controls


class CutPreviewTests(unittest.TestCase):
    def setUp(self):
        # 40 Hz gives 10 frames per quarter second, across 7-frame callbacks.
        b = self.b = Bank(128, 7)
        b.sample_rate = 40
        self.original = np.arange(1, 81, dtype=np.int16)
        samples.put(b, 0, self.original, samples.Pad(), 100)
        self.ui = Controls(b, None)

    def render(self, frames, channels=1):
        output = np.empty((frames, channels), np.int16)
        self.b.render(output, channels)
        return output[:, 0].tolist() if channels == 1 else output

    def strip(self, item, arrow):
        self.b.strip_index = grid_keys.control_items(self.b).index(item)
        self.ui.press(arrow)

    def cc(self, key, value):
        self.b.midi(SimpleNamespace(type='control_change', control=self.b.mapping[key], value=value))

    def test_level_previews_current_cut_once_without_trigger_or_sequence_event(self):
        b = self.b
        b.trim(0,'trim_start',5)
        b.trim(0,'trim_end',13)
        b.audio[0,5:13] = np.arange(1,9)*100
        self.strip('level', curses.KEY_DOWN)
        self.assertEqual(self.render(3), [95,190,285])
        self.ui.press(']')
        self.assertEqual(self.render(10), [100*k for k in range(1,9)]+[0,0])
        self.assertIsNone(b.cut_preview)
        b.change_level(0,0)
        self.assertIsNone(b.cut_preview)
        b.change_level(0,50)
        self.render(3)
        age = b.cut_preview.age
        b.change_level(0,1)
        self.assertEqual(b.cut_preview.age, age)
        self.assertEqual(b.trigger_count, 0)
        b.mute.add(0)
        self.render(8)
        b.change_level(0,-5)
        self.assertIsNone(b.cut_preview)

    def test_level_restarts_held_keys_and_keeps_loop_clock(self):
        b = self.b
        b.key_mode(True)
        b.trigger(0, key=('pad','1'))
        self.render(3)
        b.change_level(0,-10)
        self.assertEqual(b.voices['pad','1'][1],0)
        self.assertIsNone(b.cut_preview)
        b.key_mode(False)
        b.set_sync(True)
        b.toggle_loop(0)
        self.render(5)
        clock = b.clock
        b.change_level(0,10)
        self.assertIsNotNone(b.cut_preview)
        self.render(4)
        self.assertEqual(b.clock, clock+4)
        b.trigger(0)
        self.assertIsNone(b.cut_preview)
        self.assertFalse(any(self.render(10)))

    def test_tuning_replays_the_whole_cut_and_replaces_a_playing_cue(self):
        b = self.b
        b.trim(0, 'trim_start', 6)
        b.trim(0, 'trim_end', 26)
        b.pads[0] = replace(b.pads[0], pitch=11)
        b.play(0)
        self.render(3)
        self.strip('pitch', curses.KEY_UP)
        self.assertEqual(self.render(12), list(range(7, 27, 2)) + [0, 0])
        self.assertIsNone(b.cut_preview)
        self.cc('pitch', 32)  # -12 st
        slow = b.cut_preview
        self.assertTrue(np.shares_memory(slow.source, b.audio[0]))
        self.assertEqual(slow.length, 40)
        self.assertEqual(self.render(7), [7, 7, 8, 8, 9, 9, 10])
        self.cc('pitch', 32)
        self.assertIs(b.cut_preview, slow)
        self.assertEqual(playhead(b, 0), 9.5)
        self.cc('fine', 127)
        self.assertEqual(playhead(b, 0), 6)
        self.assertAlmostEqual(b.cut_preview.speed, 2**(-11/12))
        self.render(4)
        lcd_menu.Menu(b, None, None).adjust('fine', -1)
        self.assertEqual(playhead(b, 0), 6)
        self.assertAlmostEqual(b.cut_preview.speed, 2**(-11.01/12))
        self.ui.press('s')
        self.assertFalse(any(self.render(12)))
        np.testing.assert_array_equal(b.audio[0, :80], self.original)

    def test_tuning_respects_envelope_mix_and_mute(self):
        b = self.b
        samples.put(b, 0, np.full(80, 10000, 'i2'),
                    samples.Pad(attack=100, release=200, pan=-100), 60)
        self.cc('pitch', 96)  # +12 st
        out = self.render(42, 2)
        self.assertEqual(out[:5, 0].tolist(), [0, 1500, 3000, 4500, 6000])
        self.assertEqual(out[32:, 0].tolist(), list(range(6000, 0, -750)) + [0, 0])
        self.assertFalse(out[:, 1].any())
        b.mute.add(0)
        self.strip('pitch', curses.KEY_DOWN)
        self.assertFalse(any(self.render(80)))

    def test_tuning_does_not_choke_other_pads_or_capture_sequence_hits(self):
        b = self.b
        samples.put(b, 1, np.full(80, 100, 'i2'), samples.Pad(choke=1), 100)
        b.pads[0] = replace(b.pads[0], choke=1)
        b.play(1)
        b.select_slot(0)
        b.seq.record(True)
        grid_keys.set_strip_value(self.ui, 96, key='pitch')
        self.assertEqual(self.render(42), list(range(101,181,2)) + [100, 100])
        self.assertTrue(b.seq.running and b.seq.overdub)
        self.assertFalse(any(b.seq.bars[0]))
        self.assertEqual(b.trigger_count, 0)

    def test_repitched_loop_rejoins_the_grid_and_unrelated_edits_stay_quiet(self):
        b = self.b
        b.set_sync(True)
        b.toggle_loop(0)
        self.render(7)
        self.cc('pitch', 96)
        self.assertEqual(self.render(40), list(range(1,81,2)))
        self.assertEqual(b.clock, 47)
        self.assertTrue(b.looping[0])
        self.assertIsNone(b.cut_preview)
        samples.edit(b, 0, 'settings', dict(pitch=12, pan=20))
        self.assertIsNone(b.cut_preview)
        self.assertEqual(self.render(35), [0]*33 + [1,3])

    def test_pitch_limits_empty_and_unfinished_takes_do_not_retrigger(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], pitch=24)
        self.strip('pitch', curses.KEY_UP)
        self.assertIsNone(b.cut_preview)
        b.select_slot(1)
        self.strip('pitch', curses.KEY_UP)
        self.assertIsNone(b.cut_preview)
        b.select_slot(0)
        b.pending_take[0] = object()
        self.strip('pitch', curses.KEY_DOWN)
        self.assertIsNone(b.cut_preview)

    def test_strip_after_playback_ends_and_after_every_cue(self):
        self.b.preview(0)
        self.assertEqual(self.render(81), self.original.tolist()+[0])
        self.strip('trim_start', curses.KEY_UP)
        self.assertEqual(self.render(81), list(range(2, 81))+[0, 0])
        self.assertIsNone(self.b.cut_preview)
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertEqual(self.render(12), list(range(70, 80))+[0, 0])
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertEqual(self.render(11), list(range(69, 79))+[0])
        self.assertIsNone(self.b.cut_preview)
        self.assertEqual(self.b.trigger_count, 0)
        self.assertEqual(self.b.bounds(0), (1, 78))
        np.testing.assert_array_equal(self.b.audio[0, :80], self.original)

    def test_start_restarts_at_new_cut_and_stops_at_existing_end(self):
        b = self.b
        b.trim(0, 'trim_end', 53)
        b.trim(0, 'trim_start', 21)
        b.pin_loop(0)
        self.cc('trim_start', 12)
        start, end = b.bounds(0)
        self.assertLess(start, 21)
        self.assertEqual(self.render(15), self.original[start:start+15].tolist())
        # Repeated CC values leave playback running. A different Start replaces it.
        self.cc('trim_start', 12)
        self.assertEqual(self.render(1), [start+16])
        self.cc('trim_start', 31)
        start, end = b.bounds(0)
        self.assertEqual(end, 53)
        self.assertEqual(self.render(end-start+2), self.original[start:end].tolist()+[0, 0])
        self.assertIsNone(b.cut_preview)
        self.assertEqual(b.loop_bounds(0), (21, 53))
        self.assertFalse(b.looping[0])

    def test_slow_start_plays_past_preview_limit_with_other_pad(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], pitch=-12, mode='gate')
        b.trim(0, 'trim_end', 32)
        samples.put(b, 1, np.full(80, 100, 'i2'), samples.Pad(), 100)
        b.play(1)
        b.select_slot(0)
        self.strip('trim_start', curses.KEY_UP)
        self.assertTrue(np.shares_memory(b.cut_preview.source, b.audio[0]))
        expected = np.repeat(self.original[1:32], 2) + 100
        self.assertEqual(self.render(65), expected.tolist()+[100]*3)
        self.assertIsNone(b.cut_preview)
        self.assertEqual(b.positions[1], 65)

    def test_wave_edits_interrupt_playback_and_replace_each_other(self):
        self.ui.press('z')
        self.ui.press('p')
        self.assertEqual(self.render(34), list(range(1, 35)))
        self.ui.press('.')
        self.assertEqual(self.render(3), [2, 3, 4])
        self.assertEqual(playhead(self.b, 0), 4)
        self.ui.press(curses.KEY_DOWN)
        self.ui.press(',')
        self.assertEqual(self.render(13), list(range(70, 80))+[0]*3)
        self.ui.press('u')
        self.assertEqual(self.render(10), list(range(71, 81)))
        self.ui.press(chr(127))
        self.assertEqual(self.render(81), self.original.tolist()+[0])
        self.assertEqual(playhead(self.b, 0), -1)

    def test_clamped_values_do_not_retrigger_or_extend_a_cue(self):
        self.cc('trim_start', 0)
        self.assertEqual(self.render(3), [0]*3)
        self.cc('trim_end', 64)
        end = self.b.bounds(0)[1]
        self.assertEqual(self.render(4), list(range(end-9, end-5)))
        self.cc('trim_end', 64)
        self.assertEqual(self.render(7), list(range(end-5, end+1))+[0])
        self.cc('trim_start', 127)
        self.assertEqual(self.render(3), [end, 0, 0])
        self.cc('fine_start', 1)
        self.assertEqual(self.render(3), [0]*3)
        self.cc('fine_start', 127)
        self.assertEqual(self.render(3), [end-1, end, 0])

    def test_knob_and_lcd_follow_pitch_and_play_only_the_kept_side(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], pitch=12, pan=-100)
        grid_keys.set_strip_value(self.ui, 63, 'trim_start')
        start = b.bounds(0)[0]
        expected = self.original[start::2].tolist()
        wave = self.render(len(expected)+2, 2)
        self.assertEqual(wave[:, 0].tolist(), expected+[0, 0])
        self.assertFalse(wave[:, 1].any())
        b.pads[0] = replace(b.pads[0], pitch=-12, pan=0)
        lcd_menu.Menu(b, None, None).adjust('trim_end', -1)
        self.assertEqual(self.render(11), [75,75,76,76,77,77,78,78,79,79,0])

    def test_explicit_play_stop_and_replacement_take_priority(self):
        b = self.b
        self.strip('trim_end', curses.KEY_DOWN)
        b.trigger(0)
        self.assertEqual(self.render(12), list(range(1, 13)))
        self.strip('trim_start', curses.KEY_UP)
        self.ui.press('s')
        self.assertEqual(self.render(4), [0]*4)
        self.strip('trim_end', curses.KEY_DOWN)
        samples.put(b, 0, self.original, samples.Pad(), 100)
        self.assertIsNone(b.cut_preview)
        self.strip('trim_start', curses.KEY_UP)
        b.stop()
        self.assertEqual(self.render(3), [0]*3)
        self.strip('trim_start', curses.KEY_UP)
        b.record(0)
        self.assertIsNone(b.cut_preview)
        self.assertTrue(b.trim(0, 'trim_start', 1, preview=True))
        self.assertIsNone(b.cut_preview)

    def test_loop_phase_and_unrelated_pad_survive_preview(self):
        for sync in (False, True):
            with self.subTest(sync=sync):
                b = self.b
                b.stop()
                b.trim(0)
                b.set_sync(sync)
                samples.put(b, 1, np.full(80, 100, 'i2'), samples.Pad(), 100)
                b.play(1)
                b.toggle_loop(0)
                self.assertEqual(self.render(3), [101,102,103])
                self.strip('trim_end', curses.KEY_DOWN)
                self.assertEqual(self.render(14), list(range(170,180)) + [114,115,116,117])
                self.assertTrue(b.looping[0])
                self.assertEqual(b.positions[1], 17)
                self.assertIsNone(b.cut_preview)

    def test_start_plays_over_a_pinned_loop_then_rejoins_its_clock(self):
        for sync in (False, True):
            with self.subTest(sync=sync):
                b = self.b
                b.stop()
                b.set_sync(sync)
                b.trim(0, 'trim_start', 4)
                b.trim(0, 'trim_end', 12)
                b.pin_loop(0)
                b.trim(0, 'trim_end', 48)
                b.toggle_loop(0)
                self.assertEqual(self.render(3), [5, 6, 7])
                self.strip('trim_start', curses.KEY_UP)
                # The 43-frame trim plays once over the eight-frame loop. The
                # loop is then at (3 + 43) % 8 = 6, partway through a callback.
                self.assertEqual(self.render(47), list(range(6, 49)) + [11, 12, 5, 6])
                self.assertTrue(b.looping[0])
                self.assertIsNone(b.cut_preview)
                self.assertEqual(b.trigger_count, 0)

    def test_sequence_and_pitched_notes_do_not_double_or_get_recorded(self):
        b = self.b
        b.seq.bars[0][0][0] = Hit()
        b.seq.record(True)
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertEqual(self.render(13), list(range(70,80)) + [11,12,13])
        self.assertEqual(sum(len(step) for step in b.seq.bars[0]), 1)
        b.stop()
        b.key_mode(True)
        b.trigger(0, key=('keys', 1))
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertIsNone(b.cut_preview)
        self.assertEqual(self.render(13), list(range(1,14)))
        self.assertIn(('keys', 1), b.voices)

    def test_clip_edits_retrigger_only_held_pitches_even_after_the_clip_ends(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], mode='gate', velocity=True)
        b.trim(0, 'trim_end', 20)
        b.key_mode(True)
        a, c, released = ('pad:usb', 'Key Z'), ('pad:usb', 'Key S'), ('pad:usb', 'Key X')
        b.trigger(0, key=a)
        b.trigger(12, key=c, velocity=64)
        b.trigger(2, key=released)
        b.release_gate(released)
        self.render(25)
        self.assertFalse(b.voices)
        self.assertFalse(b.cut_preview)
        before = b.trigger_count
        b.trim(0, 'trim_start', 4, preview=True)
        self.assertIsNone(b.cut_preview)
        self.assertEqual(set(b.voices), {a, c})
        self.assertEqual([v[2] for v in b.voices.values()], [1., 2.])
        self.assertEqual(b.voices[c][3].velocity, 64)
        self.assertEqual(self.render(3), [7, 9, 11])
        b.release_gate(a)
        b.trim(0, 'trim_end', 17, preview=True)
        self.assertEqual(list(b.voices), [c])
        self.assertEqual(b.voices[c][1], 0)
        self.assertEqual(b.trigger_count, before)
        self.assertEqual(self.render(2), [2,3])
        b.release_gate(c)
        b.trim(0, 'trim_start', 6, preview=True)
        self.assertIsNotNone(b.cut_preview)
        self.assertFalse(b.key_group.down)
        self.assertEqual(self.render(3), [7,8,9])

    def test_trim_chord_never_adds_sequencer_hits_or_resurrects_a_disconnect(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], mode='gate', key_loop=True, key_voice='legato')
        b.key_mode(True)
        b.seq.record(True)
        keys = [('usb', 0, 60), ('usb', 0, 67)]
        for key in keys:
            b.trigger(key[2]-60, key=key)
        self.render(6)
        pending = b.seq.pending.copy()
        self.assertTrue(pending)
        self.strip('trim_start', curses.KEY_UP)
        self.assertEqual(b.voices[keys[1]][1], 0)
        self.assertEqual(b.seq.pending, pending)
        b.release_gate(keys[1])
        self.assertEqual(list(b.voices), keys[:1])
        b.disconnect('usb')
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertFalse(b.key_group.down or b.voices)
        self.assertIsNotNone(b.cut_preview)

    def test_sustain_and_released_oneshots_are_not_keys_still_held(self):
        b = self.b
        b.key_mode(True)
        b.pedal_action = 'Sustain'
        b.midi(SimpleNamespace(type='control_change', channel=0, control=b.mapping['pedal'], value=127))
        b.midi(SimpleNamespace(type='note_on', channel=0, note=60, velocity=100))
        b.midi(SimpleNamespace(type='note_off', channel=0, note=60))
        self.render(10)
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertTrue(b.voices)
        self.assertIsNotNone(b.cut_preview)
        self.assertFalse(b.key_group.down)
        b.stop()
        b.trigger(0, key=('pad:usb', 'Key Q'))
        self.render(85)
        b.stop()
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertFalse(b.key_group.down or b.voices)

    def test_keypad_feedback_and_normal_pad_hit(self):
        import interface
        import rgb_matrix
        b, c = self.b, self.ui
        c.calculator = True
        c.keymap['+'] = 'Navigate Up'
        b.strip_index = grid_keys.control_items(b).index('trim_start')
        c.press('+')
        self.assertEqual(self.render(3), [2,3,4])
        self.assertEqual(c.snapshot()[0][0][0], 'PLAY')
        self.assertEqual(dict(rgb_matrix.snapshot(b, 0).pads)[0], '>')
        self.assertAlmostEqual(interface.progress(b, 0), 3/79)
        c.press('1')
        self.assertIsNone(b.cut_preview)
        self.assertEqual(self.render(12), list(range(2, 14)))

    def test_panel_waveform_and_pinned_loop_edges(self):
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        panel.action('Wave editor')
        b = panel.b
        for item, button in (('Start','X'), ('End','Y'), ('Loop start','X'), ('Loop end','Y')):
            with self.subTest(item=item):
                panel.wave_index = panel.editor_items.index(item)
                panel.wave_press(button)
                a, z = b.loop_bounds(0) if item.startswith('Loop') else b.bounds(0)
                offset = z - 3000 if item.lower().endswith('end') else a
                length = z-a if item == 'Start' else 3000
                wave = np.empty(length+100, 'i2')
                b.render(wave, 1)
                np.testing.assert_array_equal(wave[12:length-12], b.audio[0, offset+12:offset+length-12])
                self.assertFalse(wave[length:].any())

    def test_fades_and_rapid_changes_are_block_independent(self):
        # The second adjustment arrives during the first fade and changes
        # polarity. Both the attack and the tail span several tiny blocks.
        outputs = []
        for block in (17, 256, 512, 1024):
            b = Bank(48000, block, 48000)
            source = np.full(48000, 12000, 'i2')
            source[18000:] = -12000
            samples.put(b, 0, source, samples.Pad(), 100)
            b.trim(0, 'trim_start', 10, preview=True)
            out = np.empty((12100, 2), 'i2')
            b.render(out[:23], 2)
            b.trim(0, 'trim_end', 44000, preview=True)
            self.assertTrue(np.shares_memory(b.cut_preview.source, b.audio[0]))
            b.render(out[23:], 2)
            self.assertIsNone(b.cut_preview)
            np.testing.assert_array_equal(out[:, 0], out[:, 1])
            self.assertEqual(out[22, 0], out[23, 0])
            self.assertTrue(np.all(out[100:11960] == -12000))
            self.assertFalse(out[12023:].any())
            self.assertLess(np.abs(np.diff(out[:, 0])).max(), 512)
            outputs.append(out)
        for out in outputs[1:]:
            np.testing.assert_array_equal(out, outputs[0])

    def test_boundary_in_sync_rest_does_not_move_the_clock(self):
        b = self.b
        b.tempo = 30
        b.set_sync(True)
        b.trim(0, 'trim_end', 25)
        b.toggle_loop(0)
        self.assertEqual(self.render(30)[-1], 0)
        self.strip('trim_end', curses.KEY_DOWN)
        self.assertEqual(self.render(12), list(range(15, 25))+[0, 0])
        self.assertEqual((b.clock, b.cycle, b.starts[0]), (42, 80, 0))
        self.assertEqual(self.render(39), [0]*38+[1])

    def test_short_latched_and_muted_pads(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], mode='loop', trim_end=5)
        self.strip('trim_start', curses.KEY_UP)
        self.assertEqual(self.render(6), [2,3,4,5,0,0])
        self.assertFalse(b.looping[0])
        b.mute.add(0)
        self.strip('trim_start', curses.KEY_UP)
        self.assertEqual(self.render(12), [0]*12)
        self.assertIsNone(b.cut_preview)
