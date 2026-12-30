"""Waveform shared by the two CrowPi2 display threads."""
from dataclasses import dataclass
from sound_layers import label as sound_label


@dataclass(frozen=True)
class Wave:
    slot: int
    edge: int
    frame: int
    start: int
    end: int
    peaks: tuple


def snapshot(bank, now, *, matrix=False):
    import waveform  # Pi setup reads the display options before NumPy is installed.
    with bank.lock:
        if bank.recording:
            return None
        editing = bank.follow_trim or bank.trim_lock is not None
        flash = bank.trim_flash
        if editing:
            i = bank.trim_slot
        elif flash and now < flash[1] and flash[0] == bank.trim_slot:
            i = flash[0]
        else:
            return None
        n = bank.lengths[i]
        if not n:
            return None
        start, end = bank.bounds(i)
        edge = bank.trim_edge
        frame = end if edge else start
        if editing:
            window = waveform.marker_window(n, 16, frame-edge, bank.trim_zoom,
                                            fine=waveform.fine_active(bank, i, edge, now))
            span = window.span
        else:
            span = min(n, 1024) if flash[2] else n
        if matrix:
            span = min(n, span * 4)
        first = min(n-span, max(0, frame-edge-span//2))
        source = bank.audio.clips[i]
        cache = bank.wave_cache.get(matrix)
    # Scan only on a new view. Never hold the audio lock while finding peaks.
    preview = waveform.preview(source, first, first+span, 16, 7,
                               bounds=(start, end), cache=cache)
    bank.wave_cache[matrix] = preview
    return Wave(i, edge, frame, (start-first)*16//span, (end-1-first)*16//span, preview.bars)


def lcd_lines(wave):
    label = 'END' if wave.edge else 'STA'
    bars = [chr(p) if p else ' ' for p in wave.peaks]
    for x, marker in ((wave.start, '['), (wave.end, ']')):
        if 0 <= x < 16:
            bars[x] = marker
    if wave.start == wave.end:
        bars[wave.start] = '|'
    return (f'{sound_label(wave.slot)} {label} {wave.frame:8}f', ''.join(bars))
