"""Device selection and optional Pi peripherals. Hardware imports are lazy."""
from pathlib import Path
import re
import threading
import time
import audio_settings as settings
import speaker_boot
from pirate_speaker import output_stream


def model():
    path = Path('/proc/device-tree/model')
    return path.read_text().strip('\0\n') if path.exists() else 'Generic computer'


def bluetooth_profile(board):
    if 'Zero 2 W' in board or 'Zero W' in board:
        return 'onboard LE', 12
    if any(x in board for x in ('Pi 3', 'Pi 4', 'Pi 5', 'Pi 400', 'Pi 500')):
        return 'onboard LE', 8
    return 'check adapter or use USB LE', 10


def speaker_output(devices, profile):
    """Match one native stereo PCM, even if a USB card changed its index."""
    pattern = speaker_boot.PATTERNS[profile]
    name = speaker_boot.LABEL[profile]
    matches = [i for i, d in enumerate(devices) if d['max_output_channels'] >= 2
               and re.search(r'\(hw:\d+,\d+\)', d['name']) and pattern.search(d['name'])]
    if len(matches) != 1:
        raise ValueError(f'{name} unavailable or ambiguous. Check aplay -l and run sampi-audio {profile} '
                         f'or bash setup-pi.sh --{profile}.')
    return matches[0]


def select(sd, direction, requested, profile):
    if requested is not None:
        return requested
    key = f'max_{direction}_channels'
    saved = settings.read(direction, '')
    if direction == 'output' and settings.uses_speaker(profile, saved):
        try:
            return speaker_output(sd.query_devices(), profile)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    if not saved and (profile not in ('usb', 'i2s') or
                      (profile == 'i2s' and direction == 'input')):
        if profile == 'auto':
            last = settings.read('working-' + direction, '')
            if last:
                found = [i for i, d in enumerate(sd.query_devices())
                         if d[key] and settings.device_name(d['name']) == settings.device_name(last)]
                if len(found) == 1:
                    return found[0]
        if profile == 'auto' and sd.default.device[int(direction == 'output')] == -1:
            devices = sd.query_devices()
            available = [i for i, d in enumerate(devices) if d[key]]
            if len(available) == 1:
                return available[0]
            for word in ('hifiberry', 'max98357a', 'usb', 'sampihdmi', 'vc4-hdmi'):
                matches = [i for i in available if word in devices[i]['name'].lower()]
                if len(matches) == 1:
                    return matches[0]
                if matches:
                    break
        return None

    names = {i: d['name'] for i, d in enumerate(sd.query_devices()) if d[key]}
    if saved:
        candidates = [i for i, name in names.items() if name == saved]
        if not candidates:
            candidates = [i for i, name in names.items()
                          if settings.device_name(name) == settings.device_name(saved)]
    else:
        words = ('usb',) if profile == 'usb' else (
            'hifiberry', 'max98357a', 'googlevoicehat', 'i2s', 'pcm510', 'iqaudio', 'justboom')
        candidates = [i for i, name in names.items()
                      if any(word in name.casefold() for word in words)]
    if len(candidates) != 1:
        if saved and direction == 'output':
            raise SystemExit(f'Waiting for one match for {saved}. Check Audio > Output > Audio output.')
        raise SystemExit(f'No unique {direction} device. Run sampi-config --setup to reselect it or use sampi --devices and --{direction}.')
    return candidates[0]


def devices(sd):
    print(model())
    options = sd.query_devices()
    for direction in ('input','output'):
        valid = {str(i):d['name'] for i,d in enumerate(options) if d[f'max_{direction}_channels']}
        print(f'{direction.upper()}   0-based device number or D for default')
        for i, name in valid.items():
            print(f'  {i}  {name}')
        while True:
            choice = input(f'{direction} (Enter keeps current): ').strip()
            if not choice:
                break
            if choice.lower() == 'd' or choice in valid:
                settings.save(direction, valid.get(choice,''))
                break


