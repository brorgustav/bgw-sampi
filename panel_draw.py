"""Render one snapshot, independent of the GPIO and audio drivers."""
from functools import lru_cache


@lru_cache(maxsize=6)
def grid_image(matrix, colour):
    from PIL import Image, ImageDraw
    from graphic_display import draw_matrix
    im = Image.new('RGB' if colour else '1',(240,172) if colour else (64,64),
                   '#101720' if colour else 0)
    draw_matrix(ImageDraw.Draw(im),matrix,colour)
    return im


def wrap_oled_text(text, draw, font, width, max_lines=2):
    """Fit words into a small OLED region without splitting labels."""
    words = text.split()
    result = []
    for word in words:
        candidate = (result[-1] + ' ' + word) if result else word
        if result and draw.textlength(candidate, font=font) <= width:
            result[-1] = candidate
        elif len(result) < max_lines:
            result.append(word)
        else:
            # Preserve the final value when the label needs more than two rows.
            result[-1] = '...' + words[-1]
            break
    for i, line in enumerate(result):
        if draw.textlength(line, font=font) > width:
            suffix = '...'
            while line and draw.textlength(line + suffix, font=font) > width:
                line = line[:-1]
            result[i] = line + suffix
    return result


def render(lines, view, colour, theme='Mint'):
    from PIL import Image, ImageDraw
    from graphic_display import frame, font_at
    from screen_colors import ACCENTS
    if view.page == 'Text':
        return frame(lines, colour, theme=theme)
    w,h = (240,240) if colour else (128,64)
    bg = '#101720' if colour else 0
    white = '#edf2fa' if colour else 1
    accent = ACCENTS[theme].rgb if colour else 1
    dark = '#263749' if colour else 0
    red = '#ff5e63' if colour else 1
    gold = '#ffbb42' if colour else 1
    im = Image.new('RGB' if colour else '1',(w,h),bg)
    draw = ImageDraw.Draw(im)

    def label(y,text,size=16,ink=white,x=None,limit=None):
        size = size if colour else 9
        available = limit or max(1, w-6 if x is None else 2 * min(x, w-x)-4)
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
        for j,p in enumerate(view.wave):
            x = 6+round(j*(w-13)/max(1,len(view.wave)-1))
            dy = (bottom-top)*p//200
            tone = red if rec else accent
            if view.strip and view.markers:
                start, end = view.markers[:2]
                if not start <= j*100/max(1,len(view.wave)-1) <= end:
                    if not colour and j % 3:
                        continue
                    tone = '#45596f' if colour else white
            draw.line((x,middle-dy,x,middle+dy),fill=tone,width=2 if colour else 1)
        for index, (mark, ink) in enumerate(zip(view.markers, (gold, gold, red, red, white))):
            if mark < 0:
                continue
            x = 6 + (w-13)*mark//100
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
                active = view.strip and index < 2 and view.strip.key == ('trim_start','trim_end')[index]
                if view.strip and not colour:
                    draw.line((x, top+3, x, bottom-3), fill=bg, width=3)
                thickness = (3 if active else 2) if colour else 1
                draw.line((x, top+3, x, bottom-3), fill=ink, width=thickness)
                if active:
                    draw.polygon(((x-3,top-2), (x+3,top-2), (x,top+3)), fill=ink)
                draw.rectangle((min(x, x+flag), y, max(x, x+flag), y+2), fill=ink)

    if view.strip:
        item = view.strip
        rec = bool(view.levels)
        ink = red if rec else accent
        if colour:
            label(17, item.target, 19, white, 62, 116)
            label(17, view.status, 14, ink, 180, 112)
        else:
            label(5, (item.target + '  ' + view.status).strip())
        top = 36 if colour else 12
        bottom = (94 if rec else 115) if colour else (28 if rec else 37)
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
        if colour:
            label(132, hint, 14)
            draw.line((6,147,233,147),fill=dark)
            compact = {'Input gain':'Gain', 'Monitor level':'Monitor', 'Playback':'Mode',
                       'Threshold':'Trigger', 'Crossfade':'Fade'}
            label(165, compact.get(item.previous, item.previous), 12, '#a1b5c9', 34, 60)
            label(165, '< '+item.label+' >', 17, white, limit=108)
            label(165, compact.get(item.following, item.following), 12, '#a1b5c9', 206, 60)
            draw.rounded_rectangle((5,183,234,234), radius=7, fill=ink)
            label(208, item.value, 32, bg, limit=220)
        else:
            label(44, hint)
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
        title,items,index,hint = view.menu
        heading = title + (f'  {index+1}/{len(items)}' if len(items) > 1 else '')
        label(18 if colour else 5,heading,18,accent)
        # On the OLED give a long hint its own second line. Never shrink it
        # to a single unreadably small line or cover the selected item.
        hints = wrap_oled_text(hint, draw, font_at(14 if colour else 9), w-6)
        rows = 6 if colour else 3 if len(hints) > 1 else 4
        start = min(max(0,index-rows//2),max(0,len(items)-rows))
        for j,item in enumerate(items[start:start+rows]):
            y = 52+j*27 if colour else 16+j*10
            if j+start==index:
                half = 12 if colour else 5
                draw.rectangle((2,y-half,w-3,y+half),fill=accent)
            label(y,item,16,bg if j+start==index else white)
        for n, part in enumerate(hints):
            y = (220 if len(hints) == 1 else 210+n*18) if colour else (58 if len(hints)==1 else 48+n*10)
            label(y,part,14,accent)
        return im

    label(14 if colour else 5,view.title,15,red if view.title.startswith('REC') else accent)
    if view.matrix:
        height = 156 if colour else 64
        source = grid_image(view.matrix,colour)
        if colour:
            im.paste(source.resize((240,height)),(0,27))
        else:
            im.paste(source,(0,0))
            draw.rectangle((64,0,127,63),fill=0)
            font = font_at(8)
            for j, text in enumerate((lines[0], lines[1])):
                for k, part in enumerate(wrap_oled_text(text, draw, font, 59)):
                    draw.text((67, 5+j*29+k*12), part, font=font, fill=1)
        v = view.matrix
        for slot,state in v.pads:
            pct = view.progress[slot]
            if pct < 0:
                continue
            r,c = v.grid.cell(slot)
            width = (232 if colour else 64)/v.grid.cols
            x = int(width*c)+(8 if colour else 1)
            y = int(height*(r+1)/v.grid.rows)+(19 if colour else -4)
            bar(x,y,int(width)-(16 if colour else 4),3 if colour else 2,pct/100,white)
        if not colour:
            return im
    elif view.steps:
        for i,(used,hit,current) in enumerate(view.steps):
            x = (i%4)*(57 if colour else 31)+5
            y = (i//4)*(36 if colour else 9)+(34 if colour else 11)
            fill = accent if hit else '#386392' if used and colour else dark
            if current:
                fill = gold
            draw.rectangle((x,y,x+(52 if colour else 26),y+(30 if colour else 7)),
                           fill=fill,outline=white if current or not colour else dark)
            if colour:
                label(y+15,str(i+1),14,bg if hit or current else white,x+26)
            elif current or used:
                draw.point((x+3,y+3),fill=bg if current or hit else white)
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
