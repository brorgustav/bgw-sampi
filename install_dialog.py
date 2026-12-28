"""Terminal installer. Only use modules available before the first installation."""
import curses
import textwrap
from pathlib import Path

import calculator
import hardware


def label(value):
    if isinstance(value, bool):
        return '[x]' if value else '[ ]'
    return value or 'off'


def visible(keys, values):
    return [k for k in keys
            if (k != 'keypad_device' or values['calculator'] or values['keypad_device'])
            and (k != 'exclusive_numpad' or
                 ((values['calculator'] or values['all_keyboards']) and
                  calculator.stable_device(values['keypad_device'])))]


def change(p, fields, key, delta):
    old = p[key]
    options = fields[key][1]
    if key == 'keypad_device':
        options = list(dict.fromkeys(['', *calculator.devices(), old]))
    if options:
        options = list(options)
        if old not in options:
            options.append(old)
        p[key] = options[(options.index(old)+delta) % len(options)]
    else:
        p[key] = not old
    if (key == 'calculator' and not p[key] and not p['all_keyboards']) or (key == 'keypad_device' and p[key] != old):
        p['exclusive_numpad'] = False


def frame(win, title, board, rows, selected, help_text, buttons, focus):
    height, width = win.getmaxyx()
    win.erase()
    if height < 14 or width < 50:
        win.addnstr(0, 0, 'Need 50x14. Q cancels.', max(1, width-1))
        win.refresh()
        return False
    h, w = min(26, height), min(84, width)
    box = win.derwin(h, w, (height-h)//2, (width-w)//2)
    box.box()
    box.addnstr(0, 2, ' SAMPI / HARDWARE SETUP ', w-4, curses.A_BOLD)
    box.addnstr(1, 2, board, w-4, curses.A_DIM)
    box.addnstr(2, 2, title, w-4, curses.A_BOLD)
    count = h-10
    first = max(0, min(len(rows)-count, selected-count//2))
    for n, (name, value) in enumerate(rows[first:first+count], first):
        size = min(w//2, max(12, len(value)))
        if len(value) > size:
            value = '...' + value[-(size-3):]
        text = name[:w-size-6].ljust(w-size-4) + value.rjust(size)
        box.addnstr(4+n-first, 2, text, w-4, curses.A_REVERSE if n == selected and focus is None else 0)
    for n, part in enumerate(textwrap.wrap(help_text, w-4)[:3]):
        box.addnstr(h-6+n, 2, part, w-4)
    box.addnstr(h-3, 2, 'Arrows edit   Space toggle   Tab actions   Q cancel', w-4, curses.A_DIM)
    x = 2
    for i, button in enumerate(buttons):
        tag = f' {button} '
        box.addstr(h-2, x, tag, curses.A_REVERSE if i == focus else curses.A_BOLD)
        x += len(tag)+2
    win.noutrefresh()
    box.refresh()
    return True


def run_dialog(win, p, steps, fields, hints, validate, plan=False):
    win.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    model = hardware.model()
    board = f'{model} / {hardware.bluetooth_profile(model)[0]}'
    import controller_discovery
    pads = controller_discovery.candidates()
    if not p['all_keyboards'] and pads:
        # The main editor imports the audio engine. The regular keypad picker
        # below is still available during a first install without NumPy.
        from importlib.util import find_spec
        if find_spec('numpy'):
            from sampi_config import choose
            controller_discovery.offer(win, p, choose, pads)
    hints = dict(hints)
    if pads:
        hints['all_keyboards'] = f'{len(pads)} dedicated keypad(s) detected. Auto also follows new devices.'
    try:
        product = Path('/proc/device-tree/hat/product').read_text().strip('\0\n')
        board = f'{model} / HAT {product}'
        hints['pirate_audio'] = f'HAT reports {product}. ' + hints['pirate_audio']
    except OSError:
        pass
    for key, node in [('lcd','i2c-1'),('oled','i2c-1'),('pirate_audio','spidev0.1'),
                      ('button_matrix','spidev0.1'),('joystick','spidev0.1')]:
        found = Path('/dev', node).exists()
        hints[key] = node + (' available. ' if found else ' unavailable. ') + hints[key]
    page = row = 0
    focus = editing = None
    warning = ''
    while True:
        review = page == len(steps)
        if review:
            title, keys = 'Review hardware and startup', list(fields)
        else:
            title, group = steps[page]
            keys = visible(group, p)
        row = min(row, len(keys)-1)
        key = keys[row]
        rows = [(fields[k][0], 'No primary' if k == 'keypad_device' and not p[k] else label(p[k]))
                for k in keys]
        buttons = ['Next' if not review else ('Finish preview' if plan else 'Install'), 'Back', 'Cancel']
        help_text = hints[key]
        if key == 'keypad_device' and p[key] in pads:
            help_text = 'Likely dedicated numpad. Enable isolation below to prevent terminal typing.'
        if fields[key][1]:
            help_text += ' Choices: ' + ' / '.join(fields[key][1])
        if key == 'keypad_device' and p[key]:
            help_text = p[key] + '  Use arrows to change.'
        if review:
            help_text = 'Enter revisits the highlighted option. Tab selects the final action.'
            if p['startup'] != 'keep':
                help_text += ' Startup changes can stop a running sampler.'
        if editing is not None:
            rows[row] = (fields[key][0], editing + '_')
            help_text = 'Enter saves BCM pair. Clear both pins to disable. Esc cancels edit.'
        elif focus is not None:
            if focus == 0 and review:
                help_text = ('Finish without installing or saving.' if plan else
                             'Enter starts installation and saves your choices. Sudo may ask for a password.')
            else:
                help_text = 'Enter confirms the selected action. Tab cycles actions.'
        ready = frame(win, f'{page+1}/{len(steps)+1}  {title}', board, rows, row,
                      warning or help_text, buttons, focus)
        code = win.getch()
        if code in (ord('q'), ord('Q')):
            return False
        if not ready:
            continue
        warning = ''
        enter = code in (10, 13, curses.KEY_ENTER)
        if editing is not None:
            if code == 27:
                editing = None
            elif enter:
                parts = editing.split(',')
                if editing and (len(parts) != 2 or any(not part.isdecimal() or int(part)>27
                                                        for part in parts) or int(parts[0]) == int(parts[1])):
                    warning = 'Choose two different GPIO numbers from 0 to 27.'
                else:
                    p[key], editing = editing, None
            elif code in (8, 127, curses.KEY_BACKSPACE):
                editing = editing[:-1]
            elif code == 21:
                editing = ''
            elif (48 <= code <= 57 or code == 44) and len(editing) < 7:
                editing += chr(code)
            continue
        if code == 27:
            if focus is not None:
                focus = None
            elif page:
                page, row = page-1, 0
            else:
                return False
        elif code == 9:
            focus = 0 if focus is None else (focus+1 if focus < 2 else None)
        elif code in (curses.KEY_UP, curses.KEY_DOWN):
            if focus is not None:
                focus = None
            else:
                row = (row + (1 if code == curses.KEY_DOWN else -1)) % len(keys)
        elif focus is not None:
            if code in (curses.KEY_LEFT, curses.KEY_RIGHT):
                focus = (focus + (1 if code == curses.KEY_RIGHT else -1)) % 3
            elif enter:
                if focus == 2:
                    return False
                if focus == 0 and review:
                    try:
                        validate(p)
                    except ValueError as exc:
                        warning, focus = str(exc), None
                        continue
                    return True
                page = max(0, page + (1 if focus == 0 else -1))
                row, focus = 0, None
        elif enter or code in (32, curses.KEY_LEFT, curses.KEY_RIGHT):
            if review:
                page = next(n for n, (_, group) in enumerate(steps) if key in group)
                group = visible(steps[page][1], p)
                row = group.index(key) if key in group else 0
            elif key == 'gpio':
                editing = p[key].replace(' ', '')
            else:
                change(p, fields, key, -1 if code == curses.KEY_LEFT else 1)
