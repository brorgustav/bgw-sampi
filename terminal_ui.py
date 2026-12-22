"""SSH-friendly controls. Terminal key releases are not portable."""
from concurrent.futures import ThreadPoolExecutor
import curses
import time

from audio_settings import adjust
import storage
import interface
import grid_keys
import clip_editor
import calculator
import pad_layout
import live_controls as live


ARROWS = {curses.KEY_UP: (-1, 0), curses.KEY_DOWN: (1, 0),
          curses.KEY_LEFT: (0, -1), curses.KEY_RIGHT: (0, 1)}


FUNCTIONS = {curses.KEY_F1 + i: i for i in range(16)}
PAD_CODES = {curses.KEY_ENTER: 'Enter', curses.KEY_A1: '7', curses.KEY_A3: '9',
             curses.KEY_B2: '5', curses.KEY_C1: '1', curses.KEY_C3: '3'}
# Some terminals send application-keypad SS3 sequences instead of digits.
SS3 = dict(zip("pqrstuvwxy", "0123456789"))
SS3.update({'j': '*', 'k': '+', 'm': '-', 'n': '.', 'l': '.', 'o': '/', 'M': 'Enter'})


def terminal_key(win, enabled):
    code = win.getch()
    if code == curses.KEY_MOUSE:
        return code
    if code == curses.KEY_ENTER:
        return 'Enter' if enabled else chr(10)
    if code == curses.KEY_BACKSPACE:
        return chr(127)
    if code in (getattr(curses,'KEY_SR',-9), getattr(curses,'KEY_SF',-9)):
        return '>' if code == curses.KEY_SR else '<'
    if code in ARROWS or code in FUNCTIONS:
        return code
    if enabled and code in PAD_CODES:
        return PAD_CODES[code]
    if enabled and code == 27:
        prefix = win.getch()
        if prefix == ord('O'):
            suffix = win.getch()
            if 0 <= suffix < 128 and chr(suffix) in SS3:
                return SS3[chr(suffix)]
            if suffix >= 0:
                curses.ungetch(suffix)
        if prefix >= 0:
            curses.ungetch(prefix)
    return chr(code) if 0 <= code < 128 else None


