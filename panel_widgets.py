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


def piano_notes(matrix):
    """Names of the highlighted keys, in the same order as the keyboard."""
    notes = matrix.grid.notes
    active = [notes[i] for i,state in matrix.pads if state == '>']
    if not active:
        return matrix.key_note or f'{notes[0]} – {notes[-1]}'
    if len(active) > 4:
        return ' '.join(active[:4]) + f' +{len(active)-4}'
    return ' '.join(active)


def layer_rows(draw, pair, accent, other, *, large, stacked):
    """The Piano layout has room to give each sound a full row."""
    if stacked:
        width, height, badge = 229, 25, 25
        side_size, name_size = 21, 20
    else:
        width, height, badge = 112, 22, 20
        side_size, name_size = (18, 16) if large else (15, 13)
    for i, (side, name, tone) in enumerate((('A',pair.a,accent), ('B',pair.b,other))):
        x,y = (5,151+29*i) if stacked else (5+117*i,184)
        active = side in pair.focus
        draw.rounded_rectangle((x,y,x+width,y+height),radius=4,fill=CARD)
        draw.rounded_rectangle((x,y,x+badge,y+height),radius=4,
                               fill=tone if active else BG,outline=tone if active else DIM)
        text(draw,x+badge//2,y+height//2,side,side_size,badge-3,BG if active else DIM,'mm')
        text(draw,x+badge+5,y+height//2,name or 'Empty',name_size,width-badge-6,
             INK if active and name else DIM,minimum=13 if large else None)
    if pair.balance is not None:
        split = 235-round(230*pair.balance/100)
        if split > 5:
            draw.line((5,209,split-1,209),fill=accent,width=2)
        if split < 235:
            draw.line((split,209,234,209),fill=other,width=2)
        draw.line((119,208,119,211),fill=BG)


def home(draw, view, colour, accent, *, large=True):
    data, grid = view.home, view.matrix.grid
    pair = data.layers
    page = f'{data.pad//grid.size+1}/{grid.pages}' if grid.pages > 1 else ''
    status = data.status or page
    if not colour:
        return oled_home(draw, data, view.matrix, status, large=large)
    piano = large and grid.piano
    notes = piano_notes(view.matrix) if piano and grid.pitched else ''
    if notes and status == notes:
        status = ''
    # Fixed header positions preserve the tempo and master readouts on a hit.
    draw.rounded_rectangle((5,4,70,23),radius=4,fill=accent)
    header = 17 if large else 14
    text(draw,38,13,data.badge,header,62,BG,'mm',minimum=10)
    other = secondary(accent)
    tone = RED if 'REC' in status else other if status and status != page else DIM
    text(draw,100,13,status,header,54,tone,'mm',minimum=10)
    draw.line((131,7,131,20),fill=CARD)
    # Beat and speaker symbols are vector shapes. No icon fonts required.
    draw.ellipse((138,15,142,19),fill=accent)
    draw.line(((142,17),(142,7),(146,9)),fill=accent,width=2)
    text(draw,149,13,data.tempo,header,39,INK,minimum=12)
    draw.polygon(((191,11),(194,11),(198,7),(198,19),(194,15),(191,15)),fill=DIM)
    text(draw,235,13,data.volume,header,35,INK,'rm',minimum=12 if large else None)

    # The two rows of Piano keys occupy y=62..145 at their tallest.
    # Use the space above for the notes or blend, and stack the A/B names
    # below the keys so the player's hands always line up with the same keys.
    if notes:
        text(draw,120,42,notes,27,228,accent if view.matrix.key_note else DIM,'mm',minimum=14)
    elif piano and pair and pair.balance is not None:
        text(draw,5,42,f'A {100-pair.balance:g}%',19,84,accent,minimum=15)
        text(draw,120,42,'Blend',16,56,DIM,'mm',minimum=14)
        text(draw,235,42,f'{pair.balance:g}% B',19,84,other,'rm',minimum=15)
    if pair:
        layer_rows(draw, pair, accent, other, large=large, stacked=piano)
    else:
        text(draw,120,178 if piano else 196,data.name,25 if piano else 19 if large else 15,
             226,INK,'mm',minimum=15 if large else None)
    if not data.selecting:
        for x,d in ((7,1),(232,-1)):
            draw.line(((x+4*d,221),(x,225),(x+4*d,229)),fill=DIM,width=2)
    text(draw,19,225,data.label,19 if large else 15,100,DIM,minimum=12)
    text(draw,221,225,data.value,23 if large else 18,98,accent,'rm',minimum=11)


def oled_home(draw, data, matrix, status, *, large=True):
    pair = data.layers
    label = {'Layer balance':'Blend', 'Transpose both':'Both'}.get(data.label, data.label)
    if matrix.grid.piano:
        layer = pair.focus if pair else ''
        top = f'{data.badge} {layer}  {matrix.key_note or status or data.name}'
        text(draw,64,48 if large else 49,top,10 if large else 9,125,1,'mm',minimum=9)
        text(draw,64,58 if large else 59,label+' '+data.value,10 if large else 9,125,1,'mm',minimum=8)
        return
    size = 11 if large else 9
    text(draw,96,5,data.badge,10 if large else 9,59,1,'mm',minimum=9)
    if matrix.key_note:
        text(draw,96,25,matrix.key_note,24 if large else 21,58,1,'mm',minimum=10)
    elif pair:
        for side,name,y in (('A',pair.a,17),('B',pair.b,30)):
            active = side in pair.focus
            if active:
                draw.rectangle((66,y-5,125,y+5), fill=1)
            text(draw,68,y,side+' '+(name or 'Empty'),size,56,int(not active),minimum=9)
    else:
        text(draw,96,18,data.name,size,59,1,'mm',minimum=9)
        text(draw,96,31,status,size,59,1,'mm',minimum=9)
    draw.line((68,38,124,38),fill=1)
    text(draw,96,44 if large else 45,label,size,59,1,'mm',minimum=8)
    text(draw,96,56 if large else 57,data.value,12 if large else 10,59,1,'mm',minimum=8)


def focus_lines(draw, item, fields, root, width, font):
    """Split a long active row at a word boundary, leaving room for its value."""
    name, _, value = item.partition('  ') if fields else (item, '', '')
    width -= 13 if root else 0
    if (draw.textlength(item, font=font) <= width
            and draw.textlength(value, font=font) <= width*.58):
        return None
    if value and draw.textlength(name, font=font) <= width:
        return name, ''
    # Balance the two lines including the right-aligned value on the second.
    # Menu text uses a fixed-width font on both graphic displays.
    middle = (len(name) + len(value)) // 2
    spaces = [i for i,c in enumerate(name) if c == ' ']
    split = min(spaces, key=lambda i: abs(i-middle), default=middle)
    return name[:split], name[split:].lstrip()


def menu(draw, view, colour, accent, *, large=True):
    """Keep the selected row and its value visible on both displays."""
    from graphic_display import font_at
    title, items, index, hint = view.menu
    w, ink, muted, bg = (240,INK,DIM,BG) if colour else (128,1,1,0)
    if view.menu_kind == 'notice':
        # A two-line notification has no selectable items or position.
        parts = [s for s in items if s.strip()]
        for n, part in enumerate(parts):
            y = (117 if colour else 32) + (2*n+1-len(parts))*(23 if colour else 9)
            size = (29 if large else 23) if colour else (15 if large else 12)
            text(draw,w//2,y,part,size,w-8,accent if not n else ink,
                 'mm',minimum=13 if colour else 9)
        return
    edit = view.menu_kind == 'edit'
    tone = secondary(accent) if edit and colour else accent
    counter = 'EDIT' if edit else f'{index+1}/{len(items)}' if len(items)>1 else ''
    x, y = (9,16) if colour else (2,5)
    space = (54 if colour else 36) if counter else 0
    title_size, counter_size, hint_size = (17,14,14) if colour else (9,9,9)
    if large:
        title_size, counter_size, hint_size = (21,17,16) if colour else (10,10,10)
    text(draw,x,y,title,title_size,w-2*x-space,tone,minimum=12 if colour else 8)
    if counter:
        text(draw,w-x,y,counter,counter_size,space,tone if edit else muted,'rm',
             minimum=(12 if colour else 8) if large else None)
    if colour:
        draw.line((7,30,232,30),fill=CARD)
    hints = wrap_oled_text(hint,draw,font_at(hint_size),w-6)
    if large and hints:
        # A longer explanation may need the original size to keep every word.
        full = ' '.join(hint.split())
        if ' '.join(hints) != full:
            for px in range(hint_size-1, 13 if colour else 8, -1):
                lines = wrap_oled_text(hint,draw,font_at(px),w-6)
                if ' '.join(lines) == full:
                    hints, hint_size = lines, px
                    break
    fields = view.menu_kind in ('fields','edit','steps')
    count = 6 if colour else (3 if len(hints)>1 else 4)
    size, minimum = (15,12) if colour else (9,8)
    first, pitch, radius = (46,27,12) if colour else (15,10,4)
    focus = None
    if large:
        size, minimum = (20,15) if colour else (11,9)
        count = 5 if colour else (3 if hints else 4)
        first, pitch, radius = (48,31,14) if colour else (
            (16,11,5) if len(hints)>1 else (18,13,6))
        # A long highlighted setting gets two rows. Keep its actual value
        # visible instead of squeezing both columns down to tiny text.
        if 0 <= index < len(items):
            focus = focus_lines(draw,items[index],fields,view.menu_kind=='root',
                                213 if colour else 119,font_at(minimum+1))
    extra = int(focus is not None)
    count -= extra
    start = min(max(0,index-count//2),max(0,len(items)-count))
    scroll = len(items)>count
    left = 11 if colour else 2
    right = (226 if scroll else 229) if colour else (123 if scroll else 126)
    if scroll:
        x,y,span = (235,34,158) if colour else (127,11,pitch*(count+extra)-1)
        height = max(10 if colour else 3,round(span*count/len(items)))
        pos = round((span-height)*start/(len(items)-count))
        if colour:
            draw.rectangle((x,y,x+1,y+span-1),fill=CARD)
        draw.rectangle((x,y+pos,x+int(colour),y+pos+height-1),fill=tone)
    for j,item in enumerate(items[start:start+count]):
        active = j+start==index
        y = first+(j+(extra if j+start>index else 0))*pitch
        fg = bg if active else ink
        if active:
            bottom = y+radius+pitch*extra
            if colour:
                draw.rounded_rectangle((4,y-radius,231,bottom),radius=5,fill=tone)
            else:
                draw.rectangle((0,y-radius,right+1,bottom+int(not large)), fill=tone)
        name, value = item, ''
        if fields:
            name, _, value = item.partition('  ')
        space = right-left
        if active and focus:
            top, name = focus
            text(draw,left,y,top,size,space,fg,minimum=minimum)
            y += pitch
            if not name and value:
                text(draw,right,y,value,size,space,fg,'rm',minimum=minimum)
                continue
        if value:
            value = value.strip()
            gap = 6 if colour else 3
            reserve = min(int(space*.58), int(draw.textlength(value,font=font_at(size)))+1)
            if large and active:
                name_width = int(draw.textlength(name,font=font_at(minimum)))+1
                value_width = int(draw.textlength(value,font=font_at(minimum)))+1
                if name_width+value_width+gap <= space:
                    reserve = max(value_width, min(reserve,space-gap-name_width))
            space -= reserve+gap
            text(draw,right,y,value,size,reserve,fg if active else accent,'rm',minimum=minimum)
        elif view.menu_kind == 'root':
            back = item == 'Back'
            space -= 13
            text(draw,right,y,'<' if back else '>',size,13 if large else 11,fg if active else muted,'rm')
        text(draw,left,y,name,size,space,fg,minimum=minimum)
    if colour:
        draw.line((7,196,232,196),fill=CARD)
    for j,part in enumerate(hints):
        y = (218 if len(hints)==1 else 209+j*18) if colour else (57 if len(hints)==1 else 46+j*11)
        if large and not colour and len(hints)>1:
            # DejaVu's 9 px baseline sits one pixel higher than at 10 px.
            y = (49 if hint_size == 9 else 48) + j*10
        text(draw,w//2,y,part,hint_size,w-5,tone if edit else muted,'mm')
