import unittest
from types import SimpleNamespace
import numpy as np
from bank import Bank


class BankTest(unittest.TestCase):
    def setUp(self):
        self.b = Bank(4,4)

    def take(self, i, data):
        self.b.record(i)
        self.b.capture(np.array(data,dtype='int16'),1)
        self.b.release()

    def output(self):
        block = bytearray(8)
        self.b.render(block,2)
        return np.frombuffer(block,dtype='int16').tolist()

    def test_mix(self):
        self.take(0,[30000,-30000,6])
        self.take(15,[5000,-5000])
        self.b.play(0)
        self.b.play(15)
        self.assertEqual(self.output(),[32766,32766,-32766,-32766])
        self.b.play(15)
        # Hold the linked gain briefly across a quieter block.
        np.testing.assert_allclose(self.output(), np.array([5006,5006,-5000,-5000])*32766/35000, atol=1)

    def test_all(self):
        for i in range(16):
            self.take(i,[1,2,3,4,5])
            self.b.play(i)
        self.assertEqual(self.output(),[16,16,32,32])
        self.b.stop()
        self.assertEqual(self.output(),[0]*4)

    def test_midi(self):
        self.b.midi(SimpleNamespace(type='control_change',control=64,value=127))
        note = SimpleNamespace(type='note_on',channel=0,note=63,velocity=100)
        self.b.midi(note)
        self.b.capture(np.array([9,8],dtype='int16'),2)
        self.b.release('mouse')
        self.assertTrue(self.b.recording)
        note.velocity = 0
        self.b.midi(note)
        self.assertFalse(self.b.recording)
        self.b.midi(SimpleNamespace(type='control_change',control=64,value=0))
        note.velocity = 90
        self.b.midi(note)
        self.assertEqual(self.output(),[9,9,0,0])
