"""Nonblocking input controls and a cached waveform overview."""
import curses
from sound_layers import label as sound_label
import time
from waveform import GLYPHS, preview, strip_window
from interface import meter, progress
import input_modes


OK = ('Enter', chr(10), chr(13), curses.KEY_ENTER, curses.KEY_RIGHT)
BACK = (27, chr(27), curses.KEY_LEFT, 'q', 'Q')
MOVE = (curses.KEY_UP, curses.KEY_DOWN)


def recovery_offer(c, key):
    """Review the exact take that was visible, even if a device drops again."""
    b, take = c.bank, c.recovery
    pending, c.recovery_confirm = c.recovery_confirm, ''
    if key in MOVE:
        c.recovery_row = (c.recovery_row + (1 if key == curses.KEY_DOWN else -1)) % 4
        return
    if key in OK:
        key = ('p', 'k', 'd', chr(27))[c.recovery_row]
    if key == curses.KEY_LEFT:
        key = chr(27)
    if key in (27, chr(27), 'q', 'Q', 'v', 'V', 'Enter', chr(10), chr(13), curses.KEY_ENTER):
        b.stop_preview(take.audio)
        c.recovery = None
    elif b.interrupted is not take:
        c.recovery = None
        c.say('Take changed. Reopen review.')
    elif key in ('p', 'P'):
        if not b.stop_preview(take.audio):
            b.start_preview(take.audio)
    elif key in ('s', 'S'):
        b.stop_preview(take.audio)
    elif key in ('d', 'D', 'k', 'K'):
        if pending != key.lower():
            c.recovery_confirm = key.lower()
            return
        try:
            if pending == 'k':
                take.keep(b)
                c.say(f'Partial take on pad {sound_label(take.slot)}. U undoes.')
            else:
                take.discard(b)
                c.say('Partial take discarded. Original kept.')
            c.recovery = None
        except (ValueError, OSError) as exc:
            c.recovery_error = str(exc)


def recovery_view(c, line, height, width):
    take = c.recovery
    line(0, 0, f'Interrupted take · Pad {sound_label(take.slot)}', curses.A_BOLD)
    line(1, 0, f'{len(take.audio)/take.rate:.2f}s   Original restored')
    state = 'Library / Recovered' if take.path else 'In memory'
    if take.job and not take.job.done():
        state = 'Saving recovery WAV…'
    line(2, 0, state)
    for i, label in enumerate(('P Preview / stop', 'K Replace original', 'D Discard partial WAV', 'Back')):
        line(3+i, 0, label, curses.A_REVERSE if c.recovery_row == i else 0)
    hint = {'k': '→ again to replace', 'd': '→ again to discard'}.get(c.recovery_confirm)
    line(height-1, 0, hint or c.recovery_error or take.error or '← back  → OK  +/- move', curses.A_BOLD)


def input_actions(c):
    results = [('Pair phone', 'b')]
    r = c.bank.inputs
    if r and r.virtual and not r.error and r.mode != 'Mic':
        results.append(('Route apps', 'a'))
    if getattr(c.bank, 'interrupted', None):
        results.append(('Review take', 'v'))
    return results + [('Back', chr(27))]


def press(c, key):
    r = c.bank.inputs
    session = getattr(c, 'pair_session', None)
    if session:
        if key in BACK or key in ('o', 'O') or (key in OK and not session.is_alive()):
            if session.is_alive():
                session.stop()
            else:
                c.pair_session = None
        elif (not session.cancel.is_set() and session.screen[0] == 'Trust for reconnect?'
              and not session.answer.is_set()):
            if key in MOVE:
                c.trust_phone = not c.trust_phone
            elif key in OK or key in ('Y','y','N','n'):
                session.trust = c.trust_phone if key in OK else key.lower() == 'y'
                c.trust_phone = False
                session.answer.set()
        return
    if getattr(c, 'recovery', None):
        return recovery_offer(c, key)
    actions = input_actions(c)
    c.input_row = min(c.input_row, 3 + len(actions))
    editing = getattr(c, 'input_edit', False)
    if key in OK and c.input_row >= 4:
        key = actions[c.input_row - 4][1]
    if editing and key in BACK:
        c.input_edit = False
        c.input_choice = r.mode
        return
    if key in ('v', 'V') and c.bank.interrupted:
        c.recovery = c.bank.interrupted
        c.recovery_row = 3  # Enter alone leaves the original intact.
        c.recovery_confirm = c.recovery_error = ''
        return
    if key in ('b', 'B'):
        from bluetooth_audio import PairSession
        c.trust_phone = False
        c.pair_session = PairSession()
        c.pair_session.start()
    elif key in BACK or key in ('o', 'O'):
        c.mode = ''
        if c.menu.parent:
            c.menu.resume(c)
    elif key in ('a', 'A'):
        if r.virtual and not r.error and r.mode != 'Mic':
            return 'routes'
        c.say('Select Apps, Bluetooth or Mix first')
    elif key in tuple('123456789') and c.bank.record_button.source is not None:
        import grid_keys
        if c.calculator and key in c.keymap:
            c.pad(key)
        elif key in c.shortcuts:
            grid_keys.run(c, c.shortcuts[key], terminal_digit=True)
    elif key in ('r', 'R', 'p', 'P', 's', 'S'):
        c.command(key)
        c.mode = 'inputs'
    elif key == "'":
        c.toggle_input()
    elif key in ('t', 'T'):
        c.toggle_input(recording=True)
    elif key in ('m', 'M'):
        r.set_monitor(0)
    elif key in MOVE and not editing:
        c.input_row = (c.input_row + (1 if key == curses.KEY_DOWN else -1)) % (4+len(actions))
        c.input_choice = r.mode
    elif key in MOVE or key in ('-', '+', '='):
        direction = -1 if key in (curses.KEY_DOWN, '-') else 1
        if c.input_row == 0:
            c.input_choice = r.modes[(r.modes.index(c.input_choice) + direction) % len(r.modes)]
        elif c.input_row == 1:
            with c.bank.lock:
                c.bank.input_gain = min(400, max(0, c.bank.input_gain + 5 * direction))
        elif c.input_row == 2:
            r.change_monitor_mode(direction)
        elif c.input_row == 3:
            if r.level:
                r.set_monitor(r.level + 5 * direction)
            else:
                c.say('Choose a monitor mode first')
    elif key in OK:
        retry = c.input_row == 0 and key != curses.KEY_RIGHT
        c.input_edit = not (editing or retry)
        if c.input_edit or c.input_row != 0:
            return
        try:
            r.switch(c.input_choice)
            c.virtual = r.virtual if r.mode != 'Mic' else None
            c.say('Input: ' + input_modes.label(r.mode))
        except (ValueError, RuntimeError, OSError) as exc:
            c.say(str(exc))


