"""User-side CrowPi2 matrix. Only the display thread waits for hardware."""
from dataclasses import dataclass
import math
import pad_layout
import trim_display
import socket
import sys
import threading
import time

SOCKET = '/run/sampi-rgb.sock'
MODES = ('pads', 'meter', 'progress', 'beat', 'sequencer')
BLACK, BLUE, GREEN = 0, 0x0040ff, 0x00ff28
PURPLE, RED, YELLOW, CYAN = 0xb000ff, 0xff0000, 0xffb000, 0x00ffff


COLORS = {'Off': BLACK, 'Blue': BLUE, 'Green': GREEN, 'Purple': PURPLE,
          'Red': RED, 'Yellow': YELLOW, 'Cyan': CYAN, 'White': 0xffffff,
          'Orange': 0xff5000, 'Pink': 0xff0080, 'Mint': 0x00ff88}
STATES = {'empty': 'Off', 'loaded': 'Blue', 'playing': 'Green', 'loop': 'Purple',
          'queued': 'Cyan', 'selected': 'Default', 'muted': 'Orange', 'solo': 'White',
          'armed': 'Yellow', 'recording': 'Red'}


def dim(color):
    # Leave headroom for selection without exceeding the user's brightness.
    return sum((((color >> shift) & 255)*85//100) << shift for shift in (0, 8, 16))


def palette(values):
    return {key[6:]: COLORS[name] for key, name in values.items()
            if key.startswith('color_') and name != 'Default'}


def layout(rotation, zigzag):
    indices = []
    for i in range(64):
        y, x = divmod(i, 8)
        for _ in range(rotation // 90):
            x, y = 7-y, x
        indices.append(8*y + (7-x if zigzag and y%2 else x))
    return indices


def packet(pixels, order, brightness):
    frame = bytearray(193)
    frame[0] = brightness
    for i, index in enumerate(order):
        pos = 1 + 3*index
        frame[pos:pos+3] = pixels[i].to_bytes(3, 'big')
    return frame


def waveform(wave):
    pixels = [BLACK]*64
    for x in range(8):
        height = min(6, max(wave.peaks[x*2:x*2+2]))
        color = CYAN if x*2 <= wave.end and x*2+1 >= wave.start else 0x101028
        for y in range(7-height, 7):
            pixels[y*8+x] = color
    for edge, col, row, color in ((0, wave.start, 0, GREEN), (1, wave.end, 7, RED)):
        if 0 <= col < 16:
            x = col//2
            pixels[row*8+x] = color
            if edge == wave.edge:
                pixels[(1 if edge == 0 else 6)*8+x] = 0xffffff
    return pixels


@dataclass(frozen=True)
class Display:
    pixels: tuple
    brightness: int
    mode: str
    pads: tuple = ()
    selected: int = -1
    grid: object = None
    accent: int | None = None
    key_slot: int | None = None
    names: tuple = ()
    key_note: str = ''
    layer_slot: int | None = None
    sides: tuple = ()

    def is_key_pad(self, slot):
        return slot == self.key_slot or slot == self.layer_slot


def draw(bank, now):
    view = snapshot(bank, now, leds=True)
    return list(view.pixels), view.brightness


def snapshot(bank, now, *, leds=False):
    """Logical display before any physical LED rotation or wiring corrections."""
    if leds and (power := getattr(bank, 'power_notice', None)):
        if power.seconds:
            digit = {3: (7,1,7,1,7), 2: (7,1,7,4,7), 1: (2,6,2,2,7)}[power.seconds]
            pixels = [YELLOW if 1 <= y <= 5 and 2 <= x <= 4 and digit[y-1] & (1 << (4-x))
                      else BLACK for y in range(8) for x in range(8)]
            pixels[56:64] = [YELLOW]*round(8*power.seconds/3) + [BLACK]*(8-round(8*power.seconds/3))
        else:
            ink = RED if power.detail == 'Pi stays on' else GREEN if power.title == 'Project saved' else CYAN
            pixels = [ink if x in (0,7) or y in (0,7) else BLACK for y in range(8) for x in range(8)]
        return Display(tuple(pixels), bank.rgb_brightness, 'power')
    status = getattr(bank, 'hardware_status', None)
    stage = status.stage if status else None
    if stage:
        lit = 16 * stage[0]
        return Display(tuple([0x00aa66]*lit + [0]* (64-lit)), bank.rgb_brightness, 'startup')
    wave = trim_display.snapshot(bank, now, matrix=True)
    if wave is not None:
        return Display(tuple(waveform(wave)), bank.rgb_brightness, 'trim')
    with bank.lock:
        selected = bank.grid_slot
        key_slot, layer_slot = bank.key_slot, bank._legacy_layer
        note = '' if leds else bank.key_note
        names = tuple(bank.pads[bank.display_sound(i)].name if bank.pad_ready(i) else ''
                      for i in range(bank.slot_count)) if not leds else ()
        grid = pad_layout.grid(bank)
        colors = bank.pad_colors
        muted, solo = bank.mute.copy(), bank.solo.copy()
        mode, brightness = bank.rgb_mode, bank.rgb_brightness
        if grid.pitched and mode != 4:
            # Only the keys use note indices. Sequencer hits use the real pad.
            selected, sounding = grid.sounding(bank)
            key_slot, layer_slot, muted, solo = None, None, (), ()
        seq = bank.seq
        if mode == 4:
            _, first, bar = seq.display_window()
            steps = [(bool(row), selected in row) for row in bar]
            cursor = seq.step-first if seq.running else -1
        target, armed = bank.target, bank.armed
        lengths, pos = bank.lengths[:], bank.positions[:]
        loops, starts = bank.looping[:], bank.starts[:]
        launches = frozenset(seq.launches)
        voices = {v[0] for v in bank.voices.values()}
        voices.update(seq.voices)
        voices.update(seq.keys)
        if bank.cut_preview is not None:
            voices.add(bank.cut_preview.slot)
        sides = []
        if bank.has_b:
            from sound_layers import B_OFFSET, pad_number
            voices = {pad_number(i) for i in voices}
            for i in range(bank.slot_count):
                j = i + B_OFFSET
                # Capture occupancy before a B-only sound becomes the pad's
                # display sound. A pitched key represents a note, not a pad.
                if not leds and not grid.pitched:
                    sides.append(('A' if lengths[i] else '') + ('B' if lengths[j] else ''))
                if pos[j] < lengths[j]:
                    voices.add(i)
                if not lengths[i] and target != i:
                    lengths[i], pos[i] = lengths[j], pos[j]
                if loops[j] and (not loops[i] or starts[j] is None or starts[j] <= bank.clock):
                    loops[i], starts[i] = True, starts[j]
        peak, clock, cycle = bank.peak, bank.clock, bank.cycle
        rate, tempo, capacity = bank.sample_rate, bank.tempo, bank.audio.shape[1]
    pixels = [BLACK]*64
    pads = []
    kind = MODES[mode]
    # Override only this frame so mode changes during a take survive release.
    if mode == 1 or target is not None:
        kind = 'meter' if target is None else 'armed' if armed else 'recording'
        bars = max(0, min(8, math.ceil(8 + 20*math.log10(max(1, peak)/32768)/6)))
        for row in range(bars):
            color = RED if row == 7 else YELLOW if row >= 5 else GREEN
            pixels[(7-row)*8:(8-row)*8] = [color]*8
        if target is not None:
            pixels[0] = colors.get('armed', YELLOW) if armed else colors.get('recording', RED)
            if mode == 2 and not armed:
                rows = math.ceil(8 * lengths[target] / capacity)
                for row in range(8):
                    pixels[63 - 8*row] = colors.get('recording', RED) if row < rows else BLACK
    elif mode == 4:
        for step, (used, hit) in enumerate(steps):
            color = GREEN if hit else BLUE if used else BLACK
            if step == cursor:
                color = YELLOW if hit else CYAN
            for index in pad_layout.pixels(step):
                pixels[index] = color
    elif mode == 3 and (cycle or tempo):
        phase = clock % cycle / cycle if cycle else (now * tempo / 60) % 1
        for y in range(8):
            pixels[8*y + int(phase*8)] = CYAN if phase < .125 else PURPLE
    else:
        kind = 'pads'
        for i in grid.slots(selected):
            if grid.pitched:
                state = '>' if i in sounding else '+'
                color = colors.get('playing', GREEN) if i in sounding else colors.get('loaded', BLUE)
            elif i in launches:
                state = 'Q'
                color = colors.get('queued', CYAN)
                if int(now*4) % 2:
                    color = (color >> 1) & 0x7f7f7f
            elif loops[i]:
                queued = starts[i] is not None and starts[i] > clock
                state = 'Q' if queued else 'L'
                color = colors.get('queued', CYAN) if queued else colors.get('loop', PURPLE)
            elif pos[i] < lengths[i] or i in voices:
                state = '>'
                color = colors.get('playing', GREEN)
            elif lengths[i]:
                state = '+'
                color = colors.get(f'pad_{i+1}', colors.get('loaded', BLUE))
            else:
                state = '-'
                color = colors.get('empty', BLACK)
            highlight = colors.get('selected')
            if leds and highlight != BLACK:
                if i == selected:
                    color = color or 0x303030
                else:
                    color = dim(color)
            points = grid.leds(i)
            fill = (color >> 2) & 0x3f3f3f if solo and i not in muted and i not in solo else color
            for point in points:
                pixels[point] = fill
            if i in muted:
                pixels[points[-1]] = colors.get('muted', 0xff5000)
            elif i in solo:
                pixels[points[-1]] = colors.get('solo', 0xffffff)
            if leds and i == selected and highlight and (len(points) > 1 or i not in muted and i not in solo):
                pixels[points[1] if len(points) > 1 else points[0]] = highlight
            if leds and i in (key_slot, layer_slot) and len(points) > 1:
                # Leave selection and mute/solo markers intact.
                pixels[points[-2]] = 0xffffff if color != 0xffffff else 0x00ffff
            pads.append((i, 'M' if i in muted else 'S' if i in solo else state))
    return Display(tuple(pixels), brightness, kind, tuple(pads), selected, grid,
                   colors.get('selected'), key_slot, names, note, layer_slot, tuple(sides))


def connect():
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.settimeout(3)
        sock.connect(SOCKET)
        if sock.recv(1) != b'R':
            raise OSError('RGB writer failed to start or is busy')
        return sock
    except BaseException:
        sock.close()
        raise


def send(sock, frame):
    sock.sendall(frame)
    if sock.recv(1) != b'K':
        raise OSError('RGB writer disconnected')


class Matrix:
    def __init__(self, bank, rotation, zigzag):
        self.bank = bank
        self.order = layout(rotation, zigzag)
        self.done = threading.Event()
        self.wake = bank.rgb_wake = threading.Event()
        self.thread = threading.Thread(target=self.refresh, daemon=True, name='Sampi RGB')

    def __enter__(self):
        self.thread.start()
        return self

    def refresh(self):
        while not self.done.is_set():
            try:
                with connect() as sock:
                    self.bank.rgb_status = 'connected'
                    last = None
                    sent = 0
                    while not self.done.is_set():
                        pixels, brightness = draw(self.bank, time.monotonic())
                        now = time.monotonic()
                        # Keep the writer's three-second socket timeout alive.
                        if last != (pixels, brightness) or now-sent >= 1:
                            send(sock, packet(pixels, self.order, brightness))
                            last, sent = (pixels, brightness), now
                        fps = self.bank.rgb_fps
                        if self.bank.rgb_mode == 0 and not self.bank.recording:
                            fps = min(fps, 10)
                        if self.wake.wait(1/fps):
                            self.wake.clear()
            except OSError as exc:
                if self.bank.rgb_status != 'offline':
                    print(f'RGB offline: {exc}. Check sampi-rgb-test.', file=sys.stderr)
                self.bank.rgb_status = 'offline'
                self.done.wait(3)

    def __exit__(self, *exc):
        self.done.set()
        self.wake.set()
        self.thread.join(timeout=3.5)


if __name__ == '__main__':
    import preferences
    values = preferences.load()
    order = layout(values['rgb_rotation'], values['rgb_zigzag'])
    try:
        with connect() as sock:
            for index in range(16):
                print('Slot', index+1, flush=True)
                pixels = [BLUE]*64
                for pixel in pad_layout.pixels(index):
                    pixels[pixel] = GREEN
                send(sock, packet(pixels, order, values['rgb_brightness'] or 10))
                time.sleep(.35)
    except OSError as exc:
        sys.exit(f'RGB test failed: {exc}. Close Sampi and run bash install-rgb.sh if needed.')
