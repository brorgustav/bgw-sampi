"""Optional graphic mirrors of the shared Sampi menu."""
from contextlib import contextmanager, ExitStack
from functools import lru_cache
from screen_colors import ACCENTS, large_font
import time


@lru_cache(maxsize=56)
def font_at(px):
    from PIL import ImageFont
    return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf', px)


def fitting_font(draw, text, size, width):
    """Fit a note or chord name without touching the pad or grid border."""
    while size > 7 and draw.textlength(text, font=font_at(size)) > width:
        size -= 1
    return font_at(size)


def validate(pirate, oled, matrix, stick, pins):
    if pirate and (matrix or stick):
        raise ValueError('Pirate Audio uses SPI0 and GPIO 9. Disable CrowPi2 buttons and joystick.')
    if pirate and set(pins or ()).intersection((5, 6, 7, 9, 10, 11, 13, 16, 18, 19, 20, 21, 24, 25)):
        raise ValueError('GPIO buttons conflict with Pirate Audio Speaker pins.')
    if oled and set(pins or ()).intersection((2, 3)):
        raise ValueError('OLED requires GPIO 2 and 3 for I2C.')


def piano_box(grid, slot, colour, *, height=156):
    if colour:
        # Leave room for the standalone heading and center in the remaining
        # space. The simple mirror has a larger area above its readout.
        top = 26 if grid.split and height == 156 else 0
        x, y, w, h = grid.pad_rect(slot, 232, height-10-top, 2)
        x += 4
        y += 4 + top
    else:
        # Reserve the last scan line for the selection underline. A B-start
        # keyboard has twelve naturals, so give the digits an extra pixel.
        gap = 1 if grid.split or grid.cols == 12 else 2
        x, y, w, h = grid.pad_rect(slot, 128, 43, gap)
    return x, y, x+w-1, y+h-1


# The narrowest OLED pad has just seven pixels between the outlines. At this
# size a system font merges digits with each other or the empty pad border.
TINY_GLYPHS = {
    '0': (7,5,5,5,7), '1': (2,6,2,2,7), '2': (7,1,7,4,7), '3': (7,1,7,1,7),
    '4': (5,5,7,1,1), '5': (7,4,7,1,7), '6': (7,4,7,5,7), '7': (7,1,2,2,2),
    '8': (7,5,7,5,7), '9': (7,5,7,1,7), '#': (5,7,5,7,5),
    'A': (2,5,7,5,5), 'B': (6,5,6,5,6), 'C': (7,4,4,4,7), 'D': (6,5,5,5,6),
    'E': (7,4,7,4,7), 'F': (7,4,7,4,4), 'G': (7,4,5,5,7),
}