class Controls:
    def __init__(self, bank, gain, calculator_mode=False, keymap=None):
        self.source = 'terminal'
        self.private_slot = None
        self.physical_key = None
        self.menu = interface.Menu()
        self.colors = {}
        self.view = 'auto'
        self.shortcuts = grid_keys.DEFAULTS.copy()
        self.help_return = ''
        self.help_page = self.help_top = 0
        self.context_help = False
        self.show_notes = False
        self.connections = self.take = self.adjustment = None
        self.device_rows = []
        self.navigator = ''
        self.deferred_save = False
        self.virtual = None
        from sequence_ui import Editor
        self.sequence = Editor()
        self.clip = clip_editor.Editor()
        self.live_row = 0
        self.slot_page = False
        self.monitor_button = None
        self.monitor = False
        self.monitor_notice = ''
        self.calculator = bank.calculator_mode = calculator_mode
        self.keymap = calculator.DEFAULTS.copy() if keymap is None else keymap.copy()
        self.pad_status = ''
        self.bank = bank
        self.gain = gain
        self.mode = ''
        self.saved = bank.version
        self.notice = ''
        self.until = 0

    @property
    def trim_edge(self):
        return self.bank.trim_edge

    @trim_edge.setter
    def trim_edge(self, value):
        self.bank.trim_edge = value

    @property
    def mode(self):
        return self._mode

    @mode.setter
    def mode(self, value):
        if value == 'trim' or getattr(self, '_mode', '') == 'trim':
            self.bank.trim_flash = None
            self.bank.trim_zoom = self.clip.zoom
        self._mode = value
        if value != 'trim':
            self.bank.trim_lock = self.clip.locked = None
            self.clip.help = False
        self.bank.follow_trim = value == 'trim' and self.clip.locked is None

    @property
    def selected(self):
        if self.bank.chromatic is not None:
            return self.bank.chromatic
        if self.private_slot is not None:
            return self.private_slot
        return self.bank.trim_slot if self.mode == 'trim' else self.bank.control_slot

    @selected.setter
    def selected(self, value):
        with self.bank.lock:
            if self.bank.chromatic is not None:
                return
            if self.private_slot is not None:
                self.private_slot = value
            else:
                self.bank.select_slot(value)

    def say(self, text):
        self.notice = text
        self.until = time.monotonic() + 2

    def select(self, index):
        self.selected = index
        if self.mode != 'trim':
            self.mode = ''
        self.until = 0

    def play_key(self, offset, identity):
        b = self.bank
        gate = (self.source, identity if self.physical_key is None else self.physical_key)
        with b.lock:
            if b.chromatic is None:
                return
            if b.record_button.source is not None and 0 <= offset < 16:
                return b.trigger(offset, key=gate)
            voice = b.voices.get(gate)
            if (self.physical_key is None and voice and b.pads[voice[0]].mode == 'gate'
                    and voice[3].release_at is None):
                b.release_gate(gate)
            else:
                b.trigger(offset, key=gate)

    def turn_page(self):
        if self.bank.chromatic is not None:
            self.bank.key_octave ^= 1
            self.say(self.bank.key_status())
        else:
            self.select(pad_layout.grid(self.bank).turn(self.selected))

    def hit_slot(self, index, *, terminal_digit=False):
        b = self.bank
        with b.lock:
            if b.chromatic is not None:
                return self.play_key(index, ('pad', index))
            self.select(index)
            if b.lengths[index] or b.record_button.source is not None:
                identity = index if self.physical_key is None else self.physical_key
                gate = (self.source, identity)
                if terminal_digit and b.record_button.source is None and b.pads[index].mode == 'gate' and b.gates[index] == gate:
                    b.release_gate(gate)
                else:
                    b.trigger(index, key=gate, replay_loop=not terminal_digit)

    def pad_key(self, index):
        if self.bank.chromatic is not None:
            return self.play_key(index, ('pad', index))
        self.select(index)

    def pad(self, key):
        action = self.keymap[key]
        i = self.selected
        if self.bank.chromatic is not None:
            if action == 'Switch page':
                with self.bank.lock:
                    self.bank.key_octave ^= 1
                    self.say(self.bank.key_status())
                return
            if action.startswith(('Page pad ', 'Play slot ')):
                offset = int(action.split()[-1]) - 1 + (pad_layout.grid(self.bank).size if self.bank.slice_count else 12)*self.bank.key_octave
                return self.play_key(offset, ('numpad', key))
        if action == 'Switch page':
            self.select(pad_layout.grid(self.bank).turn(i))
        elif action in ('Next slot', 'Previous slot'):
            self.select((i + (1 if action == 'Next slot' else -1)) % 16)
        elif action.startswith(('Page pad ', 'Play slot ')):
            index = int(action.split()[-1]) - 1
            if action.startswith('Page pad '):
                slots = pad_layout.grid(self.bank).slots(i)
                if index >= len(slots):
                    self.say(f'No pad here. Page has {len(slots)} slots.')
                    return
                index = slots[index]
            return self.hit_slot(index, terminal_digit=self.physical_key is None and key in "123456789")
        elif action in calculator.COMMANDS:
            return self.command(calculator.COMMANDS[action])

    def trim_key(self, key):
        bank = self.bank
        if key in ('z', 'Z', 'q', 'Q', chr(27)):
            self.mode = ''
            if self.menu.parent:
                self.menu.open, self.menu.parent = True, False
            return
        with bank.lock:
            if key in ('e', 'E'):
                if bank.recording or bank.readonly:
                    self.say('Choose a writable finished clip')
                    return
                return 'sample'
            self.clip.key(self, key.lower() if isinstance(key, str) else key)

    def paste(self, dest, kind):
        import samples
        try:
            samples.edit(self.bank, dest, kind, None)
            self.say(f'Pasted to pad {dest+1:02}. U undoes.')
        except ValueError as exc:
            self.say(str(exc))

    def shortcut(self, key):
        import samples
        b, i = self.bank, self.selected
        try:
            if key == chr(25):
                samples.copy_slot(b, i)
                self.say(f'Copied pad {i+1:02}. Ctrl+P pad / Ctrl+A sound')
            elif key in (chr(16), chr(1)):
                if not b.clipboard:
                    return self.say('Copy a pad with Ctrl+Y first')
                kind = 'paste' if key == chr(16) else 'paste_audio'
                if b.lengths[i]:
                    self.paste_request = i, kind, b.version
                    self.mode = 'paste'
                else:
                    self.paste(i, kind)
            elif key in (chr(14), chr(18)):
                owner = 'resample' if key == chr(18) else 'terminal'
                if b.recording and b.owner == owner:
                    b.release(owner)
                    return
                slot = b.record_empty(owner, i)
                label = 'Resampling' if owner == 'resample' else 'Recording'
                self.say(f'{label} pad {slot+1:02}. R finishes.')
            else:
                return 'next_bank' if key == '}' else 'previous_bank'
        except (ValueError, OSError) as exc:
            self.say(str(exc))

    def press(self, key, *, physical=True):
        if self.mode == 'paste':
            dest, kind, version = self.paste_request
            self.mode = ''
            if key not in ('Enter', chr(10), chr(13)):
                return self.say('Paste cancelled')
            if version != self.bank.version:
                return self.say('Bank changed. Paste again.')
            return self.paste(dest, kind)
        if not (self.mode or self.menu.open or self.monitor) and key in (
                chr(25), chr(16), chr(1), chr(14), chr(18), '{', '}'):
            return self.shortcut(key)
        if key == curses.KEY_MOUSE:
            try:
                _, x, y, _, state = curses.getmouse()
            except curses.error:
                return
            if (self.monitor_button and not self.menu.open and not self.mode and not self.monitor
                    and state & curses.BUTTON1_PRESSED):
                row, start, end = self.monitor_button
                if row == y and start <= x < end:
                    self.toggle_input()
            return
        if self.menu.open:
            return self.menu.press(self, chr(10) if key == 'Enter' else key)
        if self.mode == 'inputs':
            import input_view
            return input_view.press(self, key)
        if self.mode == 'duplicate':
            return grid_keys.confirm_copy(self, key)
        if self.mode == 'search':
            return grid_keys.search(self, key)
        if self.mode == 'seq':
            return self.sequence.key(self, key)
        if self.context_help:
            self.context_help = False
            if key in ('h', 'H', '?', chr(27)):
                return
        if key in ('h','H','?') and (self.mode == 'live' or self.monitor):
            self.context_help = True
            return
        if key == '?' and self.mode in ('', 'help'):
            self.mode, self.query, self.result = 'search', '', 0
            return
        returning = (key in (chr(27), 'q', 'Q') or
                     (self.mode == 'help' and key in ('h', 'H')) or
                     (self.mode == 'live' and key in ('v', 'V')) or
                     (self.monitor and key in ('w', 'W')))
        if self.menu.parent and self.mode != 'trim' and returning:
            self.mode, self.monitor = '', False
            self.menu.open, self.menu.parent = True, False
            return
        if self.mode == 'help':
            if key in ('h', 'H', 'q', 'Q', chr(27)):
                self.mode, self.help_return = self.help_return, ''
                return
            if grid_keys.help_key(self, key):
                return
        if key == chr(27) and self.mode in ('quit','delete'):
            self.mode = ''
            return
        if key == chr(9) and self.mode == 'trim':
            return self.trim_key('e')
        if key == chr(9) and self.mode != 'live':
            self.mode, self.monitor = '', False
            self.menu.open = True
            self.menu.group = None
            return
        if self.mode == 'trim':
            if key in FUNCTIONS:
                return self.pad_key(FUNCTIONS[key])
            if self.calculator and physical and isinstance(key, str) and key in '0123456789' and key in self.keymap:
                return self.pad(key)
            return self.trim_key(key)
        if self.mode == 'live':
            if key in (':', 'v', 'V', 'q', 'Q', chr(27)):
                self.mode = ''
                return
            if key == chr(9):
                self.slot_page = not self.slot_page
                self.live_row = 0
                return
            if self.slot_page and key in (chr(10), chr(13)):
                self.selected = self.bank.control_slot
                self.mode = 'trim'
                return
            if self.slot_page and key in ('z', 'Z'):
                with self.bank.lock:
                    self.bank.mute.clear()
                    self.bank.solo.clear()
                return
            if key in ARROWS:
                fields = live.MIXER if self.slot_page else live.SESSION
                dy, dx = ARROWS[key]
                self.live_row = (self.live_row + dy) % len(fields)
                with self.bank.lock:
                    self.bank.live_notice = ''
                    if dx:
                        name = list(fields)[self.live_row]
                        value = fields[name].step(live.read(self.bank, name), dx)
                        self.bank.live_notice = live.apply(self.bank, name, value)
                return
            if key in ('r', 'R', 's', 'S', 'p', 'P', ' '):
                previous = self.private_slot
                if self.slot_page and previous is None:
                    self.private_slot = self.bank.control_slot
                try:
                    self.command(key)
                finally:
                    self.private_slot = previous
                    self.mode = 'live'
            return
        if key in ('w', 'W'):
            self.monitor = not self.monitor
            self.monitor_notice = ''
            self.mode = ''
            return
        if self.monitor:
            if key in ('z', 'Z'):
                return 'reset_warnings'
            if key in ('v', 'V'):
                return 'save_warnings'
            if key in ('q', 'Q'):
                self.monitor = False
                return
            # Keep performance controls active, but never hide editing prompts.
            if key not in ('p', 'P', ' ', 's', 'S', 'l', 'L', 'r', 'R', '+', '-',
                           chr(27)) and not (self.calculator and key in self.keymap):
                self.monitor = False
        if not self.mode and not self.monitor and key in ('<','>'):
            return grid_keys.adjust_strip(self, 1 if key == '>' else -1, fine=True)
        if key in ARROWS and not self.mode and not self.monitor:
            dy, dx = ARROWS[key]
            self.until = 0
            grid_keys.move_strip(self, dx, dy)
            return
        if key in FUNCTIONS:
            if not self.mode:
                return self.hit_slot(FUNCTIONS[key])
            self.pad_key(FUNCTIONS[key])
            return
        if key in ('j', 'J'):
            self.calculator = self.bank.calculator_mode = not self.calculator
            self.mode = ''
            self.say('Calculator ' + ('on' if self.calculator else 'off'))
            return
        if self.calculator and physical:
            mapped = {chr(13): 'Enter', chr(10): 'Enter', ',': '.'}.get(key, key)
            if mapped in self.keymap:
                return self.pad(mapped)
        if (not self.calculator or not physical) and key in self.shortcuts and not self.mode:
            return grid_keys.run(self, self.shortcuts[key], terminal_digit=key in "123456789")
        return self.command(key)

    def toggle_input(self, recording=False):
        router = getattr(self.bank, 'inputs', None)
        if not router:
            self.say('Monitoring requires a recording input')
            return
        router.toggle_monitor(recording)
        self.say('Monitor ' + router.monitor_label + (' | Use headphones' if router.level else ''))

    def command(self, key):
        bank = self.bank
        owner = 'terminal' if self.source == 'terminal' else (self.source, 'record')
        if key in ARROWS:
            self.mode = ''
            self.until = 0
            dy, dx = ARROWS[key]
            self.selected = pad_layout.grid(bank).move(self.selected, dy, dx)
            return
        key = key.lower()
        prior = self.mode
        if prior != 'trim':
            self.mode = ''
        self.until = 0
        i = self.selected
        if key == "'":
            self.toggle_input()
        elif key == ';':
            self.mode = 'seq'
            self.sequence.lane = self.selected
        elif key == 'z':
            self.mode = 'trim'
        elif key == 'v':
            return 'settings'
        elif key == ':':
            self.mode = 'live'
            bank.live_notice = ''
        elif key == 'o':
            if getattr(bank, 'inputs', None):
                self.input_row = bank.inputs.modes.index(bank.inputs.mode)
                self.mode = 'inputs'
                return
            if self.virtual:
                return 'routes'
            self.say('Start with sampi --virtual-input to route apps')
        elif key in ('e', 'y', 'g'):
            if bank.recording or bank.pedal:
                self.say('Release pedal and finish recording')
            elif bank.readonly and key != 'y':
                self.say('Read-only bank')
            else:
                return {'e': 'sample', 'y': 'effects', 'g': 'banks'}[key]
        elif key in ('m','a'):
            if bank.recording:
                self.say('Finish recording before configuration')
            else:
                return 'audio' if key == 'a' else 'midi'
        elif key == 'd':
            if prior == 'delete':
                self.say('Deleted' if bank.edit(i, 'delete') else 'Cannot delete')
            else:
                self.mode = 'delete'
        elif key in ('[', ']'):
            self.say(f'Slot {i+1} volume {bank.change_level(i, 5 if key == "]" else -5)}%')
        elif key in (',', '.'):
            bank.input_gain = max(0,min(400,bank.input_gain+(10 if key == '.' else -10)))
            self.say(f'Input gain {bank.input_gain}%')
        elif key == 'n':
            bank.normalize = not bank.normalize
            self.say('Normalize new takes: '+('on' if bank.normalize else 'off'))
        elif key in ('x','f'):
            edit = 'reverse' if key == 'x' else 'normalize'
            self.say(edit if bank.edit(i, edit) else 'Select a recorded slot')
        elif key == 'c':
            with bank.lock:
                self.say(bank.key_mode(bank.chromatic is None))
        elif key == 'b':
            if not bank.tap():
                self.say('Stop loops before tapping')
            else:
                self.say(f'{bank.tempo} BPM' if len(bank.taps) > 1 else 'Tap B again')
        elif key == 'h':
            self.help_page = self.help_top = 0
            self.mode = '' if prior == 'help' else 'help'
        elif key == 'q':
            if bank.version == self.saved or bank.autosave or prior == 'quit':
                return 'quit'
            self.mode = 'quit'
        elif key == '\x1b':
            bank.stop()
        elif key == 'r':
            with bank.lock:
                if bank.readonly:
                    self.say('Read-only bank')
                elif bank.owner in ('terminal', 'resample') and owner == 'terminal':
                    bank.release(bank.owner)
                else:
                    source = (self.source, self.physical_key)
                    self.say(bank.record_button.press(bank, source, self.physical_key is not None))
        elif key == 'l':
            if bank.chromatic is not None:
                self.say('Loop disabled in Key Mode')
            elif not bank.toggle_loop(self.selected):
                self.say('Choose a recorded slot')
        elif key in ('p', ' '):
            if bank.chromatic is not None:
                return self.play_key(0, 'play')
            # SSH terminals have no portable key-up event. Tap again to release.
            gate = (self.source, self.selected if self.physical_key is None else self.physical_key)
            if self.physical_key is None and bank.gates[self.selected] == gate:
                bank.release_gate(gate)
            else:
                bank.trigger(self.selected, key=gate)
        elif key == 's':
            with bank.lock:
                if bank.target == self.selected:
                    if bank.owner == owner:
                        bank.release(owner)
                    else:
                        self.say('Release the recording control first')
                else:
                    bank.forget_voices(self.selected)
                    bank._remove_loop(self.selected)
                    bank.positions[self.selected] = bank.lengths[self.selected]
        elif key == 't':
            if not bank.set_sync(not bank.sync):
                self.say('Stop loops before switching sync')
        elif key in ('+', '=', '-'):
            try:
                self.gain.level = adjust('-' if key == '-' else '+', step=1)
                self.say(f'Master volume {self.gain.level}%')
            except OSError as error:
                self.say(str(error))
        elif key in ('u', 'i'):
            if not bank.restore(raw=key == 'i'):
                self.say('Nothing to restore')
        elif key == 'k' and not bank.readonly:
            if bank.recording:
                self.say('Finish recording before saving')
            else:
                return 'save'

    def snapshot(self):
        b = self.bank
        with b.lock:
            pads = []
            for i, size in enumerate(b.lengths):
                state = 'READY' if size else 'EMPTY'
                if i == b.target:
                    state = 'ARM' if b.armed else 'REC'
                elif b.looping[i]:
                    state = 'WAIT' if b.starts[i] is not None and b.starts[i] > b.clock else 'LOOP'
                elif b.positions[i] < size or any(v[0] == i for v in b.voices.values()):
                    state = 'PLAY'
                pads.append((state, size))
            return pads, self.selected, b.sync, b.clock, b.cycle, b.pedal, b.peak, b.version


