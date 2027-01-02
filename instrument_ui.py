"""Instrument selection and controls. No sampler bank or recording session."""
from concurrent.futures import ThreadPoolExecutor
import curses
import sys
import time
from types import SimpleNamespace

import audio_settings as settings
import calculator
from instrument_sets import EXTENSION, load
from midi_settings import note_name
from pad_layout import AUTO_NOTE, PIANO_KEYS


def title(path):
    name = path.name.removesuffix(EXTENSION)
    return ''.join(c for c in name if c.isprintable())


def prepare(path, cancelled, middle):
    preset = load(path, cancelled, middle)
    if preset.preload(cancelled):
        return preset


class Programs:
    """A single background loader. Continue playing the last good set until ready."""
    def __init__(self, engine, paths, index, middle=4):
        self.middle = middle
        self.engine, self.paths = engine, paths
        self.index = self.cursor = index
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Instrument loader')
        self.task = None
        self.message = ' · '.join(engine.instrument.warnings)
        self.generation = 0

    def close(self):
        self.generation += 1
        self.worker.shutdown(wait=False, cancel_futures=True)

    def select(self, index):
        if not 0 <= index < len(self.paths):
            self.message = f'No program {index+1}'
            return
        if index == self.cursor and (self.task or index == self.index):
            return
        self.generation += 1
        generation = self.generation
        if self.task:
            self.task.cancel()
            self.task = None
        self.cursor = index
        if index == self.index:
            self.message = ''
            return
        path = self.paths[index]
        self.message = 'Loading ' + title(path)
        self.task = self.worker.submit(prepare, path, lambda: self.generation != generation,
                                       self.middle)

    def poll(self):
        # Release memory here instead of deallocating megabytes on the audio thread.
        while self.engine.retired:
            self.engine.retired.popleft().attacks.clear()
        if self.engine.programs:
            self.select(self.engine.programs.popleft())
        if self.task and self.task.done():
            task, self.task = self.task, None
            try:
                preset = task.result()
                self.engine.switch(preset)
                self.index = self.cursor
                self.message = ' · '.join(preset.warnings)
            except (OSError, ValueError) as error:
                # Keep the cursor here so Next can pass a bad program.
                self.message = str(error)


class Keyboards:
    """Use Sampi's existing evdev discovery, grabs and per-device mappings."""
    pad_ab = False
    piano_active = True
    calculator = True
    mode = monitor = False
    nav_options = {}
    menu = SimpleNamespace(open=False)

    def __init__(self, player, saved):
        import keyboard_maps
        self.player = player
        self.bank = self  # Hub's controller state, independent of sampler.Bank.
        self.keymap = keyboard_maps.shared_keys(saved)
        self.auto = calculator.piano_shortcuts(self.keymap)
        self.keyboard_maps = saved['keyboard_maps']
        self.isolate_mapped_keys = saved['isolate_mapped_keys']
        self.held = {}

    def start(self, stack, saved, headless):
        from controllers import Hub
        from local_hid import Discovery
        self.headless = headless
        device = saved['keypad_device']
        extras = saved['extra_pads']
        bt = saved['bluetooth_enabled']
        if not bt:
            if calculator.bluetooth_id(device):
                device = ''
            extras = [p for p in extras if not calculator.bluetooth_id(p['path'])]
        if saved['all_keyboards']:
            reserved = [device] + [p['path'] for p in extras if p['enabled']]
            self.hid_discovery = Discovery(reserved, bt, gamepads=False).start(stack)
        hub = Hub(self, device, bool(device and saved['exclusive_numpad']), extras)
        stack.callback(hub.close)
        return hub

    def disconnect(self, source):
        for key in tuple(self.held):
            if key[0] == source:
                del self.held[key]
        self.player.engine.disconnect(source)

    def dispatch(self, key, config, source):
        if isinstance(key, calculator.KeyUp):
            note = self.held.pop((source, key.key), None)
            if note is not None:
                self.player.engine.note(source, 0, note, 0)
            return
        if (source, key) in self.held:
            return
        profile = config['keys']
        action = (profile or self.keymap).get(key, 'Disabled')
        if action.startswith(('Page pad ', 'Play slot ')):
            offset = int(action.split()[-1])-1
        elif not profile and key in self.auto:
            offset = calculator.PIANO_HID[key]
        elif action in calculator.NAVIGATE:
            return self.player.navigate(calculator.NAVIGATE[action])
        elif action in ('Stop all', 'Stop selected', 'Escape'):
            return self.player.panic()
        elif action in ('Volume up', 'Volume down'):
            return self.player.volume(2 if action == 'Volume up' else -2)
        else:
            return
        note = self.player.root + offset
        if note <= 127:
            self.held[source, key] = note
            self.player.engine.note(source, 0, note, 104)


