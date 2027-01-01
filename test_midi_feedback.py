"""MIDI feedback with a real renderer, fake ports, and no system MIDI traffic."""
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from bank import Bank
import config_schema
import hardware_setup
from midi_feedback import Feedback, PULSE, resolve
from pad_layout import MAX_SLOTS
import preferences
import sampi_config
from samples import Pad, put


def message(kind, **data):
    return SimpleNamespace(type=kind, **data)


class Port:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, msg):
        self.sent.append(msg)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True


class PadLights(unittest.TestCase):
    def setUp(self):
        self.b = Bank(512, 64, 8000, preroll_ms=0, trim_db=0)
        self.opts = dict(preferences.defaults(), led_output='Pads 13:1', led_channel=3)
        self.led = Feedback(self.b, self.opts)
        self.mido = SimpleNamespace(Message=message, get_output_names=Mock(return_value=['Pads 42:1']))
        for i in range(3):
            put(self.b, i, np.full(32, 5000, 'i2'), Pad(), 100)

    def test_blank_output_disables_sender_and_does_not_change_audio(self):
        values = preferences.defaults()
        disabled = Feedback(self.b, values)
        with patch.object(disabled.thread, 'start') as start:
            disabled.start()
            self.assertEqual(disabled.status, 'Off')
            disabled.close()
            start.assert_not_called()
        self.assertIsNone(self.b.led_hits)
        page = config_schema.path_for('led_output')[1]
        self.assertEqual(page.visible(values), ['led_output'])
        self.assertEqual(set(page.visible(self.opts)), set(preferences.SECTIONS['MIDI pad lights']))
        self.assertEqual(hardware_setup.requested(self.opts, values), {'midi'})
        self.assertEqual(config_schema.scope('led_output', values, self.opts, True), 'Restart')
        b = self.b
        out = np.empty(64, 'i2')
        b.trigger(0)
        b.render(out, 1)
        self.assertIsNone(b.led_hits)
        b.led_hits = 0
        b.trigger(0)
        actual = np.empty_like(out)
        b.render(actual, 1)
        np.testing.assert_array_equal(out, actual)
        self.assertEqual(b.led_hits, 1)

    def test_short_hits_survive_silent_block_and_only_changes_are_sent(self):
        b, port = self.b, Port()
        b.led_hits = 0
        led = self.led
        first = led.snapshot(0)
        self.assertEqual(list(first.values())[:4], [48,12,12,0])
        led.send(self.mido, port, first)
        self.assertEqual(len(port.sent), 16)
        led.send(self.mido, port, led.snapshot(.01))
        self.assertEqual(len(port.sent), 16)
        b.trigger(0)
        for _ in range(3):
            b.render(np.empty(64,'i2'),1)
        self.assertFalse(b.rendered_pads)
        led.send(self.mido, port, led.snapshot(1))
        self.assertEqual(len(port.sent), 17)
        self.assertEqual(vars(port.sent[-1]), dict(type='note_on', channel=2, note=48, velocity=96))
        self.assertEqual(led.snapshot(1+PULSE/2)[48], 96)
        self.assertEqual(led.snapshot(1+PULSE)[48], 48)
        b.load_generation += 1
        self.assertNotEqual(led.snapshot(1)[48], 96)

    def test_muted_solo_recording_and_overdub_priority(self):
        b = self.b
        b.toggle_loop(1)
        b.solo.add(0)
        self.assertEqual(self.led.snapshot(0)[49], 3)
        b.solo.clear()
        self.assertEqual(self.led.snapshot(0)[49], 96)
        b.mute.add(2)
        from live_controls import apply
        apply(b, 'trigger_db', -20)
        b.record(2, 'test')
        self.assertEqual(self.led.snapshot(.2)[50], 64)
        b.capture(np.full(64, 27000,'i2'), 1)
        self.assertEqual(self.led.snapshot(.3)[50], 127)
        b.release('test')
        self.assertEqual(self.led.snapshot(.4)[50], 3)
        b.loop_pass = SimpleNamespace(source=SimpleNamespace(slot=1), wait=10)
        self.assertEqual(self.led.snapshot(.5)[49], 64)
        b.loop_pass.wait = 0
        self.assertEqual(self.led.snapshot(.6)[49], 127)

    def test_both_key_layers_flash_and_sequencer_hits_are_visible(self):
        b = self.b
        b.led_hits = 0
        b.set_key_layers(0,1)
        b.trigger(0, key=('pad:usb','Key Z'))
        b.render(np.empty(64, 'i2'), 1)
        self.assertEqual(list(self.led.snapshot(1).values())[:2], [96,96])
        self.assertEqual(list(self.led.snapshot(2).values())[:2], [48,48])
        b.stop()
        b.key_mode(False)
        from sequencer import Hit
        b.seq.bars[0][0][2] = Hit(100)
        b.seq.start()
        b.render(np.empty(64, 'i2'), 1)
        self.assertEqual(self.led.snapshot(3)[50], 96)

    def test_numeric_addresses_change_and_ambiguous_destinations_are_rejected(self):
        self.mido.get_output_names.return_value = ['Other 13:1', 'Midi Through:0', 'Sampi Clock', 'Pads 99:1']
        with patch.dict(sys.modules, mido=self.mido):
            self.assertEqual(sampi_config.device_names('led_output'), ['Other 13:1', 'Pads 99:1'])
        self.assertEqual(resolve(self.mido, 'Pads 13:1'), 'Pads 99:1')
        with self.assertRaisesRegex(OSError, 'Waiting'):
            resolve(self.mido, 'Pads 99:2')
        self.mido.get_output_names.return_value.append('Pads 100:1')
        with self.assertRaisesRegex(OSError, 'Ambiguous'):
            resolve(self.mido, 'Pads 99:1')

    def test_resize_profile_and_live_remap_clear_old_range(self):
        b, port = self.b, Port()
        b.resize_slots(MAX_SLOTS)
        b.selected = MAX_SLOTS-1
        b.device_maps = True
        b.midi_devices['Pads port 1'] = dict(mapping=dict(b.mapping, play=24))
        self.led.send(self.mido, port, self.led.snapshot(0))
        highest = 24 + MAX_SLOTS - 1
        self.assertEqual((port.sent[-1].note, port.sent[-1].velocity), (highest,48))
        b.selected = 0
        b.resize_slots(16)
        self.led.send(self.mido, port, self.led.snapshot(1))
        self.assertIn((highest,0), [(msg.note,msg.velocity) for msg in port.sent])
        b.device_maps = False
        self.led.send(self.mido, port, self.led.snapshot(2))
        self.assertEqual(set(self.led.frame), set(range(48,64)))
        self.assertIn((24,0), [(msg.note,msg.velocity) for msg in port.sent])

    def test_cc_palette_and_channel_mode_protection(self):
        opts = dict(self.opts, led_message='CC', led_selected=111, led_base=80)
        preferences.validate(opts)
        led = Feedback(self.b, opts)
        port = Port()
        led.send(self.mido, port, led.snapshot(0))
        self.assertEqual(vars(port.sent[0]), dict(type='control_change', channel=2, control=80, value=111))
        led.send(self.mido, port, {})
        self.assertTrue(all(msg.value == 0 for msg in port.sent[-3:]))
        with self.assertRaisesRegex(ValueError, 'CC120'):
            preferences.validate(dict(opts, led_base=102))
        with self.assertRaises(ValueError):
            preferences.validate(dict(opts, led_muted=128))

    def test_worker_outside_lock_and_turns_lights_off_on_close(self):
        opened = threading.Event()
        sent = []
        bank = self.b
        class Out(Port):
            def send(self, msg):
                sent.append((bank.lock._is_owned(), threading.get_ident()))
                super().send(msg)
                if len(self.sent) == 16:
                    opened.set()
        port = Out()
        self.mido.open_output = Mock(return_value=port)
        with patch.dict(sys.modules, mido=self.mido):
            self.led.start()
            try:
                self.assertTrue(opened.wait(2))
            finally:
                self.led.close()
        self.mido.open_output.assert_called_once_with('Pads 42:1')
        self.assertFalse(self.led.thread.is_alive())
        self.assertTrue(all(not locked and ident != threading.get_ident() for locked,ident in sent))
        self.assertTrue(port.closed)
        self.assertEqual([msg.velocity for msg in port.sent[-3:]], [0,0,0])
        self.assertIsNone(self.b.led_hits)

    def test_disconnect_retries_and_resends_all_on_new_port(self):
        first, second = Port(), Port()
        self.mido.get_output_names.side_effect = [['Pads 14:1'], [], ['Pads 28:1']]
        self.mido.open_output = Mock(side_effect=[first, second])
        led = self.led
        def wait(interval):
            if self.mido.get_output_names.call_count > 3 or (interval == .03 and second.sent):
                led.done.set()
        # Two seconds pass before the second refresh. Reconnection is instant in this test.
        with patch.dict(sys.modules, mido=self.mido), patch.object(led.done, 'wait', wait), \
             patch('midi_feedback.time.monotonic', side_effect=[0, .1, 2.2, 4.2, 4.3]):
            led.run()
        self.assertTrue(first.closed and second.closed)
        self.assertEqual([call.args[0] for call in self.mido.open_output.call_args_list],
                         ['Pads 14:1', 'Pads 28:1'])
        self.assertEqual([vars(msg) for msg in first.sent], [vars(msg) for msg in second.sent])
        self.assertEqual(len(second.sent), 19)