def draw_trim(line, controls):
    controls.clip.draw(line, controls)


LOGO = (
    r"      (        _____ ___    __  _______  ____       )",
    r"   )   )      / ___//   |  /  |/  / __ \/  _/      (   (",
    r"  (  (  )     \__ \/ /| | / /|_/ / /_/ // /       (  )  )",
    r" ( )  ) )(   ___/ / ___ |/ /  / / ____// /       )( (  ( )",
    r"  \(_/\_)/  /____/_/  |_/_/  /_/_/   /___/       \(_/\_)/",
    r"   '----'              ///  v100  ///             '----'",
)


def draw(win, controls, rate, glitches, midi, saving):
    pads, selected, sync, clock, cycle, pedal, peak, version = controls.snapshot()
    height, width = win.getmaxyx()
    win.erase()

    top = 0

    def line(y, x, text, attr=0):
        y += top
        if y < height and x < width-1:
            try:
                win.addnstr(y, x, text, width-x-1, attr)
            except curses.error:
                pass  # A resize can race with drawing.

    controls.win = win
    controls.monitor_button = None
    if controls.menu.open:
        controls.menu.draw(win, controls, midi)
        return
    if controls.mode == 'inputs':
        import input_view
        input_view.draw(controls, line, height, width)
        win.refresh()
        return
    if controls.mode == 'seq':
        controls.sequence.draw(controls, line, height, width)
        win.refresh()
        return
    if controls.mode == 'search':
        grid_keys.draw_search(win, controls)
        return
    if controls.mode == 'paste':
        from sampler_menu import screen
        dest, kind, _ = controls.paste_request
        screen(win, f'Replace pad {dest+1:02}?', ['Audio only' if kind == 'paste_audio' else 'Audio and settings'],
               0, footer='Enter paste  Esc cancel')
        return
    if controls.mode == 'duplicate':
        from sampler_menu import screen
        src, dest, _ = controls.copy_request
        screen(win, 'Duplicate sample', [f'Pad {src+1:02} to empty pad {dest+1:02}'],
               footer='Enter copy  Esc cancel')
        return
    if controls.mode == 'help':
        grid_keys.draw_help(controls, line, height, width)
        win.refresh()
        return
    if controls.context_help:
        if controls.monitor:
            hints = ['Audio warnings', 'Z reset counts   V save report', 'W return to grid']
        else:
            hints = ['Slot mixer' if controls.slot_page else 'Recording settings',
                     'Up/down field   Left/right adjust', 'Tab switches pages   V returns',
                     'Enter trim   Z clear mute/solo' if controls.slot_page else 'R record   P play   S stop']
        for y, hint in enumerate(hints + ['H closes help']):
            line(y, 0, hint)
        win.refresh()
        return
    if width < 25 or height < 8:
        line(0, 0, 'Need 25x8. Q quits.')
        win.refresh()
        return
    now = time.monotonic()
    if hasattr(glitches, 'sample_load'):
        glitches.sample_load(now)
    if (width < 60 or height < 16) and (controls.mode in ('trim','live','help') or controls.monitor):
        line(0, 0, 'Editor needs 60x16')
        line(1, 0, 'Esc back')
        win.refresh()
        return
    if controls.mode == 'trim':
        draw_trim(line, controls)
        win.refresh()
        return
    if controls.mode == 'live':
        b = controls.bank
        fields = live.MIXER if controls.slot_page else live.SESSION
        title = 'Slot mixer | Tab recording' if controls.slot_page else 'Live settings | Tab slot mixer'
        line(0, 0, title + ' | V or Esc returns', curses.A_BOLD)
        with b.lock:
            if controls.slot_page:
                selected = b.control_slot
            rows = [(spec.label, b.mapping[k], spec.format(live.read(b, k)))
                    for k, spec in fields.items()]
            state = 'ARM' if b.armed else 'REC' if b.recording else 'Ready'
            slot = b.target if b.recording else selected
            warning = b.live_notice
        for i, (label, cc, value) in enumerate(rows):
            line(i+2, 0, f'{label:15} {value:14} CC {cc}',
                 curses.A_REVERSE if i == controls.live_row else 0)
        line(10, 0, f'{state} slot {slot+1:02} | Input {peak*100/32768:.0f}% | R record P play S stop')
        line(11, 0, 'Up/down select | Left/right adjust | M on main to learn')
        if controls.slot_page:
            line(1, 0, f'Slot {selected+1:02} | {b.pads[selected].name or "Unnamed"}')
            line(12, 0, 'Enter trims clip | Z clears all mutes and solos')
            line(13, 0, 'Temporary changes' if b.readonly else 'K on main saves slot settings except mute and solo')
        else:
            line(12, 0, 'Raw mode skips trim and pre-roll' if not b.rate else
                 'Trim and pre-roll apply when the next take starts.')
            line(13, 0, 'Trigger Off starts an armed recording immediately.')
            line(1, 0, 'RGB: ' + b.rgb_status + (' | Enable in sampi-config' if b.rgb_status == 'off' else ''))
        line(14, 0, controls.notice if controls.until > now else warning, curses.A_BOLD)
        win.refresh()
        return
    if controls.monitor:
        line(0, 0, 'Sampi / Audio warnings    W return   Z reset   V report', curses.A_BOLD)
        for row, text in enumerate(glitches.lines(now)[:height-2], 1):
            line(row, 0, text)
        footer = controls.monitor_notice or 'Input overflow = lost input | Output underflow = gap'
        target = controls.bank.target
        if target is not None:
            footer = f'REC slot {target+1} | Finish with original control'
            if controls.bank.armed:
                footer = f'ARM slot {target+1} | Waiting for {controls.bank.trigger_db} dBFS'
        elif not controls.monitor_notice and controls.until > now:
            footer = controls.notice
        line(height-1, 0, footer, curses.A_BOLD)
        win.refresh()
        return
    title = 'APP O route' if controls.virtual else 'LIVE'
    if controls.bank.readonly:
        title = 'DEMO' if controls.bank.names else 'PLAY ONLY'
    dirty = 'SAVING BANK' if saving else 'BANK UNSAVED' if version != controls.saved else ''
    if controls.bank.save_error:
        dirty = 'SAVE ERROR'
    if (width < 60 or height < 16 or controls.view == 'compact') and controls.mode != 'help':
        interface.compact(line, controls, pads, selected, dirty, width, height)
        win.refresh()
        return
    b = controls.bank
    project = getattr(b.project, 'stem', '') or 'Untitled'
    if not b.readonly:
        title = 'MIC' if not controls.virtual else 'APPS [O]'
        if getattr(controls.virtual, 'bluetooth', False):
            status = controls.virtual.bt_status
            title = ('BT + APPS' if status == 'Bluetooth routed' else
                     'BT RETRY' if 'retrying' in status else 'BT WAIT') + ' [O]'
        if getattr(b, 'inputs', None):
            title = 'OFFLINE [O]' if b.inputs.error else b.inputs.mode.upper() + ' [O]'
        if not dirty:
            dirty = 'SAVED' if b.project and b.saved_version == version and version else 'READY'
    status = f'{project[:16]}  {dirty}  Vol {controls.gain.level}%  Sync {"ON" if sync else "OFF"}'
    overview = bool(pads[selected][1] and selected != b.target and
                    controls.view != 'performance' and height >= 18)
    if controls.view != 'performance' and height >= 16 + len(LOGO) + 2*overview:
        left = (width - max(map(len, LOGO))) // 2
        for row, text in enumerate(LOGO):
            line(row, left, text, curses.A_BOLD)
        top = len(LOGO)
    else:
        brand = '// SAMPI v100' if len(status) + 15 < width else 'SAMPI'
        status = f'{brand}  {status}'
    line(0, 0, status, curses.A_BOLD)
    loaded = sum(bool(size) for _, size in pads)
    x = interface.monitor_button(line, controls, top)
    line(1, x, f'{title}  |  {loaded}/16 pads  |  MIDI {"[REC] " if pedal else ""}{midi or "off"}')
    warnings_in, warnings_out = glitches
    meter = 'In ' + interface.meter(peak) + '  Out ' + interface.meter(b.out_peak)
    if max(peak,b.out_peak) >= 32767:
        meter += ' CLIP'
    target = b.target
    if target is not None and not b.armed:
        elapsed = b.lengths[target]/rate
        meter += f'  REC {elapsed:.1f}s  {b.audio.shape[1]/rate-elapsed:.1f}s left'
    elif warnings_in or warnings_out:
        meter += f'  W warnings {warnings_in}/{warnings_out}'
    elif cycle:
        meter += f' Cycle {clock % cycle / rate:.2f}/{cycle/rate:.2f}s'
    if getattr(glitches, 'reconnecting', ''):
        meter = 'Reconnecting ' + glitches.reconnecting + ' | Check cable | W details'
    line(2, 0, meter)
    mapping = b.last_device_map or b.mapping
    channel = b.last_note_channel
    first = b.first_play_note(channel, mapping)
    key_status = b.key_status()
    pitch = 'C Keys' if key_status else 'C Key Mode'
    tempo = f'{b.tempo:g} BPM' if b.tempo else 'Free'
    if target is not None and not b.armed:
        import numpy as np
        n = b.lengths[target]
        cols = max(1, min(72, width-13))
        recent = b.audio[target, max(0, n-cols*64):n]
        bars = ''
        if len(recent) >= cols:
            bins = recent[-(len(recent)//cols)*cols:].reshape(cols, -1)
            peaks = np.abs(bins.astype(np.int32)).max(axis=1)
            bars = ''.join(' .:-=+*#%@'[min(9, int(v)//3277)] for v in peaks)
        line(3, 0, f'REC {100*n/b.audio.shape[1]:3.0f}%  {bars}')
    elif b.seq.bar_take:
        line(3, 0, f'Count-in  {4 - b.seq.step//4} beats to recording')
    else:
        line(3, 0, f'Pad {selected+1:02}  {b.levels[selected]}%  |  {pitch}  |  {tempo}  |  Z trim')
    layout = pad_layout.grid(b)
    visible = layout.slots(selected)
    cell = (width-1)//layout.cols
    performing = controls.view == 'performance'
    stride = 2
    footer_y = 12
    if performing:
        rows = layout.rows
        stride = (height-8)//rows
        footer_y = height-4
    for i in visible:
        state, size = pads[i]
        row, col = layout.cell(i)
        y, x = 4+stride*row, cell*col
        attr = controls.colors.get(state, 0)
        if i == selected:
            attr |= curses.A_REVERSE | curses.A_BOLD
        elif state == 'EMPTY':
            attr |= curses.A_DIM
        if state in ('ARM', 'REC', 'PLAY','LOOP'):
            attr |= curses.A_BOLD
        mark = f'[{i+1:02}]' if i == selected else f' {i+1:02} '
        tail = f'{first+i:2}' if controls.show_notes else ''
        if state in ('PLAY', 'LOOP') and not tail:
            bars = max(1, cell-12)
            filled = round(bars*interface.progress(b, i))
            tail = '#'*filled + '.'*(bars-filled)
        if performing:
            details = [f'{mark} {state}', b.pads[i].name or f'{size/rate:.2f}s',
                       f'{b.pads[i].mode} {b.levels[i]}%']
            if i in b.mute or i in b.solo:
                details[1] = ('MUTE ' if i in b.mute else 'SOLO ') + details[1]
            if stride >= 4 and state in ('PLAY', 'LOOP'):
                count = max(0, min(cell-1, round(interface.progress(b, i)*(cell-1))))
                details.append('#'*count + '.'*(cell-1-count))
            for offset in range(stride):
                text = details[offset] if offset < len(details) else ''
                line(y+offset, x, text[:cell-1].center(cell-1), attr)
            continue
        heading = f'{mark} {state:5} {tail}'
        line(y, x, heading[:cell-1].ljust(cell-1), attr)
        desc = controls.bank.names[i] if controls.bank.names else f'{size/rate:.2f}s'
        desc = b.pads[i].name or desc
        flag = 'M' if i in b.mute else 'S' if i in b.solo else '-' if b.solo else ' '
        if state == 'EMPTY':
            desc = 'R record' if i == selected and not b.readonly else ''
        elif b.pads[i].name and cell >= 20:
            duration = f'{size/rate:.2f}s'
            desc = desc[:cell-5-len(duration)].ljust(cell-4-len(duration)) + duration
        detail = (f' {flag} ' + desc[:cell-4]).ljust(cell-1)
        style = curses.A_BOLD if flag.strip() else curses.A_DIM if not size else 0
        line(y+1, x, detail, attr if i == selected else style)
    info = f'Slot {selected+1:02}  |  MIDI ch{channel+1} {first+selected} play / {mapping["loop"]+selected} loop'
    info = f'{b.pads[selected].mode.upper()}  ' + info
    if controls.view == 'performance':
        info = f'Pad {selected+1:02}  {b.pads[selected].mode.upper()}  {b.pads[selected].name}'
    if not b.readonly and not b.lengths[selected] and not b.recording:
        info = 'Empty pad | R record | O input | H help'
    elif not b.readonly and b.lengths[selected] and not b.recording:
        pad = b.pads[selected]
        name = pad.name or (b.names[selected] if b.names else 'Sample')
        loop = ' LOOP' if b.looping[selected] else ''
        info = f'{selected+1:02} {name} {b.lengths[selected]/rate:.2f}s {pad.mode.upper()}{loop} {pad.pitch:+}st'
    if b.recording and not b.armed:
        info = f'Recording pad {b.target+1:02} | Finish with the original record control'
    if key_status:
        info = key_status
    if b.seq.running:
        info = f'SQ {"REC" if b.seq.overdub else "PLAY"} {b.seq.pattern+1}:{b.seq.step+1:02}  |  ' + info
    if b.armed:
        info = f'Waiting for sound at {b.trigger_db} dBFS | Release recording control to cancel'
    if target is not None and not b.armed:
        info = (f'Resampling mix to pad {target+1:02} | R finishes' if b.owner == 'resample'
                else f'Recording pad {target+1:02} | Finish with the original record control')
    if b.record_button.source is not None and not b.record_button.used:
        info = 'ARMED — press a destination pad to record'
    if controls.until > time.monotonic():
        info = controls.notice
    if controls.mode == 'delete':
        info = f'D again to delete slot {selected+1}. Esc cancels.'
    if controls.mode == 'quit':
        info = 'Bank has unsaved changes. Q again discards, K saves bank.'
    if overview:
        import input_view
        input_view.waveform(controls, line, footer_y, width, rate)
        footer_y += 2
    writer = getattr(b, 'mix_writer', None)
    if writer and writer.worker:
        info = (writer.error or 'WAV REC') + ' | ' + info
    if b.pads[selected].locked:
        info = 'LOCK | ' + info
    line(footer_y, 0, info, curses.A_BOLD)
    if controls.calculator:
        page = f'{b.pad_layout} ({visible.start+1}-{visible.stop})'
        switch = next((k for k, action in controls.keymap.items() if action == 'Switch page'), None)
        if switch and layout.size < 16 and not performing:
            line(11, 0, f'{switch} switch page | Esc stop all')
    interface.draw_strip(line, controls, footer_y+1, width)
    guide = '← →  Browse setting     ↑ ↓  Adjust'
    if controls.calculator:
        guide += f'   CALC {page}  {controls.pad_status}'
    line(footer_y+2, 0, guide, curses.A_BOLD)
    footer = 'Tab menu  H help  G banks  +/- vol  Esc stop all  Q quit'
    if width >= 76:
        footer = footer.replace('G banks', 'G banks  ; steps  E edit')
    line(footer_y+3, 0, footer, curses.A_BOLD)
    win.refresh()


def configure(win, action, bank, controls):
    from midi_settings import Editor
    try:
        with Editor(bank) as editor:
            return _configure(win, action, bank, controls, editor)
    except ValueError as exc:
        controls.say(str(exc))


def _configure(win, action, bank, controls, editor=None):
    import midi_settings
    import audio_settings as settings
    fields = list(midi_settings.DEFAULTS)
    options = {k:list(range(113 if k in ('play','loop') else 128)) for k in fields}
    values = bank.mapping.copy()
    row, warning = 0, ''
    while True:
        if editor:
            learned = editor.take()
            if learned:
                field, number = learned
                if number in options[field]:
                    values[field] = number
                    warning = f'Learned {number}. Enter saves, Esc cancels.'
                else:
                    warning = 'Choose a first note from 0 to 112 for 16 slots.'
        height,width = win.getmaxyx()
        win.erase()
        lines = [f'Sampi / {action.upper()}','Up/down field | Left/right value | Enter apply | Esc cancel']
        start = max(0, row - max(1, height-4) + 1)
        for k in fields[start:start+max(1, height-4)]:
            value = values[k] if values[k] != '' else 'default'
            if editor:
                if k in ('play', 'loop'):
                    value = f'{value}–{value + 15}'
                marker = '  < listening' if editor.field == k else ''
                lines.append(f'{midi_settings.LABELS[k]:17} {value}{marker}')
            else:
                lines.append(f'{k:8} {value}')
        if editor:
            lines.append('L learn | D defaults | MIDI triggers paused in this menu')
        lines.append(warning)
        for i,line in enumerate(lines[:height]):
            if width > 1:
                win.addnstr(i,0,line,width-1,curses.A_REVERSE if i==row-start+2 else 0)
        win.refresh()
        code = win.getch()
        key = fields[row]
        if code in (27,ord('q')):
            return
        if editor:
            if code in (ord('l'), ord('L')):
                editor.arm(key)
                warning = ('Move a controller or press a pedal' if key in midi_settings.CC_KEYS
                           else 'Play a MIDI note')
                continue
            if code in (ord('d'), ord('D')):
                editor.arm(None)
                values = midi_settings.DEFAULTS.copy()
                warning = 'Defaults selected. Enter saves, Esc cancels.'
                continue
            if code in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_LEFT, curses.KEY_RIGHT):
                editor.arm(None)
                warning = ''
            if code in (10, 13, curses.KEY_ENTER) and (editor.field or editor.pending):
                continue
        if code in (curses.KEY_UP,curses.KEY_DOWN):
            row = (row+(1 if code==curses.KEY_DOWN else -1)) % len(fields)
        if code in (curses.KEY_LEFT,curses.KEY_RIGHT):
            opts = options[key]
            values[key] = opts[(opts.index(values[key])+(1 if code==curses.KEY_RIGHT else -1))%len(opts)]
        if code in (10,13,curses.KEY_ENTER):
            try:
                import json
                midi_settings.validate(values)
                with bank.lock:
                    if bank.recording or bank.pedal:
                        raise ValueError('Release pedals and finish recording')
                settings.save('midi.json',json.dumps(values))
                with bank.lock:
                    bank.mapping = values
                controls.say('MIDI mapping saved')
                return
            except (ValueError,OSError) as exc:
                warning = str(exc)


def run(bank, rate, active, glitches, project, gain, midi, *,
        calculator_mode=False, keymap=None, device='', virtual=None, exclusive=False, extras=(), interface_settings=None):
    controls = Controls(bank, gain, calculator_mode, keymap)

    controls.virtual = virtual
    controls.saved_launch_keys = set()
    opts = interface_settings or {}
    controls.view = opts.get('view', 'auto')
    controls.shortcuts.update(opts.get('shortcuts', {}))
    controls.show_notes = opts.get('show_notes', False)
    start = opts.get('startup_view', 'pads')
    controls.menu.open = start == 'menu'
    if start == 'mixer':
        controls.slot_page, controls.mode = True, 'live'
    elif start == 'trim':
        controls.mode = 'trim'
    bank.meter_enabled = True
    from controllers import Hub
    local = Hub(controls, device, exclusive, extras) if device or extras else None
    exclusive = bool(local and local.exclusive)
    bank.project = project

    def session(win):
        if getattr(bank, 'inputs', None) and hasattr(curses, 'mousemask'):
            try:
                curses.mousemask(curses.BUTTON1_PRESSED)
            except curses.error:
                pass
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        if hasattr(curses, 'set_escdelay'):
            curses.set_escdelay(25)
        from pad_navigation import Router, Window, NavigationLost
        router = Router(local, opts) if local else None
        controls.win = win
        controls.colors = interface.palette(opts.get('theme', 'classic'))
        win.keypad(True)
        win.timeout(10 if local else 25)
        pending = None
        next_draw = 0
        with ThreadPoolExecutor(max_workers=1) as worker:
            while active():
                if getattr(bank, 'lcd_menu', None) and getattr(bank, 'inputs', None):
                    controls.virtual = bank.inputs.virtual if bank.inputs.mode != 'Mic' else None
                if bank.saved_version == bank.version:
                    controls.saved = bank.version
                if pending and pending.done():
                    try:
                        controls.saved = pending.result()
                        controls.say('Saved')
                    except Exception as error:
                        controls.say(f'Save failed: {error}')
                    pending = None
                now = time.monotonic()
                if now >= next_draw:
                    controls.navigator = router.owner if router else ''
                    interface.update(controls, midi)
                    if controls.menu.open == 'devices':
                        rows = []
                        if local:
                            for pad,p,src in local.queue:
                                mark = '*' if now-router.activity.get(src, -10) < .5 else ' '
                                rows.append(mark + (p['name'] or pad.path) + '  ' + pad.status)
                        for src, (stamp, label, event_text) in getattr(midi, 'activity', {}).copy().items():
                            rows.append(('* ' if now-stamp < .5 else '  ') + label + ' ' + event_text)
                        controls.device_rows = rows
                    draw(win, controls, rate, glitches, midi, pending is not None)
                    next_draw = now + (.25 if controls.monitor else 1/bank.tui_fps)
                event = local.poll() if local and controls.calculator else None
                if local and controls.calculator:
                    controls.pad_status = local.status()
                from_menu = bool(controls.menu.open)
                if controls.deferred_save and not pending and not event:
                    controls.deferred_save = False
                    action = controls.command('k')
                else:
                    action = router.handle(event, time.monotonic()) if router and controls.calculator else None
                    if not event and action is None:
                        key = terminal_key(win, controls.calculator and not exclusive)
                        if key is None:
                            continue
                        action = controls.press(key, physical=not exclusive)
                        if local and not controls.calculator and key in ('j', 'J'):
                            router.reset()
                            local.close()
                next_draw = 0
                menu = action in ('audio','midi','sample','effects','banks','routes','settings')
                dialog = win
                if router and controls.calculator:
                    dialog = Window(dialog, router, active)
                try:
                    if action in ('previous_bank', 'next_bank'):
                        import sampler_menu
                        if pending or not bank.project:
                            controls.say('Wait for a saved bank')
                            continue
                        try:
                            storage.adjacent(bank, rate, 1 if action == 'next_bank' else -1)
                            controls.saved = bank.version
                            controls.say('Opened ' + bank.project.name)
                        except sampler_menu.ERRORS as exc:
                            controls.say(str(exc))
                        continue
                    if action in ('settings','audio'):
                        import sampi_config
                        from runtime_config import Runtime
                        if pending:
                            controls.say('Waiting for bank save')
                            continue
                        request = sampi_config.menu(dialog, running=True, runtime=Runtime(controls, glitches),
                                                   category='Audio' if action == 'audio' else None)
                        if request:
                            with bank.lock:
                                if (bank.recording or bank.pedal or any(bank.pending_take)
                                        or (not bank.readonly and bank.version != bank.saved_version)):
                                    controls.say('Settings saved. Bank changed. Save it before relaunching.')
                                    continue
                            return request
                    if action == 'routes':
                        import virtual_input
                        try:
                            virtual_input.choose(dialog, controls.virtual)
                        except (RuntimeError, ValueError, OSError) as exc:
                            controls.say(str(exc))
                    elif action == 'reset_warnings':
                        glitches.reset()
                        controls.monitor_notice = 'Counters reset. Audio continues.'
                    elif action == 'save_warnings':
                        try:
                            path = glitches.export()
                            controls.monitor_notice = 'Saved ~/Sampi/' + path.name
                        except OSError as exc:
                            controls.monitor_notice = f'Report failed: {exc}'
                    elif action == 'midi':
                        configure(dialog, action, bank, controls)
                    elif action in ('sample', 'effects', 'banks'):
                        import sampler_menu
                        if pending:
                            controls.say('Waiting for save')
                            continue
                        try:
                            if action == 'effects':
                                sampler_menu.edit_menu(dialog, controls, master=True)
                            elif action == 'sample':
                                if sampler_menu.edit_menu(dialog, controls) == 'waveform':
                                    controls.menu.parent = from_menu or controls.menu.parent
                                    from_menu = False
                            else:
                                sampler_menu.banks(dialog, controls, rate)
                        except sampler_menu.ERRORS as error:
                            controls.say(str(error))
                    elif action == 'quit':
                        if pending:
                            controls.say('Waiting for save')
                        else:
                            return
                    elif action == 'save' and not pending:
                        pending = worker.submit(storage.save, bank, rate, bank.project)
                except NavigationLost:
                    router.lost = False
                    continue
                finally:
                    if menu and getattr(bank, 'joystick', None):
                        bank.joystick.events.clear()
                if from_menu and menu:
                    controls.menu.open = True
                if router and router.owner and not (controls.menu.open or controls.mode or controls.monitor):
                    router.reset()
                if menu and router:
                    router.last = time.monotonic()
                    router.repeat = None
                    if router.owner and not (controls.menu.open or controls.mode):
                        router.reset()
            raise RuntimeError('Audio stream stopped')

    try:
        return curses.wrapper(session)
    finally:
        if local:
            local.close()
