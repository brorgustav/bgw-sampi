import unittest
from unittest.mock import patch, MagicMock, call

import hardware
import lcd_test


class Display(unittest.TestCase):
    def test_driver_and_text(self):
        driver = MagicMock()
        with patch.dict('sys.modules', {'RPLCD.i2c': driver}), patch(
                'lcd_test.shutil.which', return_value=None), patch('lcd_test.time.sleep'):
            lcd_test.main()
            driver.CharLCD.assert_called_once_with('MCP23008', 0x21, port=1,
                cols=16, rows=2, auto_linebreaks=False, backlight_enabled=True)
            screen = driver.CharLCD.return_value
            self.assertEqual(screen.write_string.call_args_list, [
                call('SAMPI LCD TEST'), call('Line 2: LOW'),
                call('SAMPI LCD TEST'), call('Line 2: HIGH')])
            self.assertTrue(screen.backlight_enabled)
            screen.close.assert_called_once_with(clear=False)
            self.assertIs(hardware.LCD(None, None).screen, screen)

    def test_busy(self):
        with patch('lcd_test.shutil.which', return_value='fuser'), patch(
                'lcd_test.subprocess.run') as run, patch('lcd_test.crowpi_lcd') as driver:
            run.return_value.returncode = 0
            with self.assertRaisesRegex(SystemExit, 'in use'):
                lcd_test.main()
            driver.assert_not_called()
