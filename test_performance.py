from types import SimpleNamespace
import unittest
from unittest.mock import patch
from bank import Bank
import performance
import preferences
import doctor


class Performance(unittest.TestCase):
    def test_auto_and_override(self):
        a = SimpleNamespace(performance='auto', block=None, voices=None)
        performance.tune(a, preferences.defaults(), 'Raspberry Pi Zero 2 W')
        self.assertEqual((a.block,a.voices,a.rgb_fps), (512,4,10))
        a.block = 128
        performance.tune(a, preferences.defaults(), 'Generic')
        self.assertEqual(a.block,128)

    def test_voice_stealing(self):
        b = Bank(64, 16)
        performance.stress(b, 2)
        b.voices['MIDI',0,49][-1].release_at = 0
        b.midi(SimpleNamespace(type='note_on', note=50, velocity=100))
        self.assertEqual({key[2] for key in b.voices}, {48,50})

    def test_offline_loop_check_covers_seams_and_both_channels(self):
        for block, count, pitch, fade, wet in ((64,0,0,0,0), (512,4,0,0,0),
                (256,3,-5,0,0), (512,4,-5,5,0), (2048,4,-5,5,50)):
            with self.subTest(block=block, pitch=pitch, wet=wet):
                bad,times = performance.loop_probe(48000,block,count,pitch,fade,wet,120)
                self.assertEqual(len(times),120)
                self.assertEqual(bad,0)
        with patch.object(Bank, 'render', lambda self,out,channels: out.fill(0)):
            bad,_ = performance.loop_probe(48000,128,2,0,0,0,2)
            self.assertGreater(bad,0)

    @patch('performance.Path.read_text', return_value='87000')
    def test_hot_board_stops_before_loop_probe(self, read):
        with self.assertRaisesRegex(SystemExit,'84 C'):
            performance.loop_probe(48000,512,4,-5,5,50,10)

    def test_stress(self):
        self.assertGreater(performance.benchmark(48000, 256, 8, 24)[1], 0)

    @patch('doctor.shutil.which', return_value='vcgencmd')
    @patch('doctor.subprocess.check_output', return_value='throttled=0x10004')
    def test_throttle(self, *args):
        self.assertIn('now throttled', doctor.throttle())
        self.assertIn('since boot undervoltage', doctor.throttle())
