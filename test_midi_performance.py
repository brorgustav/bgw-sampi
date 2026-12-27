from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np
from bank import Bank
import midi_transport
import samples
import storage


class PerformanceMidi(unittest.TestCase):
    def setUp(self):
        self.b = Bank(512, 16, 48000)
        for i in range(2):
            samples.put(self.b, i, np.arange(512, dtype='i2')*10, samples.Pad(mode='gate'), 100)

    def send(self, kind, src='Keys', ch=0, **kwargs):
        self.b.midi(SimpleNamespace(type=kind, channel=ch, **kwargs), src)

    def cc(self, key, value, **kw):
        self.send('control_change', control=self.b.mapping[key], value=value, **kw)

    def note(self, number, velocity=100, **kw):
        self.send('note_on', note=number, velocity=velocity, **kw)

    def test_sustain_follows_source_and_retrigger(self):
        b = self.b
        b.pedal_action = 'Sustain'
        self.cc('pedal', 2)
        self.note(48)
        self.note(49, ch=1)
        self.note(48, 0)
        self.note(49, 0, ch=1)
        self.assertEqual(b.positions[:2], [0, 512])
        self.assertFalse(b.pedal)
        self.note(48)
        self.cc('pedal', 1)
        self.assertEqual(b.positions[0], 0)
        self.note(48, 0)
        self.assertEqual(b.positions[0], 512)
        b.key_mode(True)
        self.note(60)
        self.cc('pedal', 127)
        self.note(60, 0)
        self.cc('pedal', 0, src='Other')
        self.assertTrue(b.voices)
        self.cc('pedal', 0)
        self.assertFalse(b.voices or b.deferred_off)
        self.assertIsNone(b.record_button.source)

    def test_pitchwheel_bends_only_midi_owner_and_returns_to_center(self):
        b = self.b
        b.bend_range = 12
        self.note(48)
        self.note(49, ch=1)
        self.send('pitchwheel', pitch=-8192)
        data = np.empty(16, 'i2')
        b.render(data, 1)
        self.assertEqual(b.positions[:2], [8, 16])
        self.send('pitchwheel', pitch=0)
        b.render(data, 1)
        self.assertEqual(b.positions[:2], [24, 32])
        b.stop()
        b.key_mode(True)
        self.send('pitchwheel', pitch=8191)
        self.note(60)
        b.render(data, 1)
        np.testing.assert_array_equal(data, np.arange(16)*20)
        self.assertEqual(b.voices['Keys',0,60][1], 32)
        b.disconnect('Keys')
        self.assertFalse(b.bends or b.voices)

    def test_centering_wheel_keeps_fractional_position(self):
        b = self.b
        b.bend_range = 12
        self.note(48)
        self.send('pitchwheel', pitch=-8192)
        data = np.empty(16, 'i2')
        b.render(data[:15], 1)
        self.assertEqual(b.positions[0], 7.5)
        self.send('pitchwheel', pitch=0)
        b.render(data, 1)
        self.assertEqual(b.positions[0], 23.5)
        np.testing.assert_array_equal(data, np.arange(16)*10 + 75)

    def test_pickup_rearms_per_slot_and_ignores_relative_controllers(self):
        b = self.b
        b.knob_pickup = True
        self.cc('level', 0)
        self.assertEqual(b.levels[0], 100)
        self.cc('level', 86)
        self.cc('level', 60)
        self.assertEqual(b.levels[0], 71)
        b.select_slot(1)
        self.cc('level', 61)
        self.assertEqual(b.levels[1], 100)
        self.cc('mute', 127)
        self.cc('fine_start', 1)
        self.assertIn(1, b.mute)
        self.assertEqual(b.bounds(1)[0], 1)
        self.cc('pitch', 10)
        self.assertEqual(b.pads[1].pitch, 0)
        self.cc('pitch', 64)
        self.cc('pitch', 127)
        self.assertEqual(b.pads[1].pitch, 24)
        self.cc('master', 0)
        self.assertNotIn('master', b.pending_cc)
        self.cc('master', 127)
        self.cc('master', 100)
        self.assertEqual(b.pending_cc['master'], 79)

    def test_pickup_survives_coarse_steps_and_external_edits(self):
        from dataclasses import replace
        b = self.b
        b.knob_pickup = True
        self.cc('choke', 90)
        self.assertIn('Pickup',b.last_adjustment[1])
        for raw in range(25):
            self.cc('choke',raw)
            self.assertEqual(b.pads[0].choke,round(16*raw/127))
        self.assertNotIn('Pickup',b.last_adjustment[1])
        b.pads[0] = replace(b.pads[0],choke=14)
        self.cc('choke',25)
        self.assertEqual(b.pads[0].choke,14)
        self.assertIn('Pickup',b.last_adjustment[1])
        self.cc('choke',111)
        self.cc('choke',0)
        self.assertEqual(b.pads[0].choke,0)

    def test_remap_requires_sustain_release(self):
        import midi_settings, preferences, runtime_config
        b = self.b
        b.pedal_action = 'Sustain'
        self.cc('pedal',127)
        runtime = runtime_config.Runtime(SimpleNamespace(bank=b),None)
        with self.assertRaisesRegex(ValueError,'Release pedals'):
            runtime.prepare(['midi_pedal'],preferences.defaults(),lambda dirty: True)
        with self.assertRaisesRegex(ValueError,'Release pedals'), midi_settings.Editor(b):
            self.fail('Changed assignments with the sustain pedal down')
        self.cc('pedal',0)
        with midi_settings.Editor(b):
            self.assertIsNotNone(b.midi_editor)

    def test_program_load_prepares_effects_off_the_control_thread(self):
        import threading
        from unittest.mock import patch
        b = self.b
        with TemporaryDirectory() as d:
            b.bank_program = 'Numbered'
            b.project = Path(d)/'001 First.zip'
            storage.save(b,48000,b.project)
            other = Path(d)/'002 Second.zip'
            storage.save(b,48000,other)
            player = midi_transport.Programs(b)
            self.addCleanup(player.close)
            self.send('program_change',program=1)
            constructor = storage.Bus
            workers = []
            def prepare(*args):
                workers.append(threading.current_thread())
                return constructor(*args)
            with patch.object(storage,'Bus',side_effect=prepare),patch('bank.Bus',side_effect=AssertionError):
                player.poll()
                player.job.result(2)
                player.poll()
            self.assertEqual(b.project,other)
            self.assertEqual(len(workers),1)
            self.assertNotEqual(workers[0],threading.current_thread())

    def test_program_switch_protects_edits_and_rechecks_after_loading(self):
        b = self.b
        with TemporaryDirectory() as d:
            b.project = Path(d)/'001 Kit.zip'
            storage.save(b, 48000, b.project)
            other = Path(d)/'002 Other.zip'
            storage.save(Bank(512,16), 48000, other)
            self.send('program_change', program=1)
            self.assertIsNone(b.program_request)
            b.bank_program = 'Numbered'
            player = midi_transport.Programs(b)
            self.addCleanup(player.close)
            self.send('program_change', program=1)
            player.poll()
            player.job.result(2)
            b.version += 1
            player.poll()
            self.assertEqual(b.lengths[0], 512)
            self.send('program_change', program=1)
            player.poll()
            self.assertIsNone(player.job)
            storage.save(b, 48000, b.project)
            self.send('program_change', program=1)
            player.poll()
            player.job.result(2)
            player.poll()
            self.assertEqual(b.project, other)
            self.assertEqual(b.lengths[0], 0)
            self.assertEqual(midi_transport.resolve_bank(Path(d), 'Alphabetical', 0).name, '001 Kit.zip')
            (Path(d)/'002 Duplicate.zip').touch()
            with self.assertRaisesRegex(ValueError,'Duplicate'):
                midi_transport.resolve_bank(Path(d), 'Numbered', 1)

    def test_clock_phase_and_no_echo(self):
        b = self.b
        b.tempo = 120
        clock = midi_transport.Clock(b, 'Out')
        messages = []
        b.seq.start()
        for ms in range(500):
            clock.tick(ms/1000, messages.append)
        self.assertEqual(messages, ['start']+['clock']*24)
        clock.tick(5, messages.append)
        clock.tick(5, messages.append)
        self.assertEqual(messages.count('clock'), 25)
        b.seq.external = True
        for ms in range(10):
            clock.tick(6+ms, messages.append)
        self.assertEqual(messages[-1], 'stop')
        self.assertEqual(messages.count('stop'), 1)
        mido = Mock()
        mido.get_output_names.return_value = ['Device 14:1']
        midi_transport.open_clock(mido, 'Device 11:1')
        mido.open_output.assert_called_once_with('Device 14:1')
