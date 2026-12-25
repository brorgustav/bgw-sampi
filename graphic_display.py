"""Optional graphic mirrors of the shared Sampi menu."""
from contextlib import contextmanager, ExitStack
from functools import lru_cache
import time


@lru_cache(maxsize=40)
def font_at(px):
    from PIL import ImageFont
    return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf', px)



def validate(pirate, oled, matrix, stick, pins):
    if pirate and (matrix or stick):
        raise ValueError('Pirate Audio uses SPI0 and GPIO 9. Disable CrowPi2 buttons and joystick.')
    if pirate and set(pins or ()).intersection((5, 6, 7, 9, 10, 11, 13, 16, 18, 19, 20, 21, 24, 25)):
        raise ValueError('GPIO buttons conflict with Pirate Audio Speaker pins.')
    if oled and set(pins or ()).intersection((2, 3)):
        raise ValueError('OLED requires GPIO 2 and 3 for I2C.')


def frame(lines, colour):
    from PIL import Image, ImageDraw
    size = (240, 240) if colour else (128, 64)
    image = Image.new('RGB' if colour else '1', size, '#101720' if colour else 0)
    draw = ImageDraw.Draw(image)
    white = '#ffffff' if colour else 1
    accent = '#52e3ca' if colour else 1
    w, h = size
    def label(text, y, height, ink):
        # The existing character LCD represents waveform levels with CGRAM codes.
        text = ''.join(' .:-=+#@'[ord(c)] if ord(c) < 8 else c for c in text).strip()
        for px in range(height, 6, -1):
            font = font_at(px)
            if draw.textlength(text, font=font) <= w-4:
                break
        draw.text((w//2, y), text, font=font, anchor='mm', fill=ink)
    label('S A M P I', 27 if colour else 7, 18 if colour else 10, accent)
    edge = 50 if colour else 14
    draw.line((4, edge, w-5, edge), fill=accent)
    label(lines[0], 95 if colour else 26, 28 if colour else 14, white)
    label(lines[1], 163 if colour else 48, 40 if colour else 20, accent)
    return image


@contextmanager
def outputs(pirate, oled, address):
    with ExitStack() as stack:
        devices = []
        if pirate:
            import st7789
            lcd = st7789.ST7789(port=0, cs=1, dc=9, backlight=13, rotation=90,
                                spi_speed_hz=40000000)
            stack.callback(lcd.set_backlight, False)
            devices.append((lcd, True))
        if oled:
            from luma.core.interface.serial import i2c
            from luma.oled.device import ssd1306
            panel = ssd1306(i2c(port=1, address=int(address, 16)), width=128, height=64)
            stack.callback(panel.cleanup)
            devices.append((panel, False))

        def show(lines):
            for device, colour in devices:
                device.display(frame(lines, colour))
        show(('Display ready', 'SAMPI'))
        yield show


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Five-second Sampi display test. Close Sampi first.')
    parser.add_argument('--pirate-audio', action='store_true')
    parser.add_argument('--oled', action='store_true')
    parser.add_argument('--oled-address', choices=('0x3c', '0x3d'), default='0x3c')
    args = parser.parse_args()
    if not (args.pirate_audio or args.oled):
        parser.error('Choose --pirate-audio or --oled or both')
    with outputs(args.pirate_audio, args.oled, args.oled_address) as show:
        show(('01 Pitch', '-3.00 st'))
        time.sleep(5)
