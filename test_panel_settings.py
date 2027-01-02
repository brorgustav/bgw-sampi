"""Drive hardware settings through the same four inputs used by the HAT."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
import json
import tempfile
import unittest

import audio_settings
import hardware_setup as support
import config_schema as schema
import midi_settings
from panel_settings import Settings
import preferences
from test_standalone import fixture


class Editor(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch.object(audio_settings, 'ROOT', self.root)
        mock.start()
        self.addCleanup(mock.stop)
        self.p = fixture()
        self.addCleanup(self.p.close)
        b = self.p.b
        b.project = self.root/'sounds.zip'
        b.saved_version = b.version
        self.p.enter()
        self.p.group = tuple(self.p.groups).index('Settings')
        self.open('Settings', 'All settings')
        self.s = self.p.tool
        self.assertIsInstance(self.s, Settings)

    def simulated_lcd(self, **kw):
        plan = support.Plan(frozenset({'lcd'}), pip=('RPLCD',), **kw)
        self.enterContext(patch('hardware_setup.on_pi', return_value=True))
        self.enterContext(patch('hardware_setup.inspect', return_value=plan))
        return plan, self.enterContext(patch('hardware_setup.execute'))

    def finish_work(self):
        if self.s.operation:
            self.s.operation[1].exception(timeout=2)
        self.p.poll()

    def test_on_display_update_and_deferred_restart(self):
        with patch('update_menu.Job') as job:
            job.return_value.return_value = (False, 'Up to date')
            self.open('System','Update Sampi','Check current')
            self.finish_work()
            self.assertEqual(self.s.page.title,'Update check')
            job.assert_called_once_with(self.p.b,(),True)
            self.send('A')
            job.reset_mock()
            self.open('Update dev','Cancel')
            job.assert_not_called()
            job.return_value.return_value = (True, 'development 123456')
            self.open('Update dev','Save & update')
            self.finish_work()
            job.assert_called_once_with(self.p.b,('dev',),False)
            self.assertEqual(self.s.page.title,'Sampi updated')
            self.send('A')
            self.assertIsNone(self.p.restart_request)
            self.open('Restart Sampi','Restart Sampi')
            self.assertEqual(self.p.restart_request.project,self.p.b.project)

    def test_update_blocked_while_recording(self):
        self.p.b.mix_writer = SimpleNamespace(active=True)
        with patch('update_menu.subprocess.Popen') as popen:
            self.open('System','Update Sampi','Update current','Save & update')
            self.assertIn('Finish mix WAV',str(self.p.detail))
            self.assertIsNone(self.p.restart_request)
            popen.assert_not_called()

    def test_deferred_update_requires_a_saved_project_to_restart(self):
        b = self.p.b
        b.update_pending = True
        b.version += 1
        self.open('System', 'Update Sampi', 'Restart Sampi', 'Restart Sampi')
        self.assertIsNone(self.p.restart_request)
        self.assertIn('save the', str(self.p.detail))
        self.send('A', 'A', 'A')
        self.assertTrue(b.update_pending)

    def wifi(self, network):
        import wifi_setup as wifi
        d = wifi.Adapter('wlan0','/dev/wifi')
        self.enterContext(patch('wifi_setup.adapters', return_value=[d]))
        self.enterContext(patch('wifi_setup.networks', return_value=[network]))
        join = self.enterContext(patch('wifi_setup.connect', return_value='Connected to Studio'))
        self.open('Connectivity','Wi-Fi')
        self.finish_work()
        self.assertIn('Wi-Fi',self.s.page.title)
        return d, join

    def test_wifi_four_button_password_is_masked_and_back_cancels(self):
        import wifi_setup as wifi
        network = wifi.Network(b'Studio', 'wpa-psk', point='/near')
        d, join = self.wifi(network)
        self.open('Scan for Wi-Fi')
        self.finish_work()
        self.open('Studio')
        self.assertEqual(self.s.page.title, 'SSH may drop')
        self.send('B')  # default Cancel
        self.open('Studio','Join Studio','Digits','1','2')
        self.assertNotIn('12',str(self.p.detail))
        self.send('A','A')
        join.assert_not_called()
        self.open('Studio','Join Studio','Digits',*'12345678')
        self.send('A')
        self.assertNotIn('12345678',str(self.p.detail))
        self.open('Connect')
        self.finish_work()
        join.assert_called_once_with(d,network,'12345678')
        self.assertIn('Connected',str(self.p.detail))
        self.send('A')
        self.assertEqual(self.s.page.title,'Connectivity')
        self.assertFalse(self.s.changes)

    def test_wifi_four_button_saved_uses_no_password(self):
        import wifi_setup as wifi
        profile = wifi.Network(b'Router', 'wpa-psk', 'uuid', 'Studio')
        d, join = self.wifi(profile)
        self.open('Saved networks')
        self.finish_work()
        self.open('Studio','Join Studio')
        self.finish_work()
        join.assert_called_once_with(d,profile,'')

    def test_system_reboot_confirm_saves_bank_before_request(self):
        with patch('hardware.model', return_value='Raspberry Pi'), patch('pi_power.subprocess.run') as run:
            self.open('System', 'Reboot Pi')
            self.assertEqual(self.s.page.index, 0)
            self.send('A')
            self.assertEqual(self.s.page.title, 'System')
            run.assert_not_called()
            self.p.b.version += 1
            self.open('Reboot Pi', 'Save & reboot')
            self.assertFalse(self.s.can_close())
            run.assert_not_called()
            self.finish_work()
            self.assertEqual(self.p.b.version, self.p.b.saved_version)
            self.assertTrue(self.p.b.project.is_file())
            self.assertEqual(self.s.page.title, 'Project saved')
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'reboot')

    def test_reboot_late_edit_cancels(self):
        with patch('hardware.model', return_value='Raspberry Pi'), patch('pi_power.subprocess.run') as run:
            self.open('System', 'Reboot Pi', 'Save & reboot')
            self.s.operation[1].result(timeout=3)
            self.p.b.version += 1
            self.finish_work()
            run.assert_not_called()
            self.assertIn('Project changed', str(self.p.detail))

    def test_display_install_cancel_and_accept(self):
        plan, install = self.simulated_lcd()
        self.s.assign('lcd', True)
        self.assertFalse(self.s.can_close())
        self.send('A')  # Busy screen does not exit the settings editor.
        self.finish_work()
        self.assertEqual(self.s.page.title, 'Install support?')
        self.send('A')
        self.assertFalse(self.s.changes)
        install.assert_not_called()
        self.assertFalse(preferences.read_all()['lcd'])
        self.s.assign('lcd', True)
        self.finish_work()
        self.open('Install + save')
        self.finish_work()
        install.assert_called_once_with(plan, background=True)
        self.assertTrue(preferences.read_all()['lcd'])
        self.assertTrue(self.s.restart_pending)
        self.assertFalse(self.s.changes)

    def test_display_install_only_offers_os_reboot_after_firmware_change(self):
        plan, install = self.simulated_lcd(boot=(b'old', b'new'))
        self.s.assign('lcd', True)
        self.finish_work()
        self.open('Install + save')
        self.finish_work()
        self.assertEqual(self.s.page.title, 'Reboot required')
        self.assertFalse(self.s.restart_pending)
        self.assertTrue(preferences.read_all()['lcd'])
        self.assertFalse(self.p.restart_request)

    def test_display_setup_failure_does_not_retry_on_next_edit(self):
        plan, install = self.simulated_lcd()
        install.side_effect = ValueError('Run sampi-config over SSH.')
        self.s.assign('lcd', True)
        self.finish_work()
        self.open('Install + save')
        self.finish_work()
        self.assertEqual(self.s.page.title, 'Setup failed')
        self.send('A')
        self.s.assign('gain', 110)
        self.assertEqual(preferences.read_all()['gain'], 110)
        self.assertFalse(preferences.read_all()['lcd'])
        self.assertFalse(self.s.values['lcd'])
        install.assert_called_once()

    def test_external_hardware_does_not_replace_selected_usb_output(self):
        self.s.assign('output', 'USB')
        self.open('Hardware', 'External hardware', 'Speaker / DAC', 'Pirate Speaker HAT')
        saved = preferences.read_all()
        self.assertEqual((saved['audio'], saved['output']), ('pirate-dac', 'USB'))

    def test_speaker_repair_only_checks_saved_board(self):
        audio_settings.save('audio', 'pirate-dac')
        self.enterContext(patch('hardware_setup.on_pi', return_value=True))
        plan = support.Plan(frozenset({'pirate-dac'}), boot=(b'old', b'new'))
        with patch('hardware_setup.inspect', return_value=plan) as inspect, patch(
                'hardware_setup.execute') as install:
            self.s.values['audio'] = self.s.original['audio'] = self.s.saved['audio'] = 'pirate-dac'
            self.open('Hardware', 'External hardware', 'Speaker setup')
            self.finish_work()
            inspect.assert_called_once_with({'pirate-dac'})
            install.assert_not_called()
            self.open('Install support')
            self.finish_work()
            install.assert_called_once_with(plan, background=True)
            self.assertEqual(self.s.page.title, 'Reboot required')
            self.assertFalse(self.p.restart_request)

    def test_display_repair_does_not_save_other_settings(self):
        plan, install = self.simulated_lcd()
        before = preferences.read_all()
        self.open('Hardware', 'Check hardware support')
        self.finish_work()
        self.open('Install support')
        self.finish_work()
        install.assert_called_once_with(plan, background=True)
        self.assertEqual(preferences.read_all(), before)

    def test_library_preview_switch_is_live_and_saved_in_both_menus(self):
        self.assertTrue(self.p.b.sample_preview)
        self.open('System', 'Sample library', 'Auto-preview WAVs', 'Off')
        self.assertFalse(self.p.b.sample_preview)
        self.assertFalse(preferences.load()['sample_preview'])
        self.send('A', 'A')
        self.open('Storage', 'Sample library', 'Auto-preview WAVs', 'On')
        self.assertTrue(self.p.b.sample_preview)
        self.assertTrue(preferences.load()['sample_preview'])
        self.assertFalse(self.s.restart_pending)

    def test_piano_transpose_is_an_optional_live_display_preference(self):
        self.open('Interface', 'Pad layout')
        self.assertFalse(any('Show transposed keys' in item for item in self.p.detail[1]))
        self.open('Pad layout', 'Piano', 'Show transposed keys', 'On')
        self.assertTrue(self.p.b.piano_transposed)
        self.assertTrue(preferences.load()['piano_transposed'])
        self.open('Show transposed keys', 'Off')
        self.assertFalse(self.p.b.piano_transposed)
        self.assertFalse(preferences.load()['piano_transposed'])
        self.assertFalse(self.s.restart_pending)

    def test_chord_retrigger_and_release_controls_save_live_on_four_buttons(self):
        self.open('Sampler', 'Chords', 'Enable chords', 'On', 'Play mode', 'Keys')
        self.open('Chord retrigger', 'New notes', 'Chord release', 'Restore root')
        self.open('Extension retrigger', 'Type held', 'Extension release', 'Remove')
        self.send('A')
        for values in (preferences.load(), self.p.b.chords.settings):
            self.assertEqual(values['chord_retrigger'], 'New notes')
            self.assertEqual(values['chord_release'], 'Restore root')
            self.assertEqual(values['chord_ext_retrigger'], 'Type held')
            self.assertEqual(values['chord_ext_release'], 'Remove')
        self.assertFalse(self.s.restart_pending)

    def test_chord_settings_on_four_buttons_save_live_without_touching_the_bank(self):
        b = self.p.b
        before = b.version
        self.open('Sampler', 'Chords', 'Enable chords', 'On')
        self.assertTrue(b.chords.enabled)
        self.open('Play mode', 'Korg')
        self.open('Scale', 'Dorian')
        self.assertEqual(b.chords.status(), 'Korg C Dorian')
        self.s.assign('chord_roll', 24)
        self.assertEqual(b.chords.settings['chord_timing'], 'Roll')
        self.s.assign('chord_humanize', 8)
        self.assertEqual(b.chords.settings['chord_timing'], 'Humanize')
        self.send('A')
        self.assertEqual(preferences.load()['chord_scale'], 'Dorian')
        self.assertEqual(preferences.load()['chord_timing'], 'Humanize')
        self.assertEqual(b.version, before)
        self.assertFalse(self.s.restart_pending)

    def test_preset_browser_loads_for_this_session_and_returns_one_level(self):
        import chord_presets as presets
        self.open('Sampler', 'Chord presets', 'Factory presets', 'Korg Double', 'Load now')
        self.assertIs(self.p.tool, self.s)
        self.assertEqual(self.s.page.title, 'Sampler')
        self.assertEqual(self.p.b.chords.settings, presets.factory('Korg Double'))
        self.assertFalse(self.s.changes)
        self.assertTrue(self.s.values['chord_double'])
        self.assertFalse(preferences.load()['chord_double'])
        self.assertIsNone(presets.default())

    def test_tempo_steps_live_switch_is_saved_outside_the_project(self):
        b = self.p.b
        before = b.version, b.seq.snapshot(b.tempo)
        self.assertEqual(self.s.values['tempo_steps'], 'Cursor only')
        self.open('Interface', 'Sequencer keys')
        for mode in ('Preview hits', 'Jump playback', 'Cursor only'):
            self.open('Tempo +/-', mode)
            self.assertEqual(b.tempo_steps, mode)
            self.assertEqual(preferences.load()['tempo_steps'], mode)
            self.assertEqual((b.version, b.seq.snapshot(b.tempo)), before)
            self.assertFalse(self.s.restart_pending or self.s.changes)

    def test_piano_layout_is_live_and_preserves_grid_orientation(self):
        self.s.assign('pad_origin', 'Top left')
        self.open('Interface', 'Pad layout', 'Pad layout', 'Piano')
        self.assertEqual(self.p.b.pad_layout, 'Piano')
        self.assertFalse(schema.visible('pad_origin', self.s.values))
        self.assertFalse(self.s.restart_pending)
        saved = preferences.load()
        self.assertEqual((saved['pad_layout'], saved['pad_origin']), ('Piano','Top left'))
        self.open('Pad layout', '4x4')
        self.assertTrue(schema.visible('pad_origin', self.s.values))
        self.assertEqual(self.p.b.pad_origin, 'Top left')

    def test_first_piano_key_is_live_and_saves_separately_from_midi(self):
        root = self.p.b.mapping['root']
        self.open('Interface', 'Pad layout', 'Pad layout', 'Piano', 'Pad 1 note')
        self.send('X','X','X','B')
        self.assertEqual(self.p.b.piano_root, 57)
        self.assertEqual(preferences.load()['piano_start'], 57)
        self.assertEqual(self.p.b.mapping['root'], root)
        self.assertFalse(self.s.restart_pending)
        self.open('Pad layout', '4x4')
        self.assertFalse(schema.visible('piano_start', self.s.values))

    def test_four_by_three_applies_and_saves_from_display(self):
        self.open('Interface', 'Pad layout', 'Pad layout', '4x3')
        self.assertEqual(self.p.b.pad_layout, '4x3')
        self.assertEqual(preferences.load()['pad_layout'], '4x3')
        self.assertEqual(preferences.load()['pad_origin'], 'Bottom left')

    def test_three_across_starts_at_bottom_and_allows_explicit_flip(self):
        self.s.assign('pad_origin', 'Top left')
        self.open('Interface', 'Pad layout', 'Pad layout', '3x4 (3 across)')
        self.assertEqual((self.p.b.pad_layout, self.p.b.pad_origin), ('3x4', 'Bottom left'))
        saved = preferences.load()
        self.assertEqual((saved['pad_layout'], saved['pad_origin']), ('3x4', 'Bottom left'))
        self.open('First pad corner', 'Top left')
        self.assertEqual(preferences.load()['pad_origin'], 'Top left')
        self.assertFalse(self.s.restart_pending)

    def test_master_link_is_optional_and_saved_for_the_next_launch(self):
        self.assertFalse(preferences.read_all()['alsa_link'])
        self.open('Audio', 'Output', 'Link master to device', 'On')
        self.assertTrue(preferences.read_all()['alsa_link'])
        self.assertTrue(self.s.restart_pending)
        self.open('Link master to device', 'Off')
        self.assertFalse(preferences.read_all()['alsa_link'])
        self.assertFalse(self.s.restart_pending)

    def test_channel_choices_save_auto_and_fixed_independently(self):
        self.open('Audio', 'Output', 'Output channels')
        self.assertEqual(list(self.p.detail[1]), ['Auto', 'Stereo', 'Mono', 'Back'])
        self.open('Mono')
        self.assertEqual(preferences.load()['out_channels'], 1)
        self.assertEqual(preferences.load()['in_channels'], 0)
        self.open('Output channels', 'Auto')
        self.assertEqual(preferences.load()['out_channels'], 0)

    def send(self,*keys):
        for key in keys:
            self.p.navigate(key)
            self.p.poll()
            self.assertLessEqual(max(map(len,self.p.display)),16)

    def open(self,*names):
        for name in names:
            self.p.poll()
            title,items,current,hint = self.p.detail
            match = next((i for i,text in enumerate(items) if text.lstrip('* ').startswith(name)),None)
            self.assertIsNotNone(match,(title,items,name))
            self.send(*('Y' * ((match-current) % len(items))),'B')

    def test_shared_key_picker_back_and_apply_on_panel(self):
        import calculator
        self.open('MIDI & Controllers', 'USB HID', 'Shared keymap', 'Performance keys',
                  'Number pad', 'KP 1', 'Navigation')
        self.send('Y', 'A', 'A')
        self.assertEqual(self.s.page.title, 'Number pad')
        self.assertEqual(self.s.values[calculator.field('1')], 'Page pad 1')
        self.open('KP 1', 'Navigation', 'Navigate Right')
        self.assertEqual(self.s.page.title, 'Number pad')
        self.assertEqual(preferences.load()[calculator.field('1')], 'Navigate Right')
        self.assertEqual(self.p.controls.keymap['1'], 'Navigate Right')
        self.assertEqual(self.p.controls.keymap['Row 1'], 'Page pad 1')
        self.assertFalse(self.s.restart_pending)

    def test_remove_duplicates_keeps_selected_keys_and_applies_once(self):
        import calculator
        self.s.assign(calculator.field('Key A'),'Play slot 1')
        self.open('MIDI & Controllers','USB HID','Shared keymap','Remove duplicates')
        self.open('One per action','Escape','Keep Backspace')
        self.send('A')
        self.assertEqual(preferences.load()[calculator.field('F1')],'Play slot 1')
        self.open('Remove duplicates','One per action','Escape','Keep Backspace')
        self.open('Unassign','Unassign')
        self.assertEqual(self.s.page.title, 'Shared keymap')
        v = preferences.load()
        for key in ('Escape','F1','Row 1'):
            self.assertEqual(v[calculator.field(key)], 'Disabled')
            self.assertEqual(self.p.controls.keymap[key], 'Disabled')
        self.assertEqual(v[calculator.field('Backspace')], 'Escape')
        self.assertEqual(v[calculator.field('Key A')], 'Play slot 1')

    def test_learn_by_action_panel_cancel_timeout_and_replace(self):
        import calculator
        import controllers
        from pad_navigation import Router
        hub = controllers.Hub(self.p.controls, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {}, headless=True)
        device = controllers.profile('usb', True)
        self.open('MIDI & Controllers', 'USB HID', 'Shared keymap', 'Learn by action', 'Navigate Left')
        self.assertTrue(self.p.learning_key)
        self.assertEqual(self.p.display[1], 'Navigate Left')
        self.send('A')
        self.assertFalse(self.p.learning_key)
        self.send('B')
        self.s.learn_deadline = 0
        self.p.poll()
        self.assertEqual(self.s.page.title, 'No key received')
        self.assertFalse(self.p.learning_key)
        self.send('A', 'B')
        count = self.p.b.trigger_count
        router.handle(('4', device, 'pad:usb'), 1)
        router.handle((calculator.KeyUp('4'), device, 'pad:usb'), 1.1)
        self.assertEqual(self.s.kind, 'confirm')
        self.assertEqual(self.p.b.trigger_count, count)
        self.send('B')  # Cancel by default.
        self.assertEqual(preferences.load()['keypad_4'], 'Page pad 4')
        self.assertFalse(self.s.restart_pending)
        self.send('B')
        router.handle(('4', device, 'pad:usb'), 2)
        self.open('Replace')
        self.assertEqual(preferences.load()['keypad_4'], 'Navigate Left')
        self.assertEqual(self.s.page.title, 'Learn by action')
        self.assertEqual(self.p.display, ('Navigate Left', '[KP 4]'))
        self.assertEqual(self.p.controls.keymap['4'], 'Navigate Left')
        self.assertEqual(self.p.controls.keymap['Left'], 'Disabled')
        self.assertEqual(preferences.load()[calculator.field('Left')], 'Disabled')
        self.send('B')
        self.s.capture_key('Key Q')
        self.p.poll()
        self.assertEqual(self.p.controls.keymap['4'], 'Disabled')
        self.assertEqual(self.p.controls.keymap['Key Q'], 'Navigate Left')
        self.assertEqual(self.p.display, ('Navigate Left', '[Key Q]'))
        self.assertFalse(self.s.restart_pending)
        self.assertFalse(self.s.changes)

    def test_piano_size_is_live_and_sets_both_keyboard_learners(self):
        import keypad_config
        self.s.assign('pad_layout', 'Piano')
        self.open('Interface', 'Pad layout', 'Sample slots')
        self.assertEqual(self.p.detail[1], ('Auto', '19', '25', '32', '37', 'Back'))
        self.send('Y', 'Y', 'Y', 'Y', 'B')
        self.assertEqual((self.p.b.pad_slots, self.p.b.slot_count), (37, 37))
        self.assertFalse(self.s.restart_pending)
        learner = keypad_config.SlotLearner(preferences.load())
        self.assertEqual(len(learner.keys), 37)
        self.assertEqual(learner.notes[-1], 'C7')
        self.send('A', 'A')
        self.open('MIDI & Controllers', 'USB HID', 'Map keyboard', 'Quick setup')
        self.assertIn('[x] Slots 1-37', self.p.detail[1])

    def test_device_capture_shows_the_target_and_rotated_pause_key_without_menu_hints(self):
        import time
        import panel_view
        from test_keyboard_setup import keyboard
        self.p.b.launch_settings = {'pirate_buttons': True}
        self.p.options['screen_rotate'] = 180
        self.open('MIDI & Controllers', 'USB HID', 'Map keyboard', 'Quick setup', 'Start 16 keys')
        first = panel_view.snapshot(self.p, time.monotonic())
        self.assertEqual(first.key_prompt.progress, '1/16')
        self.assertEqual(first.key_prompt.controls, 'Panel X to pause')
        self.assertFalse(first.buttons)
        self.s.capture_key('Key Q', keyboard())
        self.p.poll()
        second = panel_view.snapshot(self.p, time.monotonic())
        self.assertEqual((second.key_prompt.action, second.key_prompt.last_key),
                         ('Play slot 2', 'Key Q'))
        self.send('B')
        self.assertEqual(self.s.page.title, 'Paused')
        self.assertIsNone(panel_view.snapshot(self.p, time.monotonic()).key_prompt)
        self.send('A')
        self.assertEqual(self.s.key_prompt, second.key_prompt)
        self.assertFalse(self.p.b.trigger_count)
        self.assertFalse(preferences.load()['keyboard_maps'])

    def test_slot_wizard_panel_learns_without_playing_and_updates_live_once(self):
        import calculator
        import controllers
        from pad_navigation import Router
        self.s.assign('pad_layout', 'Piano')
        self.open('MIDI & Controllers', 'USB HID', 'Shared keymap', 'Learn all sample slots')
        hub = controllers.Hub(self.p.controls, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {}, headless=True)
        device = controllers.profile('usb', True)
        count = self.p.b.trigger_count
        keys = [f'Key {ch}' for ch in 'ABCDEFGHIJKLMNOPQRS']
        with patch.object(self.s.autosave, 'commit', wraps=self.s.autosave.commit) as save:
            for i, key in enumerate(keys):
                self.assertTrue(self.p.learning_key)
                self.assertEqual(self.p.display[0], self.s.learn_action.title)
                self.assertIn(f'Slot {i+1:02}/19', self.p.display[0])
                router.handle((key, device, 'pad:usb'), i)
                router.handle((calculator.KeyUp(key), device, 'pad:usb'), i+.01)
                self.p.poll()
            self.assertFalse(self.p.learning_key)
            self.assertEqual(self.p.b.trigger_count, count)
            save.assert_not_called()
            self.open('Apply 19')
            save.assert_called_once()
        self.assertEqual(self.s.page.title, 'Shared keymap')
        self.assertFalse(self.s.restart_pending)
        self.assertFalse(self.s.changes)
        for i, key in enumerate(keys, 1):
            self.assertEqual(self.p.controls.keymap[key], f'Play slot {i}')
            self.assertEqual(preferences.load()[calculator.field(key)], f'Play slot {i}')

    def test_slot_wizard_panel_timeout_resume_duplicate_and_discard(self):
        self.open('MIDI & Controllers', 'USB HID', 'Shared keymap', 'Learn all sample slots')
        before = self.s.values.copy()
        self.s.capture_key('1')
        self.s.capture_key('1')
        self.p.poll()
        self.assertIn('Slot 02/16', self.p.display[0])
        self.assertIn('used on 01', self.p.display[1])
        self.s.learn_deadline = 0
        self.p.poll()
        self.assertFalse(self.p.learning_key)
        self.open('Continue')
        self.assertTrue(self.p.learning_key)
        self.send('B')
        self.open('Skip this slot')
        self.s.capture_key('2')
        self.send('B')
        self.open('Review now', '01  ')
        self.s.capture_key('3')
        self.open('Cancel setup')
        self.assertEqual(self.s.page.title, 'Shared keymap')
        self.assertEqual(self.s.values, before)
        self.assertFalse(self.s.changes)

    def test_save_and_restore_numpad_maps_on_four_buttons(self):
        import calculator
        import numpad_maps
        key = calculator.field('+')
        direction = calculator.field('7')
        self.open('MIDI & Controllers', 'USB HID', 'Shared keymap', 'Save keymap')
        self.send('A')
        self.assertEqual(numpad_maps.names(), [])
        self.open('Save keymap', 'Save as Map 1')
        self.assertEqual(numpad_maps.names(), ['Map 1'])
        self.send('A')
        self.s.assign(key, 'Navigate Up')
        self.s.assign(direction, 'Navigate Right')
        self.open('Saved keymaps','Map 1','Load','Cancel')
        self.assertEqual(preferences.load()[key], 'Navigate Up')
        self.open('Load','Load')
        saved = preferences.load()
        self.assertEqual(saved[key], calculator.DEFAULTS['+'])
        self.assertEqual(saved[direction], calculator.DEFAULTS['7'])
        self.assertFalse(self.s.changes)
        self.send('A')
        self.open('Map 1','Delete','Cancel')
        self.assertEqual(numpad_maps.names(), ['Map 1'])
        self.open('Delete','Delete')
        self.assertFalse(numpad_maps.names())
        self.assertEqual(preferences.load(), saved)

    def test_named_keymap_load_autosaves_and_applies_bindings_live(self):
        import numpad_maps
        import calculator
        self.open('MIDI & Controllers', 'USB HID', 'Shared keymap', 'Save keymap', 'Enter name', 'Letters a-z', 'a')
        self.send('A')
        self.open('Apply text')
        self.assertEqual(numpad_maps.names(), ['a'])
        self.send('A')
        keys = {calculator.field('-'): 'Undo', calculator.field('7'): 'Navigate Left'}
        numpad_maps.save('Kit', self.s.values | keys)
        self.open('Saved keymaps', 'Kit', 'Load', 'Load')
        self.assertFalse(self.s.restart_pending)
        self.assertEqual(self.p.controls.keymap['-'], 'Undo')
        self.assertEqual(self.p.controls.keymap['7'], 'Navigate Left')
        self.assertFalse(self.s.changes)
        saved = preferences.load()
        self.assertEqual({k:saved[k] for k in keys}, keys)
        self.send('A')
        self.open('a', 'Replace', 'Replace')
        self.assertFalse(numpad_maps.differences('a', self.s.values))

    def test_pirate_button_mode_and_gestures_share_one_editor_and_return_to_parent(self):
        self.open('Hardware', 'Buttons and GPIO', 'Pirate mappings')
        self.assertTrue(self.p.detail[1][0].startswith('Pirate buttons'))
        self.open('Pirate buttons', 'legacy', 'Enable double tap', 'Off')
        self.assertEqual(self.s.values['pirate_buttons'], 'legacy')
        self.assertFalse(preferences.load()['hat_double_tap'])
        self.send('A')
        self.assertEqual(self.s.page.title, 'Buttons and GPIO')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Pirate mappings')
        self.send('A')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Buttons and GPIO')
        self.open('Pirate mappings')
        self.assertIn('legacy', self.p.detail[1][0])
        self.assertFalse(self.s.values['pirate_audio'])
        self.assertEqual(preferences.load()['pirate_buttons'], 'legacy')
        self.assertFalse(self.s.changes)

    def test_hardware_display_editors_keep_their_parent_selection_and_autosave(self):
        self.open('Hardware','External hardware','LCD display','Pirate Audio Speaker LCD','On')
        self.assertTrue(preferences.read_all()['pirate_audio'])
        self.assertIn('Pirate rotation', str(self.p.detail[1]))
        self.assertNotIn('Pirate buttons', str(self.p.detail[1]))
        self.send('A')
        self.open('RGB matrix')
        self.assertIn('RGB mode', str(self.p.detail[1]))
        self.assertNotIn('RGB rotation', str(self.p.detail[1]))
        self.open('CrowPi2 RGB matrix','On','RGB rotation','90')
        self.assertEqual(preferences.read_all()['rgb_rotation'],90)
        self.send('A')
        self.assertEqual(self.s.page.title, 'External hardware')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'RGB matrix')
        self.send('A')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'External hardware')

    def test_display_preferences_take_effect_without_a_restart(self):
        p = self.p
        self.open('Hardware', 'External hardware', 'Display power', 'Brightness')
        self.send('Y', 'A')
        self.assertEqual(p.light, 99)
        self.send('A')
        self.open('Screen pages', 'Default page', 'Waveform')
        self.assertEqual((p.base, p.page), ('Waveform', 'Waveform'))
        self.open('Page lock', 'On')
        self.open('Follow activity', 'Off')
        self.assertTrue(p.locked)
        self.assertFalse(p.options['auto_screen'])
        self.assertFalse(self.s.restart_pending)
        p.turn(1)
        self.s.assign('screen_dim', 20)
        self.assertEqual(p.base, 'Mixer')
        self.s.assign('page_mixer', 0)
        self.assertNotIn('Mixer', p.pages)
        self.assertEqual(p.base, 'Waveform')
        saved = preferences.read_all()
        self.assertEqual((saved['screen_light'], saved['first_screen'], saved['lock_screen']),
                         (99, 'Waveform', True))

    def test_activity_updates_while_browsing_and_midi_returns_to_same_row(self):
        p, b = self.p, self.p.b
        self.open('MIDI & Controllers', 'MIDI activity')
        self.assertIn('No notes yet', p.detail[1])
        b.midi(SimpleNamespace(type='note_on', channel=2, note=51, velocity=100), 'USB keys')
        p.tool.next_check = 0
        p.poll()
        self.assertEqual(p.detail[1], ('Last note 51', f"Pad 1 note {b.mapping['play']}",
                                      f"Loop 1 note {b.mapping['loop']}", 'Channel 3', 'USB keys', 'Back'))
        for direction in ('down', 'left'):
            for value in (127, 0):
                b.midi(SimpleNamespace(type='control_change', channel=0,
                                       control=b.mapping[direction], value=value))
            b.poll_navigation(p)
            p.poll()
            if direction == 'down':
                self.assertEqual(p.detail[2], 1)
        self.assertIs(p.tool, self.s)
        self.assertEqual(p.detail[1][p.detail[2]], 'MIDI activity')

    def test_recovery_and_confirm_back_return_to_system(self):
        self.open('System', 'Startup & recovery')
        self.assertIn('Device checks', self.p.detail[1])
        self.assertNotIn('All settings', self.p.detail[1])
        self.send('A')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Startup & recovery')
        with patch('subprocess.run') as run:
            self.open('Shut down Pi')
            self.assertEqual(self.p.detail[:2], ('Power off Pi?', ('Cancel', 'Power off')))
            self.send('A')
            run.assert_not_called()
        self.assertIs(self.p.tool, self.s)
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Shut down Pi')

    def test_split_settings_on_display_apply_live_and_exclude_the_other_channel(self):
        b = self.p.b
        self.open('MIDI & Controllers', 'Keyboard/Pad Channel split')
        self.assertFalse(any('Pad channel' in item for item in self.p.detail[1]))
        self.open('Enable split', 'On', 'Pad channel', '3', 'Keyboard channel')
        self.assertNotIn('3', self.p.detail[1])
        self.open('1')
        self.assertTrue(b.channel_split)
        self.assertEqual((b.pad_channel, b.keyboard_channel), (3, 1))
        self.assertEqual(preferences.load()['keyboard_channel'], 1)
        self.assertFalse(self.s.restart_pending)
        self.send('A')
        self.open('MIDI activity')
        self.assertIn('Pads ch3', self.p.detail[1])
        self.assertIn('Keys ch1', self.p.detail[1])

    def test_new_bank_from_settings_cancel_then_create(self):
        b, p = self.p.b, self.p
        source = b.project
        self.open('Storage', 'New project')
        self.send('A')
        self.assertIs(p.tool, self.s)
        self.assertEqual(b.project, source)
        self.assertFalse(source.exists())
        self.s.assign('block', 512)
        self.open('New project', 'Create and open')
        self.assertEqual(b.project, self.root/'Project 01.zip')
        self.assertTrue(b.project.is_file())
        self.assertEqual(b.lengths, [0]*16)
        self.assertFalse(p.modal or p.parents)
        self.assertEqual(p.page, 'Pads')
        self.assertFalse(self.s.autosave.offer_restart)

    def test_next_bank_closes_storage_and_settings(self):
        import storage
        b, p = self.p.b, self.p
        other = b.project.with_name('test.zip')
        storage.save(b, b.sample_rate, other)
        p.select_page('Waveform')
        self.s.assign('block', 512)
        self.assertTrue(self.s.autosave.offer_restart)
        self.open('Storage', 'Next project')
        self.assertFalse(self.s.autosave.offer_restart)
        self.assertIn('block', b.restart_settings)
        self.assertEqual(b.project, other)
        self.assertFalse(p.modal or p.parents or p.detail)
        self.assertIsNone(p.tool)
        self.assertEqual(p.page, 'Pads')

    def test_bank_save_requires_confirmation_and_preserves_settings_cursor(self):
        b = self.p.b
        b.version += 1
        self.open('Storage', 'Save project')
        self.assertEqual(self.p.detail[0], 'Save project?')
        self.send('A')
        self.assertFalse(b.project.exists())
        self.send('B', 'Y', 'B')
        self.assertTrue(b.project.is_file())
        self.assertEqual(b.saved_version, b.version)
        self.assertIs(self.p.tool, self.s)
        self.assertEqual(self.s.page.title, 'Storage')

    @patch('bluetooth_audio.PairSession')
    def test_pairing_keeps_the_bluetooth_menu_as_parent(self, pair):
        pair.return_value.screen = ('Waiting', 'A Back')
        pair.return_value.is_alive.return_value = False
        self.open('Connectivity', 'Pair phone')
        pair.return_value.start.assert_called_once()
        self.assertEqual(self.p.detail[1][0], 'Waiting')
        self.send('A')
        pair.return_value.stop.assert_called_once()
        self.assertIs(self.p.tool, self.s)
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Pair phone')

    @patch('bluetooth_power.enabled', return_value=True)
    def test_bluetooth_input_shortcut_only_changes_session(self, enabled):
        from input_router import Inputs
        b = self.p.b
        b.inputs = Inputs(b, 128, 'Mic', Mock(), lambda bt: Mock(active=True))
        b.inputs.mic = object()
        self.open('Connectivity', 'Use Bluetooth input')
        self.assertEqual(b.inputs.mode, 'Bluetooth')
        self.assertTrue(self.s.values['bluetooth_audio'])
        self.assertIs(self.p.controls.virtual, b.inputs.virtual)
        self.s.assign('gain', 110)
        self.assertFalse(self.s.changes)
        self.assertFalse(preferences.read_all()['bluetooth_audio'])
        self.assertEqual(b.inputs.mode, 'Bluetooth')

    def test_schema_reaches_each_saved_setting(self):
        seen = set(schema.INPUT_KEYS)
        for group, pages in schema.leaf_groups(schema.MENU):
            if group == 'System':
                continue
            path = group.split(' > ')
            self.open(*path)
            for page in pages:
                if page.action == 'Controllers':
                    self.open('MIDI profiles')
                    seen.add('midi_devices')
                elif page.title == 'USB HID':
                    self.open('USB HID','Input options','More numpads')
                    seen.add('extra_pads')
                    self.send('A','A')
                    seen.update(k for p in schema.CALCULATOR for k in p.all_keys)
                elif page.keys:
                    self.open(page.title)
                    seen.update(page.keys)
                else:
                    continue
                self.send('A')
            self.send(*('A' * len(path)))
        self.assertLessEqual(set(preferences.FIELDS),seen)

    def test_pad_chord_shortcut_and_pirate_buttons(self):
        p = self.p
        self.send('A','A')
        p.group = tuple(p.groups).index('Pad')
        self.send('B')
        self.open('Key Mode', 'Chords', 'Enable chords', 'On')
        self.assertTrue(p.b.chords.enabled)
        self.send('A')
        self.assertIsNone(p.tool)
        self.assertEqual((p.category, p.key), ('Pad', 'chord_settings'))
        self.assertEqual(p.value(p.key), 'Korg')
        self.send('A', 'A')
        p.action('Next chord preset')
        self.assertEqual(p.b.chords.preset, 'Keys')
        p.action('Chord generator')
        self.assertFalse(p.b.chords.enabled)
        self.assertTrue(preferences.load()['chord_enabled'])

    def test_record_menu_shortcut_shares_recording_defaults_and_returns_once(self):
        p = self.p
        self.send('A','A')
        p.group = tuple(p.groups).index('Record')
        self.send('B')
        self.open('Take options', 'Record defaults')
        self.assertIsInstance(p.tool, Settings)
        self.assertEqual(p.tool.page.title, 'Recording')
        self.open('Normalize', 'On')
        self.assertTrue(p.b.normalize)
        self.assertTrue(preferences.read_all()['normalize'])
        self.send('A')
        self.assertIsNone(p.tool)
        self.assertEqual((p.category, p.key), ('Record', 'record_settings'))

    def test_recording_exports_use_shared_library_toggle(self):
        b = self.p.b
        self.addCleanup(b.close_library)
        self.open('Storage', 'Sample library', 'Auto-save recordings', 'On')
        self.assertIsNotNone(b.library_writer)
        self.assertFalse(self.s.changes)
        self.assertIs(self.p.tool, self.s)
        self.assertFalse(self.p.restart_request)
        self.assertTrue(b.sample_autosave)
        self.assertTrue(preferences.read_all()['sample_autosave'])
        self.assertFalse(preferences.read_all()['autosave'])

    def test_volume_save_does_not_promote_live_overrides(self):
        audio_settings.save('defaults.json', '{"later":42}')
        self.open('Audio','Output','Sampi master')
        self.send('X')
        self.assertEqual(self.p.gain.level,75)
        self.assertFalse((self.root/'volume').exists())
        self.send('B')
        self.assertIs(self.p.tool,self.s)
        self.assertEqual(self.s.kind, 'fields')
        self.assertIn('Saved', self.p.detail[-1])
        self.assertEqual(self.p.gain.level,76)
        self.assertEqual(preferences.read_all()['volume'],76)
        self.assertEqual(json.loads((self.root/'defaults.json').read_text())['later'],42)
        self.assertEqual(preferences.read_all()['trim_db'],-42)

    def test_shared_accent_applies_without_restart(self):
        self.open('Hardware', 'External hardware', 'Display options', 'Screen accent', 'Pink')
        self.assertFalse(self.s.changes)
        self.assertEqual(self.s.page.title, 'Display options')
        self.assertFalse(self.p.restart_request)
        self.assertEqual(self.p.options['screen_theme'], 'Pink')
        self.assertEqual(preferences.read_all()['screen_theme'], 'Pink')

    def test_screen_font_switch_saves_live_without_touching_project_or_page(self):
        panel = self.p
        version, base = panel.b.version, panel.base
        self.assertEqual(panel.options['screen_font'], 'Large')
        self.open('Hardware', 'External hardware', 'Display options')
        for size in ('Compact', 'Large'):
            self.open('Font size', size)
            self.assertEqual(self.s.page.title, 'Display options')
            self.assertEqual(panel.options['screen_font'], size)
            self.assertEqual(preferences.load()['screen_font'], size)
            self.assertEqual((panel.b.version, panel.base), (version, base))
            self.assertFalse(self.s.changes or self.s.restart_pending)

    def test_midi_close_after_live_edit_needs_no_save(self):
        self.open('Hardware','External hardware','Display options','Color theme','mono')
        self.p.midi_menu(False)
        self.assertIsNone(self.p.tool)
        self.assertEqual(preferences.read_all()['theme'], 'mono')

    def test_direct_menu_close_keeps_value_and_second_close_defers_restart(self):
        self.open('Audio', 'Output', 'Output channels')
        self.send('Y')
        self.p.midi_menu(False)
        self.assertEqual(preferences.read_all()['out_channels'], 2)
        self.assertEqual(self.s.page.title, 'Restart Sampi?')
        self.p.midi_menu(False)
        self.assertIsNone(self.p.tool)
        self.assertFalse(self.p.modal)
        self.assertIsNone(self.p.take_restart())

    def test_back_dismisses_restart_across_visits_but_asks_for_new_launch_edits(self):
        p = self.p
        self.s.assign('block', 512)
        self.send('A', 'Y', 'A')  # Back, even when Restart now is highlighted.
        self.assertIsNone(p.tool)
        self.assertIsNone(p.take_restart())
        self.assertEqual(preferences.read_all()['block'], 512)
        for _ in range(3):
            self.send('B', 'A')
            self.assertEqual((p.category, p.key), ('Settings', 'all_settings'))
        self.send('B')
        p.tool.assign('gain', 110)
        self.send('A')
        self.assertEqual((p.category, p.key), ('Settings', 'all_settings'))
        self.assertEqual(p.b.input_gain, 110)
        self.send('B')
        p.tool.assign('block', 1024)
        self.send('A')
        self.assertEqual(p.detail[0], 'Restart Sampi?')
        self.open('Later')
        self.send('B', 'A')
        self.assertEqual((p.category, p.key), ('Settings', 'all_settings'))
        self.assertIsNone(p.take_restart())
        self.assertFalse(p.b.project.exists())
        self.assertEqual(preferences.read_all()['block'], 1024)

    def test_manual_restart_back_returns_to_system_and_does_not_prompt_on_exit(self):
        p = self.p
        self.s.assign('block', 512)
        self.open('System', 'Restart Sampi')
        self.open('Back')
        self.assertEqual(p.detail[0], 'System')
        self.assertEqual(p.detail[1][p.detail[2]], 'Restart Sampi')
        self.send('A', 'A')
        self.assertEqual((p.category, p.key), ('Settings', 'all_settings'))
        self.assertIsNone(p.take_restart())
        self.send('B')
        self.open('System', 'Restart Sampi', 'Restart now')
        self.assertEqual(p.take_restart().changed, {'block'})

    def test_system_restart_without_edits_and_usb_back(self):
        import usb_audio_reset as usb
        self.open('System', 'Restart Sampi')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Cancel')
        with patch.object(usb, 'cards', return_value=[]), patch.object(usb, 'reset') as reset:
            self.open('Reset USB')
            self.finish_work()
            self.assertEqual(self.s.page.title, 'No USB audio')
            self.open('Refresh')
            self.finish_work()
            self.send('A', 'A')
            self.assertEqual(self.s.page.title, 'System')
            self.assertIsNone(self.p.take_restart())
            self.open('Restart Sampi', 'Restart now')
            request = self.p.take_restart()
            self.assertEqual(request.changed, frozenset())
            self.assertEqual(request.project, self.p.b.project)
            self.assertIsNone(request.usb_card)
            reset.assert_not_called()
        self.assertIsNone(self.p.take_restart())

    def test_system_usb_restart_card_selection_cancel_save_and_recheck(self):
        import usb_audio_reset as usb
        card = usb.Card(2, 'Adapter', '1-1.2', '001/005', '1111:2222', '', (0,), (), 'Sampi')
        other = usb.Card(1, 'Adapter', '1-1.1', '001/004', '1111:2222', '', (0,), (), 'Idle')
        self.s.assign('block', 512)
        self.p.b.version += 1
        with patch.object(usb, 'cards', return_value=[other, card]) as scan, \
                patch.object(usb, 'reset_command'), patch.object(usb, 'reset') as reset:
            self.open('System', 'Restart Sampi', 'Reset USB')
            self.finish_work()
            self.assertTrue(self.p.detail[1][0].startswith(card.port))
            self.open(card.port)
            self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Cancel')
            self.open('Cancel')
            self.assertIsNone(self.p.take_restart())
            self.assertFalse(self.p.b.project.exists())
            self.open(card.port)
            scan.return_value = [other]
            self.open('Save + reset')
            self.finish_work()
            self.assertIn('changed', ' '.join(self.p.detail[1]))
            self.assertFalse(self.p.b.project.exists())
            self.assertIsNone(self.p.take_restart())
            scan.return_value = [other, card]
            self.send('A')
            self.open(card.port, 'Save + reset')
            self.finish_work()
            request = self.p.take_restart()
            self.assertTrue(self.p.b.project.exists())
            self.assertEqual(request.changed, {'block'})
            self.assertEqual(request.usb_card, card)
            self.assertTrue(request.unattended_usb)
            reset.assert_not_called()

    def test_system_restart_rejects_recording_and_changes_during_prompt(self):
        self.open('System', 'Restart Sampi')
        self.p.b.seq.overdub = True
        with patch('usb_audio_reset.cards') as scan:
            self.open('Reset USB')
            scan.assert_not_called()
        self.assertEqual(self.s.page.title, 'Check settings')
        self.p.b.seq.overdub = False
        self.p.b.version += 1
        self.send('A')
        self.open('Restart now')
        self.assertIn('Project changed', ' '.join(self.p.detail[1]))
        self.assertIsNone(self.p.take_restart())
        self.assertFalse(self.p.b.project.exists())

    def test_cancel_from_recovery_does_not_prompt_again_in_settings(self):
        self.s.assign('block', 512)
        self.open('System', 'Startup & recovery', 'Restart Sampi', 'Cancel')
        self.send('A', 'A', 'A')
        self.assertEqual((self.p.category, self.p.key), ('Settings', 'all_settings'))
        self.assertIsNone(self.p.take_restart())

    def test_dismissed_restart_remains_available_after_direct_midi_close(self):
        self.s.assign('block', 512)
        self.p.midi_menu(False)
        self.p.midi_menu(False)
        self.assertFalse(self.p.modal)
        self.p.enter()
        self.p.group = tuple(self.p.groups).index('Settings')
        self.open('Settings', 'All settings')
        self.assertIn('Restart Sampi', self.p.detail[1])
        self.p.midi_menu(False)
        self.assertFalse(self.p.modal)
        self.assertIsNone(self.p.take_restart())

    def test_restart_passes_only_after_confirmation(self):
        self.p.b.version += 1
        self.open('Performance','Profile and limits','Buffer frames','512')
        self.assertEqual(preferences.read_all()['block'],512)
        self.assertFalse(self.p.b.project.exists())
        self.send('A','A','A')
        self.assertFalse(self.p.restart_request)
        self.assertFalse(self.p.repeat_allowed())
        self.open('Save project + restart')
        self.assertTrue(self.p.b.project.is_file())
        self.assertEqual(self.p.take_restart().changed,{'block'})
        self.assertIsNone(self.p.take_restart())

    def test_deferred_restart_and_live_changes_can_be_combined(self):
        self.p.b.launch_settings = {'block':256}
        self.s.assign('block',512)
        self.s.assign('block',1024)
        self.s.assign('gain',150)
        self.assertEqual(self.p.b.input_gain,150)
        self.assertFalse(self.p.restart_request)
        self.p.midi_menu(False)
        self.assertEqual(self.s.page.title, 'Restart Sampi?')
        self.open('Later')
        self.assertIsNone(self.p.tool)
        self.assertEqual(preferences.read_all()['block'],1024)
        self.s = Settings(self.p)
        self.addCleanup(self.s.close)
        self.assertEqual(self.s.values['block'],1024)
        self.s.assign('block',256)
        self.assertFalse(self.s.restart_pending)
        self.assertEqual(self.s.leave(), '')

    def test_check_new_capacity_against_the_saved_startup_bank(self):
        from bank import Bank
        import storage
        path = self.root/'long-takes.zip'
        other = Bank(36000,128,12000)
        other.lengths[0] = 36000
        other.audio[0,0] = 10
        storage.save(other,12000,path)
        self.s.assign('seconds',4)
        self.s.assign('project',str(path))
        with self.assertRaisesRegex(ValueError,'too short'):
            self.s.assign('seconds',2)
        self.assertEqual(preferences.read_all()['seconds'],4)
        self.assertEqual(preferences.read_all()['project'],str(path))
        self.assertEqual(self.p.b.project,self.root/'sounds.zip')
        self.assertFalse(self.p.b.project.exists())

    def test_failed_edit_can_retry_without_repeating_other_saves(self):
        self.s.assign('gate_ms',750)
        with patch.object(preferences,'save',side_effect=OSError('no space')):
            self.open('Audio','Output','Sampi master')
            self.send('X','B')
        self.assertEqual(self.s.changes,['volume'])
        self.assertEqual(self.p.gain.level,75)
        self.send('A','A','A')
        self.open('Unsaved','Retry save')
        self.assertEqual(self.p.gain.level,76)
        self.assertEqual(preferences.read_all()['volume'],76)
        self.assertEqual(preferences.read_all()['gate_ms'],750)
        self.assertFalse(self.s.changes)
        self.assertIs(self.p.tool,self.s)

    def test_changed_bank_after_confirmation(self):
        self.s.assign('block',512)
        self.open('Restart Sampi')
        self.p.b.version += 1
        self.open('Restart now')
        self.assertIsNone(self.p.take_restart())
        self.assertFalse(self.p.b.project.exists())
        self.assertEqual(self.s.page.title,'Check settings')
        self.assertEqual(preferences.read_all()['block'],512)

    def test_mix_writer_blocks_restart_but_unrelated_volume_does_not(self):
        self.s.assign('voices',2)
        self.p.b.mix_writer = Mock(active=True)
        self.open('Restart Sampi','Restart now')
        self.assertEqual(self.s.page.title,'Check settings')
        self.p.b.mix_writer.active = False
        self.send('A')
        audio_settings.save('volume',43)
        self.open('Restart now')
        self.assertEqual(self.p.take_restart().changed, {'voices'})
        self.assertEqual(preferences.read_all()['volume'],43)

    def test_same_launch_setting_changed_elsewhere_back_leaves_restart_prompt(self):
        self.s.assign('block', 512)
        audio_settings.save('block', 1024)
        self.send('A')
        self.open('Restart now')
        self.assertEqual(self.s.page.title, 'Check settings')
        self.assertIn('Buffer frames', ' '.join(self.p.detail[1]))
        self.send('A')
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Later')
        self.send('A')
        self.assertIsNone(self.p.tool)
        self.assertIsNone(self.p.take_restart())
        self.send('A')
        self.assertTrue(self.p.at_root)
        self.send('A')
        self.assertFalse(self.p.modal)
        self.assertEqual(preferences.read_all()['block'], 1024)
        self.assertFalse(self.p.b.project.exists())

    def test_back_saves_number_choice_and_knob_with_no_extra_writes(self):
        with patch.object(preferences, 'save', wraps=preferences.save) as save:
            self.open('Audio', 'Output', 'Sampi master')
            self.send('X', 'A')
            self.assertEqual((self.p.gain.level, preferences.read_all()['volume']), (76, 76))
            self.open('Sampi master')
            self.p.menu_knob(127)
            self.send('A')
            self.assertEqual((self.p.gain.level, preferences.read_all()['volume']), (100, 100))
            self.open('Output channels')
            self.send('Y', 'Y', 'Y')  # Auto -> Stereo -> Mono -> Back
            self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Back')
            self.send('B')
            self.assertEqual(self.s.page.title, 'Output')
            self.assertEqual(preferences.read_all()['out_channels'], 1)
            self.open('Output channels')
            self.send('X', 'Y', 'A')  # Returned to the existing value.
            self.send('A', 'A', 'A')
            self.assertEqual(self.s.page.title, 'Restart Sampi?')
            self.send('A')
            self.assertIsNone(self.p.tool)
            self.assertIsNone(self.p.take_restart())
            self.assertEqual(save.call_count, 3)
        self.assertFalse(self.p.b.project.exists())

    def test_back_on_changed_radio_or_cc_still_requires_explicit_confirmation(self):
        with patch('bluetooth_power.set_radio') as radio, patch.object(preferences,'save') as save:
            self.s.edit('bluetooth_enabled')
            self.send('X','A')
            self.assertEqual(self.s.page.title,'All Bluetooth')
            self.send('A')
            self.assertTrue(self.s.values['bluetooth_enabled'])
            self.s.edit('midi_strip_right')
            self.send('Y','A')
            self.assertEqual(self.s.kind,'confirm')
            self.send('A')
            self.assertEqual(self.s.values['midi_strip_right'], 91)
            radio.assert_not_called()
            save.assert_not_called()

    def test_unrelated_save_retains_external_defaults_and_detects_later_conflict(self):
        other = preferences.read_all()
        preferences.save(dict(other, normalize=True), other)
        self.s.assign('gate_ms', 750)
        self.assertTrue(preferences.read_all()['normalize'])
        self.assertEqual(preferences.read_all()['gate_ms'], 750)
        audio_settings.save('volume', 43)
        self.s.assign('gate_ms', 800)
        with self.assertRaisesRegex(ValueError,'changed elsewhere'):
            self.s.assign('volume', 76)
        self.assertEqual(preferences.read_all()['volume'], 43)
        self.assertEqual(preferences.read_all()['gate_ms'], 800)

    def test_external_change_does_not_get_overwritten(self):
        self.open('Audio','Output','Sampi master')
        audio_settings.save('volume',43)
        self.send('X','B')
        self.assertEqual(self.s.page.title,'Check settings')
        self.assertEqual(self.p.gain.level,75)
        self.assertEqual(preferences.read_all()['volume'],43)
        self.p.midi_menu(False)
        self.open('Discard unsaved')
        self.assertIsNone(self.p.tool)
        self.assertEqual(preferences.read_all()['volume'],43)

    def test_invalid_pair_saves_together_after_correction(self):
        self.open('MIDI & Controllers','MIDI input','MIDI input','named')
        self.assertEqual(self.s.page.title,'Check settings')
        self.assertEqual(preferences.read_all()['route'],'default')
        self.send('A')
        self.s.assign('port','Keys')
        self.assertEqual(preferences.read_all()['route'],'named')
        self.assertEqual(preferences.read_all()['port'],'Keys')
        self.assertFalse(self.s.changes)

    def test_cc_swap_confirmation_and_profiles(self):
        self.s.assign('midi_strip_right',90)
        self.assertEqual(self.s.kind,'confirm')
        self.send('A')
        self.assertFalse(self.s.changes)
        self.s.assign('midi_strip_right',90)
        self.open('Swap CCs')
        self.assertEqual(self.s.values['midi_strip_left'],91)
        self.assertEqual(self.s.values['midi_strip_right'],90)
        self.open('MIDI & Controllers','MIDI profiles')
        self.s.open_profile('Piano 10:1')
        self.open('Role','Controls only')
        self.open('Map','First play note')
        self.send('Y','B')
        profile = self.s.values['midi_devices']['Piano port 1']
        self.assertEqual(profile['role'],'Controls only')
        self.assertEqual(profile['mapping']['play'],midi_settings.DEFAULTS['play']-1)
        self.assertEqual(preferences.read_all()['midi_devices']['Piano port 1'],profile)
        self.assertEqual(preferences.read_all()['midi_strip_right'],90)
        self.assertFalse(self.s.changes)
        preferences.validate(self.s.values)

    @patch('sampi_config.device_names',return_value=[])
    def test_all_fields_can_open_and_cancel_without_changing_draft(self, devices):
        for key in schema.FIELDS.keys() - set(schema.INPUT_KEYS) - {'midi_devices','extra_pads'}:
            with self.subTest(key=key):
                self.s.edit(key)
                self.s.key('A')
                self.assertEqual(len(self.s.stack),1)
        self.assertEqual(self.s.values,self.s.original)

    def test_lcd_splits_name_and_value_and_knob_adjusts(self):
        from physical_controls import Controls
        self.open('Audio','Output')
        self.assertEqual(self.p.display,('Audio output','(default)'))
        self.open('Sampi master')
        from types import SimpleNamespace
        Controls.turn(SimpleNamespace(panel=self.p),'encoder',1)
        self.send('B')
        self.assertEqual(self.s.values['volume'],76)

    def test_back_from_stepper_saves_and_reopens_at_the_updated_number(self):
        self.open('Sampler','Recording','Gate from','Adjust +/- 100')
        self.send('X','X','A')
        self.assertFalse(self.s.changes)
        self.assertEqual(preferences.read_all()['gate_ms'],1200)
        self.open('Adjust +/- 100')
        self.send('Y','B')
        self.assertEqual(self.s.values['gate_ms'],1100)
        self.assertEqual(self.p.b.gate_ms,1100)
        self.send('A','A')
        self.open('Connectivity','MIDI options','BLE name filter','Letters a-z','b')
        self.send('B','A')
        self.open('Apply text')
        self.assertEqual(self.s.values['ble'],'bb')
        self.assertEqual(preferences.read_all()['ble'],'bb')

    def test_text_saves_only_on_leaving_text_editor(self):
        self.open('Connectivity','MIDI options','BLE name filter','Letters a-z','b')
        self.send('A')
        self.assertEqual(preferences.read_all()['ble'], '')
        # Navigate to the actual Back row, past the Backspace command.
        self.send(*'X'*4)
        self.assertEqual(self.p.detail[1][self.p.detail[2]], 'Back')
        self.send('B')
        self.assertEqual(preferences.read_all()['ble'],'b')
        self.assertEqual(self.s.page.title, 'MIDI options')

    def test_step_presets_and_nested_number_keep_edits(self):
        self.open('Performance','Profile and limits','Buffer frames','Type number')
        self.open('Clear text','Digits','5','1','2')
        self.send('A','A')
        self.assertEqual(self.s.page.title, 'Buffer frames')
        self.assertEqual(preferences.read_all()['block'], 512)
        self.send('A')
        self.assertEqual(self.s.page.title, 'Profile and limits')
        self.open('Buffer frames')
        self.send('Y', 'A')
        self.assertEqual(preferences.read_all()['block'], 1024)

    def test_explicit_radio_confirmation_and_rollback(self):
        self.s.assign('bluetooth_enabled',False)
        self.assertEqual(self.s.page.title,'All Bluetooth')
        with patch('bluetooth_power.set_radio') as radio, patch.object(preferences,'save',side_effect=OSError):
            self.open('Cancel')
            radio.assert_not_called()
            self.s.assign('bluetooth_enabled',False)
            self.open('Disconnect all')
            self.assertEqual([call.args for call in radio.call_args_list],[(False,),(True,)])
        self.assertTrue(self.s.values['bluetooth_enabled'])
        self.assertFalse(self.s.changes)
        self.assertFalse(self.p.restart_request)

    def test_back_keeps_detected_device(self):
        with patch('sampi_config.device_names',return_value=['USB microphone']):
            self.open('Audio','Input','Microphone')
            if self.s.job:
                self.s.job[0].result(timeout=2)
            self.p.poll()
            self.send('Y','Y','A')
        self.assertEqual(preferences.read_all()['input'], 'USB microphone')
        self.assertEqual(self.s.page.title, 'Input')

    def test_device_scan_and_manual_path(self):
        with patch('sampi_config.device_names',return_value=['USB microphone']):
            self.open('Audio','Input','Microphone')
            if self.s.job:
                self.s.job[0].result(timeout=2)
            self.open('USB microphone')
        self.assertEqual(self.s.values['input'],'USB microphone')
        self.send('A','A')
        self.open('MIDI & Controllers','USB HID','Input options','More numpads')
        self.s.add_pad('bt:AA:BB:CC:DD:EE:FF')
        self.open('Isolated','On')
        self.assertTrue(self.s.values['extra_pads'][0]['isolated'])
        self.assertEqual(preferences.read_all()['extra_pads'], self.s.values['extra_pads'])
        self.assertFalse(self.s.changes)
        preferences.validate(self.s.values)

    def test_startup_change_is_separate_and_confirmed(self):
        with patch('panel_settings.startup',return_value='console') as run:
            self.open('System','Startup mode')
            if self.s.operation:
                self.s.operation[1].result(timeout=2)
                self.p.poll()
            self.open('Headless MIDI')
            run.assert_called_once_with('status')
            self.open('Headless MIDI')
            if self.s.operation:
                self.s.operation[1].result(timeout=2)
                self.p.poll()
            run.assert_called_with('headless')
            self.assertEqual(self.s.page.title,'Next startup')
            self.assertFalse(self.p.restart_request)

    def test_invalid_device_keeps_editor_available(self):
        with patch('sampi_config.device_names',side_effect=OSError('unplugged')):
            self.open('Audio','Output','Audio output')
            if self.s.job:
                self.s.job[0].exception(timeout=2)
            self.p.poll()
        self.assertEqual(self.s.page.title,'Device list')
        self.send('A','A','A','A')
        self.assertFalse(self.s.changes)
