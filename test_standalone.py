import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
from pathlib import Path
import numpy as np
from bank import Bank
import preferences
from panel_controls import Gestures, pages
from panel_view import snapshot, compact
from standalone import Panel
from warning_monitor import WarningMonitor


def fixture(*, pad_ab=False):
    b = Bank(24000,128,12000,trim_db=0,pad_ab=pad_ab)
    b.lcd_view = 'matrix'
    b.lengths[:5] = [12000]*5
    b.positions[:5] = b.lengths[:5]
    b.positions[0] = 6400
    b.looping[1] = True
    b.mute.add(2)
    b.audio[0,:12000] = np.random.default_rng(42).integers(-12000,12000,12000,dtype=np.int16)
    b.trim(0,'trim_start',300)
    b.trim(0,'trim_end',11000)
    b.tempo = 108
    p = Panel(b,SimpleNamespace(level=75),None,dict(preferences.defaults(),pad_ab=pad_ab),WarningMonitor(12000,128))
    b.panel = b.lcd_menu = p
    p.poll()
    return p


class Standalone(unittest.TestCase):
    def setUp(self):
        self.p = fixture(pad_ab=True)
        self.b = self.p.b
        self.addCleanup(self.p.close)

    def test_sample_action_groups_cover_available_actions_and_return(self):
        import sample_menu
        p, b = self.p, self.b
        for empty in (False, True):
            if empty:
                b.lengths[0] = 0
            available = p.pad_items()
            pages = sample_menu.layout(available)
            self.assertCountEqual([key for rows in pages.values() for key in rows if key not in pages], available)
        b.lengths[0] = 12000
        p.enter()
        p.navigate('B')
        p.poll()
        self.assertEqual(p.detail[0], 'Pad 01 · Edit A')
        self.assertEqual(p.groups['Pad'], sample_menu.GROUPS)
        for section in ('Playback', 'Envelope'):
            p.row = p.groups['Pad'].index(section)
            p.navigate('B')
        self.assertEqual(p.section, 'Envelope')
        p.navigate('B')
        self.assertEqual(p.key, 'attack')
        self.assertTrue(p.edit)
        p.press(0)
        self.assertEqual((p.section,p.key), ('Envelope','attack'))
        self.assertFalse(p.edit)
        p.navigate('X')
        p.navigate('B')
        self.assertEqual(p.key, 'Envelope')
        p.navigate('A')
        self.assertEqual(p.key, 'Playback')
        p.navigate('A')
        self.assertTrue(p.at_root)

    def test_all_live_menu_rows_reachable_and_back_keeps_focus(self):
        import live_menu, standalone
        p = self.p
        def walk():
            seen = []
            for index, key in enumerate(p.groups[p.category]):
                p.poll()
                self.assertEqual(p.key, key)
                self.assertNotEqual(p.detail[0], 'Sampi')
                if key in p.branches:
                    p.navigate('B')
                    seen.extend(walk())
                    self.assertTrue(p.back_selected)
                    p.navigate('B')
                    self.assertEqual((p.key, p.row), (key, index))
                else:
                    seen.append(key)
                p.navigate('Y')
            return seen
        p.midi_menu(True)
        reachable = set()
        for category in live_menu.ROOT:
            self.assertEqual(p.category, category)
            p.navigate('B')
            seen = walk()
            if category == 'Pad':
                self.assertCountEqual(seen, p.pad_items())
            reachable.update(seen)
            p.navigate('B')
            self.assertTrue(p.at_root)
            p.navigate('Y')
        self.assertTrue(set(p.shortcuts) <= reachable)
        self.assertTrue(set(('play_stop', 'record_steps', 'steps', 'chord_settings', 'save_defaults',
                             'record_pad', 'mix_wave', 'all_settings', 'connectivity')) <= reachable)
        self.assertTrue(set(standalone.lcd_menu.GROUPS['Effects']) <= reachable)

    def test_pad_change_cannot_run_a_different_action_between_frames(self):
        p, b = self.p, self.b
        p.enter()
        p.navigate('B')
        for section in ('Pad tools', 'Tools & slices'):
            p.row = p.groups['Pad'].index(section)
            p.navigate('B')
        p.row = p.groups['Pad'].index('sample_tools')
        b.select_slot(8)
        p.navigate('B')
        self.assertEqual(p.key, 'record_pad')
        self.assertIsNone(b.record_button.source)
        self.assertIsNone(p.tool)
        self.assertEqual(p.display[0].strip(), 'Sample changed')

    def test_return_from_wave_and_confirm_with_queued_matrix_buttons(self):
        p, b = self.p, self.b
        p.enter()
        def send(sequence):
            for key in sequence:
                p.events.put('AXYB'.index(key))
            p.poll()
        send('BYBB')
        self.assertEqual(p.editor, 0)
        send('AA')
        self.assertEqual(p.key, 'Trim & loop')
        p.row = p.groups['Pad'].index('Pad tools')
        send('B')
        p.row = p.groups['Pad'].index('Copy / paste')
        b.confirm_paste = True
        send('BBYB')
        self.assertEqual(p.confirm[0], 'paste')
        send('A')
        self.assertEqual((p.section, p.key), ('Copy / paste', 'paste'))
        send('A')
        self.assertEqual(p.key, 'Copy / paste')

    def test_sound_and_connections_return_to_the_main_menu(self):
        import live_menu
        p = self.p
        p.enter()
        p.group = live_menu.ROOT.index('Projects')
        p.navigate('B')
        p.row = p.groups['Projects'].index('Mixer & FX')
        p.navigate('B')
        self.assertTrue(p.inside)
        self.assertEqual(p.key, 'volume')
        p.navigate('B')
        self.assertTrue(p.edit)
        before = p.gain.level
        with patch('audio_settings.adjust_master', return_value=before+1):
            p.navigate('X')
        self.assertGreater(p.gain.level, before)
        p.navigate('A')
        p.navigate('A')
        self.assertEqual(p.key, 'Mixer & FX')
        p.navigate('A')
        self.assertFalse(p.inside)
        p.group = live_menu.ROOT.index('Settings')
        p.navigate('B')
        p.row = p.groups['Settings'].index('connectivity')
        p.navigate('B')
        self.assertEqual(p.tool.page.title, 'Connections')
        rows = [item.label for item in p.tool.page.items]
        self.assertIn('Devices', rows)
        self.assertIn('MIDI input', rows)
        self.assertIn('Wi-Fi', rows)
        p.navigate('A')
        self.assertIsNone(p.tool)
        self.assertEqual((p.category, p.key), ('Settings', 'connectivity'))

    def test_offline_speaker_hint_clears_and_does_not_cover_settings(self):
        from speaker_boot import SpeakerIssue
        p = self.p
        p.monitor.reconnecting = 'input, output'
        p.monitor.speaker_issue = SpeakerIssue('Pirate DAC setup', 'Audio > Speaker', 'Driver mismatch')
        p.poll()
        self.assertEqual(p.display, ('Pirate DAC setup', 'Audio > Speaker'))
        self.assertEqual(p.detail[3], 'Audio > Speaker')
        p.enter()
        p.poll()
        self.assertEqual(p.detail[0], 'Sampi menu')
        p.navigate('A')
        p.monitor.speaker_issue = None
        p.poll()
        self.assertEqual(p.display, ('Audio offline', 'Retrying'))
        p.monitor.reconnecting = 'input'
        p.poll()
        self.assertFalse(p.detail)

    def test_power_countdown_overrides_grid_and_clears(self):
        from hid_shutdown import Status
        import rgb_matrix
        from terminal_ui import Controls, draw
        from test_ui_simplicity import Screen
        p = self.p
        b = p.b
        stages = []
        for n in (3, 2, 1):
            b.power_notice = Status('Save & shut down', f'{n}s  Lift to stop', n)
            p.touch()
            p.poll()
            v = snapshot(p, time.monotonic())
            self.assertEqual(v.page, 'Power')
            self.assertEqual(compact(v, p.display), b.power_notice[:2])
            self.assertEqual(p.display, b.power_notice[:2])
            stages.append(tuple(rgb_matrix.draw(b, 100)[0]))
            win = Screen(40,12)
            draw(win, Controls(b,p.gain),12000,p.monitor,'Test',False)
            self.assertIn('Release to cancel',''.join(win.rows))
        self.assertEqual(len(set(stages)), 3)
        b.power_notice = None
        p.touch()
        p.poll()
        self.assertNotEqual(snapshot(p,time.monotonic()).page,'Power')

    def test_chord_strip_opens_on_pirate_and_follows_auditions_and_back(self):
        import grid_keys
        p, b = self.p, self.b
        b.key_mode(True)
        b.strip_index = grid_keys.control_items(b).index('chord_settings')
        p.move(0, -1)
        self.assertEqual(grid_keys.strip_key(b), 'chord_enabled')
        self.assertFalse(p.modal)
        self.assertFalse(p.repeat_allowed())
        p.move(0, -1)
        b.strip_index = grid_keys.control_items(b).index('chord_black')
        p.move(0, 1)
        b.trigger(1, key=('pad:x', 'Key S'))
        p.poll()
        view = snapshot(p, time.monotonic())
        self.assertEqual(view.strip.label, 'Black keys')
        self.assertEqual(view.strip.value, '-1 st')
        self.assertTrue(view.guide)
        self.assertTrue(p.repeat_allowed())
        b.strip_index = grid_keys.control_items(b).index('chord_back')
        p.move(0, -1)
        self.assertEqual(grid_keys.strip_key(b), 'chord_settings')
        self.assertFalse(b.chord_strip)

    def test_retries_and_connection_messages_never_cover_active_controls(self):
        from startup_status import Status
        p = self.p
        p.monitor.reconnecting = 'output'
        p.controls = SimpleNamespace(headless=True)
        status = Status(p.b)
        status.message, status.until = 'Output offline', time.monotonic()+2
        p.poll()
        self.assertTrue(p.offline_menu)
        p.move(-1, 0)
        self.assertFalse(p.offline_menu)
        self.assertEqual(snapshot(p, time.monotonic()).strip.key, 'menu')
        p.move(0, -1)
        self.assertEqual(p.detail[0], 'Sampi menu')
        p.navigate('A')
        p.notice('Copied pad 01')
        p.poll()
        self.assertEqual(p.detail[0], 'Sampi')
        p.b.keypad_menu = ('Keypad', ('Audio',), 0, 'Open')
        self.assertEqual(snapshot(p, time.monotonic()).page, 'Keypad')
        p.b.keypad_menu = None
        p.until = 0
        p.poll()
        self.assertTrue(p.offline_menu)
        p.monitor.reconnecting = 'input'
        p.poll()
        self.assertFalse(p.offline_menu)

    def test_no_input_error_from_hid_and_midi_clears_on_reconnect(self):
        from terminal_ui import Controls
        import interface
        p = self.p
        b = p.b
        c = Controls(b, p.gain)
        b.input_changed(False)
        c.press('r')
        self.assertIn('No audio input', c.notice)
        p.poll()
        self.assertEqual(p.display, ('No audio input', 'Check mic / USB'))
        self.assertEqual(snapshot(p, time.monotonic()).menu[0], 'No audio input')
        self.assertFalse(b.record_button.source or b.recording or p.modal)
        b.input_changed(True)
        p.poll()
        self.assertNotEqual(p.display[0], 'No audio input')
        b.input_changed(False)
        b.midi(SimpleNamespace(type='control_change', channel=0,
                               control=b.mapping['pedal'], value=127), 'USB')
        p.poll()
        interface.update(c, None)
        self.assertEqual(p.display[0], 'No audio input')
        self.assertIn('No audio input', c.notice)
        b.input_changed(True)
        p.poll()
        interface.update(c, None)
        self.assertFalse(c.until)
        self.assertIsNone(b.record_error)
        b.record_button.press(b, 'gpio')
        self.assertEqual(b.record_button.source, 'gpio')

    def test_no_input_warning_expires_and_internal_capture_stays_available(self):
        p, b = self.p, self.p.b
        b.input_changed(False)
        with self.assertRaisesRegex(ValueError, 'No audio input'):
            b.record_empty('terminal', 0)
        p.poll()
        self.assertEqual(p.display[0], 'No audio input')
        with patch('standalone.time.monotonic', return_value=time.monotonic()+3):
            p.poll()
            self.assertNotEqual(p.display[0], 'No audio input')
        b.record_empty('resample', 0)
        self.assertEqual(b.owner, 'resample')
        self.assertIsNone(b.record_error)

    def test_quick_input_label_only_uses_the_draft_while_editing_input(self):
        from input_router import Inputs
        p, b = self.p, self.b
        router = b.inputs = Inputs(b, 128, 'Mic', None, None)
        router.changed(False)
        p.monitor.reconnecting = 'Reconnecting audio input'
        p.open_quick()
        p.navigate('B')  # Edit volume before ever opening the input picker.
        p.poll()
        self.assertIn('Input source  Offline', p.detail[1])
        router.changed(True)
        p.monitor.reconnecting = ''
        p.poll()
        self.assertIn('Input source  Mic', p.detail[1])
        for button in 'AYYBX':  # Stage Apps, without switching the route.
            p.navigate(button)
            p.poll()
        self.assertIn('Input source  Apps', p.detail[1])
        self.assertEqual(router.mode, 'Mic')
        for button in 'AXB':  # Cancel, then edit tempo.
            p.navigate(button)
            p.poll()
        self.assertEqual(p.key, 'tempo')
        self.assertIn('Input source  Mic', p.detail[1])

    def test_quick_audio_status_cycles_details(self):
        p = self.p
        p.set_quick({'quick_audio_status': 1})
        p.open_quick()
        p.row = p.shortcuts.index('audio_status')
        p.navigate('B')
        for label in ('Hz', 'Buffer', 'Input', 'Monitor'):
            p.poll()
            self.assertIn(label, p.display[1])
            p.navigate('Y')
        p.navigate('A')
        self.assertIsNone(p.tool)
        self.assertEqual(p.key, 'audio_status')

    def test_recording_page_shows_latch_action(self):
        self.b.record_button.press(self.b, 'test', False)
        self.p.page = 'Recording'
        self.assertIn('Hold pad', snapshot(self.p, time.monotonic()).info)
        self.b.record_button.latched = True
        self.assertIn('Tap pad', snapshot(self.p, time.monotonic()).info)
        self.b.record_button.slot(self.b, 5)
        self.assertIn('Record to stop', snapshot(self.p, time.monotonic()).info)

    def test_menu_shows_position_on_character_display(self):
        self.p.enter()
        self.p.poll()
        self.assertTrue(self.p.display[0].startswith('1/'))
        self.p.navigate('B')
        self.p.poll()
        self.assertTrue(self.p.display[0].startswith('1/'))
        self.p.navigate('Y')
        self.p.poll()
        self.assertTrue(self.p.display[0].startswith('2/'))

    def test_oled_wrap_keeps_words_and_limits_width(self):
        from panel_draw import wrap_oled_text
        draw = Mock()
        draw.textlength.side_effect = lambda text, font: len(text)
        self.assertEqual(wrap_oled_text('Slot level 100%', draw, None, 10), ['Slot level', '100%'])
        lines = wrap_oled_text('Very long control setting value', draw, None, 10)
        self.assertTrue(all(len(line) <= 10 for line in lines))
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[-1].endswith('value'))

    def test_pads_and_pages(self):
        p,b = self.p,self.b
        self.assertIn(snapshot(p,0).progress[0],range(50,60))
        p.turn(1)
        self.assertEqual(p.page,'Waveform')
        p.action('Page lock')
        b.trigger(3)
        p.poll()
        self.assertEqual(p.page,'Waveform')
        p.action('Page lock')
        b.trigger(4)
        p.poll()
        self.assertEqual(p.page,'Pads')
        p.update_page(time.monotonic()+5)
        self.assertEqual(p.page,'Waveform')
        self.assertEqual(pages(dict(page_mixer=0,page_pads=8))[-1],'Pads')
        with self.assertRaises(ValueError):
            preferences.validate(dict(preferences.defaults(),page_pads=0))

    def test_pirate_buttons_exit_text_view_to_pads_then_cycle_pages(self):
        b, p = self.b, self.p
        b.lcd_view = 'text'
        b.launch_settings = {'pirate_audio':True}
        now = time.monotonic()
        self.assertEqual(snapshot(p, now).page, 'Text')
        buttons = Gestures(p)
        buttons.update(set(), now)
        buttons.update({'A','B'}, now+.01)
        p.poll()
        self.assertEqual(b.lcd_view, 'matrix')
        self.assertTrue(snapshot(p, now+5).matrix.pads)
        p.turn(1)
        self.assertEqual(snapshot(p, now+5).page, 'Waveform')

    def test_graphic_pad_follow_respects_text_preference_and_page_lock(self):
        p, b = self.p, self.b
        b.lcd_view = 'text'
        for device in ('oled', 'pirate_audio', 'lcd'):
            with self.subTest(device=device):
                b.launch_settings = {device:True}
                b.trigger(3)
                p.poll()
                view = snapshot(p, time.monotonic())
                if device == 'lcd':
                    self.assertEqual(view.page, 'Text')
                else:
                    self.assertEqual(view.matrix.selected, 3)
                self.assertEqual(snapshot(p, p.expires+1).page, 'Text')
                self.assertEqual(b.lcd_view, 'text')
        b.launch_settings = {'oled':True}
        p.locked = True
        b.trigger(1)
        p.poll()
        self.assertEqual(snapshot(p, time.monotonic()).page, 'Text')
        p.edit_knob('page', 0)
        self.assertEqual(snapshot(p, time.monotonic()).page, 'Pads')

    def test_record_destination_and_strip_menu(self):
        import grid_keys
        b, p = self.b, self.p
        b.record_button.press(b, 'hat-latch', False)
        b.record_button.slot(b, 7)
        p.poll()
        self.assertIn('Sample #8', p.display[0])
        b.record_button.index = len(grid_keys.RECORD_STRIP)-1
        p.poll()
        self.assertIn('Menu', p.display[1])
        self.assertFalse(p.repeat_allowed())
        p.move(0, -1)
        self.assertTrue(p.open)
        self.assertEqual(b.target, 7)

    def test_finish_menu_take_from_chord(self):
        b = self.b
        b.record_button.press(b,'hat-latch',False)
        b.record_button.slot(b,7)
        self.assertTrue(b.recording)
        b.capture(np.ones(512,dtype=np.int16),1)
        self.p.action('Record')
        self.assertFalse(b.recording)
        self.assertIsNone(b.record_button.source)

    def test_display_notification_after_controls(self):
        p,b = self.p,self.b
        seen = []
        b.lcd_wake = Mock()
        b.lcd_wake.set.side_effect = lambda: seen.append((p.detail, p.display))
        b.rgb_wake = Mock()
        p.action('Menu')
        p.navigate('Y')
        self.assertFalse(seen)
        p.poll()
        self.assertEqual(seen[0][0][2],1)
        p.poll()
        self.assertEqual(len(seen),1)
        p.midi_menu(False)
        p.poll()
        b.midi(SimpleNamespace(type='note_on',channel=0,note=50,velocity=100))
        p.poll()
        self.assertEqual(len(seen),3)
        self.assertEqual(b.rgb_wake.set.call_count,3)
        self.assertEqual(b.control_slot,2)

    def test_cancel_arm_returns_to_pads_immediately(self):
        p = self.p
        with patch('record_button.time.monotonic', return_value=100):
            p.action('Record')
            p.release('Record')
            p.poll()
            self.assertEqual(p.page, 'Recording')
        with patch('record_button.time.monotonic', return_value=100.5):
            p.action('Record')
            p.release('Record')
            p.poll()
            self.assertEqual(p.page, 'Pads')
            self.assertFalse(p.detail)
            self.assertFalse(self.b.record_button.strip)

    def test_record_sleep_wake(self):
        p,b = self.p,self.b
        p.options.update(screen_dim=2,screen_sleep=5,sleep_play=True)
        p.update_page(p.activity+3)
        self.assertEqual(p.light,25)
        p.update_page(p.activity+6)
        self.assertEqual(p.light,0)
        b.midi(SimpleNamespace(type='control_change',control=68,value=2,channel=0))
        self.assertEqual(b.strip_moves.pop(),(0,0))
        p.poll()
        self.assertEqual(p.light,100)
        p.action('Record')
        b.trigger(5, key=('pad',5))
        b.capture(np.full(1024,12000,'i2'),1)
        p.poll()
        v = snapshot(p,0)
        self.assertTrue(v.wave)
        self.assertEqual(v.page,'Recording')
        self.assertGreater(v.progress[0],0)
        p.update_page(p.activity+6)
        self.assertFalse(p.sleeping)
        p.release('Record')
        self.assertTrue(b.recording)
        b.release_gate(('pad',5))
        p.poll()
        self.assertEqual(p.page,'Waveform')

    def test_hat_layer_b_and_play_solo_until_the_button_is_up(self):
        import samples
        from sound_layers import B_OFFSET
        from test_sequence_notes import render
        p, b = self.p, self.b
        b.stop()
        b.select_layer('B')
        samples.put(b, B_OFFSET, np.full(1200, 1000, 'i2'), samples.Pad(mode='gate'), 100)
        b.select_layer('A')
        b.pad_balances[0] = 0
        p.options.update(hat_A='Layer B', hat_X='Play')
        g = Gestures(p)
        g.update(set(), 0)
        g.update({'A'}, .1)
        g.update({'A','X'}, .12)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [1000, 1000])
        p.poll()
        self.assertIn('B solo', p.display[0])
        for t in (.15, .20):
            g.update({'X'}, t)
        self.assertFalse(b.layer_holds)
        self.assertTrue(render(b, 32).any())
        for t in (.25, .30):
            g.update(set(), t)
        self.assertFalse(render(b, 32).any())
        self.assertEqual(b.edit_layer, 'B')

    def test_hat_layer_buttons_override_default_page_chord_and_stay_linked(self):
        import samples
        from sound_layers import B_OFFSET, LINK
        p, b = self.p, self.b
        b.stop()
        b.ensure_b()
        samples.put(b, B_OFFSET, np.full(1200, 1000, 'i2'), samples.Pad(attack=22), 100)
        p.options.update(hat_A='Layer A', hat_B='Layer B')
        g = Gestures(p)
        page = p.page
        g.update(set(), 0)
        g.update({'A','B'}, .1)
        g.update(set(), .2)
        g.update(set(), .3)
        self.assertEqual(p.page, page)
        self.assertEqual(b.layer_label, 'A+B')
        self.assertFalse(b.layer_holds)
        p.adjust('attack', 1)
        self.assertEqual(p.value('attack'), '6/23 ms')
        p.action('Layer B')
        self.assertEqual(p.value('attack'), '23 ms')
        p.action(LINK)
        self.assertEqual(p.value(LINK), '* Linked')

    def test_linked_menu_edits_the_only_sound_and_keeps_empty_file_target(self):
        import live_controls as live
        import midi_pickup
        from sound_layers import B_OFFSET
        p, b = self.p, self.b
        b.stop()
        b.select_layer('B')
        b.select_layer('A+B')
        self.assertIn('attack', p.pad_items())
        self.assertIn('record_pad', p.pad_items())
        self.assertNotIn('wave_editor', p.pad_items())
        p.adjust('attack', 1)
        p.adjust('trim_start', 1)
        frame = b.bounds(0)[0]
        self.assertGreater(frame, 0)
        self.assertEqual(p.value('trim_start'), f'{frame} fr')
        self.assertEqual(live.read(b, 'fine_start'), frame)
        self.assertEqual(midi_pickup.target(b, 'trim_start')[0], ('trim_start', 0))
        self.assertEqual(b.pads[0].attack, 6)
        self.assertEqual(b.edit_slot, B_OFFSET)
        self.assertFalse(b.lengths[B_OFFSET])
        b.select_layer('B')
        self.assertNotIn('attack', p.pad_items())

    def test_hat_layer_buttons_tune_and_mark_the_changed_side_on_the_lcd(self):
        import samples
        from sound_layers import B_OFFSET
        from test_sequence_notes import note
        p, b = self.p, self.b
        b.stop()
        b.select_layer('B')
        samples.put(b, B_OFFSET, np.full(1200, 1000, 'i2'), samples.Pad(), 100)
        b.key_mode(True)
        p.options.update(hat_A='Layer A', hat_B='Layer B')
        g = Gestures(p)
        g.update(set(), 0)
        for t, side, n, title, names in ((.1,'A',57,'Pad 01 A -3 st','>A A3  B C4'),
                                        (.5,'B',67,'Pad 01 B +7 st','A A3  >B G4')):
            g.update({side}, t)
            note(b, n, 127)
            note(b, n, 0)
            p.poll()
            self.assertEqual(tuple(line.strip() for line in p.display), (title, names))
            g.update(set(), t+.1)
            g.update(set(), t+.2)
            self.assertFalse(b.layer_holds)

    def test_hat_key_mode_uses_press_and_consumes_double_tap_and_hold(self):
        p, b = self.p, self.b
        p.options.update(hat_double_tap=True, double_ms=230, hold_ms=450)
        g = Gestures(p)
        g.update(set(), 0)
        b.key_mode_button('hold', True)
        for t in (.1, .2):
            g.update({'B'}, t)
            g.update(set(), t+.03)
            g.update(set(), t+.06)
        self.assertEqual(b.pads[0].transpose, 2)
        g.update({'X'}, .4)
        self.assertEqual(b.pads[0].transpose, 14)
        b.key_mode_button('hold', False)
        for t in (1, 2):
            g.update({'X'}, t)
        g.update(set(), 2.1)
        g.update(set(), 2.2)
        g.update(set(), 3)
        self.assertFalse(g.pending or g.repeat or p.modal)
        self.assertEqual((b.chromatic,b.strip_index,b.pads[0].transpose,b.levels[0]),(None,0,14,100))
        # Ordinary button behavior resumes on a fresh press.
        g.update({'B'}, 4)
        g.update(set(), 4.1)
        g.update(set(), 4.2)
        g.update(set(), 4.5)
        self.assertEqual(b.strip_index, 1)

    def test_hat_key_mode_ignores_previously_pressed_arrows(self):
        p, b = self.p, self.b
        p.options.update(hat_double_tap=True, double_ms=230, hold_ms=450)
        g = Gestures(p)
        for t, keys in [(0,''), (.1,'B'), (.15,''), (.2,''), (.25,'X')]:
            g.update(set(keys), t)
        self.assertIn('B', g.pending)
        b.key_mode_button('hold', True)
        g.update({'X'}, 1)
        g.update({'X'}, 2)
        self.assertEqual((b.pads[0].transpose, b.strip_index), (0, 0))
        g.update(set(), 2.1)
        g.update(set(), 2.2)
        g.update({'A'}, 3)
        b.key_mode_button('hold', False)
        self.assertEqual((b.pads[0].transpose, b.chromatic), (-1, None))

    def test_hat_single_taps_without_delay(self):
        panel = Mock(modal=False, options={'hat_double_tap': False}, b=self.b)
        g = Gestures(panel)
        g.update(set(), 0)
        for t in (.1, .2):
            g.update({'X'}, t)
            g.update(set(), t+.03)
            g.update(set(), t+.06)
            self.assertFalse(g.pending)
        self.assertEqual([c.args[0] for c in panel.action.call_args_list],
                         ['Increase', 'Increase'])

    def test_hat_rotation(self):
        from panel_controls import TAPS
        for angle, expected in [(0,'YXAB'), (90,'ABXY'), (180,'XYBA'), (270,'BAYX')]:
            panel = Mock(modal=True, editor=None, options={'screen_rotate': angle})
            g = Gestures(panel)
            g.update(set(), 0)
            for i, (key, direction) in enumerate(zip('ABXY', expected), 1):
                self.assertEqual(g.binding(key), TAPS[direction])
                g.update({key}, i)
                panel.navigate.assert_called_once_with(direction)
                panel.navigate.reset_mock()
                g.update({key}, i+.5)
                self.assertEqual(panel.navigate.call_count, int(direction in 'XY'))
                panel.navigate.reset_mock()
                g.update(set(), i+.6)
                g.update(set(), i+.7)
            self.assertEqual(g.binding('hold_B'), 'Menu')
            self.assertEqual(g.binding('AX'), 'Play')

    def test_combinations(self):
        panel = Mock(modal=False, options={}, b=self.b)
        g = Gestures(panel)
        for t,keys in [(0,'A'),(.6,'A'),(.8,''),(1,'A'),(1.7,'A'),(1.8,'AX'),(2,''),(2.1,'')]:
            g.update(set(keys),t)
        panel.action.assert_called_once_with('Play')
        panel.release.assert_called_once_with('Play')
        for t,keys in [(3,'X'),(3.05,''),(3.1,''),(3.2,'X'),(3.3,''),(3.4,''),(4,'')]:
            g.update(set(keys),t)
        panel.action.assert_called_with('Loop')
        self.assertEqual(panel.action.call_count,2)

    def test_back_row_returns_one_level(self):
        p = self.p
        p.midi_menu(True)
        p.navigate('B')
        for expected in (True, False):
            p.navigate('X')
            p.poll()
            count = len(p.detail[1])
            self.assertEqual(p.display[0], f'{count}/{count} Back')
            p.navigate('B')
            self.assertFalse(p.inside)
            self.assertEqual(p.open, expected)

    def test_menu_and_editor(self):
        p,b = self.p,self.b
        p.action('Menu')
        for key in 'BYBB':
            p.navigate(key)
        self.assertEqual(p.editor,0)
        p.fine=True
        p.navigate('X')
        self.assertEqual(b.bounds(0)[0],301)
        p.navigate('B')
        p.navigate('Y')
        self.assertEqual(b.bounds(0)[1],10999)
        p.navigate('B')
        p.navigate('X')
        self.assertEqual(b.loop_bounds(0)[0],302)
        p.navigate('B')
        p.navigate('Y')
        self.assertEqual(b.loop_bounds(0)[1],10998)
        p.navigate('B')
        p.navigate('X')
        p.poll()
        self.assertEqual(p.zoom,2)
        self.assertTrue(snapshot(p,0).editing)
        p.navigate('A')
        self.assertEqual(p.key, 'wave_editor')
        p.navigate('A')
        self.assertEqual(p.key, 'Trim & loop')
        self.assertTrue(p.inside)
        p.navigate('A')
        self.assertTrue(p.at_root)
        self.assertEqual(p.category, 'Pad')
        p.navigate('A')
        self.assertFalse(p.modal)

    def test_each_menu_row(self):
        p = self.p
        p.enter()
        for i,group in enumerate(p.groups):
            p.midi_menu(True)
            p.group = i
            p.navigate('B')
            for j,key in enumerate(p.groups[group]):
                with self.subTest(key=key):
                    p.row = j
                    p.poll()
                    self.assertTrue(p.detail)

    def test_protect_paste(self):
        p,b = self.p,self.b
        b.confirm_paste = True
        p.action('Copy')
        b.select_slot(6)
        p.action('Paste')
        p.navigate('A')
        self.assertFalse(b.lengths[6])
        p.action('Paste')
        b.version += 1
        p.navigate('B')
        self.assertFalse(b.lengths[6])
        p.action('Paste')
        p.navigate('B')
        self.assertEqual(b.lengths[6],12000)

    def test_changing_layers_cancels_pending_paste_and_audio_paste_cannot_record(self):
        from sound_layers import B_OFFSET
        p,b = self.p,self.b
        b.confirm_paste = True
        p.action('Copy')
        b.select_slot(6)
        p.action('Paste')
        b.select_layer('B')
        p.navigate('B')
        self.assertEqual((b.lengths[6], b.lengths[6+B_OFFSET]), (0, 0))
        p.confirm = 'paste_audio', 6+B_OFFSET, b.version
        p.navigate('B')
        self.assertFalse(b.recording)
        start, end = b.bounds(0)
        self.assertEqual((b.lengths[6], b.lengths[6+B_OFFSET]), (0, end-start))
        np.testing.assert_array_equal(b.audio[6+B_OFFSET, :end-start], b.audio[0, start:end])

    def require_fonts(self):
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        import graphic_display
        if Path('/System/Library/Fonts/SFNSMono.ttf').exists():
            fonts = patch.object(graphic_display,'font_at',lambda n: ImageFont.truetype('/System/Library/Fonts/SFNSMono.ttf',n))
            fonts.start()
            self.addCleanup(fonts.stop)
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('No test font')

    def test_chord_names_fit_beside_the_oled_grid(self):
        self.require_fonts()
        from panel_draw import render
        from test_sequence_notes import note
        b, p = self.b, self.p
        b.stop()
        b.pad_layout = '4x4'
        b.key_mode(True)
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Keys', chord_shape='Maj7'))
        note(b, 61, 100)
        p.poll()
        self.assertIn('C#maj7', p.display[0])
        pic = render(p.display, snapshot(p, time.monotonic()), False)
        left, _, right, _ = pic.crop((64, 12, 128, 39)).getbbox()
        self.assertGreaterEqual(left, 2)
        self.assertLessEqual(right, 62)

    def test_draw(self):
        import panel_draw
        self.require_fonts()
        p = self.p
        for page in (*p.pages,'Menu'):
            if page=='Menu':
                p.enter()
            p.base = page
            p.poll()
            v = snapshot(p,0)
            self.assertEqual(v.page,page)
            self.assertEqual(len(compact(v,p.display)),2)
            for colour in (True,False):
                pic = panel_draw.render(p.display,v,colour)
                self.assertEqual(pic.size,(240,240) if colour else (128,64))
                self.assertGreater(len(pic.getcolors(65536)),1)