def oled_label(draw, label, center, middle, ink, *, tall=False):
    # Piano keys only have seven pixels across for two digits. Use their
    # extra height while keeping the five-row digits for the step editor.
    rows = (0,1,1,2,3,3,4) if tall else (0,1,2,3,4)
    left = center - (2*len(label)-1)
    draw.point([(left+4*i+x, middle-len(rows)//2+y)
                for i, char in enumerate(label)
                for y, row in enumerate(rows)
                for x in range(3) if TINY_GLYPHS[char][row] & (4 >> x)], fill=ink)


def piano_label(draw, view, slot, state, box, ink, colour, *, large=True, marked=False):
    """Keep the label and live state inside each key, clear of the readout."""
    grid = view.grid
    x, y, right, bottom = box
    center = (x + right + 1)//2
    label = grid.notes[slot] if grid.pitched else f'{slot+1:02}'
    if not colour:
        if grid.pitched:
            label = label.rstrip('-0123456789')  # Octave appears in the readout below the keys.
        return oled_label(draw, label, center, (y+bottom)//2, ink, tall=large)
    if grid.split:
        # A folded key has room for a number, a state and the layer ticks.
        tag = 'K' if view.is_key_pad(slot) else state
        tagged = not grid.pitched and tag not in ('+', '-')
        if tagged:
            draw.text((center,y+6), tag, font=font_at(9), fill=ink, anchor='mm')
        top, end = y + (9 if tagged else 1), bottom - (6 if marked else 1)
        size = min(14 if large else 12, end-top+1)
        if grid.pitched and len(label) > 2 and right-x < 22:
            pitch = label.rstrip('-0123456789')
            label = pitch + '\n' + label[len(pitch):]
            size = 11 if large else 10
        font = fitting_font(draw, max(label.splitlines(), key=len), size, right-x-3)
        draw.text((center,(top+end)//2), label, font=font, fill=ink, anchor='mm',
                  align='center', spacing=1)
        return
    if large and grid.pitched and len(label) > 2:
        # A sharp and an octave together would force the entire note down to 7 px.
        pitch = label.rstrip('-0123456789')
        label = pitch + '\n' + label[len(pitch):]
    width = max(map(len,label.splitlines()))
    size = min(14 if large else 11, (right-x-2)*5//(3*width))
    draw.text((center,(y+bottom+1)//2), label, font=font_at(size), fill=ink, anchor='mm',
              align='center', spacing=1)
    if grid.pitched:
        return
    if state in ('M', 'S'):
        mark = view.pixels[grid.leds(slot)[-1]]
        if marked:
            draw.line((center-3,y+3,center+3,y+3), fill=f'#{mark:06x}')
        else:
            draw.rectangle((right-7,bottom-9,right-4,bottom-8), fill=f'#{mark:06x}')
    tag = 'KEY' if view.is_key_pad(slot) else state
    if tag not in ('+', '-'):
        draw.text((center,y+8), tag, font=font_at(7 if tag == 'KEY' else 12 if large else 10),
                  fill=ink, anchor='mm')


def layer_marks(draw, x, y, sides, colors, *, narrow=False):
    """Two fixed positions so the loaded side is readable even without color."""
    width = 2 if narrow else 4
    draw.rectangle((x,y,x+2*width+3,y+4), fill='#09111b')
    for offset, name, ink in zip((1,width+3), 'AB', colors):
        draw.rectangle((x+offset,y+1,x+offset+width-1,y+3),
                       fill=ink if name in sides else '#354456')


def draw_matrix(draw, view, colour, *, piano_height=156, large=True, layer_colors=None):
    """Use logical pad coordinates, or the exact 8x8 matrix for animated views."""
    width, height = (232, piano_height-8 if large else 164) if colour else (64, 64)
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
    radius = 4 if grid.piano else 6
    for slot, state in view.pads:
        if grid.piano:
            x, y, right, bottom = piano_box(grid, slot, colour, height=piano_height)
        else:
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
            if state == '-' and not selected and not rgb:
                ink = '#899fb8'
            draw.rounded_rectangle((x,y,right,bottom), radius=radius, fill=fill)
            if selected:
                # Contrast line keeps the border visible on matching pad colours.
                edge = f'#{view.accent or 0xffffff:06x}'
                border = 1 if grid.piano else 2
                draw.rounded_rectangle((x,y,right,bottom), radius=radius, outline=edge, width=border)
                draw.rounded_rectangle((x+border,y+border,right-border,bottom-border),
                                       radius=radius-border, outline=ink)
        else:
            filled = state != '-'
            # On the narrow Piano keys an empty outline would touch both digits.
            draw.rectangle((x,y,right,bottom), outline=int(filled or not grid.piano), fill=int(filled))
            ink = int(not filled)
            if selected:
                draw.line((x,bottom+1,right,bottom+1),fill=1)
        sides = view.sides[slot] if colour and layer_colors and view.sides else ''
        if grid.piano:
            piano_label(draw, view, slot, state, (x,y,right,bottom), ink, colour,
                        large=large, marked=bool(sides))
            if sides:
                layer_marks(draw, (x+right-11)//2, bottom-(6 if grid.split else 11), sides, layer_colors)
            continue
        if colour:
            text = f'{slot+1:02}'
            if view.is_key_pad(slot):
                if slot == view.key_slot:
                    text = view.key_note or text
                draw.text((x+9,y+9), 'K', font=font_at(14 if large else 12), anchor='mm', fill=ink)
            elif sides:
                # Four columns leave just twelve pixels before a large number.
                layer_marks(draw, x+4, y+5, sides, layer_colors, narrow=grid.cols==4)
            if state not in ('+', '-'):
                draw.text((right-8,y+9), state, font=font_at(14 if large else 12), anchor='mm', fill=ink)
            if state in ('M','S'):
                mark = view.pixels[grid.leds(slot)[-1]]
                draw.rectangle((right-11,bottom-7,right-4,bottom-4), fill=f'#{mark:06x}')
        else:
            text = f'{slot+1:02}' if state in ('+', '-') else state
            if view.is_key_pad(slot):
                text = 'K'
        named = colour and bool(view.names) and bool(view.names[slot]) and bottom-y >= (32 if large else 35)
        note = colour and slot == view.key_slot and view.key_note
        if note and bottom-y < 45:
            # Leave room for K, playback state and the progress line on four rows.
            named = False
        center_y = (y+bottom)//2 - (4 if named else 0)
        size = 16 if named else 20 if colour else 9
        if note:
            size = min(size, 14 if len(text) > 3 else 16 if bottom-y < 45 else 20)
        name_size, name_offset = 8, 7
        available = right-x-10
        if large and colour:
            # Keep each number and caption on separate baselines. Dense grids
            # still leave the top corners free for Key Mode and playback flags.
            if grid.rows == 4:
                size, name_size, name_offset = (19 if named else 24), 10, 7
            elif grid.rows == 3:
                size, name_size, name_offset = (24 if named else 28), 12, 9
            else:
                size, name_size, name_offset = 32, 14, 12
            center_y = (y+bottom)//2 - (min(8, name_offset-2) if named else 0)
            if grid.cols == 4 and grid.rows == 3 and not named and not note:
                # The larger uncaptioned number sits just below M/S and play.
                center_y += 2
            if note:
                if named:
                    available = right-x-29
                else:
                    center_y += 4
                size = min(size, 20)
        elif large:
            size = 10 if grid.cols == 4 or grid.rows == 4 else 13
        font = fitting_font(draw, text, size, available) if note else font_at(size)
        draw.text(((x+right)//2,center_y), text, font=font, anchor='mm', fill=ink)
        if named:
            name = view.names[slot]
            font = font_at(name_size)
            # Mute and solo use the lower right corner as a color swatch.
            reserved = 10 if large and state in ('M','S') else 0
            available = max(1, right-x-10-reserved)
            if draw.textlength(name, font=font) > available:
                while name and draw.textlength(name+'…', font=font) > available:
                    name = name[:-1]
                name += '…'
            draw.text(((x+right-reserved)//2,bottom-name_offset), name, font=font, anchor='mm', fill=ink)


def frame(lines, colour, view=None, theme='Mint', *, large=True):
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
        if large:
            height = (height*5+2)//4 if colour else (10 if view else min(height+3, 21))
        font = fitting_font(draw, text, height, w-4)
        draw.text((w//2, y), text, font=font, anchor='mm', fill=ink)
    if view is not None:
        draw_matrix(draw, view, colour, piano_height=172, large=large)
        if colour:
            draw.line((6,172,233,172), fill='#354252')
            label(lines[0], 190, 18, white)
            label(lines[1], 219, 23, accent)
        elif view.pads and view.grid.piano:
            label(lines[0], 48 if large else 49, 9, white)
            label(lines[1], 58 if large else 59, 9, white)
        else:
            for n, line in enumerate(lines):
                split = line.rfind(' ', max(0,len(line)-8), 9) if len(line)>8 else 8
                if split <= 0:
                    split = 8
                for i, part in enumerate((line[:split], line[split:].lstrip())):
                    font = fitting_font(draw, part, 13, 60) if large else font_at(11)
                    draw.text((67, 2+n*32+i*13), part, font=font, fill=1)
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
                large = large_font(options)
                state = (lines, view, light, theme, large)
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
                    picture = render(lines,view,colour,theme,large=large)
                    if colour and light < 100:
                        from PIL import ImageEnhance
                        picture = ImageEnhance.Brightness(picture).enhance(light/100)
                    if not colour and options.get('oled_rotate') == 180:
                        picture = picture.rotate(180)
                    next_frame[colour] = now+1/(fps if colour else options.get('oled_fps',5))
                else:
                    picture = frame(lines,colour,view,theme,large=large)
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
