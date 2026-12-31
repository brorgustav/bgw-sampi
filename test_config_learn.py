import unittest
from unittest.mock import MagicMock, patch
from types import SimpleNamespace
import controller_setup
import midi_settings as midi
import preferences
import sampi_config


class Learn(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (24,80)
        self.m = MagicMock()
        self.m.get_input_names.return_value = ['Midi Through:0', 'Keys 20:0']
        self.device = self.m.open_input.return_value.__enter__.return_value
        mock = patch.dict('sys.modules', mido=self.m)
        mock.start()
        self.addCleanup(mock.stop)
        self.v = preferences.defaults()

    def edit(self, key, *responses):
        self.win.getch.side_effect = [ord('l'), *responses, 27]
        sampi_config.edit(self.win, 'MIDI assignments', self.v, 'midi_'+key)

    def test_manual_strip_swap(self):
        import curses
        for response, expected in [(27, (90,91)), (10, (91,90))]:
            self.win.getch.side_effect = [curses.KEY_RIGHT, curses.KEY_UP, curses.KEY_RIGHT, response, 27]
            sampi_config.edit(self.win, 'MIDI assignments', self.v, 'midi_strip_left')
            self.assertEqual((self.v['midi_strip_left'], self.v['midi_strip_right']), expected)
            preferences.validate(self.v)

    def test_all_inputs(self):
        self.m.get_input_names.return_value = ['Midi Through:0', 'USB', 'Gone', 'BLE']
        usb, ble = MagicMock(), MagicMock()
        self.m.open_input.side_effect = [usb, OSError('gone'), ble]
        usb.__enter__.return_value.poll.return_value = SimpleNamespace(type='clock')
        ble.__enter__.return_value.poll.return_value = SimpleNamespace(type='control_change', control=3, channel=9)
        self.edit('pedal', -1, 10)
        self.assertEqual(self.v['midi_pedal'], 3)
        usb.__enter__.return_value.poll.assert_called_once()
        usb.__exit__.assert_called_once()
        ble.__exit__.assert_called_once()

    def test_disconnect_and_cancel(self):
        self.m.get_input_names.return_value = ['USB', 'BLE']
        usb, ble = MagicMock(), MagicMock()
        self.m.open_input.side_effect = [usb, ble]
        usb.__enter__.return_value.poll.side_effect = OSError('gone')
        ble.__enter__.return_value.poll.return_value = None
        self.edit('pedal', -1, 27)
        self.assertEqual(self.v, preferences.defaults())
        usb.__exit__.assert_called_once()
        ble.__exit__.assert_called_once()

    def test_global(self):
        self.device.poll.side_effect = [
            SimpleNamespace(type='note_on', note=50, velocity=0, channel=0),
            SimpleNamespace(type='note_on', note=24, velocity=100, channel=2)]
        self.edit('play', -1, 10)
        self.assertEqual(self.v['midi_play'],24)
        self.m.open_input.assert_called_once_with('Keys 20:0')
        self.m.open_input.return_value.__exit__.assert_called_once()
        self.win.timeout.assert_called_with(-1)

    def test_cancel_and_swap(self):
        self.device.poll.return_value = SimpleNamespace(type='control_change',control=72,channel=0)
        self.edit('pedal', -1, 27)
        self.assertEqual(self.v,preferences.defaults())
        self.edit('pedal', -1, 10)
        self.assertEqual((self.v['midi_pedal'],self.v['midi_preroll_ms']),(72,64))

    def test_strip_knob_learn(self):
        self.device.poll.return_value = SimpleNamespace(type='control_change',control=69,channel=0)
        self.edit('strip_knob', -1, 10)
        self.assertEqual((self.v['midi_strip_knob'],self.v['midi_sync']),(69,22))
        preferences.validate(self.v)

    def test_bad_range(self):
        for note in (64,113):
            self.device.poll.return_value = SimpleNamespace(type='note_on',note=note,channel=0,velocity=1)
            self.edit('play',-1)
            self.assertEqual(self.v,preferences.defaults())

    def test_device(self):
        self.win.getch.return_value = -1
        self.device.poll.side_effect = [SimpleNamespace(type='control_change',control=n,channel=c)
                                        for n,c in [(4,0),(121,1),(3,1)]]
        index = midi.mapping_fields(midi.LABELS, self.v['pad_ab']).index('pedal')
        choose = MagicMock(side_effect=[0,2,2,6,index,0,None,None])
        controller_setup.midi_menu(self.win,self.v,choose)
        rows = choose.call_args_list[4].args[2]
        self.assertTrue(rows[index].startswith('Record CC'))
        self.assertFalse(any(row.startswith(('Layer A CC', 'Layer B CC')) for row in rows))
        profile = next(iter(self.v['midi_devices'].values()))
        self.assertEqual(profile['mapping']['pedal'],3)
        self.assertEqual(self.v['midi_pedal'],64)
        preferences.validate(self.v)

    def test_cancel_listening(self):
        self.edit('play',27)
        self.device.poll.assert_not_called()
        self.assertEqual(self.v,preferences.defaults())
