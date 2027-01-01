"""Render one snapshot, independent of the GPIO and audio drivers."""
from functools import lru_cache

import panel_strip
import panel_widgets
from panel_widgets import wrap_oled_text


@lru_cache(maxsize=6)
def grid_image(matrix, colour, large=True, layer_colors=None):
    from PIL import Image, ImageDraw
    from graphic_display import draw_matrix
    size = (240,172) if colour else (64,64)
    if colour and large:
        # Render the larger lettering directly at LCD resolution. Resampling
        # a taller grid would soften the small captions under the pad numbers.
        size = (240,156)
    if matrix.pads and matrix.grid.piano:
        size = (240,156) if colour else (128,44)
    im = Image.new('RGB' if colour else '1', size, '#101720' if colour else 0)
    draw_matrix(ImageDraw.Draw(im),matrix,colour,large=large,layer_colors=layer_colors)
    # Keep resampling out of subsequent frames that only move the playhead.
    return im.resize((240,156)) if colour and im.height != 156 else im


def render(lines, view, colour, theme='Mint', *, large=True):
    """Paint the transport last, including over notices and the text page."""
    image = _page(lines, view, colour, theme, large=large)
    if colour and view.seq_recording:
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        draw.ellipse((221,5,237,21), fill=panel_widgets.BG)
        draw.ellipse((223,7,235,19), fill='#ff354b', outline='#fff0ef')
    return image


