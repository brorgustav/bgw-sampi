"""Drawing helpers for the live grid and menus. Used only in the display worker."""
import math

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


def blend(draw, view, accent, *, large=True):
    """Keep A on the left and B on the right, independent of edit focus."""
    guide, item = view.guide, view.strip
    title = (f'{guide.left} / {guide.right}' if guide.left != 'A' else
             item.target.replace('Sample #', 'Pad '))
    status = view.status.replace('Blend A / B', '').strip()
    text(draw,6,14,title,18 if large else 15,104,INK,minimum=12)
    text(draw,234-view.header_inset,14,status or item.label,17 if large else 14,118-view.header_inset,
         AMBER if status else DIM,'rm',minimum=12)
    draw.line((6,28,233,28),fill=CARD)
    draw.rounded_rectangle((5,175,234,236),radius=7,fill=CARD)
    for k, (wave, side, color) in enumerate(zip(view.blend, 'AB', (accent,secondary(accent)))):
        y = 42 + 58*k
        draw.rounded_rectangle((6,y-10,27,y+10),radius=4,fill=color)
        text(draw,17,y,side,18 if large else 15,20,BG,'mm')
        text(draw,33,y,wave.name or 'Ready',18 if large else 15,201,INK,minimum=14)
        mid = y+29
        draw.line((6,mid,233,mid),fill=CARD)
        for j, peak in enumerate(wave.bars):
            position = j*100/max(1,len(wave.bars)-1)
            x = 6+round(position*2.27)
            dy = round(peak*0.15)
            ink = color if wave.start <= position <= wave.end else '#45596f'
            draw.line((x,mid-dy,x,mid+dy),fill=ink,width=2)
        if wave.cursor >= 0:
            x = 6+round(wave.cursor*2.27)
            draw.line((x,mid-15,x,mid+15),fill=BG,width=5)
            draw.line((x,mid-15,x,mid+15),fill=INK,width=2)
        # These numbers describe the blend position, not measured output levels.
        amount = 100*(guide.position if k else 1-guide.position)
        text(draw,63+k*114,195,f'{side} {amount:g}%',24 if large else 20,107,color,'mm',
             minimum=18)
    x = 17 + guide.offset(206)
    draw.rounded_rectangle((17,218,223,224),radius=3,fill='#435970')
    if x != 120:
        draw.rectangle((min(x,120),218,max(x,120),224),
                       fill=accent if x<120 else secondary(accent))
    draw.line((120,215,120,227),fill=DIM)
    draw.rounded_rectangle((x-4,212,x+4,230),radius=3,fill=INK,outline=BG)


def linked_values(draw, view, accent, *, large=True):
    """Two per-layer readouts for one shared adjustment."""
    name = 'Transpose' if view.strip.key == 'transpose_both' else view.strip.label
    for k,(side,value,tone) in enumerate(zip('AB',view.layer_edit.values,(accent,secondary(accent)))):
        x = 5 + 117*k
        draw.rounded_rectangle((x,175 if large else 183,x+112,235),radius=6,fill=CARD)
        if large:
            text(draw,x+56,188,side+'  '+name,16,104,tone,'mm',minimum=11)
            text(draw,x+56,216,value,27,105,INK,'mm',minimum=14)
        else:
            text(draw,x+56,209,side+' '+value,20,104,tone,'mm',minimum=13)


