"""Extra grid bindings leave the original keyboard and numpad maps intact."""
import curses

DEFAULTS = {
    '1': 'Select pad 13', '2': 'Select pad 14', '3': 'Select pad 15', '4': 'Select pad 16',
    '5': 'Mute', '6': 'Solo', '7': 'Playback mode', '8': 'Duplicate',
    '9': 'Performance view', '0': 'Slot mixer',
}
COMMANDS = {
    'Record / finish': 'r', 'Play': 'p', 'Stop': 's', 'Loop': 'l', 'Key Mode': 'c',
    'Trim waveform': 'z', 'Undo': 'u', 'Save': 'k', 'Banks': 'g', 'Sample settings': 'e',
    'MIDI Learn': 'm', 'Sync': 't', 'Tap tempo': 'b', 'Normalize': 'f', 'Reverse': 'x',
    'Step sequencer': ';', 'Live settings': 'v', 'Audio warnings': 'w', 'Calculator': 'j',
}
ACTIONS = (*DEFAULTS.values(), *(f'Select pad {i}' for i in range(1, 13)), *COMMANDS, 'Off')


def run(c, action):
    import samples
    if action in COMMANDS:
        return c.press(COMMANDS[action], physical=False)
    if action.startswith('Select pad '):
        return c.pad_key(int(action.split()[-1])-1)
    if action == 'Performance view':
        if c.view == 'performance':
            c.view = getattr(c, 'previous_view', 'auto')
        else:
            c.previous_view, c.view = c.view, 'performance'
        return
    if action == 'Slot mixer':
        c.slot_page, c.live_row, c.mode = True, 0, 'live'
        return
    b, i = c.bank, c.selected
    with b.lock:
        if action in ('Mute', 'Solo'):
            slots = b.mute if action == 'Mute' else b.solo
            slots.symmetric_difference_update({i})
            c.say(f'Pad {i+1:02} {action} {"on" if i in slots else "off"}')
        elif action == 'Playback mode':
            modes = ('one-shot', 'gate', 'loop')
            mode = modes[(modes.index(b.pads[i].mode)+1) % len(modes)]
            try:
                samples.edit(b, i, 'settings', {'mode': mode})
                c.say(f'Pad {i+1:02} {mode}')
            except ValueError as exc:
                c.say(str(exc))
        elif action == 'Duplicate':
            if b.readonly or b.recording or not b.lengths[i]:
                return c.say('Choose a recorded pad in a writable bank after recording')
            dest = next(((i+j)%16 for j in range(1,16) if not b.lengths[(i+j)%16]), None)
            if dest is None:
                return c.say('No empty pad available')
            c.copy_request = (i, dest, b.version)
            c.mode = 'duplicate'


def confirm_copy(c, key):
    import samples
    i, dest, version = c.copy_request
    c.mode = ''
    if key not in ('Enter', '\r', '\n'):
        return c.say('Copy cancelled')
    with c.bank.lock:
        if c.bank.version != version:
            return c.say('Bank changed. Select Duplicate again.')
        try:
            samples.edit(c.bank, i, 'copy', dest)
            c.select(dest)
            c.say(f'Copied pad {i+1:02} to {dest+1:02}. U undoes.')
        except ValueError as exc:
            c.say(str(exc))


def matches(c):
    return [a for a in ACTIONS if a != 'Off' and c.query.lower() in a.lower()]


def search(c, key):
    if key in ('\x1b', '?'):
        c.mode = ''
    elif key in ('Enter', '\r', '\n'):
        rows = matches(c)
        if rows:
            c.mode = ''
            return run(c, rows[c.result])
    elif key in (curses.KEY_UP, curses.KEY_DOWN):
        c.result = (c.result + (1 if key == curses.KEY_DOWN else -1)) % max(1, len(matches(c)))
    elif key in ('\x7f', '\b'):
        c.query, c.result = c.query[:-1], 0
    elif isinstance(key, str) and len(key) == 1 and key.isprintable():
        c.query, c.result = (c.query+key)[:40], 0


def draw_search(win, c):
    from sampler_menu import screen
    rows = []
    for action in matches(c):
        keys = [COMMANDS[action].upper()] if action in COMMANDS else []
        if not c.calculator:
            keys.extend(k for k, v in c.shortcuts.items() if v == action)
        rows.append(f'{action:22} {" / ".join(keys)}')
    screen(win, 'Find action > '+c.query+'_', rows or ['No matches'], c.result,
           footer='Type to search  Up/Down  Enter run  Esc back')