def _page(lines, view, colour, theme, *, large):
    from PIL import Image, ImageDraw
    from graphic_display import fitting_font, frame, font_at
    from screen_colors import ACCENTS
    if view.page == 'Text':
        return frame(lines, colour, theme=theme, large=large)
    w,h = (240,240) if colour else (128,64)
    bg = '#101720' if colour else 0
    white = '#edf2fa' if colour else 1
    accent = ACCENTS[theme].rgb if colour else 1
    wave_ink = (panel_widgets.secondary(accent) if colour and view.layer_edit
                and view.layer_edit.side == 'B' else accent)
    dark = '#263749' if colour else 0
    red = '#ff5e63' if colour else 1
    gold = '#ffbb42' if colour else 1
    edge = white if wave_ink in (panel_widgets.AMBER, ACCENTS['Amber'].rgb) else gold
    im = Image.new('RGB' if colour else '1',(w,h),bg)
    draw = ImageDraw.Draw(im)

    def label(y,text,size=16,ink=white,x=None,limit=None):
        if not colour:
            size = 9
            if large:
                # The two bottom lines share exactly 20 pixels. Leave a row
                # below each baseline for descenders such as the y in Empty.
                size = 10 if y <= 5 or y == 49 or y >= 58 else 11
                if y in (49,59):
                    y -= 1
        elif large:
            size = (size*5+2)//4
        available = limit or max(1, w-6 if x is None else 2 * min(x, w-x)-4)
        if colour and y <= 24 and view.header_inset and (x is None or x+available//2 > 220):
            x = (w//2 if x is None else x) - view.header_inset//2
            available -= view.header_inset
        for px in range(size,6,-1):
            font = font_at(px)
            if draw.textlength(text,font=font) < available:
                break
        if draw.textlength(text, font=font) > available:
            suffix = '...'
            while text and draw.textlength(text + suffix, font=font) > available:
                text = text[:-1]
            text += suffix
        draw.text((w//2 if x is None else x,y),text,font=font,fill=ink,anchor='mm')

    def bar(x,y,width,height,amount,ink):
        length = max(0,min(width,int(width*amount)))
        draw.rectangle((x,y,x+width-1,y+height-1),fill=dark)
        if length:
            draw.rectangle((x,y,x+length-1,y+height-1),fill=ink)

    def waveform(top, bottom, rec):
        middle = (top+bottom)//2
        draw.line((6,middle,w-7,middle),fill=dark)
        if view.markers:
            start, end = view.markers[:2]
            if view.window and view.window.zoomed:
                # The other cut can be off screen. Still shade the visible part.
                a, z = view.bounds
                scale = 100 / max(1, view.window.span-1)
                start, end = (a-view.window.first)*scale, (z-1-view.window.first)*scale
        for j,p in enumerate(view.wave):
            x = 6+round(j*(w-13)/max(1,len(view.wave)-1))
            dy = (middle-top)*p//100
            tone = red if rec else wave_ink
            if (view.strip or view.editing) and view.markers:
                if not start <= j*100/max(1,len(view.wave)-1) <= end:
                    if not colour and j % 3 and p < 100:
                        continue
                    tone = '#45596f' if colour else white
                elif isinstance(view.guide, (panel_strip.Fades, panel_strip.LayerFades)) and end > start:
                    # Keep the original peaks faintly visible as the envelope changes.
                    if colour:
                        draw.line((x,middle-dy,x,middle+dy), fill='#35495f', width=2)
                    t = (j*100/max(1,len(view.wave)-1) - start) / (end-start)
                    dy = round(dy * view.guide.gain(t))
            draw.line((x,middle-dy,x,middle+dy),fill=tone,width=2 if colour else 1)
        inks = (edge, edge, red, red, white)
        for index, mark in enumerate(view.markers):
            if mark < 0:
                continue
            if (index == 4 and view.focus >= 0
                    and mark == view.markers[view.focus]):
                # Keep the cut visible while an audition starts on it.
                continue
            ink = inks[index]
            x = 6 + round((w-13)*mark/100)
            # Trim flags point inward from the top, loop flags from the bottom.
            # The playhead stays distinct on a one-bit OLED and at coincident edges.
            if index == 4:
                # A dark outline keeps the cursor readable on pale waveforms.
                draw.line((x, top+3, x, bottom-3), fill=bg, width=4 if colour else 3)
                draw.line((x, top+3, x, bottom-3), fill=ink, width=2 if colour else 1)
                draw.polygon(((x-3, top-1), (x+3, top-1), (x, top+3)), fill=ink)
            else:
                y = top if index < 2 else bottom-2
                flag = (7 if colour else 4) * (-1 if index % 2 else 1)
                active = view.focus == index
                if (view.strip or view.editing) and (active or not colour or ink == white):
                    draw.line((x, top+3, x, bottom-3), fill=bg, width=5 if colour else 3)
                thickness = (3 if active else 2) if colour else 1
                draw.line((x, top+3, x, bottom-3), fill=ink, width=thickness)
                if active:
                    tip = y+4 if index < 2 else y-4
                    draw.polygon(((x-3,y), (x+3,y), (x,tip)), fill=ink)
                draw.rectangle((min(x, x+flag), y, max(x, x+flag), y+2), fill=ink)

    def scale(guide):
        # A bipolar scale fills outwards from zero. Level has a unity tick.
        margin = 12 if colour else 6 + 6*max(len(guide.left), len(guide.right))
        x0, x1 = margin, w-1-margin

        def point(fraction):
            return x0 + round(fraction * (x1-x0))

        thumb = x0 + guide.offset(x1-x0)
        zero = point(.5) if guide.center else x0
        y = 112 if colour else 40
        muted = '#a1b5c9' if colour else white
        if colour:
            draw.rounded_rectangle((x0,y-3,x1,y+3),radius=3,fill='#3b5064')
            label(133, guide.left, 13, muted, 22, 42)
            label(133, guide.right, 13, muted, w-22, 42)
            if guide.center:
                label(133, guide.center, 13, white)
        else:
            draw.line((x0,y,x1,y),fill=white)
            label(y, guide.left, x=margin//2, limit=margin)
            label(y, guide.right, x=w-margin//2, limit=margin)
        for j in range(13):
            x = point(j/12)
            length = (6 if j%3 == 0 else 3) if colour else (3 if j%3 == 0 else 1)
            draw.line((x,y-length,x,y+length),fill=muted)
        if thumb != zero:
            draw.line((zero,y,thumb,y),fill=wave_ink,width=5 if colour else 3)
        if guide.unity is not None:
            x = point(guide.unity)
            length = 8 if colour else 4
            draw.line((x,y-length,x,y+length),fill=gold,width=2 if colour else 1)
            if colour:
                label(133,'100',13,gold,x,36)
        if colour:
            draw.rounded_rectangle((thumb-5,y-10,thumb+5,y+10),radius=3,fill=white,outline=bg,width=2)
        else:
            draw.rectangle((thumb-2,y-5,thumb+2,y+5), fill=white, outline=bg)
            draw.polygon(((thumb-2,y-7),(thumb+2,y-7),(thumb,y-5)),fill=white)

    def layer_pitch(guide):
        # Separate tracks keep both thumbs readable at unison or one semitone.
        left, right = (28, 192) if colour else (13, 104)
        zero = left + round((right-left)/2)
        for n, offset in enumerate(guide.markers(right-left)):
            y = 107+24*n if colour else 35+10*n
            ink = panel_widgets.secondary(accent) if n and colour else accent
            x = left+offset
            radius = 4 if colour else 2
            label(y, 'AB'[n], 14, ink, left//2)
            draw.line((left,y,right,y),fill='#536378' if colour else white)
            draw.line((zero,y-radius,zero,y+radius),fill=white)
            draw.line((zero,y,x,y),fill=ink,width=4 if colour else 3)
            draw.ellipse((x-radius,y-radius,x+radius,y+radius),fill=white,outline=bg)
            label(y, f'{guide[n]:+d}', 14, ink, (right+w)//2, w-right-4)

    def locator(y):
        window = view.window
        if not window or not window.zoomed:
            return
        left = 8 + (w-17)*window.first//window.length
        right = 8 + (w-17)*(window.stop-1)//window.length
        draw.line((8,y,w-9,y), fill=dark if colour else white)
        draw.line((max(8,left-1),y,min(w-9,right+1),y), fill=gold, width=4 if colour else 3)

    def trim_range():
        y = 111 if colour else 34
        if view.window and view.window.zoomed:
            left, right = (8+round((w-17)*x/view.window.length) for x in view.bounds)
            locator(98 if colour else 30)
        else:
            left,right = (8 + round((w-17)*pct/100) for pct in view.markers[:2])
        draw.line((8,y,w-9,y), fill=dark if colour else white, width=5 if colour else 1)
        draw.line((left,y,right,y), fill=wave_ink, width=5 if colour else 3)
        active = left if view.strip.key == 'trim_start' else right
        height = 8 if colour else 3
        for x in (left, right):
            draw.line((x,y-height,x,y+height), fill=white, width=2 if colour else 1)
        r = 5 if colour else 3
        draw.ellipse((active-r,y-r,active+r,y+r),fill=edge,outline=bg)
        label(133 if colour else 44, view.info, 14)

    def layer_envelopes(guide):
        left, right = (26, 174) if colour else (12, 98)
        height = 14 if colour else 6
        for n, curve in enumerate(guide.curves):
            active = guide.linked or guide.focus == n
            ink = panel_widgets.secondary(accent) if n and colour else accent
            if not active and colour:
                ink = '#91a4ba'
            y = (107 + n*24) if colour else (35 + n*10)
            bottom = y + height//2
            label(y, 'AB'[n], 14, ink, left//2)
            if not colour and active:
                draw.line((1, y+4, 10, y+4), fill=white)
            points = [(x, bottom-round(height*curve.detail_gain((x-left)/(right-left))))
                      for x in range(left, right+1)]
            if colour:
                draw.polygon([(left,bottom), *points, (right,bottom)], fill=dark)
            draw.line(points, fill=ink, width=2 if colour and active else 1)
            text = str(guide.values[n]) + (' ms' if colour else '')
            label(y, text, 14, ink, (right+w)//2, w-right-4)

    def envelope(guide):
        attack = view.strip.key == 'attack'
        margin = 30 if colour else 12
        scale = (56 if colour else 34) if guide.window_ms else margin
        x0 = margin if attack else scale
        x1 = w-1-(scale if attack else margin)
        y0,y1 = (104,138) if colour else (34,46)
        dim = '#a1b5c9' if colour else white
        duration = f'{guide.window_ms}ms'
        label((y0+y1)//2, 'A' if attack or not guide.window_ms else duration,
              16, accent if attack else dim, x0//2)
        label((y0+y1)//2, 'R' if not attack or not guide.window_ms else duration,
              16, dim if attack else accent, (w+x1)//2)
        if colour:
            draw.line((x0,y1,x1,y1),fill='#3b5064')
        curve = [(x, y1-round((y1-y0)*guide.detail_gain((x-x0)/(x1-x0)))) for x in range(x0,x1+1)]
        curve = [(x0,y1), *curve, (x1,y1)]
        if colour:
            draw.polygon(curve,fill=dark)
        # A cropped edge is not a jump to silence.
        line = curve if not guide.window_ms else curve[:-1] if attack else curve[1:]
        draw.line(line, fill=dim, width=2 if colour else 1)
        fade = guide.attack if attack else guide.release
        knee = round((x1-x0)*min(1,fade/guide.span))
        index = 1+knee if attack else len(curve)-2-knee
        draw.line(curve[:index+1] if attack else curve[index:],fill=wave_ink,width=3 if colour else 1)
        x,y = curve[index]
        r = 5 if colour else 2
        draw.ellipse((x-r,y-r,x+r,y+r),fill=wave_ink,outline=bg)

    def choices(guide):
        x0,gap = (7,4) if colour else (2,2)
        y0,y1 = (105,139) if colour else (34,46)
        for i, name in enumerate(guide.labels):
            size = (w-2*x0+gap)/len(guide.labels)
            left,right = x0+round(i*size), x0+round((i+1)*size)-gap-1
            active = i == guide.selected
            draw.rounded_rectangle((left,y0,right,y1), radius=5 if colour else 2,
                                   fill=wave_ink if active else dark)
            label((y0+y1)//2, name, 15, bg if active else white, (left+right)//2,
                  right-left-2 if large else None)

    if view.power:
        title, detail, seconds = view.power
        ink = gold if seconds else red if detail == 'Pi stays on' else accent
        label(34 if colour else 7, title, 21, ink)
        if seconds:
            draw.text((w//2, 114 if colour else 29), str(seconds), font=font_at(102 if colour else 26),
                      fill=white, anchor='mm')
            # Three segments empty as the shutdown gets nearer.
            for j in range(3):
                left = (14 if colour else 6) + j*(72 if colour else 40)
                y = 179 if colour else 45
                draw.rectangle((left,y,left+(66 if colour else 34),y+(5 if colour else 1)),
                               fill=ink if j < seconds else dark)
            label(213 if colour else 56, 'Release to cancel', 17)
        else:
            label(122 if colour else 34, detail, 27)
        return im

    if view.step_focus:
        step = view.step_focus
        # A double outline follows the editor. The clock moves underneath
        # the numbers even if the two happen to be on the same step.
        if colour:
            label(15,step.position,16,white,76,144)
            tone = red if step.transport.startswith('REC') else gold
            label(15,step.transport,13,tone,195,82)
            label(196,f'Pad {step.slot+1:02}   {step.detail}',16,accent)
            label(222,view.info if view.editing else f'Tempo +/-   {step.mode}',14,'#b1c2d4')
        else:
            label(5,step.position + '  ' + step.transport)
            label(58,view.info if view.editing else f'Pad {step.slot+1:02}  {step.detail}')
        for j,(used,hit,playing) in enumerate(step.cells):
            selected = j == step.column
            x = 7+57*(j%4) if colour else 32*(j%4)
            y = 31+38*(j//4) if colour else 11+10*(j//4)
            r,bottom = (x+53,y+33) if colour else (x+29,y+8)
            box = (x,y,r,bottom)
            fill = accent if hit else dark if used else '#192533' if colour else bg
            ink = bg if hit else white if used or selected or not colour else '#a6bace'
            draw.rounded_rectangle(box, radius=5 if colour else 1, fill=fill)
            if selected:
                draw.rounded_rectangle(box,radius=5 if colour else 1,outline=white,
                                       width=2 if colour else 1)
                if colour:
                    draw.rounded_rectangle((x+2,y+2,r-2,bottom-2),radius=3,outline=bg)
                elif hit:
                    draw.rectangle((x+1,y+1,r-1,bottom-1),fill=bg)
                    ink = white
            number = f'{step.first+j+1:02}'
            if colour:
                label(y+16, number,18,ink,x+27,36)
            else:
                from graphic_display import oled_label
                oled_label(draw, number, x+15, y+4, ink)
            if hit or used:
                mark = ink if hit else gold
                if colour:
                    draw.ellipse((r-10,y+6,r-7,y+9),fill=mark)
                else:
                    draw.rectangle((r-5,y+3,r-4,y+4),fill=mark)
            if playing:
                if colour:
                    draw.rounded_rectangle((x+10,bottom-6,r-10,bottom-3),radius=1,
                                           fill=gold,outline=bg)
                else:
                    draw.polygon(((x+2,y+2),(x+5,y+4),(x+2,y+6)),fill=ink)
        return im

    if view.shortcut:
        hint = view.shortcut
        if colour:
            label(23, 'HELD    /    ' + hint.title, 17, accent)
            spacing = 47 if len(hint.rows) > 3 else 63
            for i, (key, action) in enumerate(hint.rows):
                y = 44 + spacing*i
                draw.rounded_rectangle((8,y,231,y+spacing-6),radius=7,fill=dark)
                if len(hint.rows) > 3:
                    label(y+20, key, 15, accent, 52,80)
                    label(y+20, action, 15, white, 162,131)
                else:
                    label(y+15, key, 15, accent, limit=212)
                    label(y+37, action, 19, white, limit=212)
        else:
            label(6, 'Hold '+hint.title)
            draw.line((2,12,125,12), fill=white)
            for i, (key, action) in enumerate(hint.rows):
                y = 19+12*i if len(hint.rows)>3 else 22+16*i
                label(y, key+'  '+action)
        return im

    if view.dashboard:
        from live_dashboard import fit
        data = view.dashboard
        recording = data.status.startswith(('REC','ARM','DUB','WAV'))
        if colour:
            muted = '#a1b5c9'
            # Dense numeric row above two full-width meters. Keep positions
            # fixed as the voice count and pitch labels change.
            draw.rounded_rectangle((7,6,232-view.header_inset,33),radius=6,fill=dark)
            label(19,data.status,16,red if recording else accent)
            for x, name, value in ((40,'VOICES',str(data.voices)),(120,'CPU',data.cpu),
                                   (200,'AUDIO',data.audio)):
                label(51,name,12,muted,x,75)
                label(76,value,25,white,x,75)
            draw.line((10,97,229,97),fill=dark)
            label(114,'NOTES     /     '+str(data.held)+' HELD',12,muted)
            label(141,fit(data.notes,20) if data.notes else 'No notes',21,
                  accent if data.notes else muted)
        else:
            label(6,f'{data.voices}v  CPU {data.cpu}  A {data.audio}')
            label(20,fit(data.notes,20) if data.notes else data.status)
        for i, level in enumerate(data.levels):
            y = (180+33*i) if colour else (37+16*i)
            name = ('IN','OUT')[i]
            warning = data.clips[i] and level >= 0
            ink = red if warning else gold if level >= 29204 else accent
            x, span = (44,146) if colour else (24,75)
            label(y,name,13,white,23 if colour else 11)
            if colour:
                bar(x,y-5,span,11,level/32768,ink)
            else:
                draw.rectangle((x,y-3,x+span-1,y+3),outline=white)
                bar(x+1,y-2,span-2,5,level/32768,ink)
            amount = 'Off' if level < 0 else 'CLIP' if warning else f'{level/32768:.0%}'
            label(y,amount,13,ink,w-(25 if colour else 14))
        return im

    def strip_graph(item, rec, ink):
        if colour:
            label(17, item.target, 19, white, 62, 116)
            status = view.status
            if view.layer_edit and view.layer_edit.values:
                status = status.replace('Linked  A / B','Wave '+view.layer_edit.side)
            label(17, status, 14, ink, 180, 112)
        else:
            heading = (item.target + '  ' + view.status).strip()
            if len(heading) > 21:
                heading = heading.removeprefix('Sample ')
            label(5, heading)
        top = 34 if colour else 12
        trim = item.key in ('trim_start', 'trim_end') and bool(view.wave)
        bottom = (92 if colour else 29) if view.guide or trim else (115 if colour else 37)
        if trim and view.window and view.window.zoomed and not colour:
            bottom = 26
        if rec:
            bottom = 94 if colour else 28
        if view.wave:
            waveform(top, bottom, rec)
        elif not rec:
            label((top+bottom)//2, 'Empty pad', 18)
        if rec:
            level = view.levels[0]
            bar(6,101 if colour else 30,w-12,6 if colour else 3,view.progress[0]/100,red)
            bar(6,112 if colour else 35,w-12,6 if colour else 3,level/32767,
                red if view.clipped else accent)
        hint = view.info.split(' | ')[0] if rec else view.info if view.wave else ''
        if trim:
            trim_range()
        elif isinstance(view.guide, panel_strip.LayerPitch):
            layer_pitch(view.guide)
        elif isinstance(view.guide, panel_strip.Scale):
            scale(view.guide)
        elif isinstance(view.guide, panel_strip.LayerFades):
            layer_envelopes(view.guide)
        elif isinstance(view.guide, panel_strip.Fades):
            envelope(view.guide)
        elif isinstance(view.guide, panel_strip.Choices):
            choices(view.guide)
        else:
            label(132 if colour else 44, hint, 14)

    if view.strip:
        item = view.strip
        rec = bool(view.levels)
        ink = red if rec else wave_ink
        if colour and view.blend:
            panel_widgets.blend(draw,view,accent,large=large)
        elif colour and view.capture:
            ink = panel_widgets.recording(draw,view,accent,waveform,large=large)
        else:
            strip_graph(item,rec,ink)
        if colour:
            draw.line((6,147,233,147),fill=dark)
            compact = {'Input gain':'Gain', 'Monitor level':'Monitor', 'Playback':'Mode',
                       'Threshold':'Trigger', 'Crossfade':'Fade', 'Layer balance':'Blend',
                       'Transpose both':'Tune A+B', 'Transpose A':'Tune A', 'Transpose B':'Tune B'}
            y, arrow, center, width = (161,9,67,96) if large or view.blend else (165,68,34,60)
            for name, direction in ((item.previous,1), (item.following,-1)):
                x = arrow if direction == 1 else w-1-arrow
                draw.line(((x+4*direction,y-4), (x,y), (x+4*direction,y+4)), fill=ink, width=2)
                label(y, compact.get(name,name), 14 if large else 12, '#a1b5c9',
                      center if direction == 1 else w-center, width)
            if view.blend:
                # The dual readout and slider replace the single value card.
                return im
            if view.layer_edit and view.layer_edit.values:
                if not large:
                    label(165,item.label,17,white,limit=88)
                panel_widgets.linked_values(draw,view,accent,large=large)
            elif large:
                # The active name gets a full line, including on long A/B controls.
                draw.rounded_rectangle((5,175,234,236), radius=7, fill=ink)
                label(187, item.label, 16, bg, limit=220)
                label(216, item.value, 30, bg, limit=220)
            else:
                label(165, item.label, 17, white, limit=88)
                draw.rounded_rectangle((5,183,234,234), radius=7, fill=ink)
                label(208, item.value, 32, bg, limit=220)
        else:
            draw.rectangle((0,50,w-1,h-1), fill=white)
            label(56, item.label+'  '+item.value, ink=bg)
        return im

    if view.page == 'Strip':
        label(22 if colour else 6, view.title, 16, accent)
        label(86 if colour else 23, lines[0], 24, white)
        label(145 if colour else 40, lines[1], 32, accent)
        label(218 if colour else 58, '< > Browse   ^ v Adjust', 15, white)
        return im

    if view.menu:
        panel_widgets.menu(draw,view,colour,accent,large=large)
        return im

    if colour and view.capture:
        panel_widgets.recording(draw,view,accent,waveform,large=large)
        return im

    home = bool(view.home and view.matrix and view.matrix.pads)
    if not home:
        label(14 if colour else 5,view.title,15,red if view.title.startswith(('REC','WAV REC')) else accent)
    if view.matrix:
        height = 156 if colour else 64
        inks = (accent, panel_widgets.secondary(accent)) if colour and view.matrix.sides else None
        source = grid_image(view.matrix,colour,large,inks)
        piano = view.matrix.pads and view.matrix.grid.piano
        im.paste(source, (0,27 if colour else 0))
        if piano and not colour:
            if home:
                panel_widgets.home(draw,view,colour,accent,large=large)
            else:
                label(49, lines[0])
                label(59, lines[1])
            return im
        if not (colour or home):
            draw.rectangle((64,0,127,63),fill=0)
            font = font_at(10 if large else 8)
            note = view.matrix.key_note
            if note and note in lines[0].split():
                heading = lines[0].replace(note, '').strip()
                draw.text((95, 6), heading[:9 if large else 11], font=font, fill=1, anchor='mm')
                draw.text((96, 26), note, font=fitting_font(draw, note, 21, 58), fill=1, anchor='mm')
                for k, part in enumerate(wrap_oled_text(lines[1], draw, font, 59)):
                    draw.text((67, 42+k*10), part, font=font, fill=1)
            else:
                for j, text in enumerate(lines):
                    for k, part in enumerate(wrap_oled_text(text, draw, font, 59)):
                        draw.text((67, 5+j*29+k*12), part, font=font, fill=1)
        v = view.matrix
        for slot,state in v.pads:
            pct = view.progress[slot]
            if pct < 0:
                continue
            if piano:
                if not v.grid.pitched:
                    from graphic_display import piano_box
                    x,_,right,bottom = piano_box(v.grid,slot,colour)
                    bar(x+3,27+bottom-5,right-x-5,2,pct/100,white)
                continue
            r,c = v.grid.cell(slot)
            width = (232 if colour else 64)/v.grid.cols
            x = int(width*c)+(8 if colour else 1)
            y = int(height*(r+1)/v.grid.rows)+(19 if colour else -4)
            if colour and large:
                # Place progress in the gap between pads, clear of the caption.
                y = 28+(height-8)*(r+1)//v.grid.rows
            bar(x,y,int(width)-(16 if colour else 4),3 if colour else 2,pct/100,white)
        if home:
            panel_widgets.home(draw,view,colour,accent,large=large)
            return im
        if not colour:
            return im
    elif view.steps:
        for i,(used,hit,current) in enumerate(view.steps):
            x = (i%4)*(57 if colour else 31)+5
            y = (i//4)*(36 if colour else 9)+(34 if colour else 11)
            number = str(view.step_offset+i+1)
            if colour:
                fill = gold if current else accent if hit else '#386392' if used else dark
                draw.rectangle((x,y,x+52,y+30), fill=fill, outline=white if current else dark)
                label(y+15,number,14,bg if hit or current else white,x+26)
            else:
                # A filled number is a hit on this pad. The playhead arrow
                # stays legible even when it coincides with a hit.
                if hit:
                    draw.rectangle((x,y,x+26,y+7),fill=white)
                ink = bg if hit else white
                draw.text((x+14,y+4), number, font=font_at(8), fill=ink, anchor='mm')
                if current:
                    draw.polygon(((x+2,y+1),(x+6,y+4),(x+2,y+6)),fill=ink)
                if used and not hit:
                    draw.rectangle((x+22,y+3,x+23,y+4),fill=ink)
    elif view.page=='Mixer':
        for j,(name,level) in enumerate(zip(('L','R','IN'),view.levels)):
            y = 52+j*43 if colour else 17+j*11
            label(y,name,15,white,20 if colour else 9)
            x = 42 if colour else 19
            bar(x,y-(6 if colour else 2),w-x-10,13 if colour else 5,level/32767,
                red if level>=32767 else gold if level>26000 else accent)
        if colour:
            label(165,view.info,15)
    else:
        rec = view.page == 'Recording'
        top = 33 if colour else 11
        bottom = (105 if rec else 155) if colour else (30 if rec else 44)
        if view.editing and view.window and view.window.zoomed:
            bottom = 140 if colour else 37
            locator(151 if colour else 41)
        waveform(top, bottom, rec)
        if rec:
            level = view.levels[0]
            bar(6,119 if colour else 33,w-12,9 if colour else 3,view.progress[0]/100,red)
            bar(6,137 if colour else 39,w-12,9 if colour else 3,level/32767,red if level>=32767 else accent)
            if view.clipped or level>=32767:
                y = 96 if colour else 22
                draw.rectangle((w//2-24,y-8,w//2+24,y+8),fill=red)
                label(y,'CLIP',15,bg)
        if colour:
            if rec:
                action, _, source = view.info.partition(' | ')
                label(166, action, 18)
                if source:
                    # Keep the target once known. The prompt already names
                    # the gesture required to start or finish the take.
                    target = lines[0]+'  ' if lines[0].startswith('Sample') else ''
                    lines = (target+source, lines[1])
            else:
                label(168,view.info if view.wave else 'Empty pad',14)
    if colour:
        draw.line((6,185,233,185),fill=dark)
        label(199,lines[0],16)
        label(224,lines[1],20,accent)
    else:
        info = view.info if view.page == 'Recording' else lines[0]
        if view.page == 'Recording' and draw.textlength(info, font=font_at(9)) > w-6:
            info = info.partition(' | ')[0]
        label(49, info)
        label(59,lines[1])
    return im