def level_meter(draw, view, accent, y, height, size):
    """The threshold tick and peak bar share a -60 to 0 dBFS scale."""
    data = view.capture
    peak = data.peak
    db = 20*math.log10(max(1,peak)/32768)
    value = 'Off' if peak<0 else 'Silent' if not peak else f'{round(db,1) or 0:.1f} dBFS'
    warning = peak >= 32767 or view.clipped
    text(draw,6,y,'Output' if data.state == 'MIX' else 'Input',size,66,DIM)
    if warning:
        draw.rounded_rectangle((76,y-9,121,y+9),radius=3,fill=RED)
        text(draw,99,y,'CLIP',16,44,BG,'mm')
    text(draw,234,y,value,size,108,RED if warning else INK,'rm',minimum=14)
    top = y+size//2+5
    def pos(level):
        return 6+round(227*min(1,max(0,1+level/60)))
    draw.rectangle((6,top,233,top+height-1),fill=CARD)
    if peak and db > -60:
        for start,end,color in ((-60,-12,accent),(-12,-3,AMBER),(-3,0,RED)):
            if db > start:
                draw.rectangle((pos(start),top,pos(min(db,end)),top+height-1),fill=color)
    if data.trigger and data.state not in ('REC','MIX'):
        x = pos(data.trigger)
        draw.rectangle((x-2,top-3,x+2,top+height+2),fill=BG)
        draw.line((x,top-2,x,top+height+1),fill=INK,width=2)


def recording(draw, view, accent, waveform, *, large=True):
    """A pad doesn't become a recording destination until it is pressed."""
    data = view.capture
    take = data.take
    strip = bool(view.strip)
    running = data.state in ('REC','MIX')
    title = {'ARM':'ARMED','LATCH':'LATCHED'}.get(data.state,data.state)
    if data.peak < 0:
        title = 'OFFLINE'
    tone = RED if running or data.peak < 0 else AMBER if title != 'READY' else accent
    size = 18 if large else 15
    draw.rounded_rectangle((5,4,91,26),radius=5,fill=tone)
    text(draw,48,15,title,size,82,BG,'mm',minimum=14)
    if data.wav:
        text(draw,116,15,'WAV',15,43,RED,'mm')
    text(draw,234-view.header_inset,15,data.target,20 if large else 17,94-view.header_inset,INK,'rm',minimum=14)
    if not strip or not running:
        text(draw,6,43,data.source,size,117 if data.monitor else 228,INK,minimum=14)
        text(draw,234,43,data.monitor,size,106,DIM,'rm',minimum=13)
    if running:
        waveform(32 if strip else 58, 61 if strip else 108, True)
        y = 74 if strip else 122
        text(draw,6,y,f'{take.elapsed:.1f}s',size,87,INK,minimum=14)
        text(draw,234,y,f'{take.remaining:.1f}s left',size,135,DIM,'rm',minimum=14)
        top = y+12
        draw.rectangle((6,top,233,top+5),fill=CARD)
        if take.frames:
            draw.rectangle((6,top,6+round(227*take.frames/take.limit),top+5),fill=RED)
        level_meter(draw,view,accent,107 if strip else 158,6 if strip else 10,16 if strip else size)
    else:
        trigger = f'Trigger {data.trigger:g} dBFS' if data.trigger else 'Manual start'
        if strip:
            text(draw,120,70,trigger,size,225,AMBER if data.trigger else DIM,'mm')
            level_meter(draw,view,accent,98,10,size)
        else:
            level_meter(draw,view,accent,74,16,size)
            for x, label, anchor in ((6,'-60','lm'),(119,'-30','mm'),(188,'-12','mm'),(234,'0','rm')):
                text(draw,x,117,label,13,35,DIM,anchor)
            text(draw,120,145,trigger,size,225,AMBER if data.trigger else INK,'mm')
            info = 'Waiting for sound' if data.state == 'WAIT' else f'Up to {data.limit:g}s'
            text(draw,120,170,info,size,225,DIM,'mm')
    action = data.action or 'Press Record'
    if action == 'Release pad':
        action = 'Release to cancel' if data.state == 'WAIT' else 'Release to finish'
    if data.peak < 0:
        action = 'Check input settings'
    if strip:
        text(draw,120,135,action,size,230,INK,'mm',minimum=13)
    else:
        draw.rounded_rectangle((5,192,234,235),radius=7,fill=CARD)
        if take and take.silence_ms:
            text(draw,120,204,action,size,219,INK,'mm',minimum=14)
            text(draw,120,224,f'Auto stop {take.silence_ms}ms',15,219,DIM,'mm')
        else:
            text(draw,120,213,action,24 if large else 19,218,INK,'mm',minimum=15)
    return tone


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
    badge = data.badge
    if notes and status == notes:
        status = ''
    if data.capacity and view.matrix.key_note:
        if notes and len(notes) + len(data.capacity) <= 23:
            notes += '  ·  ' + data.capacity
        else:
            # Keep the chord name in the header, even on a compact grid.
            locked = '*' if data.badge.startswith('*') else ''
            badge = f'{locked}K{data.pad+1:02} {data.capacity}'
    # Fixed header positions preserve the tempo and master readouts on a hit.
    draw.rounded_rectangle((5,4,70,23),radius=4,fill=accent)
    header = 17 if large else 14
    text(draw,38,13,badge,header,62,BG,'mm',minimum=10)
    other = secondary(accent)
    tone = RED if 'REC' in status else other if status and status != page else DIM
    text(draw,100,13,status,header,54,tone,'mm',minimum=10)
    # Trade the decorative note for the recording lamp without shrinking the values.
    right = 235-view.header_inset
    if not view.seq_recording:
        draw.line((131,7,131,20),fill=CARD)
        draw.ellipse((138,15,142,19),fill=accent)
        draw.line(((142,17),(142,7),(146,9)),fill=accent,width=2)
    text(draw,right-86,13,data.tempo,header,39,INK,minimum=12)
    x = right-44
    draw.polygon(((x,11),(x+3,11),(x+7,7),(x+7,19),(x+3,15),(x,15)),fill=DIM)
    text(draw,right,13,data.volume,header,35,INK,'rm',minimum=12 if large else None)

    # Folded keyboards use the full grid height. Keep the A/B names below it.
    stacked = piano and not grid.split
    if notes:
        text(draw,120,42,notes,27,228,accent if view.matrix.key_note else DIM,'mm',minimum=14)
    elif piano and pair and pair.balance is not None:
        text(draw,5,42,f'A {100-pair.balance:g}%',19,84,accent,minimum=15)
        text(draw,120,42,'Blend',16,56,DIM,'mm',minimum=14)
        text(draw,235,42,f'{pair.balance:g}% B',19,84,other,'rm',minimum=15)
    elif piano and data.piano_detail:
        text(draw,120,42,data.piano_detail,19,228,DIM,'mm',minimum=14)
    if pair:
        layer_rows(draw, pair, accent, other, large=large, stacked=stacked)
    else:
        text(draw,120,178 if stacked else 196,data.name,25 if stacked else 19 if large else 15,
             226,INK,'mm',minimum=15 if large else None)
    if not data.selecting:
        for x,d in ((7,1),(232,-1)):
            draw.line(((x+4*d,221),(x,225),(x+4*d,229)),fill=DIM,width=2)
    label = {'Layer balance':'Blend', 'Master volume':'Master', 'Transpose both':'Tune A+B',
             'Transpose A':'Tune A', 'Transpose B':'Tune B'}.get(data.label, data.label)
    left = 74 if label == 'Blend' else 100
    text(draw,19,225,label,19 if large else 15,left,DIM,minimum=12)
    text(draw,221,225,data.value,23 if large else 18,198-left,accent,'rm',minimum=11)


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


