"""Drawing helpers for the live grid and menus. Used only in the display worker."""

BG = '#101720'
CARD = '#223144'
INK = '#eef5fc'
DIM = '#a7bcd1'
AMBER = '#ffbf57'
RED = '#ff686e'


def secondary(accent):
    """Keep A and B distinct when the user's main accent is already amber."""
    from screen_colors import ACCENTS
    return '#72caff' if accent == ACCENTS['Amber'].rgb else AMBER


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


def text(draw, x, y, value, size, width, ink, anchor='lm', *, minimum=None):
    """Keep long filenames inside their column without shrinking a whole row."""
    from graphic_display import font_at
    value = ' '.join(value.split())
    font = font_at(size)
    if minimum:
        while size > minimum and draw.textlength(value, font=font) > width:
            size -= 1
            font = font_at(size)
    if draw.textlength(value, font=font) > width:
        stop = min(len(value), int(width / max(1,draw.textlength('M',font=font))))
        while stop and draw.textlength(value[:stop]+'…',font=font) > width:
            stop -= 1
        value = value[:stop].rstrip()+'…'
    draw.text((x,y),value,font=font,fill=ink,anchor=anchor)


def home(draw, view, colour, accent):
    data, grid = view.home, view.matrix.grid
    pair = data.layers
    page = f'{data.pad//grid.size+1}/{grid.pages}' if grid.pages > 1 else ''
    status = data.status or page
    if not colour:
        return oled_home(draw, data, view.matrix, status)
    # Fixed header positions preserve the tempo and master readouts on a hit.
    draw.rounded_rectangle((5,4,70,23),radius=4,fill=accent)
    text(draw,38,13,data.badge,14,62,BG,'mm',minimum=10)
    other = secondary(accent)
    tone = RED if 'REC' in status else other if status and status != page else DIM
    text(draw,100,13,status,14,54,tone,'mm',minimum=10)
    draw.line((131,7,131,20),fill=CARD)
    # Beat and speaker symbols are vector shapes. No icon fonts required.
    draw.ellipse((138,15,142,19),fill=accent)
    draw.line(((142,17),(142,7),(146,9)),fill=accent,width=2)
    text(draw,149,13,data.tempo,14,39,INK,minimum=12)
    draw.polygon(((191,11),(194,11),(198,7),(198,19),(194,15),(191,15)),fill=DIM)
    text(draw,235,13,data.volume,14,35,INK,'rm')

    if pair:
        for side, name, x, tone in (('A',pair.a,5,accent), ('B',pair.b,122,other)):
            active = side in pair.focus
            draw.rounded_rectangle((x,184,x+112,206),radius=4,fill=CARD)
            draw.rounded_rectangle((x,184,x+20,206),radius=4,
                                   fill=tone if active else BG,outline=tone if active else DIM)
            text(draw,x+10,195,side,15,17,BG if active else DIM,'mm')
            text(draw,x+25,195,name or 'Empty',13,86,INK if active and name else DIM)
        if pair.balance is not None:
            split = 235-round(230*pair.balance/100)
            if split > 5:
                draw.line((5,209,split-1,209),fill=accent,width=2)
            if split < 235:
                draw.line((split,209,234,209),fill=other,width=2)
            draw.line((119,208,119,211),fill=BG)
    else:
        text(draw,120,196,data.name,15,226,INK,'mm')
    if not data.selecting:
        for x,d in ((7,1),(232,-1)):
            draw.line(((x+4*d,221),(x,225),(x+4*d,229)),fill=DIM,width=2)
    text(draw,19,225,data.label,15,100,DIM,minimum=12)
    text(draw,221,225,data.value,18,98,accent,'rm',minimum=11)


