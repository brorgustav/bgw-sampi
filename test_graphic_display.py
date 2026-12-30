import unittest
from unittest.mock import MagicMock, patch
import graphic_display as graphics
import pad_layout
from panel_view import Screen


class Screens(unittest.TestCase):
    def test_rgb565_matches_driver_order_for_every_rotation(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        import numpy as np
        src = np.random.default_rng(42).integers(0, 256, (240,240,3), dtype=np.uint8)
        src[0,:4] = [[255,0,0],[0,255,0],[0,0,255],[255,255,255]]
        image = Image.fromarray(src)
        for rotation in (0,90,180,270):
            with self.subTest(rotation=rotation):
                r,g,b = np.rot90(src,rotation//90).astype(np.uint16).transpose(2,0,1)
                expected = ((r>>3)<<11) | ((g>>2)<<5) | (b>>3)
                actual = graphics._rgb565(image,rotation)
                self.assertEqual(len(actual), 240*240*2)
                self.assertEqual(actual, expected.astype('>u2').tobytes())

    def test_bulk_write_uses_one_transfer_and_propagates_io_errors(self):
        from unittest.mock import call
        lcd = MagicMock(_rotation=270, _dc=9)
        with patch.object(graphics, '_rgb565', return_value=b'frame') as pack:
            image = object()
            graphics._show_pirate(lcd, image)
            pack.assert_called_once_with(image,270)
            self.assertEqual(lcd.mock_calls,[call.set_window(),call.set_pin(9,True),
                                             call._spi.writebytes2(b'frame')])
            lcd._spi.writebytes2.side_effect = OSError('SPI detached')
            with self.assertRaisesRegex(OSError,'SPI detached'):
                graphics._show_pirate(lcd, image)
            lcd.display.assert_not_called()
            lcd._spi.writebytes2 = None
            graphics._show_pirate(lcd, image)
            lcd.display.assert_called_once_with(image)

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

    def test_input_bypasses_frame_timer_but_not_deduplication(self):
        spi, serial, oled = MagicMock(), MagicMock(), MagicMock()
        with patch.dict('sys.modules', {'st7789': spi, 'luma.core.interface.serial': serial,
                                        'luma.oled.device': oled}), patch.object(graphics, 'frame'), \
                patch('panel_draw.render'), patch.object(graphics.time,'monotonic',return_value=1):
            with graphics.outputs(True, True, '0x3c') as show:
                lines = ('Pad','Level')
                first = Screen('Pads',100,title='01')
                second = Screen('Pads',100,title='02')
                show(lines,first,1)
                show(lines,second,1)
                for device in (spi.ST7789.return_value, oled.ssd1306.return_value):
                    self.assertEqual(device.display.call_count,2)
                show(lines,second,1,urgent=True)
                show(lines,second,1,urgent=True)
                for device in (spi.ST7789.return_value, oled.ssd1306.return_value):
                    self.assertEqual(device.display.call_count,3)

    def test_changed_accent_repaints_only_color_display(self):
        spi, serial, oled = MagicMock(), MagicMock(), MagicMock()
        options = dict(screen_theme='Mint')
        modules = {'st7789': spi, 'luma.core.interface.serial': serial, 'luma.oled.device': oled}
        with patch.dict('sys.modules', modules), patch.object(graphics, 'frame'), \
                patch('panel_draw.render') as render, patch.object(graphics.time,'monotonic',return_value=1):
            with graphics.outputs(True, True, '0x3c', options) as show:
                lines = ('Pad', 'Level')
                screen = Screen('Strip', 100)
                show(lines, screen)
                options['screen_theme'] = 'Pink'
                show(lines, screen)
                show(lines, screen)
                render.assert_called_with(lines, screen, True, 'Pink', large=True)
                self.assertEqual(spi.ST7789.return_value.display.call_count, 3)
                self.assertEqual(oled.ssd1306.return_value.display.call_count, 2)

    def test_font_change_repaints_both_displays_even_when_contents_are_unchanged(self):
        spi, serial, oled = MagicMock(), MagicMock(), MagicMock()
        options = dict(screen_font='Compact')
        modules = {'st7789': spi, 'luma.core.interface.serial': serial, 'luma.oled.device': oled}
        with patch.dict('sys.modules', modules), patch.object(graphics, 'frame') as frame, \
                patch('panel_draw.render') as render, patch.object(graphics.time,'monotonic',return_value=1):
            with graphics.outputs(True, True, '0x3c', options) as show:
                self.assertEqual([call.kwargs['large'] for call in frame.call_args_list], [False,False])
                screen = Screen('Menu', 100)
                for mode in ('Compact', 'Large', 'Large', 'Compact'):
                    options['screen_font'] = mode
                    show(('Font size', 'Setting'), screen, 1)
                self.assertEqual([call.kwargs['large'] for call in render.call_args_list],
                                 [False,False,True,True,False,False])

    def test_shared_states(self):
        from bank import Bank
        from hardware import character_lines
        import rgb_matrix as rgb
        b = Bank(1000,64,1000)
        b.pad_layout = '4x2'
        b.pad_origin = 'Top left'
        b.lengths[9] = 100
        b.play(9)
        b.mute.add(10)
        v = rgb.snapshot(b,0)
        self.assertEqual(v.selected, 9)
        self.assertEqual(v.pads[:3], ((8,'-'),(9,'>'),(10,'M')))
        self.assertEqual(v.pixels[v.grid.pixel(9)], rgb.GREEN)
        self.assertEqual(character_lines(('10 Pitch','C3/24 -3 st'),v),
                         ('10 ->M-----','Pitch -3 st'))
        b.record(2)
        self.assertEqual(rgb.snapshot(b,0).mode,'recording')
        b.release()
        self.assertEqual(rgb.snapshot(b,0).mode,'pads')

    def test_no_led_board_required(self):
        import config_schema
        import preferences
        for key in ('pirate_audio', 'oled', 'lcd'):
            values = dict(preferences.defaults(), rgb=False)
            values[key] = True
            self.assertTrue(config_schema.visible('lcd_view', values))
            self.assertTrue(config_schema.visible('rgb_mode', values))
            self.assertFalse(config_schema.visible('rgb_rotation', values))

    def display_font(self):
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

    def test_default_is_larger_and_cached_separately_from_compact(self):
        self.display_font()
        import panel_draw
        from bank import Bank
        import rgb_matrix
        from PIL import ImageDraw
        self.addCleanup(panel_draw.grid_image.cache_clear)
        bank = Bank(1000,64,1000)
        bank.pad_layout = '3x3'
        matrix = rgb_matrix.snapshot(bank,0)
        view = Screen('Menu', 100, menu=('Options', ('Level', 'Tempo +/-  Jump playback',
                      'Font size  Large','Back'), 1, 'Auto-save / Live'),
                      menu_kind='fields')
        original = ImageDraw.ImageDraw.text
        for colour in (True, False):
            panel_draw.grid_image.cache_clear()
            sizes = {}
            def track(draw, xy, text, *args, **kw):
                sizes[text] = kw['font'].size
                return original(draw, xy, text, *args, **kw)
            with patch.object(ImageDraw.ImageDraw, 'text', track):
                compact = panel_draw.grid_image(matrix,colour,False)
                old_number = sizes['01']
                panel_draw.render(('',''),view,colour,large=False)
                old_row = sizes['Level']
                sizes.clear()
                large = panel_draw.grid_image(matrix,colour,True)
                panel_draw.render(('',''),view,colour)
                self.assertGreater(sizes['01'],old_number)
                self.assertGreater(sizes['Level'],old_row)
                self.assertIn('Jump playback',sizes)
                self.assertNotEqual(large.tobytes(),compact.tobytes())
                self.assertIs(panel_draw.grid_image(matrix,colour,False),compact)

    def test_long_selected_label_and_value_survive_large_layout(self):
        self.display_font()
        from PIL import ImageDraw
        from panel_draw import render
        selected = 'Apply ALSA volume at startup'
        view = Screen('Menu', 100, menu=('Startup volume', ('Level  100', selected+'  Off',
                      'Output card  Default', 'Mixer name  Speaker','Back'), 1, 'Auto-save / Live'),
                      menu_kind='fields')
        original = ImageDraw.ImageDraw.text
        for colour in (True,False):
            foreground = '#101720' if colour else 0
            labels = []
            def track(draw, xy, text, *args, **kw):
                if kw['fill'] == foreground:
                    labels.append((xy[1],xy[0],text))
                return original(draw, xy, text, *args, **kw)
            with patch.object(ImageDraw.ImageDraw, 'text', track):
                render(('',''),view,colour)
            self.assertEqual(' '.join(text for _,_,text in sorted(labels)),selected+' Off')

    def test_large_menu_keeps_complete_two_line_hints(self):
        self.display_font()
        from PIL import ImageDraw
        from panel_draw import render
        original = ImageDraw.ImageDraw.text
        for colour, hint in ((True, 'Move the edit cursor and leave playback alone.'),
                             (False, 'Adjust the edit step while playback runs')):
            view = Screen('Menu', 100, menu=('Keys', ('Tempo +/-  Cursor only',), 0, hint),
                          menu_kind='fields')
            labels = []
            def track(draw, xy, text, *args, **kw):
                if xy[1] >= (200 if colour else 46):
                    labels.append(text)
                return original(draw, xy, text, *args, **kw)
            with patch.object(ImageDraw.ImageDraw, 'text', track):
                render(('',''),view,colour)
            self.assertEqual(' '.join(labels),hint)

    def test_sizes(self):
        self.display_font()
        from PIL import ImageColor
        from panel_draw import render
        from screen_colors import ACCENTS
        lines = ('Pad', 'Pitch')
        menu = Screen('Menu', 100, menu=('Pad', ('Level', 'Pitch'), 1, 'Enter'))
        for name, spec in ACCENTS.items():
            color = ImageColor.getrgb(spec.rgb)
            self.assertEqual(render(lines, menu, True, name).getpixel((4, 79)), color)
            self.assertEqual(render(lines, Screen('Text', 100), True, name).getpixel((4, 50)), color)
            rec = Screen('Recording', 100, levels=(32767,), progress=(50,))
            self.assertEqual(render(lines, rec, True, name).getpixel((7, 120)), (255,94,99))
        for colour, size, mode in [(True, (240,240), 'RGB'), (False, (128,64), '1')]:
            image = graphics.frame(('01 Pitch', '-3.00 st'), colour)
            self.assertEqual((image.size, image.mode), (size, mode))
            self.assertGreater(len(image.getcolors(maxcolors=240*240)), 1)
            from bank import Bank
            import rgb_matrix
            b = Bank(1000,64,1000)
            for layout in pad_layout.LAYOUTS:
                b.pad_layout = layout
                for b.rgb_mode in range(len(rgb_matrix.MODES)):
                    v = rgb_matrix.snapshot(b,0)
                    picture = graphics.frame(('01 Pitch','C3/24 -3.00 st'),colour,v)
                    self.assertEqual((picture.size,picture.mode),(size,mode))
                    self.assertNotEqual(picture.tobytes(), image.tobytes())
