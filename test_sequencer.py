import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from bank import Bank
from samples import Pad
from sequencer import Hit, Sequencer
from terminal_ui import Controls
import storage


class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 37, 800)
        self.b.pads[0] = Pad()  # Single-frame timing impulse.
        self.b.lengths[0] = self.b.positions[0] = 1
        self.b.audio[0, 0] = 127
        self.q = self.b.seq

    def hits(self, n):
        out = np.zeros(n, 'i2')
        self.b.render(out, 1)
        return np.flatnonzero(out).tolist()

    def test_metronome_accent_swing_and_toggle(self):
        from sequence_ui import Editor
        c = Controls(self.b, None)
        editor = Editor()
        self.q.swing = 35
        editor.key(c, 'g')
        self.q.start()
        out = np.empty((1601, 2), 'i2')
        self.b.render(out, 2)
        np.testing.assert_array_equal(out[:,0], out[:,1])
        self.assertEqual(out[::400,0].tolist(), [5500,3500,3500,3500,5500])
        self.assertFalse(out[20:400].any())
        editor.key(c, 'G')
        self.assertEqual(self.hits(500), [])

    def test_metronome_external_clock(self):
        q = self.q
        q.external = q.metronome = True
        q.midi(self.b, 'usb', 'start')
        self.assertEqual(self.hits(10), [])
        q.midi(self.b, 'usb', 'clock')
        self.assertEqual(self.hits(1), [0])
        q.midi(self.b, 'usb', 'stop')
        self.assertEqual(self.hits(30), [])

    def test_tap_during_playback(self):
        from unittest.mock import patch
        c = Controls(self.b, None)
        c.press(';')
        c.press(' ')
        with patch('bank.time.monotonic', return_value=10) as clock:
            c.press('t')
            clock.return_value = 10.75
            c.press('T')
            self.assertEqual(self.b.tempo, 80)
            version = self.b.version
            clock.return_value = 14
            c.press('t')
            self.assertEqual(self.b.tempo, 80)
            self.assertEqual(self.b.version, version)
            clock.return_value = 14.5
            c.press('t')
            self.assertEqual(self.b.tempo, 120)
            self.assertEqual(self.b.version, version + 1)
            self.assertTrue(self.q.running)
            c.press('m')
            c.press('t')
            self.assertEqual(self.b.taps, [])

    def test_swing_chain_block_boundaries(self):
        q = self.q
        q.swing = 25
        q.chain = (0, 1)
        for s in range(3):
            q.bars[0][s][0] = Hit()
        q.bars[1][0][0] = Hit()
        q.start()
        self.assertEqual(self.hits(3201), [0, 125, 200, 3200])
        self.assertEqual(q.pattern, 1)

    def test_editor_save_and_restore(self):
        c = Controls(self.b, None)
        for key in ';\nPvBA ':
            c.press(key)
        self.assertEqual(self.hits(2), [0])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'bank.zip'
            storage.save(self.b, 800, path)
            storage.load(self.b, 800, path)
        self.assertEqual(self.b.seq.bars[0][0][0], Hit(122, 100, 1, 10))
        self.assertEqual(self.b.seq.chain, (0,))
        self.assertFalse(self.b.seq.running)

    def test_live_quantization(self):
        self.q.start()
        self.q.overdub = True
        self.hits(75)
        self.b.trigger(0, 82)
        self.assertEqual(self.q.bars[0][1][0], Hit(82))
        self.assertEqual(self.hits(3226), [0, 3225])
        self.b.stop()
        self.assertFalse(self.q.running)

    def test_external(self):
        self.q.external = True
        def send(kind, source='USB'):
            self.b.midi(SimpleNamespace(type=kind), source)
        send('start')
        for _ in range(6):
            send('clock')
            send('clock', 'BLE')
        self.assertEqual(self.q.step, 0)
        send('clock')
        self.assertEqual(self.q.step, 1)
        self.hits(820)
        self.assertFalse(self.q.running)

    def test_invalid_pattern(self):
        data = json.loads(json.dumps(self.q.snapshot(120)))
        data['events'] = [[0, 16, 0, 100, 100, 0, None]]
        del data['lengths']  # A legacy, single-page sequence cannot contain step 17.
        with self.assertRaises(ValueError):
            Sequencer.load(data)
