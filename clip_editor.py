"""Waveform view with bounded sampling. Audio markers use source frames."""
import curses
import time
import numpy as np
from live_controls import trim_step


def snap(audio, frame, low, high, radius=256):
    left, right = max(1, low, frame-radius), min(len(audio)-1, high, frame+radius)
    if left > right:
        return frame
    before, after = audio[left-1:right], audio[left:right+1]
    crossings = np.flatnonzero(((before < 0) != (after < 0)) | (after == 0)) + left
    return int(crossings[np.argmin(abs(crossings-frame))]) if crossings.size else frame


WIDTH = 52


class Editor:
    def __init__(self):
        self.zoom = 1
        self.snap = False
        self.speed = 1
        self.scroll = False
        self.locked = None
        self.help = False

    def key(self, c, key):
        b = c.bank
        i = c.selected if self.locked is None else b.trim_slot
        if not b.lengths[i] and key != 't':
            return
        if key in ('+', '=', '-'):
            # Keep zoom steps reversible, down to one source frame per column.
            maximum = 1 << ((max(1, b.lengths[i])-1)//WIDTH).bit_length()
            self.zoom = min(maximum, self.zoom*2) if key != '-' else max(1, self.zoom//2)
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
                c.selected = i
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
            b.trim(i)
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
            b.trim(i, ('trim_start','trim_end')[edge], frame)

    def draw(self, line, c):
        b, width = c.bank, WIDTH
        if self.help:
            for y, text in enumerate((
                    'Clip editor / H to return',
                    'Up/down marker    Left/right move    , . one frame',
                    '+/- zoom   A follow playhead   F step   N snap to zero',
                    '[ start preview   ] end preview   I full clip   P play',
                    'Edge and full previews stop the slot loop.',
                    'L loop    B pin/unpin loop to current markers',
                    'U undo trim    Backspace reset    T lock this clip',
                    f"Fine CC {b.mapping['fine_start']}/{b.mapping['fine_end']} start/end   1 forward   127 back",
                    'E sample settings    S stop    Enter Back')):
                line(y, 0, text)
            return
        with b.lock:
            i = c.selected if self.locked is None else b.trim_slot
            n = b.lengths[i] if b.target != i else 0
            start, end = b.bounds(i)
            pad = b.pads[i]
            pos = int(b.positions[i])
            if n and b.starts[i] is not None and b.clock >= b.starts[i] and pos == n:
                a, z = b.loop_bounds(i)
                phase = int(((b.clock-b.starts[i]) % b.period(b.duration(i, z-a))) * pad.speed)
                if phase < z-a:
                    pos = a + phase
            if pos == n:
                pos = next((start+int(v[1]) for v in b.voices.values() if v[0] == i), n)
            source = b.last_source.removeprefix('port:').split('/')[-1]
            if n:
                span = min(n, max(width, n//self.zoom))
                center = pos if self.scroll and pos < n else (start,end-1)[c.trim_edge]
                first = min(n-span, max(0, center-span//2))
                count = min(span, width*128)
                data = b.audio[i, np.linspace(first, first+span-1, count, dtype=np.intp)]
        line(0, 0, f'Clip {i+1:02}  {pad.name[:12]}  {pad.mode}  {self.zoom}x  ' +
             ('LOCK' if self.locked is not None else 'FOLLOW') + '  H help', curses.A_BOLD)
        if not n:
            line(3, 0, 'ERROR 404 SAMPLE NOT FOUND   Enter Back')
            return
        line(1, 0, f'Step {self.speed}% / zoom   Snap {"on" if self.snap else "off"}   ' +
             ('Scroll  ' if self.scroll else '') + source[:16])
        peaks = np.zeros(width, dtype=np.int32)
        np.maximum.at(peaks, np.arange(count)*width//count, np.abs(data.astype(np.int32)))
        heights = np.ceil(peaks * 3 / max(1, int(peaks.max())))
        left = max(0, (start-first)*width//span)
        right = min(width, ((end-first)*width+span-1)//span)
        for row in range(-3, 4):
            wave = ''.join('#' if h > abs(row) else '-' if not row else ' ' for h in heights)
            line(row+5, 2, wave, curses.A_DIM)
            if right > left:
                line(row+5, left+2, wave[left:right], curses.A_REVERSE | c.colors.get('READY', 0))
            if first <= pos < first+span:
                line(row+5, 2+(pos-first)*width//span, '|', curses.A_BOLD | c.colors.get('PLAY', 0))
        for j, (name, frame, cc) in enumerate((('Start',start,'trim_start'), ('End',end,'trim_end'))):
            line(9+j, 0, f'{name:5} {frame:9} fr {frame*1000/b.sample_rate:9.2f} ms  {100*frame/n:5.1f}%  CC {b.mapping[cc]}',
                 curses.A_REVERSE if j == c.trim_edge else 0)
        loop = f'Loop {pad.loop_start}-{pad.loop_end}' if pad.loop_end else 'B pin loop'
        line(11, 0, f'Length {(end-start)/b.sample_rate:.5f}s   {loop}')
        line(12, 0, 'Up/down marker  Left/right move  , . frame  +/- zoom')
        line(13, 0, 'P replay  S stop  L loop  [ ] edges  U undo  T lock')
        line(14, 0, c.notice if c.until > time.monotonic() else 'Tab settings  N snap  I full  Backspace reset  Enter Back')
