from dataclasses import replace
import json
import unittest
from unittest.mock import MagicMock, patch

from bank import Bank
import button_matrix as matrix


class ButtonMatrix(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16)
        self.b.lengths[:] = self.b.positions[:] = [100]*16
        self.buttons = matrix.Buttons(self.b)

    def send(self, value):
        for _ in range(3):
            self.buttons.update(value)

    def test_idle_debounce_and_release(self):
        self.b.pads[1] = replace(self.b.pads[1], mode='gate')
        self.send(1)
        self.assertEqual(self.b.positions[1], 100)
        self.send(None)
        self.buttons.update(2)
        self.buttons.update(None)
        self.send(1)
        self.assertEqual(self.b.positions[2], 100)
        self.assertEqual(self.b.positions[1], 0)
        self.assertEqual(self.b.control_slot, 1)
        self.b.render(bytearray(8), 1)
        self.send(1)
        self.assertEqual(self.b.positions[1], 4)
        self.send(None)
        self.assertEqual(self.b.positions[1], 100)

    def test_lcd_record_ends_on_destination_release(self):
        self.buttons.menu = MagicMock(open=True)
        for pad in (None, 4, None, 2):
            self.send(pad)
        self.assertEqual(self.b.target, 2)
        self.b.capture(bytes(12), 1)
        self.send(None)
        self.assertFalse(self.b.recording)
        self.assertEqual(self.b.lengths[2], 6)

    def test_loop_and_other_inputs(self):
        self.b.pads[0] = replace(self.b.pads[0], mode='loop')
        self.b.key_mode(True)
        self.send(None)
        self.send(3)
        self.send(None)
        self.assertFalse(any(self.b.looping))
        self.assertEqual(self.b.chromatic, 0)
        self.assertEqual(self.b.voices[matrix.SOURCE, 3][:3], (0, 0., 2**(3/12)))
        self.send(3)
        self.assertIn((matrix.SOURCE, 3), self.b.voices)
        self.b.render(bytearray(202), 1)
        self.assertFalse(self.b.voices)

    def test_default_and_calibration(self):
        decode = matrix.decoder()
        self.assertIsNone(decode(1023))
        self.assertEqual({decode(i-1) for i in matrix.LIMITS}, set(range(16)))
        values = [i*60 for i in reversed(range(16))] + [1023]
        with patch('builtins.input', return_value=''), patch('button_matrix.time.sleep'), \
             patch('button_matrix.audio_settings.save') as save, patch('builtins.print'):
            matrix.calibrate(MagicMock(side_effect=[v for v in values for _ in range(15)]))
        decode = matrix.decoder(json.loads(save.call_args.args[1]))
        self.assertEqual([decode(v) for v in values], list(range(16))+[None])
        with self.assertRaises(ValueError):
            matrix.decoder([1]*17)

    def test_spi_and_lost_reader(self):
        driver = MagicMock()
        spi = driver.SpiDev.return_value
        spi.xfer2.return_value = [0, 3, 255]
        with patch.dict('sys.modules', spidev=driver), matrix.reader() as read:
            self.assertEqual(read(), 1023)
            spi.open.assert_called_once_with(0, 1)
            spi.xfer2.assert_called_once_with([1, 192, 0])
        spi.close.assert_called_once()
        self.b.pads[0] = replace(self.b.pads[0], mode='gate')
        self.send(None)
        self.send(0)
        self.buttons.read = MagicMock(side_effect=OSError('unplugged'))
        self.buttons.decode = matrix.decoder()
        with patch('builtins.print'):
            self.buttons.poll()
        self.assertEqual(self.b.positions[0], 100)
