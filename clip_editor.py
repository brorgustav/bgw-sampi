"""Waveform editor. Audio markers use source frames."""
import curses
import time
import numpy as np
import waveform
from live_controls import trim_step
from sound_layers import label as sound_label, pad_number


def snap(audio, frame, low, high, radius=256):
    left, right = max(1, low, frame-radius), min(len(audio)-1, high, frame+radius)
    if left > right:
        return frame
    before, after = audio[left-1:right], audio[left:right+1]
    crossings = np.flatnonzero(((before < 0) != (after < 0)) | (after == 0)) + left
    return int(crossings[np.argmin(abs(crossings-frame))]) if crossings.size else frame


WIDTH = 52


class JoinPreview:
    """Listen across a loop boundary without enabling a loop or moving voices."""
    audio = None

    def play(self, bank, slot, expected=None):
        from recording import Interpolator
        with bank.lock:
            clip = bank.audio.clips[slot]
            if (not bank.lengths[slot] or bank.target == slot or bank.pending_take[slot]
                    or (expected is not None and clip is not expected)):
                raise ValueError('Choose a finished sample')
            version = bank.version
            a, z = bank.loop_bounds(slot)
            pad = bank.pads[slot]
            level = bank.levels[slot]
            rate = bank.sample_rate

        # Do the interpolation on the control thread, outside the audio lock.
        # Short loops repeat. The exact wrap is always at the midpoint.
        half = max(1, rate // 4)
        width = min((z-a)//2, pad.crossfade * rate // 1000)
        start = (-half * pad.speed) % (z-a)
        wave = Interpolator(2*half).render(clip[a:z], np.arange(2*half), start,
                                          pad.speed, True, crossfade=width)
        wave *= level / 100
        # Soften only the two outer cuts, never the seam being auditioned.
        fade = min(half//3, rate//500)
        if fade:
            ramp = np.linspace(0, 1, fade)
            wave[:fade] *= ramp
            wave[-fade:] *= ramp[::-1]
        with bank.lock:
            if (clip is not bank.audio.clips[slot] or bank.version != version
                    or bank.target == slot or bank.loop_bounds(slot) != (a, z)):
                raise ValueError('Sample changed. Try again.')
            self.audio = wave
            bank.start_preview(wave)

    def stop(self, bank):
        audio, self.audio = self.audio, None
        return audio is not None and bank.stop_preview(audio)


class Editor:
    def __init__(self):
        self.join = JoinPreview()
        self.preview = None
        self.zoom = 1
        self.columns = WIDTH
        self.snap = False
        self.speed = 1
        self.scroll = False
        self.locked = None
        self.help = False

    def key(self, c, key):
        b = c.bank
        i = b.sound_slot(c.selected) if self.locked is None else b.trim_slot
        if not b.lengths[i] and key != 't':
            return
        if key in ('p', ' ', 's', 'i', '[', ']'):
            stopped = self.join.stop(b)
            if stopped and key == 's':
                return
        if key in ('+', '=', '-', 'a', 'u', '0', chr(8), chr(127),
                   curses.KEY_UP, curses.KEY_DOWN, curses.KEY_LEFT, curses.KEY_RIGHT):
            b.trim_flash = None
        if key in ('+', '=', '-'):
            # Keep zoom steps reversible, down to one source frame per column.
            maximum = waveform.zoom_limit(b.lengths[i], self.columns)
            zoom = min(self.zoom, maximum)
            self.zoom = min(maximum, zoom*2) if key != '-' else max(1, zoom//2)
            b.trim_zoom = self.zoom
        elif key == 'a':
            self.scroll = not self.scroll
        elif key == 'n':
            self.snap = not self.snap
        elif key == 'f':
            self.speed = {1: .1, .1: 5, 5: 1}[self.speed]
        elif key == 'h':
            self.help = not self.help
        elif key == 't':
            self.locked = i if self.locked is None else None
            b.trim_lock = self.locked
            b.follow_trim = self.locked is None
            if self.locked is None:
                c.selected = pad_number(i)
        elif key == 'u':
            b.undo_trim(i)
        elif key == 'b':
            b.pin_loop(i, clear=bool(b.pads[i].loop_end))
        elif key in ('[', ']', 'i'):
            b.audition(i, {'[':'start', ']':'end', 'i':'original'}[key])
        elif key in ('p', ' '):
            b.preview(i)
        elif key in ('l', 's'):
            prior = c.private_slot
            c.private_slot = i
            try:
                c.command(key)
            finally:
                c.private_slot = prior
        elif key in ('0', chr(8), chr(127)):
            b.trim(i, preview=True)
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            c.trim_edge = int(key == curses.KEY_DOWN)
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT, ',', '.'):
            n = b.lengths[i]
            if not n or i == b.target:
                return
            a, end = b.bounds(i)
            coarse = key not in (',', '.')
            delta = trim_step(n, zoom=self.zoom, speed=self.speed, fine=not coarse)
            delta *= -1 if key in (curses.KEY_LEFT, ',') else 1
            edge = c.trim_edge
            low, high = (a+1, n) if edge else (0, end-1)
            old = (a, end)[edge]
            frame = min(high, max(low, old+delta))
            if self.snap and coarse and low < frame < high:
                frame = snap(b.audio[i, :n], frame, max(low, old+1) if delta > 0 else low,
                             min(high, old-1) if delta < 0 else high)
            error = b.trim(i, ('trim_start','trim_end')[edge], frame, preview=True)
            if not error and not coarse:
                b.trim_flash = (i, time.monotonic()+3, True)

    def draw(self, line, c, columns=WIDTH+3, height=15):
        b = c.bank
        width = self.columns = max(1, min(WIDTH, columns-3))
        if self.help:
            for y, text in enumerate((
                    'Clip editor / H to return',
                    'Up/down marker    Left/right move    , . frame + detail',
                    '+/- zoom   A follow playhead   F step   N snap to zero',
                    '[ start preview   ] end preview   I full clip   P play',
                    'J seam only at pitch, with crossfade. Skips Sync rests.',
                    'S/E trim   [ ] pinned loop   | playhead',
                    'Move Start to play through. End plays the last 250 ms.',
                    'Manual [ ] and I previews stop the slot loop.',
                    'L loop    B pin/unpin loop to current markers',
                    'U undo trim    Backspace reset    T lock this clip',
                    f"Fine CC {b.mapping['fine_start']}/{b.mapping['fine_end']} start/end   1 forward   127 back",
                    'E pad editor    S stop    Enter Back')):
                line(y, 0, text)
            return
        with b.lock:
            i = b.sound_slot(c.selected) if self.locked is None else b.trim_slot
            n = b.lengths[i] if b.target != i else 0
            start, end = b.bounds(i)
            pad = b.pads[i]
            pos = int(b.display_position(i))
            if n and b.starts[i] is not None and b.clock >= b.starts[i] and pos == n:
                a, z = b.loop_bounds(i)
                phase = int(((b.clock-b.starts[i]) % b.period(b.duration(i, z-a))) * pad.speed * b.variation[i])
                if phase < z-a:
                    pos = a + phase
            if pos == n:
                pos = next((b.key_bounds(i)[0]+int(v[1]) for v in b.voices.values() if v[0] == i), n)
            source = b.last_source.removeprefix('port:').split('/')[-1]
            edge = c.trim_edge
            fine = waveform.fine_active(b, i, edge, time.monotonic())
            center = pos if self.scroll and pos < n and not fine else (start,end-1)[edge]
            window = waveform.marker_window(n, width, center, self.zoom, fine=fine)
            clip = b.audio.clips[i] if n else None
        first, span = window.first, window.span
        if columns < 55 or height < 11:
            active = ('Start', 'End')[edge]
            line(0, 0, f'{sound_label(i)} {active} {(start,end)[edge]}fr {window.label}', curses.A_BOLD)
        else:
            line(0, 0, f'Clip {sound_label(i)}  {pad.name[:12]}  {pad.mode}  {window.label}  ' +
                 ('LOCK' if self.locked is not None else 'FOLLOW') + '  H help', curses.A_BOLD)
        if not n:
            line(3, 0, 'ERROR 404 SAMPLE NOT FOUND   Enter Back')
            return
        timing = b.loop_label(i)
        if window.zoomed:
            extent = f'{first}-{window.stop-1}fr'
            size = max(2, min(22, columns-len(extent)-5))
            detail = '1 frame' if fine else f'Step {self.speed}% / zoom'
            if self.snap:
                detail += '  Snap'
            line(1, 0, f'[{window.locator(size)}] {extent}  {detail}')
        else:
            line(1, 0, (timing + '   ' if timing else '') + f'Step {self.speed}% / zoom   Snap {"on" if self.snap else "off"}   ' +
                 ('Scroll  ' if self.scroll else '') + source[:16])
        self.preview = waveform.preview(clip, first, first+span, width, 3,
                                        bounds=(start, end), cache=self.preview)
        heights = self.preview.bars
        left = max(0, (start-first)*width//span)
        right = min(width, ((end-first)*width+span-1)//span)
        cursor = window.column(pos, width)
        for row in range(-2, 3):
            wave = ''.join('#' if h > abs(row) else '-' if not row else ' ' for h in heights)
            line(row+5, 2, wave, curses.A_DIM)
            if right > left:
                line(row+5, left+2, wave[left:right], curses.A_REVERSE | c.colors.get('READY', 0))
            if cursor >= 0:
                line(row+5, 2+cursor, '|', curses.A_BOLD | c.colors.get('PLAY', 0))
        # Separate marker rows keep the trim, pinned loop and cursor visible
        # even when all three occupy the same waveform column.
        def marks(y, frames, symbols, color, selected=None):
            order = (1, 0) if selected == 0 else (0, 1)
            for edge in order:
                frame = frames[edge] - edge  # end is exclusive
                column = window.column(frame, width)
                if column >= 0:
                    x = 2 + column
                    style = curses.A_BOLD | c.colors.get(color, 0)
                    line(y, x, symbols[edge], style | (curses.A_REVERSE if edge == selected else 0))

        marks(2, (start, end), 'SE', 'accent', c.trim_edge)
        if pad.loop_end:
            marks(8, (pad.loop_start, pad.loop_end), '[]', 'LOOP')
        if height < 11:
            if height > 9 or (height == 9 and not pad.loop_end):
                line(height-1, 0, ',. Frame  +/- Zoom  H Help')
            return
        for j, (name, frame, cc) in enumerate((('Start',start,'trim_start'), ('End',end,'trim_end'))):
            line(9+j, 0, f'{name:5} {frame:9} fr {frame*1000/b.sample_rate:9.2f} ms  {100*frame/n:5.1f}%  CC {b.mapping[cc]}',
                 curses.A_REVERSE if j == c.trim_edge else 0)
        loop = f'Loop {pad.loop_start}-{pad.loop_end}' if pad.loop_end else 'B pin loop'
        line(11, 0, f'Length {(end-start)/b.sample_rate:.5f}s   {loop}  XF {pad.crossfade}ms')
        line(12, 0, 'Up/down marker  Left/right move  , . frame  +/- zoom')
        line(13, 0, 'P play  S stop  J seam only  L loop  [ ] edges  U undo  T lock')
        line(14, 0, c.notice if c.until > time.monotonic() else 'Tab settings  N snap  I full  Backspace reset  Enter Back')
