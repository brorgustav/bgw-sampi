import unittest
from unittest.mock import MagicMock, patch
import graphic_display as graphics


class Screens(unittest.TestCase):
    def test_both_and_cleanup(self):
        spi, serial, oled = MagicMock(), MagicMock(), MagicMock()
        with patch.dict('sys.modules', {'st7789': spi, 'luma.core.interface.serial': serial,
                                        'luma.oled.device': oled}), patch.object(graphics, 'frame') as frame:
            with graphics.outputs(True, True, '0x3d') as show:
                show(('01 Pitch', '-3.00 st'))
            serial.i2c.assert_called_once_with(port=1, address=61)
            self.assertEqual(spi.ST7789.call_args.kwargs['cs'], 1)
            self.assertEqual(spi.ST7789.return_value.display.call_count, 2)
            self.assertEqual(oled.ssd1306.return_value.display.call_count, 2)
            spi.ST7789.return_value.set_backlight.assert_called_once_with(False)
            oled.ssd1306.return_value.cleanup.assert_called_once()

    def test_sizes(self):
        from pathlib import Path
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        if Path('/System/Library/Fonts/SFNSMono.ttf').exists():
            fonts = patch.object(graphics, 'font_at', lambda px: ImageFont.truetype(
                '/System/Library/Fonts/SFNSMono.ttf', px))
            fonts.start()
            self.addCleanup(fonts.stop)
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('Display font unavailable')
        for colour, size, mode in [(True, (240,240), 'RGB'), (False, (128,64), '1')]:
            image = graphics.frame(('01 Pitch', '-3.00 st'), colour)
            self.assertEqual((image.size, image.mode), (size, mode))
            self.assertGreater(len(image.getcolors(maxcolors=240*240)), 1)
