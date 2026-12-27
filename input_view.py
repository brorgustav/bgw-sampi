"""Nonblocking input controls and a cached full-clip overview."""
import curses
import time
import numpy as np
from interface import meter, progress


def press(c, key):
    r = c.bank.inputs
    session = getattr(c, 'pair_session', None)
    if session:
        if key in (27, chr(27), 'q', 'Q', 'o', 'O'):
            if session.is_alive():
                session.stop()
            else:
                c.pair_session = None
        elif (key in ('Y', 'y', 'N', 'n') and not session.cancel.is_set()
              and session.screen[0] == 'Trust for reconnect?' and not session.answer.is_set()):
            session.trust = key.lower() == 'y'
            session.answer.set()
        return
    if c.input_row == 6 and key in ('Enter', chr(10), chr(13), curses.KEY_ENTER):
        c.input_row = 0
        key = chr(27)
    if key in ('b', 'B'):
        from bluetooth_audio import PairSession
        c.pair_session = PairSession()
        c.pair_session.start()
    elif key in (27, chr(27), 'q', 'Q', 'o', 'O'):
        c.mode = ''
        c.menu.open, c.menu.parent = c.menu.parent, False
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
    elif key in (curses.KEY_UP, curses.KEY_DOWN):
        c.input_row = (c.input_row + (1 if key == curses.KEY_DOWN else -1)) % 7
    elif key in (curses.KEY_LEFT, curses.KEY_RIGHT, '-', '+', '='):
        step = -5 if key in (curses.KEY_LEFT, '-') else 5
        if c.input_row == 4:
            with c.bank.lock:
                c.bank.input_gain = min(400, max(0, c.bank.input_gain + step))
        elif c.input_row == 5:
            r.set_monitor(r.level + step)
    elif key in ('Enter', chr(10), chr(13), curses.KEY_ENTER) and c.input_row < 4:
        try:
            r.switch(r.modes[c.input_row])
            c.virtual = r.virtual if r.mode != 'Mic' else None
            c.say('Input: ' + r.mode)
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
        line(height-1, 0, 'Esc cancel' if running else 'Esc back')
        return
    if height < 12 or width < 32:
        line(0, 0, f'Input {r.mode} | slot {c.selected+1:02}', curses.A_BOLD)
        labels = ['Mic', 'Apps', 'Bluetooth', 'Mix', f'Gain {b.input_gain}%', f'Monitor {r.monitor_label}', 'Back']
        visible = max(1, height-3)
        first = min(max(0, c.input_row-visible+1), max(0, len(labels)-visible))
        for row, i in enumerate(range(first, min(len(labels), first+visible)), 1):
            line(row, 0, labels[i], curses.A_REVERSE if c.input_row == i else 0)
        line(height-2, 0, (r.error or '↑↓ select  ←→ adjust'))
        line(height-1, 0, 'B pair  Esc back')
        return
    line(0, 0, f'INPUT / {r.mode}   Pad {c.selected+1:02}   ' +
         ('ARM' if b.armed else 'REC' if b.recording else 'Ready'), curses.A_BOLD)
    labels = ['Mic        Microphone', 'Apps       Virtual input',
              'Bluetooth  Auto-route to Apps', 'Mix        Mic + Apps (50/50)',
              f'Gain       {b.input_gain}%', f'Monitor    {r.monitor_label}', 'Back']
    for i, label in enumerate(labels):
        text = ('* ' if i < 4 and r.mode == r.modes[i] else '  ') + label
        line(i+1, 0, text.ljust(32), curses.A_REVERSE if c.input_row == i else 0)
    line(8, 0, 'Mic '+meter(r.peaks[0], 6)+' Apps '+meter(r.peaks[1], 6))
    import record_feedback
    take = record_feedback.snapshot(b)
    line(9, 0, 'Input '+meter(b.peak, 12) + (' CLIP' if record_feedback.clipped(b) else '') +
         ('  ' + take.detail() if take else ''))
    if height >= 15:
        line(10, 0, "' live monitor   T record only   M mute")
        line(11, 0, 'R then pad / R finish   P play   S stop | Use headphones')
    status = r.virtual.bt_status if r.virtual and r.virtual.bluetooth else ''
    if not status and b.last_midi_note:
        source, channel, note = b.last_midi_note
        status = f'MIDI {source} | ch {channel} note {note}'
    if not r.online and r.mode in ('Mic', 'Mix'):
        status = 'Mic disconnected'
    if r.error:
        status = 'Enter retries | ' + r.error
    if c.until > time.monotonic():
        status = c.notice
    line(height-3, 0, status or 'Monitor with headphones only', curses.A_BOLD)
    line(height-2, 0, 'Up/down select  Left/right adjust')
    line(height-1, 0, 'Enter use  B pair  A apps  Esc')


def waveform(c, line, y, width, rate):
    b, slot = c.bank, c.selected
    with b.lock:
        n = b.lengths[slot]
        if not n or slot == b.target:
            return
        start, end = b.bounds(slot)
        data = b.audio.clips[slot]
        playing = (b.positions[slot] < n or b.looping[slot] or
                   any(v[0] == slot for v in b.voices.values()))
        pos = start + progress(b, slot)*(end-start) if playing else None
        if pos is None and slot in b.seq.voices:
            pos = b.seq.voices[slot][0]
    cols = min(180, width-2)
    cache = getattr(c, 'overview', None)
    if not cache or cache[0] is not data or cache[1:3] != (n, cols):
        bins = np.arange(cols)*n//cols
        samples = data[:n]
        peaks = np.maximum(np.maximum.reduceat(samples, bins).astype(np.int32),
                           -np.minimum.reduceat(samples, bins).astype(np.int32))
        chars = ' .:-=+*#%@'
        wave = ''.join(chars[i] for i in peaks*9//max(1, int(peaks.max())))
        c.overview = data, n, cols, wave
    wave = c.overview[3]
    left, right = start*cols//n, (end-1)*cols//n
    import grid_keys
    label = f'Pad {slot+1:02}   [ {start/rate:.3f}s - {end/rate:.3f}s ]   {n/rate:.3f}s   Z trim'
    line(y, 0, grid_keys.hints(c,label), c.colors.get('muted',0))
    line(y+1, 0, wave, curses.A_DIM)
    line(y+1, left, wave[left:right+1], c.colors.get('accent',curses.A_REVERSE))
    line(y+1, left, '[' if left != right else '|', curses.A_BOLD)
    if left != right:
        line(y+1, right, ']', curses.A_BOLD)
    if pos is not None:
        line(y+1, min(right, max(left, int(pos*cols/n))), '|', curses.A_BOLD | c.colors.get('focus',0))
