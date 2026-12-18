"""Waveform shared by the two CrowPi2 display threads."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Wave:
    slot: int
    edge: int
    frame: int
    start: int
    end: int
    peaks: tuple


def snapshot(bank, now, *, matrix=False):
    with bank.lock:
        if bank.recording:
            return None
        editing = bank.follow_trim or bank.trim_lock is not None
        flash = bank.trim_flash
        if editing:
            i = bank.terminal_slot if bank.trim_lock is None else bank.trim_slot
        elif flash and now < flash[1] and flash[0] == bank.control_slot:
            i = flash[0]
        else:
            return None
        n = bank.lengths[i]
        if not n:
            return None
        start, end = bank.bounds(i)
        edge = bank.trim_edge
        frame = end if edge else start
        span = min(n, max(16, n // bank.trim_zoom)) if editing else n
        if not editing and flash[2]:
            span = min(span, 1024)
        if matrix:
            span = min(n, span * 4)
        first = min(n-span, max(0, frame-edge-span//2))
        source = bank.audio.clips[i]
        cache = bank.wave_cache.get(matrix)
    # Scan only on a new view. Never hold the audio lock while finding peaks.
    if cache and cache[0] is source and cache[1:3] == (first, span):
        peaks = cache[3]
    else:
        peaks = []
        for x in range(16):
            a = first + x*span//16
            b = first + (x+1)*span//16
            part = source[a:max(a+1, b)]
            peaks.append(max(int(part.max()), -int(part.min())))
        scale = max(1, max(peaks))
        peaks = tuple((v*7 + scale-1)//scale for v in peaks)
        bank.wave_cache[matrix] = (source, first, span, peaks)
    return Wave(i, edge, frame, (start-first)*16//span, (end-1-first)*16//span, peaks)


def lcd_lines(wave):
    label = 'END' if wave.edge else 'STA'
    bars = [chr(p) if p else ' ' for p in wave.peaks]
    for x, marker in ((wave.start, '['), (wave.end, ']')):
        if 0 <= x < 16:
            bars[x] = marker
    if wave.start == wave.end:
        bars[wave.start] = '|'
    return (f'{wave.slot+1:02} {label} {wave.frame:8}f', ''.join(bars))