class Player:
    def __init__(self, engine, audio, paths, index, saved, middle=4):
        self.engine, self.audio, self.saved = engine, audio, saved
        self.programs = Programs(engine, paths, index, middle)
        self.choices = tuple(f'{i+1:02}  {title(p)}' for i,p in enumerate(paths))
        self.root = 60 if saved['piano_start'] == AUTO_NOTE else saved['piano_start']
        self.midi = self.hub = self.lcd = self.buttons = None
        self.remembered = settings.read('last-instrument', '')
        self._save = None
        self.preview = {}
        self.warning = ''
        self._screen = None

    def close(self):
        if self._save:
            try:
                self._save.result()
            except OSError as error:
                print(f'Could not remember instrument: {error}', file=sys.stderr)
        self.programs.close()

    def start(self, stack, args):
        if args.hid and sys.platform.startswith('linux'):
            self.keys = Keyboards(self, self.saved)
            self.hub = self.keys.start(stack, self.saved, args.headless)
            if not self.hub.remote and not args.headless:
                from terminal_ui import echo_keys
                self.echo_keys = echo_keys
        if args.pirate_audio:
            from display_worker import pirate_screen
            from panel_controls import directions
            import pirate_buttons
            try:
                self.lcd = stack.enter_context(pirate_screen(self.saved))
                self.order = directions(self.saved)
                if self.saved['pirate_buttons'] != 'off':
                    self.buttons = stack.enter_context(pirate_buttons.buttons(self.saved['pirate_buttons']))
            except (ImportError, OSError, RuntimeError, ValueError) as error:
                self.warning = 'Pirate hardware: ' + str(error)

    def navigate(self, direction):
        if direction in ('Left', 'Right'):
            programs = self.programs
            programs.select((programs.cursor + (1 if direction == 'Right' else -1)) % len(programs.paths))
        else:
            new = self.root + (12 if direction == 'Up' else -12)
            if 0 <= new <= 127 - (len(PIANO_KEYS)-1):
                self.root = new

    def hat(self, dx, dy):
        physical = {(-1,0):'A', (1,0):'B', (0,-1):'X', (0,1):'Y'}[dx,dy]
        key = self.order[physical]
        if key in ('A','B'):
            self.navigate('Left' if key == 'A' else 'Right')
        else:
            self.volume(2 if key == 'X' else -2)

    def volume(self, delta):
        self.engine.volume = max(0, min(100, self.engine.volume + delta))

    def panic(self):
        self.engine.panic()
        self.preview.clear()

    def key(self, key, now):
        if self.hub and not self.hub.remote and self.hub.terminal_echo(self.echo_keys(key)):
            return
        moves = {curses.KEY_LEFT:'Left', curses.KEY_RIGHT:'Right',
                 curses.KEY_UP:'Up', curses.KEY_DOWN:'Down'}
        if key in moves:
            self.navigate(moves[key])
        elif key in ('\n', '\r', curses.KEY_ENTER):
            self.programs.select(self.programs.cursor)
        elif key in ('q','Q'):
            return True
        elif key in (' ', '\x1b'):
            self.panic()
        elif key in ('+','=','-'):
            self.volume(-2 if key == '-' else 2)
        elif isinstance(key, str) and key.lower() in PIANO_KEYS:
            note = self.root + PIANO_KEYS.index(key.lower())
            if note <= 127:
                self.engine.note('terminal', 0, note, 104)
                self.preview[note] = now + .7

    def release_previews(self, now):
        for note, deadline in tuple(self.preview.items()):
            if now >= deadline:
                self.engine.note('terminal', 0, note, 0)
                del self.preview[note]

    def status(self):
        engine, monitor = self.engine, self.audio.monitor
        detail = 'Ready'
        last = engine.last
        if last:
            note, velocity, root, band = last
            detail = f'{note_name(note)}  vel {velocity}  ·  source {note_name(root)}  ≤ {band}'
        title_line = f'{self.programs.index+1:02}   {title(engine.instrument.path)}'
        warning = ('Output offline · retrying' if monitor.reconnecting else
                   self.programs.message or engine.tails.error or self.warning)
        return (title_line, detail, f'{len(engine.voices)}/{engine.limit} voices   '
                f'Volume {engine.volume}%   Keys from {note_name(self.root)}',
                f'{engine.rate} Hz   {engine.block} frames   {monitor.names[1]}',
                'MIDI   ' + (self.midi.status if self.midi else 'Off'),
                'HID    ' + (self.hub.status() if self.hub else 'Off'),
                f'Underruns {monitor.stats[1].counts[2]}   Stream misses {engine.misses}   '
                f'Peaks limited {engine.limited}   Stolen {engine.stolen}', warning)

    def screen(self, state):
        from panel_view import Screen
        programs = self.programs
        last = self.engine.last
        held = note_name(last[0]) if last else 'Ready'
        hint = state[-1] or f'{held}   Keys {note_name(self.root)}   {self.engine.volume}%'
        return Screen('Instrument', 100, menu=('Instrument', self.choices, programs.cursor, hint))

    def display(self, win, previous):
        state = self.status()
        if state == previous:
            return previous
        if win:
            draw(win, state, self.programs)
        elif (previous is None or any(previous[n] != state[n] for n in (0,3,4,5,7))):
            print(' | '.join(state[n] for n in (0,3,4,5,7) if state[n]), flush=True)
        if self.lcd:
            frame = self.screen(state)
            if frame != self._screen:
                try:
                    self.lcd((state[0], state[1]), frame, fps=10, urgent=True)
                    self._screen = frame
                except (RuntimeError, ValueError, OSError) as exc:
                    self.lcd = None
                    self.warning = f'Pirate display: {exc}'
        return state

    def run(self, headless, stopping):
        if headless:
            self.loop(None, stopping)
        else:
            curses.wrapper(self.loop, stopping)

    def remember(self):
        # Even a tiny synchronous preference write can stall evdev on an SD card.
        if self._save:
            if not self._save.done():
                return
            try:
                self._save.result()
            except OSError as error:
                self.warning = f'Could not remember program: {error}'
            self._save = None
        current = str(self.engine.instrument.path)
        if current != self.remembered and 'output' in self.audio.streams:
            self.remembered = current
            self._save = self.programs.worker.submit(settings.save, 'last-instrument', current)

    def loop(self, win, stopping):
        if win:
            win.nodelay(True)
            win.keypad(True)
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            curses.set_escdelay(30)
        previous = None
        redraw = audio_check = 0
        while not stopping():
            now = time.monotonic()
            if now >= audio_check:
                self.audio.poll()
                self.engine.output_available('output' in self.audio.streams)
                audio_check = now + .1
            self.programs.poll()
            self.remember()
            if self.hub:
                for _ in range(32):
                    event = self.hub.poll()
                    if not event:
                        break
                    self.keys.dispatch(*event)
            if self.buttons:
                try:
                    self.buttons(self.hat)
                except (RuntimeError, OSError, ValueError) as exc:
                    self.buttons = None
                    self.warning = f'Pirate buttons: {exc}'
            if win:
                try:
                    key = win.get_wch()
                except curses.error:
                    pass
                else:
                    if key == curses.KEY_RESIZE:
                        previous = None
                    elif self.key(key, now):
                        return
            self.release_previews(now)
            if now >= redraw:
                previous = self.display(win, previous)
                redraw = now + .083
            time.sleep(.005 if win or self.hub or self.buttons else .025)