def probe(sd, args, block):
    """Time the real callback path with silent output and discarded input."""
    from bank import Bank
    warnings = [0, 0]
    calls = [0,0]
    durations = [[], []]
    b = Bank(args.rate, block, args.rate)
    from performance import stress
    stress(b, getattr(args, 'voices', 8))

    def capture(data, frames, timing, status):
        start = time.perf_counter()
        calls[0] += 1
        if status and calls[0] > 3:
            warnings[0] += 1
        b.capture(data, args.in_channels)
        if not b.recording:
            # Keep the test output silent. Never play or save captured input.
            b.record(0)

        if calls[0] > 3 and frames:
            durations[0].append((time.perf_counter()-start)*args.rate/frames)

    def render(data, frames, timing, status):
        start = time.perf_counter()
        calls[1] += 1
        if status and calls[1] > 3:
            warnings[1] += 1
        b.render(data, args.out_channels)
        if calls[1] > 3 and frames:
            durations[1].append((time.perf_counter()-start)*args.rate/frames)

    opts = dict(samplerate=args.rate, dtype='int16', blocksize=block, latency='low')
    with output_stream(sd,device=args.output,channels=args.out_channels,callback=render,**opts) as out, \
         sd.RawInputStream(device=args.input,channels=args.in_channels,callback=capture,**opts) as mic:
        time.sleep(2)
        latency = (mic.latency+out.latency)*1000
        load = mic.cpu_load + out.cpu_load
        active = mic.active and out.active
    # Compare each callback to its actual frame count. A low final cpu_load
    # reading alone can conceal regular deadline misses.
    if min(map(len, durations)) < 8:
        print(f'{block} frames: too few callbacks')
        return False, latency
    p99 = max(sorted(row)[(99*len(row)-1)//100] for row in durations)
    ok = active and not any(warnings) and load < .70 and p99 < .85
    print(f'{block} frames: reported I/O {latency:.2f} ms, load {load:.0%}, '
          f'p99 deadline use {p99:.0%}, warnings {sum(warnings)}')
    return ok, latency


def optimize(sd, args):
    results = []
    for n in (64,128,256,512,1024):
        try:
            ok, ms = probe(sd, args, n)
            if ok:
                results.append((ms,n))
        except (sd.PortAudioError, ValueError) as error:
            print(n, error)
    if not results:
        raise SystemExit('No stable block found. Existing setting unchanged.')
    block = min(results)[1]
    settings.save('block', block)
    print('Saved block size', block)
    if getattr(args, 'effective_profile', 'custom') != 'custom':
        print('Choose Custom in Performance to use this result instead of the profile buffer.')


def measure(sd, args):
    """Cross-correlate a quiet, deterministic probe with a physical return."""
    import numpy as np
    rate = args.rate
    rng = np.random.default_rng(42)
    pulse = (rng.uniform(-1,1,rate//20)*1000).astype(np.int16)
    recorded = np.zeros(2*rate,dtype=np.int16)
    played = np.zeros_like(recorded)
    played[rate//2:rate//2+len(pulse)] = pulse
    streams = []
    cursors = [0,0]
    starts = [None,None]

    def callback(index, data, frames, timing, status):
        if status:
            streams.append(str(status))
        start = cursors[index]
        if starts[index] is None:
            starts[index] = time.monotonic()
        n = max(0,min(frames,len(played)-start))
        channels = args.out_channels if index else args.in_channels
        buf = np.frombuffer(data,dtype=np.int16).reshape(-1,channels)
        if index:
            buf.fill(0)
            buf[:n] = played[start:start+n,None]
        else:
            recorded[start:start+n] = buf[:n,0]
        cursors[index] += frames

    options = dict(samplerate=rate,blocksize=args.block,dtype='int16',latency='low')
    with sd.RawInputStream(device=args.input,channels=args.in_channels,callback=lambda *x:callback(0,*x),**options), \
         output_stream(sd,device=args.output,channels=args.out_channels,callback=lambda *x:callback(1,*x),**options):
        time.sleep(2.1)
    if min(cursors)<rate or streams:
        raise SystemExit('Stream was interrupted. Retry with a larger block.')
    offset = round((starts[1]-starts[0])*rate) + rate//2
    print(f'Estimated acoustic round trip: {estimate(recorded,pulse,offset,rate):.2f} ms')


def estimate(recorded,pulse,offset,rate):
    import numpy as np
    n = len(recorded)+len(pulse)
    corr = np.fft.irfft(np.fft.rfft(recorded,n)*np.fft.rfft(pulse[::-1],n),n)
    if offset < 0 or offset+rate > len(recorded):
        raise ValueError('Audio clocks do not align')
    start = offset+len(pulse)-1
    window = np.abs(corr[start:start+rate])
    peak = int(window.argmax())
    if window[peak] <= 9*np.std(window):
        raise ValueError('No reliable return. Check speaker, microphone and routing.')
    return peak*1000/rate


def crowpi_lcd():
    from RPLCD.i2c import CharLCD
    return CharLCD('MCP23008', 0x21, port=1, cols=16, rows=2,
                   auto_linebreaks=False, backlight_enabled=True)


def character_lines(lines, view):
    """One status character per pad in visual row order, then the active control."""
    if view.pads:
        row = [' '] * view.grid.size
        for slot, state in view.pads:
            if view.grid.piano:
                # The character LCD has one cell per sample, without gaps.
                index = slot
            else:
                y, x = view.grid.cell(slot)
                index = y * view.grid.cols + x
            row[index] = 'K' if view.is_key_pad(slot) else state
        top = ''.join(row)
        if len(top) > 16:
            # Follow the selected Piano pad on a 16-character LCD.
            first = max(0, view.selected - 15)
            top = top[first:first+16]
        if len(top) < 16:
            top = f'{view.selected+1:02} ' + top
    else:
        levels = [sum(bool(view.pixels[y*8+x]) for y in range(8)) for x in range(8)]
        top = view.mode[:6].upper() + ' ' + ''.join(chr(min(7,n)) if n else ' ' for n in levels)
    if lines[0].startswith('Sample #'):
        sample = lines[0].split()[1]
        width = 15 - len(sample)
        text = lines[1]
        if len(text) > width:
            text = text[:width-8] + '~' + text[-7:]
        return top, sample + ' ' + text
    label = lines[0].split(' ', 1)[-1]
    value = lines[1].split(' ', 1)[-1]
    return top, (label[:max(0, 15-len(value))] + ' ' + value)[-16:]


class LCD:
    def __init__(self, bank, gain, *, mirror=None, character=True):
        self.mirror = mirror
        self.screen = crowpi_lcd() if character else None
        self.bank, self.gain = bank, gain
        self.done = threading.Event()
        self.wake = threading.Event()
        if bank is not None:
            bank.lcd_wake = self.wake
        self.thread = threading.Thread(target=self.refresh,daemon=True)

    def lines(self, now):
        import trim_display
        from sound_layers import label
        b = self.bank
        menu = getattr(b, 'lcd_menu', None)
        if menu:
            display = menu.display
            if display:
                return display
        wave = trim_display.snapshot(b, now)
        if wave is not None:
            return trim_display.lcd_lines(wave)
        with b.lock:
            i = b.target if b.recording else b.edit_slot
            state = ('ARM' if b.armed else 'REC' if b.recording else 'LOOP' if b.looping[i]
                     else 'PLAY' if b.display_position(i) < b.lengths[i] else 'STOP')
            duration = b.lengths[i]/b.sample_rate
        return f'Sampi {label(i)} {state}', f'{duration:.1f}s Vol {self.gain.level}%'

    def refresh(self):
        # CGRAM slots 1..7 hold bottom-aligned waveform bars.
        for height in range(1, 8) if self.screen else ():
            self.screen.create_char(height, (0,)*(8-height) + (31,)*height)
        previous = (None, None)
        light_on = True
        import rgb_matrix
        while True:
            urgent = False
            if hasattr(self.bank, 'lcd_menu'):
                panel = getattr(self.bank, 'panel', None)
                fps = max(self.bank.lcd_fps, panel.options['oled_fps'] if panel and self.mirror else 1)
                urgent = self.wake.wait(1 / fps)
                if urgent:
                    self.wake.clear()
                if self.done.is_set():
                    break
            elif self.done.wait(1 / self.bank.lcd_fps):
                break
            now = time.monotonic()
            lines = self.lines(now)
            menu = getattr(self.bank, 'lcd_menu', None)
            view = None
            panel = getattr(self.bank,'panel',None)
            if panel:
                import panel_view
                view = panel_view.snapshot(panel,now)
            elif (getattr(self.bank, 'lcd_view', 'text') == 'matrix' and menu
                    and not menu.open and now >= menu.until):
                view = rgb_matrix.snapshot(self.bank, now)
            if self.mirror:
                try:
                    self.mirror(lines,view,self.bank.lcd_fps,urgent=urgent)
                except Exception as exc:
                    import sys
                    print(f'Display stopped: {exc}', file=sys.stderr)
                    self.mirror = None
            if not self.screen:
                continue
            if panel:
                if light_on != bool(view.light):
                    light_on = self.screen.backlight_enabled = bool(view.light)
                if not light_on:
                    lines = ('','')
                elif not (view.matrix and self.bank.lcd_view == 'text'):
                    lines = panel_view.compact(view,lines)
            elif view:
                lines = character_lines(lines, view)
            for row, line in enumerate(lines):
                if line == previous[row]:
                    continue
                self.screen.cursor_pos = (row, 0)
                text = line[:16].ljust(16)
                if any(ord(ch) < 8 for ch in text):
                    for ch in text:
                        self.screen.write(ord(ch))
                else:
                    self.screen.write_string(text)
            previous = lines

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self,*exc):
        self.done.set()
        self.wake.set()
        self.thread.join()
        if self.screen:
            self.screen.close(clear=True)
