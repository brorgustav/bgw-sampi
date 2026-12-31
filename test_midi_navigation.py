from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_standalone import fixture


class Navigation(unittest.TestCase):
    def setUp(self):
        self.panel = fixture()
        self.addCleanup(self.panel.close)
        self.bank = self.panel.b
        clock = patch('bank_midi.time')
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.monotonic.return_value = 0

    def send(self, cc, value, source='USB'):
        self.bank.midi(SimpleNamespace(type='control_change', channel=0,
                                       control=cc, value=value), source)

    def poll(self, now):
        self.clock.monotonic.return_value = now
        self.bank.poll_navigation(self.panel)

    def tap(self, cc):
        self.send(cc, 120)
        self.send(cc,1)
        self.bank.poll_navigation(self.panel)

    def test_dedicated_strip_keys(self):
        self.send(91, 120)
        self.poll(0)
        self.assertEqual(self.bank.strip_index, 1)
        self.poll(.61)
        self.assertEqual(self.bank.strip_index, 2)
        self.send(91, 0)
        self.assertFalse(self.panel.modal)
        self.tap(90)
        self.tap(90)
        self.tap(92)
        self.assertEqual(self.bank.levels[0], 95)
        self.tap(93)
        self.assertEqual(self.bank.levels[0], 100)
        self.tap(68)
        self.tap(91)
        self.assertTrue(self.panel.open)
        self.assertFalse(self.panel.inside)
        self.assertEqual(self.bank.strip_index, 1)

    def test_key_mode_chord_uses_both_navigation_maps_and_preserves_playback(self):
        b = self.bank
        b.select_slot(1)
        self.assertTrue(b.looping[1])
        self.send(20, 2)
        for raw in (119, 120, 121, 127, 111):
            self.send(93, raw)
        self.poll(1)
        self.assertEqual(b.pads[1].transpose, 12)
        self.assertFalse(b.arrow_holds)
        self.send(93, 110)
        for cc, expected in ((100,24), (92,12), (101,0), (90,-1),
                             (99,0), (98,-1), (91,0), (93,12)):
            self.tap(cc)
            self.assertEqual(b.pads[1].transpose, expected, cc)
            self.assertEqual(b.strip_index, 0)
            self.assertFalse(self.panel.modal)
        self.send(20, 1)
        self.poll(3)
        self.assertIsNone(b.chromatic)
        self.assertTrue(b.looping[1])
        self.assertFalse(b.key_mode_holds)
        self.assertEqual((b.pads[1].transpose, b.pads[1].pitch, b.levels[1]), (12, 0, 100))
        self.panel.poll()
        self.assertEqual(self.panel.display[1], 'Transpose +12 st')
        self.tap(93)
        self.assertEqual(b.levels[1], 105)

    def test_mapped_chord_preserves_key_voices_and_next_note_is_transposed(self):
        b = self.bank
        b.key_mode(True)
        b.midi(SimpleNamespace(type='note_on', channel=0, note=60, velocity=100), 'BLE')
        original = b.voices['BLE', 0, 60]
        b.mapping = dict(b.mapping, key_mode=34, up=35)
        self.send(34, 127)
        self.send(35, 127)
        self.send(34, 0)  # releasing the modifier first cannot leak a held arrow
        self.poll(10)
        self.send(35, 0)
        self.assertIs(b.voices['BLE', 0, 60], original)
        self.assertEqual(b.key_slot, 0)
        b.midi(SimpleNamespace(type='note_on', channel=0, note=60, velocity=100), 'USB')
        self.assertAlmostEqual(b.voices['USB', 0, 60][2], 2.0)
        self.assertEqual(b.levels[0], 100)

    def test_paired_knob_arrows_and_modifier_identify_the_pads_in_order(self):
        import grid_keys
        from panel_view import snapshot
        import time

        b, p = self.bank, self.panel
        b.resize_slots(19)
        b.lengths[18] = b.positions[18] = 100
        b.set_key_layers(18, 0)
        # A first arrow in the same control tick as the layer pick wins.
        self.tap(91)
        self.assertEqual(snapshot(p, time.monotonic()).strip.key, 'layer_balance')
        self.tap(91)
        self.tap(91)
        self.assertEqual(grid_keys.strip_key(b), 'transpose_b')
        self.send(22, 64)
        self.poll(0)
        self.send(22, 96)
        self.poll(0)
        self.assertEqual((b.pads[18].transpose, b.pads[0].transpose), (0, 12))
        self.tap(91)
        self.tap(92)
        self.tap(92)
        self.assertEqual(grid_keys.strip_view(p).value, '-2 / +10')
        self.send(20, 127)
        self.tap(91)
        self.tap(92)
        self.send(20, 0)
        p.poll()
        self.assertEqual((b.pads[18].transpose, b.pads[0].transpose), (-13, -1))
        self.assertEqual(p.display[0].strip(), 'Sample #19+#1')
        self.assertEqual(p.display[1], 'A -13  B -1 st')
        self.assertIn('19+01', b.live_notice)
        self.assertIsNone(p.shortcut)
        self.assertFalse(p.modal or b.arrow_holds or b.strip_moves)

    def test_remapped_strip_knob_previews_balance_in_the_running_panel(self):
        import numpy as np
        import midi_settings
        import samples
        from test_sequence_notes import render
        b = self.bank
        # CC22 selects the preset on a BGWxChords controller. The knob can be
        # remapped independently without changing the sampler's defaults.
        b.mapping = midi_settings.validate(dict(b.mapping, strip_knob=58))
        for i in (0, 1):
            pad = samples.Pad(key_loop=True, pan=100 if i else -100)
            samples.put(b, i, np.full(128, 1400*(i+1), 'i2'), pad, 100)
        b.set_key_layers(0, 1)
        self.tap(91)
        self.assertFalse(render(b, 256, 2).any())
        for raw, expected in ((0, [1400, 0]), (127, [0, 2800]), (64, [1400, 2800])):
            self.send(58, raw)
            self.poll(0)
            self.assertEqual(render(b, 512, 2)[-1].tolist(), expected)
        for raw, balance in ((63, 49.2), (64, 50), (65, 50.8)):
            self.send(58, raw)
            self.poll(0)
            self.assertEqual(b.layer_balance, balance)
        self.assertEqual(b.trigger_count, 0)

    def test_horizontal_chords_never_queue_repeats_or_open_a_menu(self):
        b = self.bank
        b.mapping = dict(b.mapping, key_mode=34, right=35, strip_left=36, chord_major=90)
        for cc, expected in ((35, 1), (36, 0)):
            self.send(34, 127)
            for raw in (119, 120, 127, 111):
                self.send(cc, raw)
            self.send(34, 0)
            self.poll(5)
            self.send(cc, 0)
            self.poll(10)
            self.assertEqual(b.pads[0].transpose, expected)
            self.assertFalse(b.arrow_holds or b.strip_moves or self.panel.modal)
            self.assertIsNone(b.chromatic)
            self.assertEqual(b.strip_index, 0)
        self.tap(35)
        self.assertEqual(b.strip_index, 1)

    def test_older_arrows_do_not_turn_into_chords_on_delayed_poll(self):
        b = self.bank
        self.send(91, 127)
        self.poll(.1)
        self.assertEqual(b.strip_index, 1)
        self.send(20, 127)
        self.poll(.8)
        self.poll(1.2)
        self.send(20, 0)
        self.send(91, 0)
        self.poll(2)
        self.assertEqual((b.pads[0].transpose, b.strip_index, b.chromatic), (0, 1, 0))
        self.assertFalse(b.arrow_holds)
        # A previous tap waiting in the queue is not a fresh arrow either.
        self.send(98, 127)
        self.send(98, 0)
        self.send(20, 127)
        self.poll(3)
        self.assertEqual(b.pads[0].transpose, 0)
        self.tap(91)
        self.send(20, 0)
        self.assertEqual((b.pads[0].transpose, b.chromatic), (1, 0))

    def test_key_hold_reset_disconnect_and_midi_learn(self):
        import midi_settings
        b = self.bank
        for cancel in (lambda: b.disconnect('USB'), b.stop):
            self.send(20, 127)
            cancel()
            self.send(20, 0)
            self.assertFalse(b.key_mode_holds)
            self.assertIsNone(b.chromatic)
        self.send(20, 127)
        with midi_settings.Editor(b):
            self.send(20, 0)
        self.tap(92)
        self.assertEqual((b.pads[0].transpose, b.levels[0]), (0, 95))
        self.assertIsNone(b.chromatic)

    def test_transpose_has_limits_and_is_an_undoable_pad_setting(self):
        from dataclasses import replace
        b = self.bank
        for sign, cc in ((-1, 92), (1, 93)):
            b.pads[0] = replace(b.pads[0], transpose=23*sign, cents=13, pitch=2)
            before = b.version
            self.send(20, 127)
            self.tap(cc)
            self.tap(cc)
            self.send(20, 0)
            self.assertEqual(b.version, before+1)
            self.assertEqual((b.pads[0].transpose, b.pads[0].cents, b.pads[0].pitch),
                             (24*sign, 13, 2))
            self.assertTrue(b.restore())
            self.assertEqual(b.pads[0].transpose, 23*sign)

    def test_chord_on_protected_or_empty_pad_never_toggles_or_adjusts_strip(self):
        from dataclasses import replace
        b = self.bank
        b.pads[0] = replace(b.pads[0], locked=True)
        for slot in (0, 12):
            b.select_slot(slot)
            before = b.version
            self.send(20, 127)
            self.tap(93)
            self.send(20, 0)
            self.assertEqual(b.version, before)
            self.assertIsNone(b.chromatic)
            self.assertEqual(b.levels[slot], 100)
            self.assertIn('locked' if not slot else 'Empty', b.live_notice)

    def test_arrow_threshold_and_jitter(self):
        for cc in (91, 99, 100):
            for value in (2, 64, 110, 119):
                self.send(cc, value)
        self.poll(1)
        self.assertFalse(self.bank.arrow_holds)
        self.assertEqual(self.bank.strip_index, 0)
        self.assertEqual(self.bank.levels[0], 100)
        for value in (120, 119, 111, 127, 110):
            self.send(91, value)
        self.poll(2)
        self.assertEqual(self.bank.strip_index, 1)
        for value in (120, 119, 121, 64):
            self.send(99, value)
        self.poll(3)
        self.assertEqual(self.bank.strip_index, 2)
        self.assertFalse(self.panel.open)
        self.send(68, 2)
        self.poll(4)
        self.assertTrue(self.panel.open)

    def test_strip_upgrade(self):
        import midi_settings as m
        old = {k:v for k,v in m.DEFAULTS.items() if k not in m.STRIP_ARROWS}
        old.update(key_mode=90, solo=91, mute=92, velocity=93)
        self.assertEqual(m.upgrade(old.copy()), m.DEFAULTS)
        custom = m.upgrade(dict(old, pedal=20))
        self.assertEqual(custom['pedal'], 20)
        self.assertEqual(custom['key_mode'], 90)

    def test_tap_and_hold(self):
        self.send(99, 120)
        self.poll(.599)
        self.assertEqual(self.bank.strip_index,0)
        self.send(99,127)
        self.poll(.6)
        self.assertTrue(self.panel.open)
        self.send(99,1)
        self.poll(.8)
        self.assertFalse(self.panel.inside)
        self.tap(99)
        self.assertTrue(self.panel.inside)
        self.tap(101)
        self.assertEqual(self.panel.row,1)
        self.tap(100)
        self.assertEqual(self.panel.row,0)
        self.tap(98)
        self.assertFalse(self.panel.inside)
        self.tap(99)
        self.send(98, 120)
        self.poll(1.41)
        self.assertFalse(self.panel.modal)
        self.send(98,0)
        self.poll(2)
        self.assertEqual(self.bank.strip_index,0)
        self.tap(99)
        self.assertEqual(self.bank.strip_index,1)
        self.tap(98)
        self.assertEqual(self.bank.strip_index,0)

    def test_release_before_poll_does_not_confirm(self):
        self.panel.action('Copy')
        self.bank.select_slot(6)
        self.bank.confirm_paste = True
        self.panel.action('Paste')
        self.assertTrue(self.panel.confirm)
        self.send(99,127)
        self.clock.monotonic.return_value = .6
        self.send(99,0)
        self.poll(1)
        self.assertFalse(self.bank.lengths[6])
        self.assertIsNone(self.panel.confirm)
        self.assertTrue(self.panel.open)
        self.tap(99)
        self.tap(68)
        self.assertFalse(self.panel.modal)

    def test_menu_ccs_move_and_confirm_but_a_held_arrow_cannot_accept(self):
        p = self.panel
        self.tap(68)
        self.tap(101)  # Record
        self.tap(99)
        self.tap(101)
        self.tap(101)
        self.tap(99)  # Take options
        self.tap(100)
        self.tap(100)
        self.assertEqual(p.key, 'save_defaults')
        with patch.object(p, 'save') as save:
            self.tap(99)
            self.assertTrue(p.confirm)
            self.assertFalse(p.confirm_yes)
            self.send(101, 127)
            self.poll(.1)
            self.assertTrue(p.confirm_yes)
            self.poll(.8)
            self.assertTrue(p.confirm_yes)
            self.send(101, 0)
            save.assert_not_called()
            self.tap(99)
            save.assert_called_once_with('save_defaults')

    def test_overlapping_arrows_reset_without_queued_step_or_repeat(self):
        b = self.bank
        b.mapping = dict(b.mapping, strip_up=34, strip_down=35)
        for first, second in ((34, 35), (101, 100)):
            with self.subTest(first=first):
                b.levels[0] = 45
                before = b.version
                self.send(first, 120)
                self.send(second, 127)
                self.send(first, 127)
                self.poll(0)
                self.poll(4)
                self.assertEqual((b.levels[0], b.version), (100, before+1))
                self.assertFalse(b.arrow_holds)
                self.send(first, 110)
                self.send(second, 0)
                self.tap(first)
                self.assertEqual(b.levels[0], 105 if first == 34 else 95)

    def test_fast_arrow_burst_opens_menu_and_resets_after_leaving_menu_item(self):
        import grid_keys
        b = self.bank
        for up in (93, 100):
            b.strip_index = 0
            for cc in (90, up):
                self.send(cc, 127)
                self.send(cc, 0)
            self.poll(.1)
            self.assertEqual(grid_keys.strip_key(b), 'menu')
            self.assertTrue(self.panel.open)
            self.panel.midi_menu(False)
            b.levels[0] = 45
            for cc in (91,93,92):
                self.send(cc, 127)
            for cc in (91,93,92):
                self.send(cc, 0)
            self.poll(.2)
            self.assertEqual((grid_keys.strip_key(b), b.levels[0]), ('level', 100))
            self.assertFalse(self.panel.modal)

    def test_opposite_arrows_on_menu_keep_the_normal_open_action(self):
        import grid_keys
        b = self.bank
        b.strip_index = grid_keys.control_items(b).index('menu')
        self.send(92, 127)
        self.send(93, 127)
        self.poll(.1)
        self.assertTrue(self.panel.at_root)
        self.assertFalse(b.arrow_holds)
        self.assertEqual(b.levels[0], 100)

    def test_reset_after_repeat_and_queued_strip_selection(self):
        from dataclasses import replace
        b = self.bank
        b.levels[0] = 45
        self.send(92, 123)
        self.poll(0)
        self.poll(.8)
        self.assertEqual(b.levels[0], 35)
        self.send(93, 120)
        self.poll(.9)
        self.assertEqual(b.levels[0], 100)
        self.send(92, 0)
        self.send(93, 0)
        b.levels[0] = 70
        b.pads[0] = replace(b.pads[0], pitch=7)
        for cc in (91,93,92):
            self.send(cc, 127)
        for cc in (91,93,92):
            self.send(cc, 0)
        self.poll(1)
        self.assertEqual((b.levels[0], b.pads[0].pitch), (70, 0))

    def test_reset_does_not_cross_midi_sources_channels_or_pads(self):
        b = self.bank
        b.levels[:2] = [40, 60]
        self.send(92, 127)
        self.send(93, 127, 'BLE')
        self.poll(0)
        self.assertEqual(b.levels[0], 40)
        b.disconnect('BLE')
        b.midi(SimpleNamespace(type='control_change', channel=1, control=93, value=127), 'USB')
        self.poll(.1)
        self.assertEqual(b.levels[0], 45)
        self.send(93, 127)
        b.select_slot(1)
        self.poll(1)
        self.assertEqual(b.levels[:2], [45, 60])
        self.assertFalse(b.arrow_holds)

    def test_repeat_accelerates_and_stops(self):
        self.send(101, 120)
        self.poll(0)
        self.assertEqual(self.bank.levels[0],95)
        self.poll(.59)
        self.assertEqual(self.bank.levels[0],95)
        self.poll(.6)
        self.poll(.7)
        self.assertEqual(self.bank.levels[0],90)
        self.poll(3)
        self.poll(3.07)
        self.assertEqual(self.bank.levels[0],80)
        self.send(101,1)
        self.poll(4)
        self.assertEqual(self.bank.levels[0],80)

    def test_remap_disconnect_and_stop(self):
        self.bank.mapping = dict(self.bank.mapping,right=19)
        self.send(19, 120,'BLE')
        self.send(100, 120)
        self.poll(0)
        self.bank.disconnect('BLE')
        self.poll(1)
        self.assertFalse(self.panel.open)
        self.assertEqual(self.bank.levels[0],110)
        self.bank.stop()
        self.poll(2)
        self.assertEqual(self.bank.levels[0],110)
        self.tap(19)
        self.assertEqual(self.bank.strip_index,1)

    def test_strip_knob_follows_navigation_in_order(self):
        b = self.bank
        b.strip = ('level', 'pitch', 'mute')
        self.send(22, 127)
        self.send(99, 120)
        self.send(99, 0)
        self.send(22, 0)
        self.poll(0)
        self.assertEqual((b.levels[0], b.pads[0].pitch), (150, -24))
        self.send(22, 64)
        self.poll(0)
        self.assertEqual(b.pads[0].pitch, 0)
        self.tap(99)
        for raw in (2, 20, 127, 1, 0):
            self.send(22, raw)
            self.poll(0)
            self.assertEqual(0 in b.mute, raw >= 2)

    def test_strip_knob_recording_and_menu(self):
        import grid_keys
        from unittest.mock import Mock
        b = self.bank
        b.record_button.strip = True
        b.inputs = Mock(mode='Mic', modes=('Mic','Apps','Bluetooth','Mix'))
        for value in range(90):
            self.send(22, value)
        self.poll(0)
        b.inputs.switch.assert_called_once_with('Bluetooth')
        b.record_button.index = grid_keys.RECORD_STRIP.index('input_gain')
        self.send(22, 127)
        self.poll(0)
        self.assertEqual(b.input_gain, 400)
        self.tap(68)
        self.send(22, 0)
        self.poll(0)
        self.assertEqual(b.input_gain, 400)

    def test_strip_knob_remap_and_stale_target(self):
        import midi_settings
        old = dict(midi_settings.DEFAULTS, pedal=22)
        del old['strip_knob']
        self.bank.mapping = midi_settings.upgrade(old)
        knob = self.bank.mapping['strip_knob']
        self.assertNotEqual(knob, 22)
        self.assertEqual(self.bank.mapping['pedal'], 22)
        self.send(knob, 0)
        self.bank.select_slot(1)
        self.poll(0)
        self.assertEqual(self.bank.levels[1], 100)
        self.send(knob, 0)
        self.poll(0)
        self.assertEqual(self.bank.levels[1], 0)

    def test_strip_output_and_loop(self):
        import performance_cc
        b = self.bank
        b.strip = ('master','loop')
        with patch('audio_settings.adjust',return_value=50) as adjust:
            self.send(22, 64)
            self.poll(0)
            performance_cc.flush(b,self.panel.gain)
            adjust.assert_called_once_with('v 50')
        self.tap(99)
        for value in (127, 63, 2, 1):
            self.send(22, value)
            self.poll(0)
            self.assertEqual(b.looping[0], value >= 2)

    def knob(self, raw):
        self.send(22,raw)
        self.poll(0)
        self.panel.poll()

    def select_category(self, name):
        groups = tuple(self.panel.groups)
        self.knob((groups.index(name)*128 + len(groups)-1)//len(groups))
        self.assertEqual(self.panel.category, name)

    def test_knob_browse_and_edit(self):
        p = self.panel
        self.tap(68)
        self.knob(127)
        self.assertEqual(p.category,'Settings')
        self.select_category('Pad')
        self.tap(99)
        self.knob(127)
        self.assertEqual(p.key,'Pad tools')
        rows = p.groups['Pad']
        self.knob((rows.index('Playback')*128+len(rows)-1)//len(rows))
        self.tap(99)
        rows = p.groups['Pad']
        self.knob((rows.index('Pitch & velocity')*128+len(rows)-1)//len(rows))
        self.tap(99)
        rows = p.groups['Pad']
        self.knob((rows.index('pitch')*128+len(rows)-1)//len(rows))
        self.assertEqual(p.key,'pitch')
        self.tap(99)
        self.knob(127)
        self.assertEqual(self.bank.pads[0].pitch,24)
        self.tap(98)
        self.knob(0)
        self.assertEqual(p.key,'pitch')
        self.tap(98)
        self.assertEqual(p.key,'Pitch & velocity')
        self.tap(98)
        self.assertEqual(p.key,'Playback')
        self.assertEqual(self.bank.pads[0].pitch,24)

    def test_knob_steps_and_tools(self):
        p = self.panel
        self.tap(68)
        self.select_category('Sequencer')
        self.tap(99)
        self.knob(64)
        self.tap(99)
        self.knob(127)
        self.assertEqual(p.tool.index,15)
        self.assertFalse(any(self.bank.seq.bars[0]))
        self.tap(99)
        self.assertIn(0,self.bank.seq.bars[0][15])
        self.knob(64)
        self.assertEqual(p.tool.index,8)
        self.tap(98)
        self.assertEqual(p.key, 'steps')
        self.tap(98)
        self.assertTrue(p.at_root)
        p.set_quick({'quick_style': 1, 'quick_volume': 0})
        self.select_category('Settings')
        self.tap(99)
        self.tap(99)
        self.tap(99)
        self.knob(0)
        self.tap(99)
        self.knob(100)
        self.assertEqual(self.bank.pad_layout,'4x4')
        self.knob(127)
        self.assertEqual(self.bank.pad_layout,'Piano')

    def test_knob_wave_and_confirmation(self):
        p,b = self.panel,self.bank
        p.action('Wave editor')
        p.trim_snap = False
        self.knob(0)
        self.assertEqual(b.bounds(0)[0],0)
        p.wave_index = p.editor_items.index('Loop end')
        self.knob(127)
        self.assertEqual(b.loop_bounds(0)[1],b.lengths[0])
        p.wave_index = p.editor_items.index('Clear loop')
        before = b.version
        self.knob(0)
        self.assertEqual(b.version,before)
        self.tap(98)
        p.action('Copy')
        b.select_slot(6)
        b.confirm_paste = True
        p.action('Paste')
        self.knob(127)
        self.assertTrue(p.confirm)
        self.assertFalse(b.lengths[6])
        self.tap(98)
        self.assertFalse(b.lengths[6])
