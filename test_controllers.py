from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

import audio_settings
from bank import Bank
import calculator
import controllers
import preferences
import sampler
import sampi_config
from terminal_ui import Controls

USB = '/dev/input/by-id/usb-Pad-event-kbd'
BT = 'bt:AA:BB:CC:DD:EE:FF'


class Controllers(unittest.TestCase):
    def setUp(self):
        self.bank = Bank(64, 16)
        self.bank.lengths[:] = [8] * 16
        self.controls = Controls(self.bank, None, True)
        self.extra = controllers.profile(BT, True)
        self.hub = controllers.Hub(self.controls, USB, False, [self.extra])
        self.usb, self.bt = [item[0] for item in self.hub.queue]

    def test_shared_instrument_independent_key_releases(self):
        from dataclasses import replace
        b = self.bank
        b.pads[3] = replace(b.pads[3], mode='gate')
        self.controls.select(3)
        self.controls.press('/')
        usb, bt = list(self.hub.queue)
        def send(device, key):
            self.hub.dispatch((key, device[1], device[2]))
        send(usb, '0')
        send(bt, '2')
        send(usb, '2')
        self.assertEqual(len(b.voices), 2)
        send(usb, calculator.KeyUp('2'))
        self.assertEqual(list(b.voices), [(bt[2], '2')])
        self.assertEqual(b.voices[bt[2], '2'][:3], (3, 0., 2**(13/12)))
        send(bt, calculator.KeyUp('2'))
        self.assertFalse(b.voices)
        self.assertEqual(b.control_slot, 3)

    def test_gate_keyup_and_one_shot(self):
        from dataclasses import replace
        import numpy as np
        b = self.bank
        b.pads[0] = replace(b.pads[0], mode='gate')
        b.audio[0, :8] = 100
        b.audio[1, :8] = 200
        self.usb.device = MagicMock()
        self.usb.keys = {79: '1', 80: '2'}
        self.bt.device = MagicMock()
        def event(code, value):
            return SimpleNamespace(type=1, value=value, code=code)
        self.usb.device.read.side_effect = [
            [event(79, 1), event(79, 2), event(80, 1)],
            [event(79, 0), event(80, 0)]]
        for _ in range(2):
            self.hub.dispatch(self.hub.poll())
        out = np.empty(2, dtype='i2')
        b.render(out, 1)
        self.assertEqual(out.tolist(), [300, 300])
        for _ in range(2):
            self.hub.dispatch(self.hub.poll())
        b.render(out, 1)
        self.assertEqual(out.tolist(), [200, 200])

    def test_gate_survives_other_device_release(self):
        from dataclasses import replace
        self.bank.pads[0] = replace(self.bank.pads[0], mode='gate')
        self.usb.pending.extend(['1', calculator.KeyUp('1')])
        self.bt.pending.extend(['1', calculator.KeyUp('1')])
        for _ in range(3):
            self.hub.dispatch(self.hub.poll())
        self.assertEqual(self.bank.gates[0], ('pad:' + BT, '1'))
        self.hub.dispatch(self.hub.poll())
        self.assertIsNone(self.bank.gates[0])

    def test_physical_pads_follow_in_trim(self):
        self.controls.press('z')
        self.extra.update(independent=True)
        self.usb.pending.extend(['1', calculator.KeyUp('1')])
        self.bt.pending.extend(['2', '2'])
        for expected in [0, 1, 1, 1]:
            self.hub.dispatch(self.hub.poll())
            self.assertEqual(self.controls.mode, 'trim')
            self.assertEqual(self.controls.selected, expected)
        self.controls.press('.')
        self.assertEqual(self.bank.bounds(1), (1, 8))
        self.assertEqual(self.bank.bounds(0), (0, 8))

    def test_round_robin_and_midi(self):
        self.assertFalse(self.usb.exclusive)
        self.assertTrue(self.bt.exclusive)
        self.usb.pending.extend(['1', '3'])
        self.bt.pending.append('2')
        with patch.object(self.bank, 'trigger') as play:
            self.hub.dispatch(self.hub.poll())
            self.hub.dispatch(self.hub.poll())
            self.bank.midi(SimpleNamespace(type='note_on', note=51, velocity=100), 'port:keys')
            self.hub.dispatch(self.hub.poll())
            self.assertEqual([x.args[0] for x in play.call_args_list], [0, 1, 3, 2])
        self.assertEqual(self.controls.source, 'terminal')

    def test_page_and_mapping(self):
        self.extra.update(independent=True, keys={'0':'Switch page', '1':'Page pad 1', '2':'Play slot 16'})
        self.hub.queue.rotate(-1)  # Bluetooth changes page before USB plays.
        self.bt.pending.extend(['0', '1', '2'])
        self.usb.pending.extend(['1', '2'])
        for _ in range(3):
            self.hub.dispatch(self.hub.poll())
        self.assertEqual(self.hub.slots['pad:' + BT], 9)
        self.assertEqual(self.controls.selected, 9)
        for _ in range(2):
            self.hub.dispatch(self.hub.poll())
        self.assertEqual(self.hub.slots['pad:' + BT], 15)
        self.assertEqual(self.controls.selected, 15)

    def test_device_action_does_not_replace_shared_map_during_dispatch(self):
        # A device action can open an editor which polls other keyboards.
        c, hub = self.controls, self.hub
        shared = c.keymap
        custom = dict(self.extra, keys={'1': 'Play slot 4'})
        usb, bt = hub.queue
        def editor(*args, **kwargs):
            play.side_effect = None
            self.assertIs(c.keymap, shared)
            hub.remap({'1': 'Play slot 6'})
            hub.dispatch(('1', usb[1], usb[2]))
        with patch.object(c, 'hit_slot', side_effect=editor) as play:
            hub.dispatch(('1', custom, bt[2]))
        self.assertEqual([call.args[0] for call in play.call_args_list], [3, 5])
        self.assertEqual(custom['keys'], {'1': 'Play slot 4'})
        self.assertEqual(c.keymap['1'], 'Play slot 6')

    def test_extra_pad_map_blocks_default_keys_and_incomplete_power_chords(self):
        self.controls.keymap.update({'1':'Copy pad', '3':'Paste pad', '4':'Undo'})
        self.extra['keys'] = {'1':'Copy pad','2':'Play slot 16'}
        self.hub.remap({})
        self.assertEqual(self.bt.allowed, {'1','2'})
        self.assertFalse(self.bt.reboot_keys)
        self.assertTrue(self.usb.reboot_keys)
        self.hub.dispatch(('Enter', self.extra, 'pad:'+BT))
        self.assertIsNone(self.bank.record_button.source)
        self.extra['keys'].clear()
        self.hub.remap({})
        self.assertIn('Enter', self.bt.allowed)
        self.assertTrue(self.bt.reboot_keys)

    def test_disconnect_and_rejoin(self):
        self.usb.device = MagicMock()
        self.bt.device = MagicMock()
        self.usb.pending.append('Enter')
        self.bt.pending.append('Enter')
        for _ in range(2):
            self.hub.dispatch(self.hub.poll())
        self.assertFalse(self.bank.recording)
        self.bank.trigger(1)
        self.assertEqual(self.bank.owner, ('record-button', ('pad:' + USB, 'Enter')))
        self.bt.device.read.side_effect = OSError()
        self.assertIsNone(self.hub.poll())
        self.assertTrue(self.bank.recording)
        self.usb.device.read.side_effect = OSError()
        self.assertIsNone(self.hub.poll())
        self.assertFalse(self.bank.recording)
        self.usb.retry = 0
        with patch.dict('sys.modules', evdev=MagicMock()):
            self.hub.poll()
        self.assertIsNotNone(self.usb.device)
        self.hub.close()
        self.assertIsNone(self.usb.device)

    def test_settings_and_repair(self):
        original = dict(preferences.defaults(), keypad_device=USB)
        values = original.copy()
        controllers.remember(values, BT, True, True)
        with patch.object(sampi_config, 'choose', side_effect=[3, 5, 1, None]):
            sampi_config.edit_pad(None, values, 0)
        controllers.remember(values, BT.lower(), True, False)
        self.assertEqual(original['extra_pads'], [])
        self.assertEqual(len(values['extra_pads']), 1)
        pad = values['extra_pads'][0]
        self.assertTrue(pad['independent'])
        self.assertFalse(pad['isolated'])
        self.assertEqual(pad['keys']['1'], 'Disabled')
        with TemporaryDirectory() as root, patch.object(audio_settings, 'ROOT', Path(root)):
            preferences.save(values, preferences.defaults())
            self.assertEqual(preferences.read_all(), values)

    def test_invalid_profiles(self):
        for bad in [dict(self.extra, keys={'Q': 'Undo'}), dict(self.extra, isolated=1),
                    dict(self.extra, path='/dev/input/event1'), dict(self.extra, path=BT.lower())]:
            with self.assertRaises(ValueError):
                controllers.validate(USB, [self.extra, bad])

    def test_headless_numpad_without_midi(self):
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .005
        argv = ['sampler.py', '--no-defaults', '--headless', '--numpad', USB, '--demo', '--no-midi']
        with patch.dict('sys.modules', sounddevice=sd), patch('sys.argv', argv), \
                patch('hardware.select'), patch('sampler.output_device'), \
                patch.object(calculator, 'LocalPad') as pad, patch.object(Bank, 'trigger') as play, \
                patch('sampler.time.sleep', side_effect=KeyboardInterrupt):
            pad.return_value.poll.side_effect = ['2', None]
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
            self.assertEqual(play.call_args.args[0], 1)
            pad.return_value.close.assert_called_once()
