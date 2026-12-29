"""Optional graphic mirrors of the shared Sampi menu."""
from contextlib import contextmanager, ExitStack
from functools import lru_cache
from screen_colors import ACCENTS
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


def piano_box(grid, slot, colour):
    row, col = grid.position(slot)
    if colour:
        left = 5 + round(29*col)
        top = 23 + row*75
        return left, top, left+25, top+43
    left = 1 + round(16*col)
    top = 1 + row*22
    return left, top, left+13, top+18


def draw_piano(draw, view, colour):
    from pad_layout import PIANO_KEYS
    grid = view.grid
    for i, state in view.pads:
        x, y, right, bottom = piano_box(grid, i, colour)
        center = (x+right)//2
        white = grid.cell(i)[0] == 1
        cap = PIANO_KEYS[i % grid.size].upper()
        chosen = i == view.selected
        number = f'{i+1:02}'
        if colour:
            ink = '#101720' if white else '#f7fbff'
            fill = ('#e4edf3' if white else '#222f40') if state != '-' else (
                    '#8794a2' if white else '#18212b')
            if state == '>':
                fill, ink = '#71edbe', '#0d1920'
            edge = f'#{view.accent or 0x5ff1c0:06x}' if chosen else '#465768'
            draw.rounded_rectangle((x,y,right,bottom), radius=4, fill=fill, outline=edge, width=2 if chosen else 1)
            if chosen:
                draw.rounded_rectangle((x+2,y+2,right-2,bottom-2), radius=3, outline=ink)
            draw.text((center,y+12), cap, font=font_at(16), fill=ink, anchor='mm')
            note = grid.notes[i % grid.size]
            draw.text((center,y+26), note, font=font_at(8 if len(note)>3 else 10), fill=ink, anchor='mm')
            if state != '-':
                rgb = view.pixels[grid.leds(i)[3]]
                draw.rounded_rectangle((x+5,bottom-9,right-5,bottom-6),radius=1,fill=f'#{rgb:06x}')
            tag = 'KEY' if i == view.key_slot else number if not grid.pitched else ''
            if state not in ('+', '-', '>'):
                tag += state
            draw.text((center,y-10), tag, font=font_at(10),
                      fill=edge if chosen else '#d3deeb', anchor='mm')
        else:
            lit = white != (state == '>')
            draw.rectangle((x,y,right,bottom), fill=int(lit), outline=1)
            draw.text((center,y+5), cap, font=font_at(9), fill=int(not lit), anchor='mm')
            tag = grid.notes[i] if grid.pitched else number
            if state not in ('+', '-'):
                tag = state
            draw.text((center,y+13), tag, font=font_at(6), fill=int(not lit), anchor='mm')
            if chosen:
                draw.line((x,bottom+2,right,bottom+2),fill=1)