def draw(c, line, height, width):
    b = c.bank
    r = b.inputs
    session = getattr(c, 'pair_session', None)
    if session:
        import textwrap
        running = session.is_alive()
        rows = ('Closing pairing...',) if running and session.cancel.is_set() else session.screen
        y = 0
        for item in rows:
            for part in textwrap.wrap(item, max(1, width-1)):
                if y < height-1:
                    line(y, 0, part, curses.A_BOLD if not y else 0)
                    y += 1
        if running and rows[0] == 'Trust for reconnect?':
            line(height-1, 0, ('Yes' if c.trust_phone else 'No') + '  +/- change  → OK', curses.A_REVERSE)
        else:
            line(height-1, 0, '← cancel' if running else '← back  → done')
        return
    if getattr(c, 'recovery', None):
        return recovery_view(c, line, height, width)
    import record_feedback
    take = record_feedback.snapshot(b)
    action = record_feedback.instruction(b, c, fixed_keys=True)
    alert = record_feedback.warning(b)
    narrow = width < 36
    pending = c.input_row == 0 and c.input_choice != r.mode
    source = input_modes.label(c.input_choice if pending else r.mode, narrow)
    header = input_modes.label(r.mode, narrow) + '  '
    if take:
        header += f'{take.state} {sound_label(take.slot)}'
        if width >= 36:
            header += f'   {take.elapsed:.1f}s   {take.remaining:.1f}s left'
    elif b.record_button.source is not None:
        header += 'LATCH' if b.record_button.latched else 'ARMED'
    else:
        header += f'Pad {sound_label(c.sound)}   Live'
    line(0, 0, header, curses.A_BOLD | c.colors.get('header', 0))
    # Keep alerts, the finish gesture and the source on separate rows even at 25x8.
    size = min(20, max(4, width-14))
    line(1, 0, (alert or 'Input') + ' ' + meter(b.peak, size),
         curses.A_BOLD | c.colors.get('REC' if alert else 'meter', 0))
    labels = [('Source', source + (' *' if pending else '')),
              ('Gain' if narrow else 'Input gain', f'{b.input_gain}%'),
              ('Monitor' if narrow else 'Monitor mode', r.monitor_mode),
              ('Level' if narrow else 'Monitor level', f'{r.level}%' if r.level else '—')]
    labels.extend((name, '>' if name != 'Back' else '') for name, _ in input_actions(c))
    c.input_row = min(c.input_row, len(labels)-1)
    start = 3 if height >= 12 else 2
    count = min(len(labels), max(1, height-start-(3 if height >= 11 else 2)))
    first = max(0, c.input_row-count+1)
    for i, (name, value) in enumerate(labels[first:first+count], first):
        row = ('> ' if i == c.input_row else '  ') + name.ljust(10 if narrow else 19) + value
        line(start+i-first, 0, row, curses.A_REVERSE if c.input_row == i else 0)
    status = r.virtual.bt_status if r.virtual and r.virtual.bluetooth else ''
    if not status and b.last_midi_note:
        device, channel, note = b.last_midi_note
        status = f'MIDI {device} | ch {channel} note {note}'
    if c.until > time.monotonic():
        status = c.notice
    if not r.online and r.mode in ('Mic', *input_modes.MIXED):
        status = 'Mic disconnected'
    if r.stale:
        status = 'No PCM. Source Enter retries.'
    if r.error:
        status = 'Source Enter retries | ' + r.error
    y = start+count
    if height >= y+4:
        line(y, 0, 'Mic '+meter(r.peaks[0], 5)+' Apps '+meter(r.peaks[1], 5))
    if height >= y+6:
        line(y+1, 0, "' Live   T Record only   M Off")
        line(y+2, 0, 'R Record  P Play  S Stop')
    if height >= 11:
        line(height-3, 0, status or 'Use headphones', curses.A_BOLD)
    if c.input_edit:
        hint = 'EDIT  +/- change  → apply' if c.input_row == 0 else 'EDIT  +/- adjust  → done'
    else:
        hint = '← back  → OK  +/- move' if c.input_row >= 4 else '← back  → edit  +/- move'
    line(height-2, 0, action or (status if height < 11 and status else hint), curses.A_BOLD)
    if b.interrupted:
        line(height-1, 0, 'V Partial take  Esc Back', curses.A_BOLD)
    else:
        line(height-1, 0, 'B Pair  A Apps  Esc Back' if narrow else '↑↓ Move   B Pair   A Apps   Esc Back')


