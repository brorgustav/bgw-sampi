from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import controllers
import audio_settings
import numpad_wizard as wizard
import preferences
import sampi_config
import pad_layout


ADDRESS = 'AA:BB:CC:DD:EE:FF'
DEVICE = 'Device ' + ADDRESS + ' My Pad'
PAIRED = '  Paired: yes\n  Trusted: yes\n  Connected: yes'


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        for mock in (patch.dict('sys.modules', evdev=MagicMock()),
                     patch('numpad_wizard.shutil.which', return_value='bluetoothctl')):
            mock.start()
            self.addCleanup(mock.stop)
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (20, 72)
        self.values = preferences.defaults()

    def test_gamepad_pairing_checks_selected_device_without_replacing_numpad(self):
        self.values.update(keypad_device='/dev/input/by-id/usb-Pad-event-kbd',exclusive_numpad=True)
        old = self.values.copy()
        devices = 'Device 11:22:33:44:55:66 An audio device\nDevice '+ADDRESS+' 8BitDo SN30 Pro'
        for button in (None, 'Button SOUTH'):
            with patch.object(wizard, 'ctl', side_effect=['Powered: yes', devices, 'Paired: no',
                              'Paired: yes', '', '', PAIRED]) as ctl, patch.object(wizard, 'pair') as pair, \
                    patch('keypad_config.capture', return_value=button) as test:
                message = wizard.wizard(self.win, self.values, MagicMock(side_effect=[1,0,0]), gamepad=True)
            pair.assert_called_once_with(self.win, ADDRESS, gamepad=True)
            ctl.assert_any_call('trust', ADDRESS)
            self.assertEqual(test.call_args.kwargs['bluetooth_id'], 'bt:'+ADDRESS)
            self.assertTrue(test.call_args.kwargs['gamepad_only'])
            self.assertEqual(self.values, old if button is None else dict(old, gamepad='on'))
            self.assertIn('cancelled' if button is None else 'Bottom face', message)

    def test_scanner_keeps_named_and_known(self):
        other = '11:22:33:44:55:66'
        devices = wizard.candidates(DEVICE+'\nDevice '+other+' Headphones',
                    '[NEW] '+DEVICE+'\n[CHG] '+DEVICE+' RSSI: -32', '')
        self.assertEqual(devices, [(ADDRESS,'My Pad'), (other,'Headphones')])

    def test_already_paired_never_pair_again(self):
        with patch.object(wizard, 'ctl', return_value=PAIRED) as ctl, patch.object(wizard,'pair') as pair:
            self.assertEqual(wizard.connect(self.win, ADDRESS), 'bt:'+ADDRESS)
            pair.assert_not_called()
            self.assertTrue(all(c.args == ('info',ADDRESS) for c in ctl.call_args_list))

    def test_fresh_pair_trust_connect(self):
        with patch.object(wizard,'ctl',side_effect=['Paired: no','Paired: yes','','',PAIRED]) as ctl, \
                patch.object(wizard,'pair') as pair:
            self.assertEqual(wizard.connect(self.win, ADDRESS), 'bt:'+ADDRESS)
            pair.assert_called_once_with(self.win, ADDRESS)
            ctl.assert_any_call('trust',ADDRESS)
            ctl.assert_any_call('--timeout','15','connect',ADDRESS,seconds=18,optional=True)

    def test_cancel_after_connect_preserves_usb(self):
        self.values.update(keypad_device='/dev/input/by-id/usb-Pad-event-kbd',exclusive_numpad=True)
        old = self.values.copy()
        with patch.object(wizard,'ctl',side_effect=['Powered: yes',DEVICE,PAIRED,PAIRED]), \
                patch.object(wizard,'test_key',return_value=None):
            wizard.wizard(self.win,self.values,MagicMock(side_effect=[1,0,0]))
        self.assertEqual(self.values, old)

    def test_failure_does_not_change_settings(self):
        with patch.object(wizard,'ctl',side_effect=['Powered: yes',DEVICE,'Paired: no','Paired: no']), \
                patch.object(wizard,'pair'), patch.object(wizard,'test_key') as test:
            wizard.wizard(self.win,self.values,MagicMock(side_effect=[1,0,0,2]))
            test.assert_not_called()
        self.assertEqual(self.values, preferences.defaults())

    def test_decline_or_cancel_selection_keeps_existing_controller(self):
        for answer in (1, None):
            values = dict(self.values, keypad_device='/dev/input/by-id/usb-Pad-event-kbd',
                          calculator=True, exclusive_numpad=True, route='usb')
            before = values.copy()
            choose = MagicMock(side_effect=[1, 0, 0, answer])
            with self.subTest(answer=answer), patch.object(
                    wizard, 'ctl', side_effect=['Powered: yes', DEVICE, PAIRED, PAIRED]), patch.object(
                    wizard, 'test_key', return_value='1'):
                wizard.wizard(self.win, values, choose)
                self.assertEqual(values, before)
                self.assertEqual(choose.call_count, 4)

    def test_primary_and_additional_choices(self):
        usb = '/dev/input/by-id/usb-Pad-event-kbd'
        bt = 'bt:' + ADDRESS
        for answer in (0, 2, 3, 4):
            other = controllers.profile('bt:11:22:33:44:55:66')
            values = dict(self.values, keypad_device=usb,
                          extra_pads=[controllers.profile(bt.lower()), other])
            choose = MagicMock(side_effect=[1, 0, 0, answer])
            with self.subTest(answer=answer), patch.object(
                    wizard, 'ctl', side_effect=['Powered: yes', DEVICE, PAIRED, PAIRED]), patch.object(
                    wizard, 'test_key', return_value='1'):
                wizard.wizard(self.win, values, choose)
                preferences.validate(values)
                self.assertTrue(values['calculator'])
                if answer in (0, 2):
                    self.assertEqual(values['keypad_device'], bt)
                    self.assertEqual(values['exclusive_numpad'], answer == 0)
                    self.assertEqual(values['extra_pads'], [other])
                else:
                    self.assertEqual(values['keypad_device'], usb)
                    self.assertEqual(values['extra_pads'][0]['isolated'], answer == 3)
                    self.assertEqual(values['extra_pads'][1:], [other])

    def test_wizard_from_calculator_and_save(self):
        with tempfile.TemporaryDirectory() as d, patch.object(audio_settings,'ROOT',Path(d)), \
                patch.object(wizard,'ctl',side_effect=['Powered: no','','[NEW] '+DEVICE,DEVICE,PAIRED,PAIRED]), \
                patch.object(wizard.calculator,'LocalPad') as pad:
            pad.return_value.poll.return_value = '1'
            self.win.getch.side_effect = [ord('b'),10,10,10,10,10,ord('s')]
            self.assertEqual(sampi_config.edit(self.win,'Calculator controls',self.values),'save')
            pad.assert_called_once_with('bt:'+ADDRESS)
            pad.return_value.close.assert_called_once()
            preferences.save(self.values,preferences.defaults())
            saved = preferences.read_all()
            self.assertTrue(saved['calculator'] and saved['exclusive_numpad'])
            self.assertEqual(saved['keypad_device'],'bt:'+ADDRESS)

    def test_bottom_left_layout(self):
        self.assertEqual(pad_layout.cell(0),(3,0))
        self.assertEqual(pad_layout.cell(15),(0,3))
        self.assertEqual(pad_layout.pixels(0),(48,49,56,57))
        self.assertEqual(sorted(p for i in range(16) for p in pad_layout.pixels(i)),list(range(64)))
        self.assertEqual(pad_layout.move(0, -1, 0), 4)
        self.assertEqual(pad_layout.move(4, 1, 0), 0)
