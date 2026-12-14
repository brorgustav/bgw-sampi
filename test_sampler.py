import unittest
from array import array
from sampler import Sampler


class TestSampler(unittest.TestCase):
    def setUp(self):
        self.s = Sampler(5)

    def output(self, channels=1):
        block = array('h', [99] * (3 * channels))
        self.s.render(block, channels, memoryview(bytes(12)).cast('h'))
        return block.tolist()

    def test_play(self):
        self.s.record()
        self.s.capture(array('h', [-1, 2, 3, 4]), 1)
        self.s.play()
        self.assertEqual(self.output(), [0]*3)
        self.s.release()
        self.assertEqual(self.output(), [0]*3)
        self.s.play()
        self.assertEqual(self.output(2), [-1,-1,2,2,3,3])
        self.s.play()
        self.assertEqual(self.output(), [-1,2,3])
        self.assertEqual(self.output(), [4,0,0])

    def test_limit_and_replace(self):
        self.s.record()
        for _ in range(3):
            self.s.capture(array('h', [1,9,2,8,3,7]), 2)
        self.assertFalse(self.s.recording)
        self.s.play()
        self.assertEqual(self.output(), [1,2,3])
        self.assertEqual(self.output(), [1,2,0])
        self.s.record()
        self.s.capture(array('h', [7]), 1)
        self.s.stop()
        self.s.play()
        self.assertEqual(self.output(), [7,0,0])
