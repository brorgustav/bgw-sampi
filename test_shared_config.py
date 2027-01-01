import curses
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, MagicMock, patch

import audio_settings
import hardware_setup as support
from bank import Bank
import config_schema as schema
from input_router import Inputs
import preferences
import runtime_config
import sampi_config
import storage
from terminal_ui import Controls


# Right opens the editor. +/- change a value, then Right keeps it.
INCREMENT = (curses.KEY_RIGHT, curses.KEY_UP, curses.KEY_RIGHT)
NEXT = (curses.KEY_RIGHT, curses.KEY_DOWN, curses.KEY_RIGHT)


class SharedMenu(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        mock = patch.object(audio_settings, 'ROOT', self.root)
        mock.start()
        self.addCleanup(mock.stop)
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (10, 36)
        self.b = Bank(48000, 256, 48000)
        self.b.project = self.root/'sounds.zip'
        self.c = Controls(self.b, SimpleNamespace(level=100))
        self.runtime = runtime_config.Runtime(self.c, Mock())
        self.b.inputs = Inputs(self.b, 256, 'Mic', Mock(), lambda bt: Mock(active=True))
        self.b.inputs.mic = object()

    @patch('sampi_config.curses.reset_prog_mode')
    @patch('sampi_config.curses.endwin')
    @patch('sampi_config.curses.def_prog_mode')
    @patch('sampi_config.choose')
    @patch('bluetooth_power.set_radio')
    def test_radio_changes_only_on_confirmed_save(self, radio, choose, *_):
        old = preferences.read_all()
        off = dict(old, bluetooth_enabled=False)
        choose.return_value = 0
        self.assertFalse(sampi_config.save_with_hardware(self.win, off, old))
        radio.assert_not_called()
        choose.return_value = 1
        radio.side_effect = OSError('blocked')
        with self.assertRaises(OSError):
            sampi_config.save_with_hardware(self.win, off, old)
        self.assertTrue(preferences.load()['bluetooth_enabled'])
        radio.side_effect = None
        sampi_config.save_with_hardware(self.win, off, old)
        radio.assert_called_with(False, interactive=True)
        self.assertFalse(preferences.load()['bluetooth_enabled'])
        with self.assertRaisesRegex(ValueError, 'Bluetooth is off'):
            self.b.inputs.switch('Bluetooth')
        self.assertEqual(self.b.inputs.mode, 'Mic')
        sampi_config.save_with_hardware(self.win, old, off)
        radio.assert_called_with(True, interactive=True)
        self.assertTrue(preferences.load()['bluetooth_enabled'])

    def test_radio_off_preserves_wired_controls_and_app_capture(self):
        import bluetooth_power
        address = 'bt:00:11:22:33:44:55'
        usb = dict(path='/dev/input/by-id/usb-Pad-event-kbd')
        args = SimpleNamespace(ble='Keys', reconnect=address[3:], auto_controllers=True,
                               bluetooth_audio=True, virtual_input=True, midi='all',
                               numpad=address, exclusive_numpad=True, extra_pads=[usb, dict(path=address)],
                               list=False, devices=False, midi_config=False)
        with patch('bluetooth_power.enabled', return_value=False), patch('bluetooth_power.Path') as root, \
                patch('bluetooth_power.set_radio') as radio:
            adapter = MagicMock()
            adapter.__truediv__.return_value.read_text.side_effect = ['bluetooth','0']
            root.return_value.glob.return_value = [adapter]
            bluetooth_power.apply_launch(args)
            radio.assert_called_once_with(False)
        self.assertFalse(any((args.ble, args.reconnect, args.auto_controllers, args.bluetooth_audio,
                              args.numpad, args.exclusive_numpad)))
        self.assertTrue(args.virtual_input)
        self.assertEqual(args.extra_pads, [usb])
        self.assertEqual(args.midi, 'all')

    def test_radio_targets_bluetooth_only(self):
        import bluetooth_power
        with patch('bluetooth_power.shutil.which', return_value='/usr/sbin/rfkill'), \
                patch('bluetooth_power.subprocess.run') as run:
            run.return_value.returncode = 0
            for on, action in ((False,'block'), (True,'unblock')):
                bluetooth_power.set_radio(on)
                self.assertEqual(run.call_args.args[0], ['/usr/sbin/rfkill', action, 'bluetooth'])

    def menu(self, *keys, running=True):
        self.win.performance = self.c if running else None
        self.win.getch.side_effect = [ord(k) if isinstance(k,str) else k for k in keys]
        with patch('curses.curs_set'):
            return sampi_config.menu(self.win, running=running, runtime=self.runtime if running else None)

    def test_learn_numpad_action_saves_from_config_and_live_settings(self):
        import calculator
        down = curses.KEY_DOWN
        for live, key, finish in ((False, '4', ('s', 'q')), (True, '5', (27, 27, 27, 27, 'q', 10))):
            with self.subTest(live=live), patch('keypad_config.capture', return_value=key):
                self.menu('3', '4', down, down, 10, 10, 10, down, 10, *finish, running=live)
                saved = preferences.load()
                self.assertEqual(saved[calculator.field(key)], 'Navigate Left')
                self.assertEqual(saved[calculator.field('Left')], 'Disabled')
                self.assertEqual(saved['keypad_4'], 'Disabled' if live else 'Navigate Left')
                self.assertEqual(saved['midi_strip_left'], 90)
                if live:
                    self.assertEqual(self.c.keymap[key], 'Navigate Left')
                    self.assertFalse(self.b.restart_settings)

    def simulated_setup(self, plan):
        self.enterContext(patch('hardware_setup.on_pi', return_value=True))
        self.enterContext(patch('hardware_setup.inspect', return_value=plan))
        for name in ('def_prog_mode', 'endwin', 'reset_prog_mode'):
            self.enterContext(patch('curses.' + name))
        return self.enterContext(patch('hardware_setup.execute'))

    def test_setup_review_and_save_once(self):
        plan = support.Plan(frozenset({'lcd'}), pip=('RPLCD',))
        install = self.simulated_setup(plan)
        with patch('sampler_menu.screen') as screen:
            self.menu('4', '1', '1', 10, 's', curses.KEY_DOWN, curses.KEY_DOWN, 10, 27,
                      curses.KEY_DOWN, 10, 'q', running=False)
        self.assertIn('Hardware setup / Changes', [c.args[1] for c in screen.call_args_list])
        install.assert_called_once_with(plan)
        self.assertTrue(preferences.read_all()['lcd'])

    def test_declined_setup_keeps_offline_draft_for_retry(self):
        plan = support.Plan(frozenset({'lcd'}), pip=('RPLCD',))
        install = self.simulated_setup(plan)
        self.menu('4', '1', '1', 10, 's', 27, 's', curses.KEY_DOWN, 10, 'q', running=False)
        install.assert_called_once_with(plan)
        self.assertTrue(preferences.read_all()['lcd'])

    def test_live_setup_precedes_switch_and_cancellation_does_not_repeat(self):
        plan = support.Plan(frozenset({'virtual'}), apt=('pulseaudio-utils',))
        install = self.simulated_setup(plan)
        observed = []
        install.side_effect = lambda plan: observed.append(self.b.inputs.mode)
        self.menu('1', '1', *NEXT, 27, 27, '2', curses.KEY_DOWN, curses.KEY_LEFT, 'q')
        install.assert_not_called()
        self.assertEqual(self.b.inputs.mode, 'Mic')
        self.assertFalse(preferences.read_all()['virtual_input'])
        self.menu('1', '1', *NEXT, curses.KEY_DOWN, 10, 'q')
        self.assertEqual(observed, ['Mic'])
        self.assertTrue(preferences.read_all()['virtual_input'])
        self.assertEqual(self.b.inputs.mode, 'Apps')

    def test_failed_setup_never_switches_or_saves(self):
        plan = support.Plan(frozenset({'virtual'}), apt=('pulseaudio-utils',))
        install = self.simulated_setup(plan)
        install.side_effect = OSError('package download failed')
        with patch.object(self.runtime, 'switch') as switch:
            self.menu('1', '1', *NEXT, curses.KEY_DOWN, 10, 'q')
        install.assert_called_once()
        switch.assert_not_called()
        self.assertFalse(preferences.read_all()['virtual_input'])

    def test_tool_prerequisites_before_first_use(self):
        plan = support.Plan(frozenset({'receiver'}), services=('receiver',))
        install = self.simulated_setup(plan)
        with patch('sampi_config.prompt', return_value='yes'), patch('sampi_config.run_tool') as run:
            with patch('sampi_config.choose', return_value=0):
                sampi_config.tools_menu(self.win, 'Phone or tablet')
                run.assert_not_called()
                install.assert_not_called()
            with patch('sampi_config.choose', return_value=1):
                sampi_config.tools_menu(self.win, 'Set up receiver')
                install.assert_called_once_with(plan)
                run.assert_not_called()  # No second setup after installing the policy.
                sampi_config.tools_menu(self.win, 'Receiver status')
                install.assert_called_once()
                run.assert_called_once_with(self.win, ('bluetooth_audio.py', 'status'))

    def attach_panel(self):
        from standalone import Panel
        from warning_monitor import WarningMonitor
        monitor = self.runtime.glitches = WarningMonitor(48000, 256)
        panel = self.b.panel = Panel(self.b, self.c.gain, self.b.project,
                                     preferences.defaults(), monitor)
        panel.controls = self.c
        self.addCleanup(panel.close)
        return panel

    def test_in_session_tools_share_categories_without_changing_offline_defaults(self):
        panel = self.attach_panel()
        offline = schema.menu_for(None)
        tree = schema.menu_for(panel)
        self.assertEqual(list(tree), list(offline))
        actions = [p.action for pages in tree.values() for p in pages]
        for action in schema.SESSION_ACTIONS:
            self.assertEqual(actions.count(action), 1)
        self.assertFalse(any(page.action in schema.SESSION_ACTIONS
                             for pages in offline.values() for page in pages))
        self.assertEqual(offline, schema.MENU)
        self.assertEqual(tree, schema.menu_for(panel))

    def test_three_across_from_terminal_preserves_explicit_corner_after_switch(self):
        old = preferences.read_all()
        preferences.save(dict(old, pad_layout='4x3', pad_origin='Top left'), old)
        self.menu('5', '2', *NEXT, 's', 27, 27, 'q', running=False)
        saved = preferences.read_all()
        self.assertEqual((saved['pad_layout'], saved['pad_origin']), ('3x4', 'Bottom left'))
        self.b.pad_layout = '3x4'
        self.menu('5', '2', curses.KEY_DOWN, *NEXT, 'q')
        self.assertEqual((self.b.pad_layout, self.b.pad_origin), ('3x4', 'Top left'))
        self.assertEqual(preferences.load()['pad_origin'], 'Top left')

    def test_terminal_slot_choice_updates_runtime_and_shared_saved_preference(self):
        self.b.pad_layout = 'Piano'
        self.menu('5', '2', curses.KEY_DOWN, curses.KEY_DOWN,
                  curses.KEY_RIGHT, curses.KEY_DOWN, curses.KEY_DOWN, curses.KEY_RIGHT, 'q')
        self.assertEqual((self.b.slot_count, preferences.load()['pad_slots']), (25, 25))
        self.assertEqual(self.runtime.snapshot(preferences.defaults())['pad_slots'], 25)

    def test_split_navigation_and_relaunch_use_distinct_channels(self):
        self.attach_panel()
        self.menu('3', '9', 10, curses.KEY_DOWN, *NEXT, curses.KEY_DOWN, *NEXT, 'q')
        b = self.b
        self.assertEqual((b.channel_split, b.pad_channel, b.keyboard_channel), (True, 11, 1))
        self.assertEqual(b.note_route(1), 'ignore')
        self.assertEqual(b.note_route(10), 'pads')
        self.assertEqual(b.note_route(0), 'keys')
        self.assertFalse(getattr(b, 'restart_settings', {}))
        self.assertEqual(preferences.load()['pad_channel'], 11)
        request = runtime_config.Restart(self.c.saved_launch_keys, None)
        flags = ['--no-channel-split', '--keyboard-channel', '5', '--pad-channel=4', '--midi', 'all']
        self.assertEqual(runtime_config.launch_args(flags, request), ['--midi', 'all'])

    def test_offline_split_hides_channels_when_disabled_and_skips_conflicts(self):
        self.menu('3', '8', 10, curses.KEY_DOWN, curses.KEY_DOWN, *NEXT,
                  curses.KEY_UP, curses.KEY_END, 27, 's', 'q', running=False)
        saved = preferences.read_all()
        self.assertEqual(saved['keyboard_channel'], 1)
        self.assertNotIn(1, schema.editor_field('pad_channel', saved).choices)
        self.assertNotIn(10, schema.editor_field('keyboard_channel', saved).choices)
        self.assertEqual(schema.editor_field('keyboard_channel', saved).label(0), 'All others')
        page = schema.path_for('pad_channel')[1]
        self.assertEqual(page.visible(dict(saved, channel_split=False)), ['channel_split'])

    def test_terminal_new_bank_returns_to_grid_and_leaves_existing_file_intact(self):
        self.attach_panel()
        current = self.b.project
        storage.save(self.b, self.b.sample_rate, current)
        before = current.read_bytes()
        self.b.version += 1
        self.menu('6', '5', *'New', 10, 27, 27, 'q')
        self.assertEqual(self.b.project, current)
        self.assertFalse((self.root/'New.zip').exists())
        self.menu('6', '5', *'New', 10, curses.KEY_DOWN, curses.KEY_DOWN, 10)
        self.assertEqual(self.b.project, self.root/'New.zip')
        self.assertTrue(self.b.project.is_file())
        self.assertEqual(self.c.saved, self.b.version)
        self.assertEqual(current.read_bytes(), before)
        self.assertEqual(preferences.read_all()['project'], '')

    def test_offline_new_bank_saves_startup_path_only_on_save(self):
        with patch('sampler.startup_bank', return_value=self.b.project):
            self.menu('6', '5', 27, 27, 'q', running=False)
            self.assertFalse(list(self.root.glob('*.zip')))
            self.menu('6', '5', *'Solo', 10, 's', 27, 'q', running=False)
        path = self.root/'Solo.zip'
        self.assertEqual(preferences.read_all()['project'], str(path))
        storage.load(self.b, self.b.sample_rate, path)
        self.assertFalse(any(self.b.lengths))

    def test_bad_adjacent_bank_keeps_storage_open(self):
        panel = self.attach_panel()
        current = self.b.project
        current.with_name('invalid.zip').write_bytes(b'broken')
        with patch('sampler_menu.screen') as screen:
            self.menu('6', '8', 27, 'q')
        frame = [c.args for c in screen.call_args_list if c.args[1].endswith('> Storage')][-1]
        self.assertIn('Invalid project', frame[4])
        self.assertIn('Next project', frame[2][frame[3]])
        self.assertEqual(self.b.project, current)
        self.assertFalse(panel.modal)

    def test_terminal_opens_activity_and_returns_to_matching_row(self):
        panel = self.attach_panel()
        with patch('sampler_menu.screen') as screen:
            self.menu('3', '7', -1, curses.KEY_DOWN, 27, 27, 'q')
        frames = [c.args for c in screen.call_args_list]
        readings = [row for row in frames if row[1] == 'MIDI activity']
        self.assertEqual([row[3] for row in readings], [0, 1])
        self.assertIn('No notes yet', readings[0][2])
        category = [row for row in frames if row[1].endswith('> MIDI & Controllers')][-1]
        self.assertIn('MIDI activity', category[2][category[3]])
        self.assertFalse(panel.modal)

    def test_action_search_locates_the_command_without_running_it(self):
        self.attach_panel()
        with patch('sampi_config.prompt', return_value='shut down'), \
                patch('sampler_menu.screen') as screen, patch('sampi_config.panel_action') as run:
            self.menu('/', 10, 27, 'q')
        run.assert_not_called()
        target = next(call.args for call in screen.call_args_list if call.args[1] == 'SAMPI CONFIG > System')
        self.assertIn('Shut down Pi', target[2][target[3]])

    def test_system_update_terminal_offers_current_and_development_commands(self):
        index = str([p.action for p in schema.MENU['System']].index('Update Sampi')+1)
        down = curses.KEY_DOWN
        with patch('sampi_config.run_tool') as run, patch('pi_power.check_other_session'):
            self.menu('9', index, 10, down, 10, down, 10, 10, 10, down, 10,
                      down, 10, down, 10, 27, 'q', running=False)
        self.assertEqual([c.args[1] for c in run.call_args_list],
                         [('bash','sampi-update','--check'),('bash','sampi-update','dev','--check'),
                          ('bash','sampi-update'),('bash','sampi-update','dev')])

    def test_system_update_live_can_cancel_and_restart_only_after_install(self):
        self.attach_panel()
        self.b.saved_version = self.b.version
        index = str([p.action for p in schema.MENU['System']].index('Update Sampi')+1)
        down = curses.KEY_DOWN
        with patch('update_menu.Job') as job:
            self.menu('9',index,down,down,down,10,10,27,'q')
            job.assert_not_called()
            job.return_value.return_value = (True, 'development 123456')
            result = self.menu('9',index,down,down,down,10,down,10,down,10)
            job.assert_called_once_with(self.b,('dev',),False)
            self.assertEqual(result.project,self.b.project)
            self.assertTrue(self.b.update_pending)

    def test_external_updater_protects_the_separate_sampler(self):
        import pi_power
        with patch('sampi_quit.processes', return_value=[(55, 1, 'sampler.py', [])]), \
                patch('pi_power.os.close') as close:
            with self.assertRaisesRegex(ValueError, 'System > Update Sampi'):
                pi_power.check_other_session('Update Sampi')
        close.assert_called_once_with(55)

    def test_connectivity_wifi_saved_profile_and_password_masked(self):
        import wifi_setup as wifi
        index = str([p.action for p in schema.MENU['Connectivity']].index('Wi-Fi')+1)
        device = wifi.Adapter('wlan0','/card')
        network = wifi.Network(b'Room','wpa-psk',point='/studio')
        profile = wifi.Network(b'Stage','wpa-psk','studio')
        with patch('wifi_setup.adapters',return_value=[device]), \
                patch('wifi_setup.networks',side_effect=[[network],[profile]]) as names, \
                patch('wifi_setup.connect',return_value='Connected') as join:
            key = ' Test? $Aa '
            self.menu('7',index,curses.KEY_DOWN,10,10,curses.KEY_DOWN,10,*key,10,10,'q',running=False)
            join.assert_called_once_with(device,network,key)
            self.assertNotIn('Test?',str(self.win.addnstr.call_args_list))
            join.reset_mock()
            self.menu('7',index,10,10,curses.KEY_DOWN,10,10,'q')
            join.assert_called_once_with(device,profile,'')
            self.assertEqual([call.kwargs['scan'] for call in names.call_args_list],[True,False])

    def test_connectivity_wifi_cancel_before_switch_or_from_password(self):
        import wifi_setup as wifi
        index = str([p.action for p in schema.MENU['Connectivity']].index('Wi-Fi')+1)
        with patch('wifi_setup.adapters',return_value=[wifi.Adapter('wlan0','/card')]), \
                patch('wifi_setup.networks',return_value=[wifi.Network(b'Room','wpa-psk',point='/studio')]), \
                patch('wifi_setup.connect') as join:
            self.menu('7',index,curses.KEY_DOWN,10,10,10,10,curses.KEY_DOWN,10,*'Test?',27,27,27,'q')
            join.assert_not_called()
            self.assertNotIn('Test?',str(self.win.addnstr.call_args_list))

    def test_system_reboot_confirmation_defaults_to_cancel_and_saves_live_bank(self):
        self.attach_panel()
        self.b.version += 1
        index = str([p.action for p in schema.MENU['System']].index('Reboot Pi')+1)
        with patch('hardware.model', return_value='Raspberry Pi'), patch('pi_power.subprocess.run') as run:
            self.menu('9', index, 10, 'q')
            run.assert_not_called()
            self.menu('9', index, curses.KEY_DOWN, 10, 'q')
            self.assertEqual(self.b.saved_version, self.b.version)
            self.assertTrue(self.b.project.is_file())
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'reboot')

    def test_external_reboot_refuses_other_running_sampler_or_non_pi(self):
        index = str([p.action for p in schema.MENU['System']].index('Reboot Pi')+1)
        with patch('hardware.model', return_value='Generic') as board, \
                patch('sampi_quit.processes', return_value=[(841, '2', 'sampler.py', [])]) as other, \
                patch('pi_power.subprocess.run') as run:
            self.menu('9', index, curses.KEY_DOWN, 10, 'q', running=False)
            run.assert_not_called()
            other.assert_not_called()
            board.return_value = 'Raspberry Pi'
            with patch('pi_power.os.close') as close:
                self.menu('9', index, curses.KEY_DOWN, 10, 'q', running=False)
                close.assert_called_with(841)
            run.assert_not_called()
            other.return_value = []
            self.menu('9', index, curses.KEY_DOWN, 10, 'q', running=False)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-1], 'reboot')

    def test_terminal_back_and_right_cannot_confirm_shutdown(self):
        panel = self.attach_panel()
        with patch('subprocess.run') as cmd, patch('sampler_menu.screen') as screen:
            self.win.getch.side_effect = [curses.KEY_RIGHT, 27]
            sampi_config.panel_action(self.win, panel, 'shutdown')
        self.assertFalse(panel.modal)
        self.assertIn('Power off Pi?', screen.call_args.args[1])
        self.assertEqual(screen.call_args.args[2][0], 'Cancel')
        cmd.assert_not_called()

    def test_direct_page_uses_normal_autosave_and_one_back(self):
        self.attach_panel()
        self.win.getch.side_effect = [*INCREMENT, 27]
        with patch('curses.curs_set'):
            result = sampi_config.menu(self.win, running=True, runtime=self.runtime, entry_key='gain')
        self.assertIsNone(result)
        self.assertEqual(self.b.input_gain, 101)
        self.assertEqual(preferences.read_all()['gain'], 101)
        self.assertEqual(self.win.getch.call_count, 4)

    def test_same_root_and_reachable_fields(self):
        self.assertEqual(self.c.press('v'), 'settings')
        self.assertEqual(list(schema.MENU)[-1],'Advanced settings')
        covered = set(schema.INPUT_KEYS) | {'midi_devices','extra_pads'}
        for pages in schema.MENU.values():
            for page in pages:
                covered.update(page.all_keys)
        self.assertFalse(set(preferences.FIELDS)-covered)
        roots = []
        for running in (True,False):
            with patch('sampler_menu.screen') as screen:
                self.menu('q', running=running)
                roots.append(screen.call_args.args[2])
        self.assertEqual(roots[0], roots[1])

    def test_grouped_fields_and_tools(self):
        keys = [k for _, pages in schema.leaf_groups(schema.MENU) for page in pages for k in page.keys]
        self.assertEqual(len(keys),len(set(keys)))
        self.assertEqual(schema.path_for('pad_layout')[0],'Interface')
        self.assertEqual(schema.path_for('calculator')[0],'MIDI & Controllers')
        self.assertEqual(schema.path_for('rate')[0],'Advanced settings')
        actions = {p.action for _, pages in schema.leaf_groups(schema.MENU) for p in pages}
        actions.update(t for group in schema.TOOL_GROUPS.values() for t in group)
        self.assertFalse(set(sampi_config.TOOLS)-actions)

    def test_numbers_appear_only_on_reachable_shortcuts(self):
        with patch('sampler_menu.screen') as screen:
            self.menu('4','1','0',27,27,'7',27,'q')
        pages = {call.args[1]: call.args[2] for call in screen.call_args_list}
        self.assertIn('0. Advanced settings',pages['SAMPI CONFIG'][9])
        hardware = pages['SAMPI CONFIG > Hardware > External hardware']
        self.assertGreater(len(hardware), 10)
        for i, line in enumerate(hardware[:-1]):
            if i < 9:
                self.assertTrue(line.startswith(f'{i+1}. '))
            else:
                self.assertFalse(line.strip()[0].isdigit())
        self.assertEqual(pages['SAMPI CONFIG > Connectivity'],
                         ['1. Bluetooth devices >', '2. Pair device >', '3. MIDI options >',
                          '4. Adapter >', '5. Bluetooth power  On >', '6. Wi-Fi •', 'Back'])

    def test_bluetooth_pair_and_device_paths(self):
        with patch.object(sampi_config,'tools_menu') as tool:
            self.menu('7','2',10,27,27,'q',running=False)
            tool.assert_called_once_with(self.win,'Phone or tablet')
        with patch.object(sampi_config,'run_tool') as run, patch.object(sampi_config,'prompt',return_value='My Pi'):
            sampi_config.tools_menu(self.win,'Phone or tablet')
            run.assert_called_once_with(self.win,('bluetooth_audio.py','pair','My Pi'))
        with patch('bluetooth_dashboard.show') as show, patch('bluetooth_audio.query') as change:
            self.menu('7','1',27,'q')
            show.assert_called_once_with(self.win,self.b)
            change.assert_not_called()

    def test_back_one_level(self):
        with patch('sampler_menu.screen') as screen:
            self.menu('5','1',10,27,27,27,'q',running=False)
        history = [(c.args[1],c.args[3]) for c in screen.call_args_list]
        self.assertEqual(history[-3:], [('SAMPI CONFIG > Interface > Terminal size',0),
                                       ('SAMPI CONFIG > Interface',0),('SAMPI CONFIG',4)])

    def test_back_from_device_and_confirmation(self):
        with patch('bluetooth_audio.paired_devices',return_value={'AB':'Phone'}), \
                patch('bluetooth_audio.query',return_value='') as query, patch('sampler_menu.screen') as screen:
            self.menu('7','1',10,curses.KEY_DOWN,curses.KEY_DOWN,10,27,27,27,27,'q',running=False)
        history = [(c.args[1],c.args[3]) for c in screen.call_args_list]
        self.assertEqual(history[-4:], [('Phone AB',2),('Bluetooth devices',0),
                                       ('SAMPI CONFIG > Connectivity',0),('SAMPI CONFIG',6)])
        query.assert_called_once_with('bluetoothctl','info','AB')

    def test_cancel_exit_stays_in_editor(self):
        with patch('sampler_menu.screen') as screen:
            self.menu('2','1',curses.KEY_DOWN,*INCREMENT,'q',27,'r',27,27,'q',running=False)
        calls = screen.call_args_list
        index = next(i for i,c in enumerate(calls) if c.args[1]=='Unsaved changes')
        self.assertIn('Sampler > Recording',calls[index+1].args[1])
        self.assertEqual(calls[index+1].args[3],1)

    def test_back_to_search_results(self):
        with patch('sampi_config.prompt',side_effect=['volume',None]),patch('sampler_menu.screen') as screen:
            self.menu('/',curses.KEY_DOWN,10,27,27,'q')
        self.assertEqual(screen.call_args_list[-2].args[1:4:2],('Search results',1))

    def test_system_overview_and_descriptions(self):
        self.runtime.glitches.reconnecting = ''
        rows = sampi_config.system_overview(preferences.defaults(), self.runtime)
        self.assertTrue(any(row.startswith('Project:') for row in rows))
        self.assertTrue(any(row.startswith('Engine:') for row in rows))
        self.assertEqual(set(schema.CATEGORY_HELP), set(schema.MENU))

    def test_hardware_submenus_and_visible_display_controls(self):
        external = 'Hardware > External hardware'
        buttons = 'Hardware > Buttons and GPIO'
        expected = {
            'lcd': (external, 'LCD display'), 'oled_address': (external, 'LCD display'),
            'screen_rotate': (external, 'LCD display'), 'oled_fps': (external, 'LCD display'),
            'rgb_rotation': (external, 'RGB matrix'), 'rgb_fps': (external, 'RGB matrix'),
            'screen_theme': (external, 'Display options'), 'first_screen': (external, 'Screen pages'),
            'screen_font': (external, 'Display options'),
            'screen_sleep': (external, 'Display power'), 'audio': (external, 'Speaker / DAC'),
            'pirate_buttons': (buttons, 'Pirate mappings'), 'hat_A': (buttons, 'Pirate mappings'),
            'lcd_hold_ms': (buttons, 'CrowPi2 controls'), 'gpio': (buttons, 'GPIO pins'),
        }
        for key, path in expected.items():
            parent, page = schema.path_for(key)
            self.assertEqual((parent, page.title), path)
        lcd = schema.path_for('lcd')[1]
        rgb = schema.path_for('rgb')[1]
        values = preferences.defaults()
        self.assertNotIn('screen_rotate', lcd.visible(values))
        self.assertNotIn('oled_address', lcd.visible(values))
        values.update(pirate_audio=True, oled=True, performance='custom')
        self.assertIn('screen_rotate', lcd.visible(values))
        self.assertIn('oled_address', lcd.visible(values))
        self.assertIn('rgb_mode', rgb.visible(values))  # LCD grid without physical RGB board
        self.assertNotIn('rgb_rotation', rgb.visible(values))
        values['rgb'] = True
        self.assertIn('rgb_rotation', rgb.visible(values))
        self.assertIn('rgb_fps', rgb.visible(values))

    def test_narrow_terminal_keeps_the_active_editor_and_speaker_selection_readable(self):
        from sampler_menu import screen
        from test_ui_simplicity import Screen
        win = Screen(32, 10)
        for name in ('Pirate mappings', 'Display options', 'LCD display', 'RGB matrix'):
            parent = 'Buttons and GPIO' if name == 'Pirate mappings' else 'External hardware'
            screen(win, f'* SAMPI CONFIG > Hardware > {parent} > {name}', ['One','Two','Back'])
            self.assertIn(name, win.rows[0])
            self.assertTrue(win.rows[0].startswith('* '))
        with patch('sampler_menu.screen') as frames:
            self.menu('4','1','q', running=False)
        self.assertIn('6. Speaker / DAC  Auto >', frames.call_args.args[2])

    def test_live_speaker_choice_keeps_selection_on_back(self):
        self.attach_panel()
        self.menu('4', '1', '6', curses.KEY_DOWN, 27, 'q', 27)
        self.assertEqual(preferences.read_all()['audio'], 'system')
        self.assertFalse(getattr(self.b, 'hardware_reboot', False))

    def test_pirate_buttons_and_mappings_share_one_draft_and_breadcrumb(self):
        before = preferences.read_all()
        with patch('sampler_menu.screen') as screen:
            self.menu('4','2','1',*NEXT,27,27,'3',curses.KEY_DOWN,
                      curses.KEY_DOWN,10,27,'s','q', running=False)
        history = [c.args for c in screen.call_args_list]
        branch = 'SAMPI CONFIG > Hardware > Buttons and GPIO'
        self.assertIn(branch + ' > Pirate mappings', [row[1] for row in history])
        parent = next(row for row in history if row[1] == '* ' + branch)
        self.assertIn('* 1. Pirate mappings', parent[2][parent[3]])
        hardware = next(row for row in history if row[1] == '* SAMPI CONFIG > Hardware')
        self.assertIn('* 2. Buttons and GPIO', hardware[2][hardware[3]])
        alias = next(row for row in history if row[1] == '* SAMPI CONFIG > Hardware > Pirate mappings')
        self.assertIn('legacy', alias[2][0])
        after = preferences.read_all()
        self.assertEqual(after, dict(before, pirate_buttons='legacy', hat_double_tap=False))
        self.assertFalse(support.requested(after, before))

    def test_search_nested_settings_once_and_never_run_a_tool(self):
        with patch('sampi_config.prompt',side_effect=['pirate buttons',None]), \
                patch('sampler_menu.screen') as screen:
            self.menu('/',10,27,27,'q',running=False)
        results = next(c.args[2] for c in screen.call_args_list if c.args[1] == 'Search results')
        self.assertEqual(results, ['Pirate buttons / Hardware > Buttons and GPIO > Pirate mappings','Back'])
        with patch('sampi_config.prompt',return_value='speaker setup'), \
                patch('sampler_menu.screen') as screen, patch('hardware_setup.inspect') as inspect:
            self.menu('/',10,27,27,'q',running=False)
        inspect.assert_not_called()
        history = [(c.args[1],c.args[3]) for c in screen.call_args_list]
        self.assertEqual(history[-3:], [('SAMPI CONFIG > Hardware > External hardware',6),
                                       ('SAMPI CONFIG > Hardware',0),('SAMPI CONFIG',3)])

    def test_usb_hid_menu_and_overview_open_same_keyboard_setup(self):
        self.assertEqual(schema.path_for('keyboard_maps')[1].title, 'USB HID')
        for path in (('3','4'), ('9','1',10)):
            with patch('sampi_config.choose',return_value=4), patch('sampler_menu.screen') as screen:
                self.menu(*path, *([curses.KEY_DOWN] * 3), 10, 10, 27, 27, 27, 27, 'q', running=False)
            history = [call.args[1] for call in screen.call_args_list]
            self.assertIn('USB HID > Input options > Setup', history)
            self.assertIn('MIDI & Controllers > USB HID', history)
            self.assertEqual(history[-2], 'SAMPI CONFIG > MIDI & Controllers')
            self.assertIn('Map keyboard', next(call.args[2] for call in screen.call_args_list
                                                if call.args[1] == 'MIDI & Controllers > USB HID'))

    def test_overview_display_routes_to_current_device_and_back_to_hardware(self):
        for matrix in (False,True):
            old = preferences.read_all()
            preferences.save(dict(old, rgb=matrix),old)
            with patch('sampi_config.choose',return_value=5), patch('sampler_menu.screen') as screen:
                self.menu('9','1',10,27,27,27,'q',running=False)
            path = 'SAMPI CONFIG > Hardware > External hardware'
            leaf = 'RGB matrix' if matrix else 'LCD display'
            history = [(c.args[1],c.args[3]) for c in screen.call_args_list]
            self.assertEqual(history[-4:], [(path+' > '+leaf,0), (path,int(matrix)),
                                           ('SAMPI CONFIG > Hardware',0),('SAMPI CONFIG',3)])

    def test_entry_key_directly_opens_nested_rgb_editor_and_keeps_back_local(self):
        self.attach_panel()
        self.win.getch.side_effect = [27]
        with patch('sampler_menu.screen') as screen, patch('curses.curs_set'):
            sampi_config.menu(self.win, True, runtime=self.runtime, entry_key='rgb')
        screen.assert_called_once()
        self.assertEqual(screen.call_args.args[1], 'SAMPI CONFIG > Hardware > External hardware > RGB matrix')

    def test_enable_external_hardware_keeps_named_output(self):
        audio_settings.save('output', 'Realtek USB2.0 Audio (hw:2,0)')
        self.menu('4', '1', '6', curses.KEY_END, curses.KEY_UP, 10, 's', 27, 27, 'q', running=False)
        saved = preferences.read_all()
        self.assertEqual((saved['audio'], saved['output']), ('pirate-dac', 'Realtek USB2.0 Audio (hw:2,0)'))

    def test_repair_existing_speaker_from_hardware_without_saving_or_installing_other_devices(self):
        audio_settings.save('audio', 'pirate-dac')
        plan = support.Plan(frozenset({'pirate-dac'}), boot=(b'old', b'new'))
        with patch.object(support, 'on_pi', return_value=True), patch.object(
                support, 'inspect', return_value=plan) as inspect, patch(
                'sampi_config.install_support', return_value=False) as review, patch(
                'preferences.save') as save:
            self.menu('4', '1', '7', 27, 'q', running=False)
        inspect.assert_called_once_with({'pirate-dac'})
        review.assert_called_once_with(self.win, plan)
        save.assert_not_called()

    def test_speakers_picker_highlights_renumbered_card_or_warns_on_replacement(self):
        audio_settings.save('output', 'USB PnP (hw:1,0)')
        for found, row, warning in [('USB PnP (hw:2,0)', 2, False), ('Realtek (hw:1,0)', 0, True)]:
            with patch('sampi_config.device_names', return_value=['HDMI', found]), \
                    patch('sampi_config.choose', return_value=None) as picker:
                self.menu('1','2',10,27,'q',running=False)
                self.assertEqual(picker.call_args.args[3], row)
                self.assertEqual('missing' in picker.call_args.args[4], warning)
        self.assertEqual(preferences.read_all()['output'], 'USB PnP (hw:1,0)')

    def test_audio_overview_live_and_offline(self):
        from warning_monitor import WarningMonitor
        settings = preferences.defaults()
        offline = sampi_config.audio_overview(settings)
        self.assertIn('Rate: Auto at startup', offline)
        hat = sampi_config.audio_overview(dict(settings, audio='pirate-dac', output='USB'))
        self.assertIn('Output: USB', hat)
        self.assertIn('Output channels: Auto', hat)
        monitor = WarningMonitor(48000, 256)
        monitor.names = ['USB mic', 'USB speakers']
        monitor.streams = [SimpleNamespace(latency=.01, channels=2), SimpleNamespace(latency=.02, channels=1)]
        self.runtime.glitches = monitor
        rows = sampi_config.audio_overview(settings, self.runtime)
        self.assertIn('Engine: 48000 Hz / 256 frames', rows)
        self.assertIn('Input: USB mic', rows)
        self.assertIn('Mic channels: Stereo', rows)
        self.assertIn('Output channels: Mono', rows)
        self.assertIn('Mic channels: Auto', offline)
        self.assertIn('Output channels: Auto', offline)
        self.assertIn('Output latency: 20.0 ms', rows)
        self.assertTrue(any(row.startswith('Monitoring:') for row in rows))
        self.assertIn('Output underflows: 0', rows)
        self.b.inputs.mode = 'Bluetooth'
        monitor.streams[0] = None
        self.assertIn('Input latency: App capture (unavailable)',
                      sampi_config.audio_overview(settings, self.runtime))

    def test_scope_and_compact_breadcrumbs(self):
        v = preferences.defaults()
        self.assertEqual(schema.scope('volume', v, v, False), 'Next launch')
        self.assertEqual(schema.scope('volume', v, v, True), 'Live')
        self.assertEqual(schema.scope('monitoring', v, v, True), 'Session')
        self.assertEqual(schema.scope('monitor_default', v, v, True), 'Restart')
        self.assertEqual(schema.scope('bluetooth_enabled', v, v, False), 'System')
        self.assertEqual(schema.scope('input_mode', v, v, True), 'Live')
        disabled = dict(v, play_only=True)
        self.assertEqual(schema.scope('input_mode', v, disabled, True), 'Restart')
        self.assertEqual(schema.scope('input_mode', disabled, v, True), 'Restart')
        self.win.getmaxyx.return_value = (10, 32)
        self.menu('1', 10, 27, 'q', running=False)
        lines = [call.args[2] for call in self.win.addnstr.call_args_list]
        self.assertTrue(any(line.startswith('Audio > Input') for line in lines))
        self.assertTrue(any('[Next launch]' in line for line in lines))

    def test_mixed_is_explicit_and_saved(self):
        for initial in ('Application', 'Bluetooth + apps'):
            v = preferences.defaults()
            schema.set_value(v, 'input_mode', initial)
            self.assertFalse(schema.visible('bluetooth_audio', v))
            schema.set_value(v, 'input_mode', 'Mixed')
            self.assertTrue(schema.visible('bluetooth_audio', v))
            self.assertEqual(schema.input_label(v), 'Mic + Apps')
            before = v.copy()
            schema.set_value(v, 'bluetooth_audio', True)
            self.assertEqual(schema.input_label(v), 'Mic + Apps + BT')
            self.assertEqual(schema.pending(before, v), ['bluetooth_audio'])
            self.assertFalse(self.runtime.needs_restart(['bluetooth_audio'], v))
            preferences.save(v, preferences.read_all())
            loaded = preferences.read_all()
            self.assertEqual(schema.input_label(loaded), 'Mic + Apps + BT')
            self.runtime.switch(loaded)
            self.assertEqual(self.b.inputs.mode, 'Mix + BT')
            self.b.inputs.virtual.set_bluetooth.assert_called_with(True)
            self.assertEqual(schema.input_label(self.runtime.snapshot(before)), 'Mic + Apps + BT')
            self.runtime.switch(before)
            self.b.inputs.virtual.set_bluetooth.assert_called_with(False)
            self.assertEqual(self.b.inputs.mode, 'Mix')

    def test_mixed_key_selection_and_bluetooth_power(self):
        self.c.press('o')
        self.c.press(curses.KEY_RIGHT)
        self.c.press('-')
        self.c.press('Enter')
        self.assertEqual(self.b.inputs.mode, 'Mix + BT')
        self.c.press(curses.KEY_RIGHT)
        self.c.press('-')
        self.c.press('Enter')
        self.assertEqual(self.b.inputs.mode, 'Mix')
        audio_settings.save('defaults.json', '{"bluetooth_enabled":false}')
        with self.assertRaises(ValueError):
            self.b.inputs.switch('Mix + BT')
        self.assertEqual(self.b.inputs.mode, 'Mix')

    def test_input_mode_round_trip(self):
        values = preferences.defaults()
        for mode in schema.MODES:
            schema.set_value(values, 'input_mode', mode)
            self.assertEqual(schema.input_mode(values),mode)
            self.assertEqual(schema.visible('input',values), mode in ('Microphone','Mixed'))
            self.assertEqual(values['play_only'], mode == 'Disabled')
            self.assertEqual(values['virtual_input'],mode in ('Application','Bluetooth + apps','Mixed'))
        values.update(rgb=False, performance='auto')
        self.assertFalse(schema.visible('rgb_rotation',values))
        self.assertFalse(schema.visible('block',values))

    def test_auto_save_before_next_key_and_no_writes_while_browsing(self):
        before = self.b.gate_ms
        keys = iter([ord('2'),ord('1'),curses.KEY_DOWN,*INCREMENT,*INCREMENT,27,27,27])
        checked = []
        def read():
            key = next(keys)
            if key == curses.KEY_UP or (key == 27 and len(checked) == 2):
                checked.append((self.b.gate_ms,preferences.read_all()['gate_ms']))
            return key
        self.win.getch.side_effect = read
        with patch('curses.curs_set'),patch('sampler_menu.screen') as screen, \
                patch('preferences.save',wraps=preferences.save) as save:
            self.assertIsNone(sampi_config.menu(self.win,running=True,runtime=self.runtime))
        self.assertEqual(checked,[(before+i,before+i) for i in range(3)])
        self.assertEqual(save.call_count,2)
        self.assertNotIn('Unsaved changes',[c.args[1] for c in screen.call_args_list])

    def test_back_saves_picker_values_and_typed_numbers_once(self):
        with patch.object(preferences, 'save', wraps=preferences.save) as save:
            # Sampi master, typed at its cursor and accepted with Escape.
            self.menu('1', '2', curses.KEY_DOWN, 10, 21, '4', '6', 27, 27, 27, 27)
            self.assertEqual((self.c.gain.level, preferences.read_all()['volume']), (46, 46))
            # The selectable Back row keeps the last highlighted output count.
            self.menu('1','2', curses.KEY_END, 10, curses.KEY_END, curses.KEY_DOWN, 10, 27, 27, 27, 27)
            self.assertEqual(preferences.read_all()['out_channels'], 1)
            self.assertEqual(self.b.restart_settings, {'out_channels': 0})
            self.assertEqual(save.call_count, 2)
            self.assertFalse(self.b.project.exists())

    def test_back_from_choice_via_left_and_explicit_cancel(self):
        self.menu('1','1',10,curses.KEY_DOWN,curses.KEY_LEFT,'q')
        self.assertEqual(self.b.inputs.mode, 'Apps')
        self.assertTrue(preferences.read_all()['virtual_input'])
        with patch.object(preferences, 'save') as save:
            self.menu('1','1',10,curses.KEY_DOWN,'q','q')
            self.menu('1','2',curses.KEY_DOWN,10,21,'1',7,'q')
            self.menu('1','1',10,27,'q')
            save.assert_not_called()

    def test_typed_text_back_row_and_standalone_review(self):
        self.menu('6','2',10,21,'/','t','m','p',curses.KEY_DOWN,10,27,27,'q')
        self.assertEqual(preferences.read_all()['sample_dir'], '/tmp')
        # The external command still stages its edits until S.
        self.menu('1','2',curses.KEY_END,10,curses.KEY_END,27,'q',curses.KEY_END,10,running=False)
        self.assertEqual(preferences.read_all()['out_channels'], 0)
        self.menu('1','2',curses.KEY_END,10,curses.KEY_END,27,'s',27,27,running=False)
        self.assertEqual(preferences.read_all()['out_channels'], 1)

    def test_volume_cc_during_restart_prompt_keeps_both_values(self):
        def choose(win, title, labels, *a, **kw):
            self.assertEqual(title, 'Restart Sampi?')
            audio_settings.adjust('v 43')
            return 1
        with patch.object(sampi_config, 'choose', side_effect=choose):
            request = self.menu('8','1',curses.KEY_END,*INCREMENT,27,27,27)
        self.assertEqual(request.changed, {'block'})
        self.assertEqual(preferences.read_all()['block'], 257)
        self.assertEqual(preferences.read_all()['volume'], 43)
        self.assertFalse(self.b.project.exists())

    def test_saved_restart_edits_reopen_and_restart_without_extra_write(self):
        self.b.launch_settings = {'block':256}
        self.b.version += 1
        self.assertIsNone(self.menu('8','1',curses.KEY_END,*INCREMENT,*INCREMENT,'q',10))
        self.assertEqual(preferences.read_all()['block'],258)
        self.assertEqual(self.b.launch_settings['block'],256)
        self.assertFalse(self.b.project.exists())
        with patch('preferences.save') as save:
            # Later is remembered across visits. Restart is still available
            # explicitly and must ask before saving a dirty bank.
            self.assertIsNone(self.menu('q'))
            request = self.menu('9', '3', curses.KEY_DOWN, 10)
        self.assertEqual(request.changed,{'block'})
        self.assertTrue(self.b.project.exists())
        save.assert_not_called()

    def test_restart_back_is_shared_with_lcd_and_only_new_edits_ask_again(self):
        from panel_settings import Settings
        panel = self.attach_panel()
        self.b.launch_settings = {'block':256}
        self.assertIsNone(self.menu('8','1',curses.KEY_END,*INCREMENT,'q',curses.KEY_DOWN,27))
        self.assertEqual(self.b.deferred_restart, {'block'})
        with patch.object(sampi_config, 'choose', side_effect=AssertionError('repeated prompt')):
            self.assertIsNone(self.menu('q'))
            self.assertIsNone(self.menu('2','1',curses.KEY_DOWN,*INCREMENT,'q'))
        settings = Settings(panel)
        self.addCleanup(settings.close)
        self.assertEqual(settings.leave(), '')
        settings.assign('block', 512)
        self.assertIsNone(settings.leave())
        self.assertEqual(settings.page.title, 'Restart Sampi?')
        self.assertEqual(settings.key('A'), '')
        self.assertIsNone(self.menu('q'))
        # Manual cancel keeps the cursor on the System menu.
        self.assertIsNone(self.menu('9', '3', curses.KEY_LEFT, 27, 'q'))
        self.assertIsNone(panel.take_restart())
        self.assertEqual(preferences.read_all()['block'], 512)

    def test_hardware_reboot_reminder_does_not_intercept_every_exit(self):
        self.b.hardware_reboot = True
        with patch.object(sampi_config, 'choose', side_effect=AssertionError('repeated reboot reminder')):
            self.assertIsNone(self.menu('q'))

    def test_failed_input_save_rolls_back_and_can_be_retried(self):
        with patch('preferences.save',side_effect=OSError('no space')):
            self.menu('1','1',*NEXT,'r','q')
        self.assertEqual(self.b.inputs.mode,'Mic')
        self.assertFalse(preferences.read_all()['virtual_input'])
        self.menu('1','1',*NEXT,'q')
        self.assertEqual(self.b.inputs.mode,'Apps')
        self.assertTrue(preferences.read_all()['virtual_input'])

    def test_mixed_profile_applies_live_and_defers_only_launch_settings(self):
        profile = self.root/'settings.json'
        profile.write_text(json.dumps(dict(preferences.defaults(),block=512,gate_ms=800,virtual_input=True)))
        with patch('setup_ui.prompt',return_value=str(profile)), \
                patch('sampi_config.choose',side_effect=[1,1,0]) as choose:
            self.menu('6','4','q')
        self.assertEqual(choose.call_args_list[1].args[1],'Import and save these settings?')
        self.assertEqual(preferences.read_all()['block'],512)
        self.assertEqual(self.b.inputs.mode,'Apps')
        self.assertEqual(self.b.gate_ms,800)
        self.assertEqual(set(self.b.restart_settings),{'block'})

    def test_confirm_paste_live_and_persisted(self):
        self.assertFalse(self.b.confirm_paste)
        self.menu('2','2', *([curses.KEY_DOWN]*3), curses.KEY_RIGHT,'s')
        self.assertTrue(self.b.confirm_paste)
        self.assertTrue(preferences.read_all()['confirm_paste'])
        self.assertTrue(self.runtime.snapshot(preferences.defaults())['confirm_paste'])

    def test_live_library_toggle_and_mid_take_guard(self):
        self.addCleanup(self.b.close_library)
        self.menu('6','2',curses.KEY_DOWN,curses.KEY_RIGHT,'s')
        self.assertTrue(self.b.sample_autosave)
        self.assertTrue(preferences.read_all()['sample_autosave'])
        self.assertTrue(self.runtime.snapshot(preferences.defaults())['sample_autosave'])
        self.assertFalse(self.b.autosave)
        self.b.record(0)
        settings = preferences.defaults()
        for key in ('sample_dir','sample_autosave'):
            with self.assertRaisesRegex(ValueError, 'Finish recording'):
                self.runtime.prepare({key}, settings, Mock())
        self.b.release()
        self.menu('6','2',curses.KEY_DOWN,curses.KEY_RIGHT,'s')
        self.assertFalse(self.b.sample_autosave)
        self.assertFalse(preferences.read_all()['sample_autosave'])

    def test_live_silence_stop(self):
        values = preferences.read_all()
        self.assertTrue(schema.visible('silence_ms', values))
        for mode in (dict(raw=True), dict(play_only=True), dict(trim_db=0)):
            self.assertFalse(schema.visible('silence_ms', dict(values, **mode)))
        self.assertFalse(self.runtime.needs_restart({'silence_ms'}, values))
        self.runtime.apply({'silence_ms'}, dict(values, silence_ms=750))
        self.assertEqual(self.runtime.snapshot(values)['silence_ms'], 750)
        self.b.record(0)
        self.assertEqual(self.b.silence_frames, 36000)

    def test_cancelled_radio_change_stays_cancelled_on_next_edit(self):
        with patch('sampi_config.choose',return_value=0) as choice, \
                patch('bluetooth_power.set_radio') as radio:
            self.menu('7','5',10,27,27,'2','1',curses.KEY_DOWN,*INCREMENT,'q')
        self.assertEqual(choice.call_count,1)
        radio.assert_not_called()
        self.assertTrue(preferences.read_all()['bluetooth_enabled'])
        self.assertEqual(preferences.read_all()['gate_ms'],1001)

    def test_session_monitor_does_not_write_configuration(self):
        with patch('preferences.save') as save:
            self.menu('1','1',curses.KEY_END,*NEXT,'q')
        self.assertGreater(self.b.inputs.level,0)
        save.assert_not_called()
        self.assertFalse(self.b.restart_settings)

    def test_navigation_learn_saves_only_after_confirmation(self):
        import calculator
        down = curses.KEY_DOWN
        keys = ('3','4',down,down,10,down,down,10,'g')
        with patch('keypad_config.capture',side_effect=['1',None]), \
                patch('sampi_config.choose',return_value=0), \
                patch('preferences.save') as save:
            self.menu(*keys,'q')
        save.assert_not_called()
        with patch('keypad_config.capture',side_effect='1234'), \
                patch('sampi_config.choose',return_value=0), \
                patch('preferences.save',wraps=preferences.save) as save:
            self.menu(*keys,'q')
        self.assertEqual(save.call_count,1)
        saved = preferences.read_all()
        self.assertEqual([saved[calculator.field(k)] for k in '1234'],list(calculator.NAVIGATE))

    def test_live_input_and_monitor(self):
        self.menu('1','1',*NEXT,*NEXT,curses.KEY_END,*NEXT,'q')
        self.assertEqual(self.b.inputs.mode, 'Bluetooth')
        self.assertEqual(self.b.inputs.level,25)
        self.assertTrue(preferences.read_all()['bluetooth_audio'])
        self.assertNotIn('monitoring', json.loads((self.root/'defaults.json').read_text()))
        self.menu('1','1','d','q')
        self.assertEqual(self.b.inputs.mode, 'Mic')
        self.assertFalse(preferences.read_all()['virtual_input'])

    def test_no_runtime_leaks_or_lost_keys(self):
        audio_settings.save('defaults.json', '{"future_option":{"a":1}}')
        self.b.input_gain = 154
        self.menu('2','1',curses.KEY_DOWN,curses.KEY_DOWN,10,'s')
        self.assertTrue(self.b.normalize)
        self.assertEqual(self.b.input_gain,154)
        self.assertEqual(preferences.read_all()['gain'],100)
        self.assertEqual(json.loads((self.root/'defaults.json').read_text())['future_option'],{'a':1})
        self.assertFalse(self.b.project.exists())

    def test_revert_and_cancel(self):
        self.menu('2','1',*INCREMENT,'r','q',running=False)
        self.menu('1','2',curses.KEY_DOWN,*NEXT,'q',curses.KEY_END,10,running=False)
        self.assertFalse(list(self.root.iterdir()))

    def test_reset_usb_audio_cancel_and_recording_guard(self):
        import usb_audio_reset as usb
        card = usb.Card(2, 'Adapter', '1-1.2', '001/005', '1111:2222', '', (0,), (), 'Sampi')
        with patch.object(usb, 'cards', return_value=[card]) as scan, \
                patch.object(usb, 'reset_command'), patch.object(usb, 'confirmed') as reset:
            self.b.version = 2
            # First Enter picks the card, next Enter accepts the default Cancel.
            self.assertIsNone(self.menu('1','6',10,10,'q'))
            scan.assert_called()
            scan.reset_mock()
            self.b.record(0)
            self.assertIsNone(self.menu('1','6','q'))
            scan.assert_not_called()
            reset.assert_not_called()
            self.assertFalse(self.b.project.exists())

    def test_system_usb_restart_closes_audio_first_relaunches_without_prompt_on_failure(self):
        import os
        import sampler
        import usb_audio_reset as usb
        from startup_status import Status
        card = usb.Card(2, 'Adapter', '1-1.2', '001/005', '1111:2222', '', (0,), (), 'Sampi')
        down = curses.KEY_DOWN
        sd = MagicMock()
        for stream in (sd.RawInputStream, sd.RawOutputStream):
            stream.return_value.__enter__.return_value.latency = .01
        self.win.getmaxyx.return_value = (24,80)
        self.win.getch.side_effect = [ord('v'), ord('9'), ord('3'), down, down, 10, 10, down, 10]
        with patch.dict(os.environ), patch.dict('sys.modules', sounddevice=sd), \
                patch('sys.argv', ['sampler.py', '--tui', '--no-midi']), \
                patch('pathlib.Path.home', return_value=self.root), patch('curses.curs_set'), \
                patch('curses.wrapper', side_effect=lambda f:f(self.win)), \
                patch.object(usb, 'cards', return_value=[card]), patch.object(usb, 'reset_command'), \
                patch.object(usb, 'reset', side_effect=RuntimeError('Card busy')) as reset, \
                patch('builtins.input', side_effect=AssertionError('unexpected prompt')), \
                patch('os.execv') as launch:
            request = sampler.main()
            self.assertEqual(request.usb_card, card)
            for stream in (sd.RawInputStream, sd.RawOutputStream):
                stream.return_value.__exit__.assert_called_once()
            reset.assert_not_called()
            runtime_config.relaunch(request)
            reset.assert_called_once_with(card, interactive=False)
            self.assertEqual(launch.call_args.args[1][2:],
                             ['--tui', '--no-midi', '--project', str(request.project)])
            status = Status(self.b)
            self.assertIn('USB reset failed. Card busy', status.checks)
            self.assertNotIn('SAMPI_USB_RESULT', os.environ)

    def test_external_system_restart_checks_active_service_and_restarts_after_failed_reset(self):
        import restart_menu
        import usb_audio_reset as usb
        down = curses.KEY_DOWN
        card = usb.Card(1, 'USB', '1-1.2', '001/005', '1111:2222', '', (0,), (), 'Sampi')
        events = []
        def service(action, *args):
            events.append(action)
            return 'ActiveState=active\nMainPID=42'
        def reset(target, *, interactive):
            self.assertEqual(target, card)
            self.assertFalse(interactive)
            events.append('reset')
            raise RuntimeError('No permission')
        with patch.object(restart_menu, 'service', side_effect=service), \
                patch.object(usb, 'cards', return_value=[card]) as scan, \
                patch.object(usb, 'reset_command'), patch.object(usb, 'reset', side_effect=reset):
            self.menu('9', '3', down, down, 10, 10, down, 10, 10, 'q', running=False)
            self.assertEqual(events, ['show', 'show', 'stop', 'reset', 'start'])
            self.assertTrue(all(call.kwargs['owner_pid'] == 42 for call in scan.call_args_list))
        with patch.object(restart_menu, 'service', return_value='ActiveState=inactive\nMainPID=0') as run:
            self.menu('9', '3', 10, 'q', running=False)
            self.assertEqual([call.args[0] for call in run.call_args_list], ['show'])

    def test_reset_usb_audio_stages_target_after_saving_bank(self):
        import usb_audio_reset as usb
        other = usb.Card(0, 'Adapter', '1-1.1', '001/004', '1111:2222', '', (0,), (), 'Idle')
        selected = usb.Card(2, 'Adapter', '1-1.2', '001/005', '1111:2222', '', (0,), (), 'Sampi')
        self.b.version = 2
        self.b.lengths[0] = 1
        self.b.audio[0,0] = 4321
        with patch.object(usb, 'cards', return_value=[other,selected]), \
                patch.object(usb, 'reset_command'), patch.object(usb, 'confirmed', return_value=1) as reset, \
                patch('os.execv') as launch, patch('sys.argv', ['sampler.py','--tui','--midi','all']):
            request = self.menu('1','6',curses.KEY_DOWN,10,curses.KEY_DOWN,10)
            reset.assert_not_called()
            self.assertEqual(request.usb_card, selected)
            self.assertTrue(self.b.project.is_file())
            self.assertTrue(runtime_config.ready_to_restart(self.b))
            runtime_config.relaunch(request)
            reset.assert_called_once_with(selected, restart=True)
            self.assertEqual(launch.call_args.args[1][2:],
                             ['--tui','--midi','all','--project',str(self.b.project)])

    def test_external_usb_audio_reset_refresh_and_return(self):
        import usb_audio_reset as usb
        card = usb.Card(1, 'USB', '1-1.2', '001/005', '1111:2222', '', (0,), (), 'Idle')
        with patch.object(usb, 'cards', side_effect=[[],[card],[card],[card]]), \
                patch.object(usb, 'reset_command'), patch.object(usb, 'confirmed') as reset, \
                patch('curses.def_prog_mode'), patch('curses.endwin'), patch('builtins.input'), \
                patch('curses.reset_prog_mode') as resume:
            self.assertIsNone(self.menu('1','6',10,10,curses.KEY_DOWN,10,'q',running=False))
            reset.assert_called_once_with(card)
            resume.assert_called_once()

    def test_dirty_restart_confirm_and_preserve_project(self):
        self.b.version = 2
        self.b.audio[0,0] = 1234
        self.b.lengths[0] = 1
        request = self.menu('8','1',curses.KEY_END,*INCREMENT,'s',curses.KEY_DOWN,10)
        self.assertIsInstance(request,runtime_config.Restart)
        self.assertEqual(preferences.read_all()['block'],257)
        restored = Bank(48000,257,48000)
        storage.load(restored,48000,self.b.project)
        self.assertEqual(restored.audio[0,0],1234)
        args = runtime_config.launch_args(['--tui','--block=128','--midi','all','--project','old.zip'],request)
        self.assertEqual(args,['--tui','--midi','all','--project',str(self.b.project)])

    def test_reject_incompatible_bank_or_active_recording(self):
        storage.save(self.b,48000,self.b.project)
        v = dict(preferences.defaults(), rate=44100)
        self.assertIsNotNone(self.runtime.prepare(['rate'], v, lambda dirty: True))
        self.b.record(0)
        with self.assertRaisesRegex(ValueError, 'Finish'):
            self.runtime.prepare(['block'], v, lambda dirty: True)

    def test_restart_preserves_no_defaults_and_midi_override(self):
        request = runtime_config.Restart(frozenset({'reconnect','voices'}), None)
        with patch('sys.argv',['sampler.py','--no-defaults','--midi','all','--voices=8']), patch('os.execv') as launch:
            runtime_config.relaunch(request)
        self.assertEqual(launch.call_args.args[1][2:],
                         ['--no-defaults','--midi','all','--resume-settings=reconnect,voices'])

    def test_relaunch_arguments(self):
        request = runtime_config.Restart(frozenset({'virtual_input','bluetooth_audio'}), None)
        with patch('sys.argv',['sampler.py','--tui','--input','2','--no-virtual-input','--output=HDMI']), \
                patch('os.execv') as launch:
            runtime_config.relaunch(request)
        self.assertEqual(launch.call_args.args[1][2:], ['--tui','--output=HDMI'])

    def test_startup_override_inventory_and_saved_route_take_precedence_on_restart(self):
        import launch_flags
        args = ['--headless','--bank','--no-sync','--midi','auto','--ble=MyDevice',
                '--reconnect','private','--rate=44100','--output','private']
        self.assertEqual(launch_flags.overrides(args),
                         ('--no-sync', '--midi auto', '--ble', '--reconnect', '--rate', '--output'))
        self.b.launch_flags = launch_flags.overrides(args)
        self.runtime.glitches.reconnecting = ''
        overview = sampi_config.system_overview(preferences.defaults(), self.runtime)
        self.assertIn('Launch override: --midi auto', overview)
        file = self.root/'sampi.env'
        file.write_text('OPTIONS="--bank --midi auto --sync --output=private"\n')
        self.assertEqual(launch_flags.service_flags(file), ('--midi auto', '--sync', '--output'))
        for setting in ('route','usb_filter','ble','port'):
            request = runtime_config.Restart(frozenset({setting}),None)
            self.assertEqual(runtime_config.launch_args(args, request),
                             ['--headless','--bank','--no-sync','--rate=44100','--output','private'])

    def test_tui_returns_restart_after_closing_audio(self):
        import sampler
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        sd.RawInputStream.return_value.__enter__.return_value.latency = .01
        self.win.getmaxyx.return_value = (24,80)
        self.win.getch.side_effect = [ord('v'),ord('8'),ord('1'),curses.KEY_END,
                                      *INCREMENT,ord('s'),curses.KEY_DOWN,10]
        with patch.dict('sys.modules',sounddevice=sd), patch('sys.argv',['sampler.py','--tui','--no-midi']), \
                patch('pathlib.Path.home',return_value=self.root), patch('curses.curs_set'), \
                patch('curses.wrapper',side_effect=lambda f:f(self.win)):
            request = sampler.main()
        self.assertIsInstance(request,runtime_config.Restart)
        sd.RawInputStream.return_value.__exit__.assert_called_once()
        sd.RawOutputStream.return_value.__exit__.assert_called_once()

    def test_no_restart_for_midi_mapping(self):
        self.menu('3','2',*NEXT,'q')
        self.assertEqual(self.b.mapping['play'],47)
        self.assertEqual(preferences.read_all()['midi_play'],47)

    def test_explicit_repair_keeps_original(self):
        audio_settings.save('defaults.json', '{malformed')
        preferences.save(preferences.defaults(), {})
        backup, = self.root.glob('backup-*')
        self.assertEqual((backup/'defaults.json').read_text().strip(), '{malformed')
        self.assertEqual(preferences.read_all(),preferences.defaults())

    def test_failure_to_switch_input_keeps_mode(self):
        self.b.inputs.open_apps = Mock(side_effect=RuntimeError('audio unavailable'))
        self.menu('1','1',*NEXT,'s','q',curses.KEY_END,10)
        self.assertEqual(self.b.inputs.mode, 'Mic')
        self.assertFalse(preferences.read_all()['virtual_input'])

    def test_relaunch_respects_unrelated_overrides(self):
        request = runtime_config.Restart(frozenset({'voices'}),None)
        args = runtime_config.launch_args(['--tui','--block','512','--voices','16','--no-midi'],request)
        self.assertEqual(args,['--tui','--block','512','--no-midi'])