def draw_matrix(draw, view, colour):
    """Use logical pad coordinates, or the exact 8x8 matrix for animated views."""
    width, height = (232, 164) if colour else (64, 64)
    inset = 4 if colour else 0
    if not view.pads:
        step = height // 8
        for index, rgb in enumerate(view.pixels):
            y, x = divmod(index, 8)
            left = inset + (width-8*step)//2 + x*step
            top = inset + y*step
            ink = f'#{rgb:06x}' if colour else int(bool(rgb))
            draw.rectangle((left, top, left+step-2, top+step-2), fill=ink)
        return
    grid = view.grid
    if grid.piano:
        return draw_piano(draw, view, colour)
    for slot, state in view.pads:
        row, col = grid.cell(slot)
        x = inset + col*width//grid.cols
        y = inset + row*height//grid.rows
        gap = 4 if colour else 2
        right = inset + (col+1)*width//grid.cols-gap
        bottom = inset + (row+1)*height//grid.rows-gap
        selected = slot == view.selected
        rgb = view.pixels[grid.pixel(slot)]
        if colour:
            fill = f'#{rgb:06x}' if rgb else '#192331'
            light = 299*(rgb>>16) + 587*((rgb>>8)&255) + 114*(rgb&255) > 140000
            ink = '#09111b' if light else '#ffffff'
            draw.rounded_rectangle((x,y,right,bottom), radius=6, fill=fill)
            if selected:
                # Contrast line keeps the border visible on matching pad colours.
                edge = f'#{view.accent or 0xffffff:06x}'
                draw.rounded_rectangle((x,y,right,bottom), radius=6, outline=edge, width=2)
                draw.rounded_rectangle((x+2,y+2,right-2,bottom-2), radius=4, outline=ink)
            text = f'{slot+1:02}'
            if slot == view.key_slot:
                text = view.key_note or text
                draw.text((x+9,y+9), 'K', font=font_at(12), anchor='mm', fill=ink)
            if state not in ('+', '-'):
                draw.text((right-8,y+9), state, font=font_at(12), anchor='mm', fill=ink)
            if state in ('M','S'):
                mark = view.pixels[grid.leds(slot)[3]]
                draw.rectangle((right-11,bottom-7,right-4,bottom-4), fill=f'#{mark:06x}')
        else:
            filled = state != '-'
            draw.rectangle((x,y,right,bottom), outline=1, fill=int(filled))
            ink = int(not filled)
            text = f'{slot+1:02}' if state in ('+', '-') else state
            if slot == view.key_slot:
                text = 'K'
            if selected:
                draw.line((x,bottom+1,right,bottom+1),fill=1)
        named = colour and bool(view.names) and bool(view.names[slot]) and bottom-y >= 35
        note = colour and slot == view.key_slot and view.key_note
        if note and bottom-y < 45:
            # Leave room for K, playback state and the progress line on four rows.
            named = False
        center_y = (y+bottom)//2 - (4 if named else 0)
        size = 16 if named else 20 if colour else 9
        if note:
            size = min(size, 14 if len(text) > 3 else 16 if bottom-y < 45 else 20)
        draw.text(((x+right)//2,center_y), text, font=font_at(size), anchor='mm', fill=ink)
        if named:
            name = view.names[slot]
            font = font_at(8)
            available = max(1, right-x-10)
            if draw.textlength(name, font=font) > available:
                while name and draw.textlength(name+'…', font=font) > available:
                    name = name[:-1]
                name += '…'
            draw.text(((x+right)//2,bottom-7), name, font=font, anchor='mm', fill=ink)


def frame(lines, colour, view=None, theme='Mint'):
    from PIL import Image, ImageDraw
    size = (240, 240) if colour else (128, 64)
    image = Image.new('RGB' if colour else '1', size, '#101720' if colour else 0)
    draw = ImageDraw.Draw(image)
    white = '#ffffff' if colour else 1
    accent = ACCENTS[theme].rgb if colour else 1
    w, h = size
    def label(text, y, height, ink):
        # The existing character LCD represents waveform levels with CGRAM codes.
        text = ''.join(' .:-=+#@'[ord(c)] if ord(c) < 8 else c for c in text).strip()
        for px in range(height, 6, -1):
            font = font_at(px)
            if draw.textlength(text, font=font) <= w-4:
                break
        draw.text((w//2, y), text, font=font, anchor='mm', fill=ink)
    if view is not None:
        draw_matrix(draw, view, colour)
        if colour:
            draw.line((6,172,233,172), fill='#354252')
            label(lines[0], 190, 18, white)
            label(lines[1], 219, 23, accent)
        elif view.pads and view.grid.piano:
            label(lines[0], 49, 9, white)
            label(lines[1], 59, 9, white)
        else:
            for n, line in enumerate(lines):
                split = line.rfind(' ', max(0,len(line)-8), 9) if len(line)>8 else 8
                if split <= 0:
                    split = 8
                for i, part in enumerate((line[:split], line[split:].lstrip())):
                    draw.text((67, 2+n*32+i*13), part, font=font_at(11), fill=1)
        return image
    label('S A M P I', 27 if colour else 7, 18 if colour else 10, accent)
    edge = 50 if colour else 14
    draw.line((4, edge, w-5, edge), fill=accent)
    label(lines[0], 95 if colour else 26, 28 if colour else 14, white)
    label(lines[1], 163 if colour else 48, 40 if colour else 20, accent)
    return image


def _rgb565(picture, rotation):
    """Match the ST7789 window order, with two big-endian bytes per pixel."""
    import numpy as np
    # Rotate before packing so the channel operations use contiguous buffers.
    if rotation:
        picture = picture.rotate(rotation, expand=True)
    red, green, blue = (np.frombuffer(ch.tobytes(), np.uint8) for ch in picture.split())
    pixels = np.empty((len(red), 2), np.uint8)
    pixels[:, 0] = (red & 0xf8) | (green >> 5)
    pixels[:, 1] = ((green & 0x1c) << 3) | (blue >> 3)
    return pixels.tobytes()


def _show_pirate(lcd, picture):
    """Avoid holding up the Python audio callbacks during a full SPI frame."""
    # The installer pins st7789 1.0.1. Its display() repeatedly switches D/C
    # and does a full-duplex xfer for every 4 KiB of a write-only image.
    # spidev.writebytes2 accepts a buffer, chunks it in C and releases the GIL.
    write = getattr(getattr(lcd, '_spi', None), 'writebytes2', None)
    pin = getattr(lcd, '_dc', None)
    rotation = getattr(lcd, '_rotation', None)
    if (not callable(write) or pin is None or rotation not in (0, 90, 180, 270)
            or not callable(getattr(lcd, 'set_pin', None))
            or not callable(getattr(lcd, 'set_window', None))):
        return lcd.display(picture)
    data = _rgb565(picture, rotation)
    lcd.set_window()
    lcd.set_pin(pin, True)
    write(data)


@contextmanager
def outputs(pirate, oled, address, options=None):
    options = {} if options is None else options
    with ExitStack() as stack:
        devices = []
        if pirate:
            import st7789
            lcd = st7789.ST7789(port=0, cs=1, dc=9, backlight=13, rotation=options.get('screen_rotate',90),
                                spi_speed_hz=40000000)
            stack.callback(lcd.set_backlight, False)
            devices.append((lcd, True))
        if oled:
            from luma.core.interface.serial import i2c
            from luma.oled.device import ssd1306
            panel = ssd1306(i2c(port=1, address=int(address, 16)), width=128, height=64)
            stack.callback(panel.cleanup)
            devices.append((panel, False))

        previous = {}
        next_frame = {}
        def show(lines, view=None, fps=5, *, urgent=False):
            from panel_view import Screen
            from panel_draw import render
            now = time.monotonic()
            for device, colour in devices:
                last = previous.get(colour)
                light = view.light if isinstance(view,Screen) else 100
                theme = options.get('screen_theme', 'Mint') if colour else 'Mint'
                state = (lines, view, light, theme)
                before = last[2] if last else 100
                if before != light:
                    if colour:
                        if not light or not before:
                            device.set_backlight(bool(light))
                    elif light:
                        device.show()
                        device.contrast(255*light//100)
                    else:
                        device.hide()
                if not light:
                    previous[colour] = state
                    continue
                if last == state:
                    continue
                if not urgent and last and last[2:] == state[2:] and now < next_frame.get(colour,0):
                    continue
                if isinstance(view,Screen):
                    picture = render(lines,view,colour,theme)
                    if colour and light < 100:
                        from PIL import ImageEnhance
                        picture = ImageEnhance.Brightness(picture).enhance(light/100)
                    if not colour and options.get('oled_rotate') == 180:
                        picture = picture.rotate(180)
                    next_frame[colour] = now+1/(fps if colour else options.get('oled_fps',5))
                else:
                    picture = frame(lines,colour,view,theme)
                if colour:
                    _show_pirate(device, picture)
                else:
                    device.display(picture)
                previous[colour] = state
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
