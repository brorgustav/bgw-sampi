import curses
import unittest
from unittest.mock import Mock, patch
import numpy as np
from bank import Bank
from input_router import Inputs
from terminal_ui import Controls
from input_view import waveform


class Routing(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 4)
        self.apps = Mock(active=True)
        self.r = self.b.inputs = Inputs(self.b, 4, 'Mic', Mock(), lambda bt: self.apps)
        self.r.mic = object()
        self.ui = Controls(self.b, Mock(level=50))

    def test_input_strip_resets_to_launch_source(self):
        import grid_keys
        self.b.record_button.strip = True
        self.b.record_button.index = grid_keys.RECORD_STRIP.index('input_source')
        self.r.switch('Mix + BT')
        grid_keys.reset_strip(self.ui)
        self.assertEqual(self.r.mode, 'Mic')
        self.apps.set_bluetooth.assert_called_with(False)
        self.assertIs(self.r.virtual, self.apps)  # Keep the existing app capture available.

    def test_retry_backoff_preserves_selected_sources(self):
        router = self.r
        router.switch('Mix + BT')
        router.auto_retry = True
        self.apps.active = False
        recovered = Mock(active=True)
        router.open_apps = Mock(side_effect=[OSError('unavailable'), recovered])
        with patch('input_router.time.monotonic') as clock:
            clock.return_value = 10.
            router.poll()
            self.assertTrue(self.b.input_offline)
            clock.return_value = 11.
            router.poll()
            router.open_apps.assert_not_called()
            clock.return_value = 12.
            router.poll()
            self.assertEqual(router.error, 'unavailable')
            clock.return_value = 15.
            router.poll()
            router.open_apps.assert_called_once_with(True)
            clock.return_value = 16.
            router.poll()
            self.assertFalse(self.b.input_offline)
            self.assertIs(router.virtual, recovered)
            self.assertEqual(router.mode, 'Mix + BT')
            self.assertEqual(router.error, '')
            recovered.set_bluetooth.assert_called_once_with(True)

    def test_source_knob_ranges_are_shared_and_preserve_single_inputs(self):
        import grid_keys
        from standalone import Panel
        from types import SimpleNamespace
        panel = SimpleNamespace(b=self.b)
        for raw in range(128):
            mode = (('Mic', 'Apps', 'Bluetooth')[raw // 32] if raw < 96 else
                    'Mix' if raw < 112 else 'Mix + BT')
            grid_keys.set_strip_value(self.ui, raw, 'input_source')
            Panel.edit_knob(panel, 'input', raw)
            self.assertEqual(self.r.mode, mode)
            self.assertEqual(panel.input_choice, mode)

    def test_stereo_and_monitor(self):
        self.r.set_monitor(100)
        self.r.feed(0, np.array([30000, 0, -30000, 0], np.int16), 2)
        out = np.array([4000, 0, -4000, 0], np.int16)
        self.r.render(out, 2)
        np.testing.assert_allclose(out, np.array([34000, 30000, -34000, -30000])*32766/34000, atol=1)
        self.assertEqual(self.b.peak, 30000)

    def test_switch_and_record(self):
        for key in ('o', curses.KEY_RIGHT, '+', '+', 'Enter'):
            self.ui.press(key)
        self.apps.set_bluetooth.assert_called_with(True)
        self.assertEqual(self.ui.press('a'), 'routes')
        self.r.switch('Mix')
        self.b.record(0)
        with self.assertRaises(ValueError):
            self.r.switch('Mic')
        self.r.capture(np.full(4, 30000, np.int16), 1)
        self.r.feed(0, np.full(4, 20000, np.int16), 1)
        self.assertEqual(self.b.peak, 25000)
        self.b.release()
        self.r.switch('Mic')
        self.apps.set_bluetooth.assert_called_with(False)
        self.r.capture(np.full(4, 30000, np.int16), 1)
        self.assertEqual(self.b.peak, 0)

    def test_four_keys_use_source_gain_monitor_and_back(self):
        right, left = curses.KEY_RIGHT, curses.KEY_LEFT
        ui = self.ui
        for key in ('o', right, '+', left):
            ui.press(key)
        self.assertEqual((self.r.mode, ui.input_choice), ('Mic', 'Mic'))
        self.assertEqual(ui.mode, 'inputs')
        for key in (right, '+', right, '-', right, '+', left, '-', right, '+', right):
            ui.press(key)
        self.assertEqual(self.r.mode, 'Apps')
        self.assertEqual(self.b.input_gain, 105)
        self.assertNotEqual(self.r.monitor_mode, 'Off')
        for _ in range(3):
            ui.press('-')
        self.assertEqual(ui.press(right), 'routes')
        ui.press('-')
        ui.press(right)
        self.assertFalse(ui.mode)

    def test_offline_keeps_take_and_retries(self):
        self.r.switch('Bluetooth')
        self.b.record()
        self.r.capture(np.full(4, 1200, np.int16), 1)
        self.apps.active = False
        self.r.poll()
        self.assertTrue(self.b.input_offline)
        self.assertFalse(self.b.recording)
        self.assertEqual(self.b.lengths[0], 4)
        self.b.play()
        out = np.zeros((4, 2), np.int16)
        self.b.render(out, 2)
        self.assertTrue(out.any())
        self.apps = Mock(active=True)
        self.ui.press('o')
        self.ui.press('Enter')
        self.assertIs(self.r.virtual, self.apps)
        self.assertFalse(self.b.input_offline)

    def test_immediate_new_take_discards_monitor_queue(self):
        self.r.set_monitor(100, True)
        self.b.record()
        self.r.feed(0, np.full(4, 1234, np.int16), 1)
        self.b.release()
        self.b.record()
        out = np.zeros(4, np.int16)
        self.r.render(out, 1)
        self.assertFalse(out.any())
        self.r.feed(0, np.full(4, 99, np.int16), 1)
        self.r.render(out, 1)
        self.assertEqual(out.tolist(), [99]*4)

    def test_short_clip(self):
        self.b.lengths[0] = 1
        self.b.audio[0, 0] = -32768
        waveform(self.ui, Mock(), 12, 80, 48000)
        self.assertEqual(self.ui.overview[3], '@'*78)

    def test_idle_and_record_only_monitor(self):
        self.check_monitor('Mic')

    def test_bluetooth_record_only_monitor(self):
        self.check_monitor('Bluetooth')

    def check_monitor(self, mode):
        self.r.switch(mode)
        self.r.set_monitor(0)
        def listen(expected):
            self.r.feed(int(mode == 'Bluetooth'), np.full(4, 4000, np.int16), 1)
            out = np.full(8, 10, np.int16)
            self.r.render(out, 2)
            self.assertEqual(out.tolist(), [10+expected]*8)
        listen(0)
        self.ui.press("'")
        listen(1000)
        self.ui.press("'")
        listen(0)
        self.ui.press('o')
        self.ui.press('t')
        listen(0)
        self.ui.press('r')
        listen(0)
        self.ui.press('1')
        listen(1000)
        self.ui.press('r')
        listen(0)
        self.ui.press('m')
        self.ui.press('o')
        self.assertEqual(self.b.audio[0,0], 4000)