def draw(win, state, programs):
    height, width = win.getmaxyx()
    win.erase()
    def line(y, text, attr=0):
        if 0 <= y < height and width > 3:
            try:
                win.addnstr(y, 1, text, width-2, attr)
            except curses.error:
                pass
    line(0, ' SAMPI   /   INSTRUMENT ', curses.A_REVERSE | curses.A_BOLD)
    line(1, state[0], curses.A_BOLD)
    line(2, state[1])
    line(3, state[2])
    if height >= 14:
        for i, value in enumerate(state[3:7], 4):
            line(i, value, curses.A_DIM if i != 7 else 0)
    top = 9 if height >= 14 else 4
    size = max(0, height - top - 4)
    start = max(0, min(programs.cursor-size//2, len(programs.paths)-size))
    for row, index in enumerate(range(start, min(start+size, len(programs.paths))), top):
        line(row, f' {index+1:02}   {title(programs.paths[index])} ',
             curses.A_REVERSE if index == programs.cursor else 0)
    line(height-4, state[-1], curses.A_BOLD)
    line(height-3, 'Left/Right instrument   Up/Down keyboard octave   +/- volume')
    line(height-2, 'Play  ' + ' '.join(PIANO_KEYS.upper()))
    line(height-1, 'Space stop    Q quit')
    win.refresh()