def button_cards(draw, buttons, ink, *, large=True):
    """Use the whole key name, including compound or remapped controls."""
    for (key,verb),(x,width) in zip(buttons, ((37,64),(120,92),(203,64))):
        if len(key) > 7:
            key = key.replace('Left ','L').replace('Right ','R').replace('Key ','')
        draw.rounded_rectangle((x-width//2,198,x+width//2,236),radius=5,fill=CARD)
        text(draw,x,208,key,17 if large else 15,width-4,ink,'mm',minimum=10)
        text(draw,x,226,verb,15 if large else 13,width-4,INK,'mm')


def decision(draw, view, *, large=True):
    """A two-button question has no list cursor or default selection."""
    title, items, _, _ = view.menu
    text(draw,120-view.header_inset//2,23,title,20 if large else 16,218-view.header_inset,AMBER,'mm')
    draw.line((8,43,231,43),fill=CARD)
    text(draw,120,72 if view.title else 83,items[0],26 if large else 21,226,INK,'mm',minimum=14)
    if view.title:
        text(draw,120,104,view.title,19 if large else 16,218,AMBER,'mm')
    for i,(key,verb) in enumerate(view.buttons):
        y = 144+i*57
        tone = DIM if not i else AMBER
        draw.rounded_rectangle((6,y-23,233,y+23),radius=6,fill=CARD)
        draw.rounded_rectangle((12,y-17,123,y+17),radius=4,fill=tone)
        text(draw,68,y,key or '—',22 if large else 18,101,BG,'mm',minimum=12)
        text(draw,137,y,verb,22 if large else 18,90,INK)


def learn_key(draw, prompt, accent, *, large=True):
    """A fixed capture target, distinct from a list of selectable actions."""
    from graphic_display import font_at
    p = prompt
    size = 18 if large else 15
    text(draw, 8, 17, 'Press a key', size+2, 154, INK)
    text(draw, 232, 17, p.progress, size, 70, accent, 'rm')
    draw.rounded_rectangle((8, 34, 231, 39), radius=2, fill=CARD)
    if p.total:
        progress = max(4, round(223*p.step/p.total))
        draw.rounded_rectangle((8, 34, 8+progress, 39), radius=2, fill=accent)
    text(draw, 120, 55, p.keyboard, size-1, 222, DIM, 'mm', minimum=13)
    draw.rounded_rectangle((6, 70, 233, 124), radius=7, fill=accent)
    px = size + 7
    if draw.textlength(p.action, font=font_at(size)) <= 214:
        text(draw, 120, 97, p.action, px, 214, BG, 'mm', minimum=size)
    else:
        for i, line in enumerate(wrap_oled_text(p.action, draw, font_at(size), 214)):
            text(draw, 120, 85+i*23, line, size, 214, BG, 'mm')
    if p.total:
        for y, label, value in ((143, 'Next', p.next_action or 'Review'),
                                (169, 'Last', p.last_key or '—')):
            text(draw, 9, y, label, size-2, 45, DIM)
            text(draw, 231, y, value, size, 174, INK, 'rm', minimum=13)
    else:
        text(draw, 120, 154, p.instruction, size, 224, DIM, 'mm')
    draw.line((8, 187, 231, 187), fill=CARD)
    if p.warning:
        for i, line in enumerate(wrap_oled_text(p.warning, draw, font_at(size-1), 226)):
            text(draw, 120, 203+i*21, line, size-1, 226, AMBER, 'mm')
    else:
        if p.total:
            text(draw, 120, 202, p.instruction, size-2, 224, DIM, 'mm')
        text(draw, 120, 224 if p.total else 213, p.controls, size-1, 224, accent, 'mm')


def menu(draw, view, colour, accent, *, large=True):
    """Keep the selected row and its value visible on both displays."""
    from graphic_display import font_at
    if colour and view.key_prompt:
        return learn_key(draw, view.key_prompt, accent, large=large)
    title, items, index, hint = view.menu
    w, ink, muted, bg = (240,INK,DIM,BG) if colour else (128,1,1,0)
    buttons = colour and view.buttons
    if buttons and view.menu_kind == 'decision':
        return decision(draw,view,large=large)
    from panel_controls import CONFIRM_PAGES
    branch = view.menu_kind in ('root', 'sections')
    question = colour and view.menu_kind in CONFIRM_PAGES
    description = buttons and (branch or question or view.menu_kind in
                               ('list','options','devices','checklist','exit','text','number'))
    if description and hint in (f'{buttons[0][0]} Back  {buttons[-1][0]} Open',
                                f'{buttons[0][0]} Back  {buttons[-1][0]} Choose'):
        hint = ''
    # Keep all five tasks in place until the player explicitly highlights Back.
    if colour and (branch or view.menu_links) and index < 5 and len(items) == 6 and items[-1] == 'Back':
        items = items[:-1]
    if description and items[index] == 'Back':
        hint = 'Close the menu' if view.menu_kind == 'root' else 'Return one level'
    if view.menu_kind == 'notice':
        # A two-line notification has no selectable items or position.
        parts = [s for s in items if s.strip()]
        for n, part in enumerate(parts):
            y = (117 if colour else 32) + (2*n+1-len(parts))*(23 if colour else 9)
            size = (29 if large else 23) if colour else (15 if large else 12)
            text(draw,w//2,y,part,size,w-8,accent if not n else ink,
                 'mm',minimum=13 if colour else 9)
        return
    edit = view.menu_kind == 'edit' or (colour and view.menu_kind == 'number')
    tone = secondary(accent) if (edit or question) and colour else accent
    # Learn already displays the key number. Its rows are prompts, not steps.
    counter = 'EDIT' if edit else f'{index+1}/{len(items)}' if len(items)>1 and view.menu_kind != 'learn_key' else ''
    if colour and (branch or (len(items) <= 5 and not edit)):
        counter = ''
    x, y = (9,16) if colour else (2,5)
    space = (54 if colour else 36) if counter else 0
    title_size, counter_size, hint_size = (17,14,14) if colour else (9,9,9)
    if large:
        title_size, counter_size, hint_size = (21,17,16) if colour else (10,10,10)
    right = w-x-(view.header_inset if colour else 0)
    text(draw,x,y,title,title_size,right-x-space,tone,minimum=12 if colour else 8)
    if counter:
        text(draw,right,y,counter,counter_size,space,tone if edit else muted,'rm',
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
            focus = focus_lines(draw,items[index],fields,branch,
                                213 if colour else 119,font_at(minimum+1))
    if description:
        count = min(count, 5 if large else 6)
        # Leave room for the category description above the navigation keys.
        first,pitch,radius = (46,26,12) if large else (43,21,10)
    extra = int(focus is not None)
    count -= extra
    start = min(max(0,index-count//2),max(0,len(items)-count))
    scroll = len(items)>count
    left = 11 if colour else 2
    right = (226 if scroll else 229) if colour else (123 if scroll else 126)
    if scroll:
        x,y,span = (235,34,126 if description else 158) if colour else (127,11,pitch*(count+extra)-1)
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
        elif ((branch or (colour and view.menu_links)) and
              (item == 'Back' or j+start in view.menu_links)):
            back = item == 'Back'
            space -= 13
            text(draw,right,y,'<' if back else '>',size,13 if large else 11,fg if active else muted,'rm')
        text(draw,left,y,name,size,space,fg,minimum=minimum)
    if colour and view.envelope:
        # The envelope menu has exactly three rows including Back. Leave
        # room for a wrapped value and keep the mapped controls below.
        top = 158 if extra else 136
        for j, (side, ms) in enumerate(view.envelope):
            left = 5 + j*117
            right = left + 112 if len(view.envelope) == 2 else 234
            draw.rounded_rectangle((left,top,right,191), radius=5, fill=CARD)
            if not side:
                text(draw,(left+right)//2,(top+191)//2,f'{ms} ms',23 if large else 18,right-left-10,
                     INK,'mm',minimum=12)
                continue
            ink = accent if side == 'A' else secondary(accent)
            text(draw,left+5,(top+191)//2,side,20 if large else 16,18,ink)
            text(draw,right-5,(top+191)//2,f'{ms} ms',23 if large else 18,right-left-29,
                 INK,'rm',minimum=12)
    if buttons:
        button_cards(draw,view.buttons,tone,large=large)
        if not description:
            return
    elif colour:
        draw.line((7,196,232,196),fill=CARD)
    for j,part in enumerate(hints):
        y = (218 if len(hints)==1 else 209+j*18) if colour else (57 if len(hints)==1 else 46+j*11)
        if description:
            y = 178 if len(hints)==1 else 170+j*17
        if large and not colour and len(hints)>1:
            # DejaVu's 9 px baseline sits one pixel higher than at 10 px.
            y = (49 if hint_size == 9 else 48) + j*10
        text(draw,w//2,y,part,hint_size,w-5,tone if edit else muted,'mm')