def oled_home(draw, data, matrix, status):
    pair = data.layers
    label = {'Layer balance':'Blend', 'Transpose both':'Both'}.get(data.label, data.label)
    if matrix.grid.piano:
        layer = pair.focus if pair else ''
        top = f'{data.badge} {layer}  {matrix.key_note or status or data.name}'
        text(draw,64,49,top,9,125,1,'mm')
        text(draw,64,59,label+' '+data.value,9,125,1,'mm',minimum=8)
        return
    text(draw,96,5,data.badge,9,59,1,'mm')
    if matrix.key_note:
        text(draw,96,25,matrix.key_note,21,58,1,'mm',minimum=10)
    elif pair:
        for side,name,y in (('A',pair.a,17),('B',pair.b,30)):
            active = side in pair.focus
            if active:
                draw.rectangle((66,y-5,125,y+5), fill=1)
            text(draw,68,y,side+' '+(name or 'Empty'),9,56,int(not active))
    else:
        text(draw,96,18,data.name,9,59,1,'mm')
        text(draw,96,31,status,9,59,1,'mm')
    draw.line((68,38,124,38),fill=1)
    text(draw,96,45,label,9,59,1,'mm',minimum=8)
    text(draw,96,57,data.value,10,59,1,'mm',minimum=8)


def menu(draw, view, colour, accent):
    """Keep the label and current value on the same row, even on a 128px screen."""
    from graphic_display import font_at
    title, items, index, hint = view.menu
    w, ink, muted, bg = (240,INK,DIM,BG) if colour else (128,1,1,0)
    if view.menu_kind == 'notice':
        # A two-line notification has no selectable items or position.
        parts = [s for s in items if s.strip()]
        for n, part in enumerate(parts):
            y = (117 if colour else 32) + (2*n+1-len(parts))*(23 if colour else 9)
            text(draw,w//2,y,part,23 if colour else 12,w-8,accent if not n else ink,
                 'mm',minimum=13 if colour else 9)
        return
    edit = view.menu_kind == 'edit'
    tone = secondary(accent) if edit and colour else accent
    counter = 'EDIT' if edit else f'{index+1}/{len(items)}' if len(items)>1 else ''
    x, y = (9,16) if colour else (2,5)
    space = (54 if colour else 36) if counter else 0
    text(draw,x,y,title,17 if colour else 9,w-2*x-space,tone,minimum=12 if colour else 8)
    if counter:
        text(draw,w-x,y,counter,14 if colour else 9,space,tone if edit else muted,'rm')
    if colour:
        draw.line((7,30,232,30),fill=CARD)
    hints = wrap_oled_text(hint,draw,font_at(14 if colour else 9),w-6)
    count = 6 if colour else (3 if len(hints)>1 else 4)
    start = min(max(0,index-count//2),max(0,len(items)-count))
    scroll = len(items)>count
    left = 11 if colour else 2
    right = (226 if scroll else 229) if colour else (123 if scroll else 126)
    if scroll:
        x,y,span = (235,34,158) if colour else (127,11,10*count-1)
        height = max(10 if colour else 3,round(span*count/len(items)))
        pos = round((span-height)*start/(len(items)-count))
        if colour:
            draw.rectangle((x,y,x+1,y+span-1),fill=CARD)
        draw.rectangle((x,y+pos,x+int(colour),y+pos+height-1),fill=tone)
    for j,item in enumerate(items[start:start+count]):
        y = 46+j*27 if colour else 15+j*10
        active = j+start==index
        fg = bg if active else ink
        if active:
            if colour:
                draw.rounded_rectangle((4,y-12,231,y+12),radius=5,fill=tone)
            else:
                draw.rectangle((0,y-4,right+1,y+5), fill=tone)
        size = 15 if colour else 9
        minimum = 12 if colour else 8
        name, value = item, ''
        if view.menu_kind in ('fields','edit','steps'):
            name, _, value = item.partition('  ')
        space = right-left
        if value:
            value = value.strip()
            reserve = min(int(space*.58), int(draw.textlength(value,font=font_at(size)))+1)
            space -= reserve+(6 if colour else 3)
            text(draw,right,y,value,size,reserve,fg if active else accent,'rm',minimum=minimum)
        elif view.menu_kind == 'root':
            back = item == 'Back'
            space -= 13
            text(draw,right,y,'<' if back else '>',size,11,fg if active else muted,'rm')
        text(draw,left,y,name,size,space,fg,minimum=minimum)
    if colour:
        draw.line((7,196,232,196),fill=CARD)
    for j,part in enumerate(hints):
        y = (218 if len(hints)==1 else 209+j*18) if colour else (57 if len(hints)==1 else 46+j*11)
        text(draw,w//2,y,part,14 if colour else 9,w-5,tone if edit else muted,'mm')
