from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import audio_settings
from bank import Bank
from midi_settings import note_ranges
import pad_readout
import project_settings
import rgb_matrix
import sampler_menu
import samples
from sound_layers import B_OFFSET
import storage
from terminal_ui import Controls
from test_sequence_notes import note, render
from test_standalone import fixture


class LoopLaunchTests(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(8000, 257, 8000, trim_db=0, pad_ab=True)
        b.tempo = 120
        b.sync = False
        self.put(0)
        self.seq = b.seq

    def put(self, slot, mode='loop', pan=0):
        pad = samples.Pad(mode=mode, attack=0, release=0, pan=pan)
        samples.put(self.b, slot, np.full(800, 2000, 'i2'), pad, 100)

    def start(self, mode='Next beat', before=3797):
        self.b.set_loop_launch(0, mode)
        self.seq.start()
        self.assertFalse(render(self.b, before).any())

    def test_now_and_stopped_transport_are_immediate(self):
        b = self.b
        self.assertEqual('Now', b.loop_launch[0])
        self.seq.start()
        b.trigger(0)
        self.assertTrue(render(b, 23).all())
        b.trigger(0)
        b.set_loop_launch(0, 'Next bar')
        self.seq.stop()
        b.trigger(0)
        self.assertTrue(render(b, 1).any())
        self.assertFalse(self.seq.launches)

    def test_next_beat_is_frame_accurate_and_cancelled_by_a_second_hit(self):
        b = self.b
        self.seq.swing = 29
        self.start()
        b.trigger(0)
        self.assertFalse(b.looping[0])
        self.assertEqual(b.loop_label(0, compact=True), 'Q01·1')
        b.trigger(0)
        self.assertFalse(self.seq.launches)
        b.trigger(0)
        b.select_slot(2)
        audio = render(b, 257)
        self.assertFalse(audio[:203].any())
        self.assertTrue(audio[203:].all())
        self.assertEqual(4, self.seq.step)
        self.assertEqual(2, b.selected)
        self.assertFalse(self.seq.launches)
        b.trigger(0)
        self.assertFalse(b.looping[0])

    def test_bar_between_pages_and_beat_queues_are_independent(self):
        b = self.b
        self.put(1)
        self.seq.set_length(b, 32)
        self.start('Next bar')
        b.set_loop_launch(1, 'Next beat')
        b.trigger(0)
        b.trigger(1)
        self.assertEqual('Q01·13', b.loop_label(0, compact=True))
        render(b, 204)
        self.assertEqual([False, True], b.looping[:2])
        render(b, 11999)
        self.assertFalse(b.looping[0])
        render(b, 1)
        self.assertEqual((16, [True, True]), (self.seq.step, b.looping[:2]))
        self.assertFalse(b.sync)

    def test_length_sync_does_not_add_a_second_launch_delay(self):
        b = self.b
        self.put(1)
        b.sync = True
        self.start()
        b.trigger(1)  # Its independent sync grid begins 203 frames before the beat.
        b.trigger(0)
        render(b, 204)
        self.assertEqual(203, b.starts[0])
        self.assertTrue(b.looping[0])
        self.assertTrue(b.sync)
        self.assertEqual(b.loop_rest(0), 3200)

    def test_choke_stops_playing_sound_without_eating_later_launch(self):
        b = self.b
        self.put(1)
        for i in (0, 1):
            samples.edit(b, i, 'settings', {'choke': 1})
        self.start('Next bar')
        b.trigger(0)
        b.trigger(1)
        self.assertIn(0, self.seq.launches)
        render(b, 16000 - 3797 + 1)
        self.assertEqual([True, False], b.looping[:2])

    def test_next_beat_follows_fractional_tempo_at_48k(self):
        b = self.b = Bank(8000, 1024, 48000, trim_db=0)
        self.put(0)
        self.seq = b.seq
        b.tempo = 117
        b.seq.swing = 17
        self.start(before=256)
        b.trigger(0)
        wait = round(48000 * 60 / b.tempo) - 256
        audio = render(b, wait+128)
        self.assertFalse(audio[:wait].any())
        self.assertTrue(audio[wait:].all())

    def test_latched_button_cancel_and_linked_pair(self):
        b = self.b
        self.put(0, 'gate', -100)
        b.select_layer('B')
        self.put(B_OFFSET, 'one-shot', 100)
        b.select_layer('A+B')
        self.start()
        self.assertTrue(b.control_loop())
        self.assertTrue(b.control_loop(enabled=True))
        self.assertIn(0, self.seq.launches)
        self.assertTrue(b.control_loop())
        self.assertFalse(self.seq.launches)
        b.control_loop()
        audio = render(b, 257, 2)
        self.assertFalse(audio[:203].any())
        self.assertTrue(audio[203:].all())
        self.assertTrue(b.looping[0] and b.looping[B_OFFSET])
        b.trigger(0)
        self.assertFalse(any(b.looping))
        b.trigger(0)  # Paused temporary loops are quantized on the next press too.
        self.assertIn(0, self.seq.launches)

    def test_released_gate_beside_loop_does_not_stick(self):
        b = self.b
        self.put(0, 'loop', -100)
        b.select_layer('B')
        self.put(B_OFFSET, 'gate', 100)
        self.start()
        key = ('hid', 1)
        b.trigger(0, key=key)
        b.release_gate(key)
        audio = render(b, 250, 2)
        self.assertTrue(audio[203:, 0].all())
        self.assertFalse(audio[:, 1].any())
        self.assertIsNone(b.gates[B_OFFSET])

    def test_midi_clock_and_loop_range_keep_channel_and_velocity(self):
        b, seq = self.b, self.seq
        seq.external = True
        b.set_loop_launch(0, 'Next beat')
        seq.midi(b, 'USB', 'start')
        seq.midi(b, 'USB', 'clock')
        _, loop = note_ranges(b.mapping, b.slot_count)
        note(b, loop, 92)
        for _ in range(23):
            seq.midi(b, 'USB', 'clock')
        self.assertFalse(render(b, 2048).any())
        seq.midi(b, 'USB', 'clock')
        self.assertTrue(render(b, 1).any())
        self.assertEqual(('USB', 0), b.envelopes[0].midi_channel)
        b.trigger(0)
        note(b, loop, 100)
        self.assertIn(0, seq.launches)
        seq.midi(b, 'USB', 'stop')
        self.assertFalse(seq.launches)

    def test_overdub_stamps_the_boundary_once(self):
        self.start()
        self.seq.overdub = True
        self.b.trigger(0)
        self.assertFalse(any(self.seq.bars[0]))
        render(self.b, 204)
        self.assertIn(0, self.seq.bars[0][4])
        self.assertFalse(self.seq.voices)

    def test_stop_replacement_key_mode_and_mode_edits_cancel_pending_audio(self):
        b = self.b
        for cancel in (self.seq.stop, b.stop, lambda: self.put(0), lambda: b.key_mode(True),
                       lambda: samples.edit(b, 0, 'settings', {'mode': 'gate'})):
            self.start()
            b.trigger(0)
            self.assertTrue(self.seq.launches)
            cancel()
            self.assertFalse(self.seq.launches)
            b.key_mode(False)
            self.assertFalse(render(b, 501).any())

    def test_saved_per_logical_pad_old_project_and_invalid_value(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', root/'config'))
        b = self.b
        b.project = root/'A.zip'
        project_settings.initialize(b)
        self.start('Next bar')
        b.trigger(0)
        storage.save_current(b, 8000, b.project)
        storage.switch(b, 8000, root/'B.zip', create=True)
        self.assertFalse(b.seq.launches)
        self.assertEqual('Now', b.loop_launch[0])
        storage.switch(b, 8000, root/'A.zip')
        self.assertEqual('Next bar', b.loop_launch[0])
        self.assertFalse(b.seq.launches)
        data = project_settings.snapshot(b)
        data['loop_launch'] = ['Other']
        with self.assertRaisesRegex(ValueError, 'loop launch'):
            project_settings.validate(data, b.lengths)
        del data['loop_launch']
        project_settings.install(b, project_settings.validate(data, b.lengths))
        self.assertEqual('Now', b.loop_launch[0])

    def test_lcd_and_tui_show_queued_pad_and_same_value(self):
        p = fixture()
        b = p.b
        b.stop()
        b.select_slot(0)
        self.assertEqual('Now', p.value('loop_launch'))
        p.adjust('loop_launch', 1)
        self.assertEqual('Next beat', p.value('loop_launch'))
        self.assertTrue(b.restore())
        self.assertEqual('Now', p.value('loop_launch'))
        self.assertTrue(b.redo())
        sampler_menu.sample_action(None, b, 0, 'loop_launch')
        self.assertEqual('Next bar', p.value('loop_launch'))
        b.seq.start()
        b.control_loop()
        self.assertEqual('Queued', p.value('loop'))
        self.assertEqual('Q01·1', pad_readout.home(p, 20, '', '', '').status)
        self.assertEqual('WAIT', Controls(b, SimpleNamespace(level=90)).snapshot()[0][0][0])
        frame = rgb_matrix.snapshot(b, 20)
        self.assertIn((0, 'Q'), frame.pads)
        self.assertNotEqual(frame.pixels, rgb_matrix.snapshot(b, 20.25).pixels)
        p.edit_knob('loop_launch', 0)
        self.assertFalse(b.seq.launches)
        self.assertEqual('Now', p.value('loop_launch'))
