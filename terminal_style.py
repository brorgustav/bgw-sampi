"""Curses styles. Pair IDs are allocated once per theme, never while drawing."""
import curses

# Fixed xterm palette. No redefinition of the user's terminal colors.
INK = {
    'base': (253, 234), 'muted': (246, 234), 'accent': (86, 234),
    'header': (231, 24), 'section': (117, 234), 'footer': (253, 236),
    'focus': (16, 86), 'record': (16, 210), 'warn': (222, 234),
    'card': (255, 236), 'card_detail': (250, 236),
    'selected': (231, 24), 'selected_detail': (195, 24),
    'empty': (245, 235), 'rule': (241, 234), 'good': (120, 234),
    'meter': (86, 234), 'armed': (16, 222), 'slot': (231, 236),
}
HUES = {'Blue':117, 'Green':120, 'Purple':183, 'Red':210, 'Yellow':222,
        'Cyan':87, 'White':255, 'Orange':215, 'Pink':212, 'Mint':86}
current = {}


def stop():
    current.clear()


def studio(accent='Mint'):
    from screen_colors import ACCENTS
    hue = ACCENTS[accent].xterm
    import rgb_matrix
    result = {}
    pairs = {}

    def pair(fg,bg):
        if (fg,bg) not in pairs:
            number = 1+len(pairs)
            if number >= curses.COLOR_PAIRS:
                raise curses.error('Too few colour pairs')
            curses.init_pair(number,fg,bg)
            pairs[fg,bg] = curses.color_pair(number)
        return pairs[fg,bg]

    for key, (fg,bg) in INK.items():
        if key in ('accent', 'meter'):
            fg = hue
        elif key == 'focus':
            bg = hue
        result[key] = pair(fg,bg)
    for name, hue in HUES.items():
        rgb = rgb_matrix.COLORS[name]
        result[rgb] = pair(hue,236)
        result['selected',rgb] = pair(hue,24)
    for state, name in (('READY','Blue'), ('REC','Red'), ('ARM','Yellow'),
                        ('WAIT','Cyan'), ('LOOP','Purple'), ('PLAY','Green')):
        default = rgb_matrix.COLORS[name]
        result[state] = result[default]
        result['selected',state] = result['selected',default]
    result['EMPTY'] = result['empty']
    result['selected','EMPTY'] = result['selected']
    current.update(result)
    return result


def background(win, colors):
    # Fixed-size canvases draw into a pad and copy it to the real screen.
    if hasattr(win,'bkgdset'):
        try:
            win.bkgdset(' ', colors.get('base',0))
        except curses.error:
            pass


def menu(key, fallback=0):
    return current.get(key,fallback)


def strip(line, controls, row, width):
    """Keep the live value in a high-contrast block, even on a narrow screen."""
    import grid_keys
    colors = controls.colors
    _,slot,label,value = grid_keys.strip_parts(controls)
    keys = grid_keys.strip_items(controls.bank)
    pos = keys.index(grid_keys.strip_key(controls.bank))
    previous = grid_keys.strip_label(keys[pos-1])
    following = grid_keys.strip_label(keys[(pos+1)%len(keys)])
    center = f' {label}  {value} '
    target = grid_keys.strip_target(controls.bank, slot)
    sample = f' {target} '
    space = width-1-len(center)-len(sample)
    attr = colors['armed' if controls.bank.record_button.strip else 'focus']
    if space < 2:
        text = grid_keys.compact_strip(target, label, value, width)
        line(row,0,text.center(width-1),attr|curses.A_BOLD)
        return
    line(row,0,sample,colors['header']|curses.A_BOLD)
    left = space//2
    a = ('  '+previous+' < ') if left >= len(previous)+5 else '<'
    b = (' > '+following) if space-left >= len(following)+3 else '>'
    line(row,len(sample),a.rjust(left),colors['card_detail'])
    line(row,len(sample)+left,center,attr|curses.A_BOLD)
    line(row,len(sample)+left+len(center),b.ljust(space-left),colors['card_detail'])