def layer_overview(c, line, y, width, rate):
    """Compare two loaded sounds using the same peak, trim and cursor logic as a single."""
    import grid_keys
    b = c.bank
    with b.lock:
        key = grid_keys.strip_key(b)
        if (key in ('trim_start','trim_end') or b.record_button.strip
                or not (b.layers_linked or key == 'layer_balance') or b.mix_partner is None):
            return False
        slots = b.control_slot, b.mix_partner
        names = 'AB' if b._legacy_layer is None else tuple(sound_label(i) for i in slots)
        labels = [f'{side}  {b.pads[i].mode.upper()}  {b.levels[i]}%  {b.pads[i].pitch:+}st  {b.lengths[i]/rate:.2f}s'
                  for side,i in zip(names,slots)]
    line(y,0,'    |    '.join(labels),c.colors.get('section',0) | curses.A_BOLD)
    def inset(row,x,text,attr=0):
        line(row,x+3,text,attr)
    for j, slot in enumerate(slots):
        line(y+j+1,0,names[j],c.colors.get('accent' if not j else 'section',0) | curses.A_BOLD)
        waveform(c, inset, y+j, width-3, rate, caption=False, layer=slot, second=bool(j))
    return True


def waveform(c, line, y, width, rate, *, caption=True, layer=None, second=False):
    import grid_keys
    b = c.bank
    cols = max(1, min(180, width-2))
    with b.lock:
        key = grid_keys.strip_key(b)
        slot = grid_keys.strip_sound(b, key) if layer is None else layer
        if not b.valid_sound(slot):
            return  # The project can change between the two overview rows.
        n = b.lengths[slot]
        if not n or slot == b.target:
            return
        start, end = b.bounds(slot)
        data = b.audio.clips[slot]
        group = b.key_group.groups.get(slot)
        playing = b.display_position(slot) < n or b.looping[slot] or group is not None
        pos = start + progress(b, slot)*(end-start) if playing else None
        if group and group.voices and b.cut_preview is None:
            pos = b.key_bounds(slot)[0] + next(reversed(group.voices.values()))[1]
        if pos is None:
            pos = b.seq.position(b, slot)
        now = time.monotonic()
        window = strip_window(b, slot, key, cols, now)
        if window.zoomed:
            cols = max(1, cols-len(window.label)-1)
            window = strip_window(b, slot, key, cols, now)
    field = 'second_overview' if second else 'overview'
    cache = getattr(c, field, None)
    frame = preview(data, window.first, window.stop, cols, len(GLYPHS)-1, bounds=(start, end),
                    cache=cache[4] if cache else None)
    if not cache or frame is not cache[4]:
        wave = ''.join(GLYPHS[i] for i in frame.bars)
        cache = data, n, cols, wave, frame
        setattr(c,field,cache)
    wave = cache[3]
    left, right = window.column(start, cols), window.column(end-1, cols)
    label = f'Pad {sound_label(slot)}   [ {start/rate:.3f}s - {end/rate:.3f}s ]   {n/rate:.3f}s   Z trim'
    if caption:
        line(y, 0, grid_keys.hints(c,label), c.colors.get('muted',0))
    line(y+1, 0, wave, curses.A_DIM)
    lo, hi = max(0, left), right+1 if right >= 0 else cols
    line(y+1, lo, wave[lo:hi], c.colors.get('accent',curses.A_REVERSE))
    if window.zoomed:
        line(y+1, cols+1, window.label, curses.A_BOLD)
    cursor = window.column(pos, cols)
    if cursor >= 0:
        line(y+1, cursor, '|', curses.A_BOLD | c.colors.get('focus',0))
    if left >= 0:
        line(y+1, left, '[' if left != right else '|', curses.A_BOLD)
    if right >= 0 and left != right:
        line(y+1, right, ']', curses.A_BOLD)
