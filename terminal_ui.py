"""SSH-friendly controls. Terminal key releases are not portable."""
from concurrent.futures import ThreadPoolExecutor
import curses
import time

from audio_settings import adjust_master
import storage
import interface
from terminal_draw import draw, draw_trim, LOGO
import grid_keys
import key_strip
import sequence_controls as sq
import sound_layers as layers
import clip_editor
import terminal_size
import calculator
import bgwxchords
import pad_layout
import live_controls as live


ARROWS = {curses.KEY_UP: (-1, 0), curses.KEY_DOWN: (1, 0),
          curses.KEY_LEFT: (0, -1), curses.KEY_RIGHT: (0, 1)}


FUNCTIONS = {curses.KEY_F1 + i: i for i in range(pad_layout.MAX_SLOTS)}
PAD_CODES = {curses.KEY_ENTER: 'Enter', curses.KEY_A1: '7', curses.KEY_A3: '9',
             curses.KEY_B2: '5', curses.KEY_C1: '1', curses.KEY_C3: '3'}
# Some terminals send application-keypad SS3 sequences instead of digits.
SS3 = dict(zip("pqrstuvwxy", "0123456789"))
SS3.update({'j': '*', 'k': '+', 'm': '-', 'n': '.', 'l': '.', 'o': '/', 'M': 'Enter'})
SHIFTED_HID = {symbol:'Row '+digit for digit, symbol in zip('1234567890', '!@#$%^&*()')}
SHIFTED_HID.update({'+':'Equals', '_':'Dash', ':':'Semicolon', '?':'Slash',
                    '<':'Comma', '>':'Period', '{':'Left bracket', '}':'Right bracket',
                    '~':'Grave', '|':'Backslash', '"':'Quote'})


def hid_keys(key):
    """Physical equivalents of a local terminal key on the performance grid."""
    if key in FUNCTIONS:
        return ('F'+str(FUNCTIONS[key]+1),)
    if key in ARROWS:
        return ({curses.KEY_UP:'Up',curses.KEY_DOWN:'Down',
                 curses.KEY_LEFT:'Left',curses.KEY_RIGHT:'Right'}[key],)
    if isinstance(key,str) and len(key)==1:
        if key.isdigit():
            return ('Row '+key, key)
        if key.isalpha():
            return ('Key '+key.upper(),)
    return {chr(10):('Enter','Return'), chr(13):('Enter','Return'), chr(27):('Escape',),
            chr(9):('Tab',), chr(127):('Backspace',), ' ':('Space',), '.':('.','Period'),
            '/':('/','Slash'), '-':('-','Dash'), ',':('Comma','KP comma'), '=':('Equals','KP equals'),
            '[':('Left bracket',), ']':('Right bracket',), ';':('Semicolon',), "'":('Quote',),
            chr(92):('Backslash',), chr(96):('Grave',), chr(8):('Backspace',),
            }.get(key,(key,))


def echo_keys(key):
    """Include the physical keys behind terminal Ctrl and Shift shortcuts."""
    names = hid_keys(key)
    if isinstance(key, str) and len(key) == 1:
        if 1 <= ord(key) <= 26:
            return (*names, 'Key ' + chr(64 + ord(key)))
        if key in SHIFTED_HID:
            return (*names, SHIFTED_HID[key])
    return names


def terminal_code(win, keypad=False):
    """Read one timed curses key, including application-keypad signs over SSH."""
    code = win.getch()
    if code != 27:
        return code
    # Only raw terminal windows have a curses input queue for ungetch.
    # Other event sources already deliver one key at a time unless they
    # explicitly requested application-keypad decoding.
    screen = win.screen if isinstance(win, terminal_size.Canvas) else win
    if not keypad and not isinstance(screen, curses.window):
        return code
    prefix = win.getch()
    if prefix == ord('O'):
        suffix = win.getch()
        symbol = SS3.get(chr(suffix)) if 0 <= suffix < 128 else None
        if symbol and (keypad or symbol in ('+', '-')):
            return curses.KEY_ENTER if symbol == 'Enter' else ord(symbol)
        if suffix >= 0:
            curses.ungetch(suffix)
    if prefix >= 0:
        curses.ungetch(prefix)
    return code


def terminal_key(win, enabled):
    code = terminal_code(win, enabled)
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
    return chr(code) if 0 <= code < 128 else None


class Controls:
    def __init__(self, bank, gain, calculator_mode=False, keymap=None):
        self.source = 'terminal'
        self.private_slot = None
        self.physical_key = None
        self.terminal_arrow = None
        self.envelope_slot = None
        self.delete_target = None
        self.clipboard_actions = ()
        from local_hid import via_ssh
        self.ssh = via_ssh()
        self.menu = interface.Menu(pad_ab=bank.pad_ab)
        self.terminal_options = {}
        self.fit_terminal = False
        self.colors = {}
        self.view = 'auto'
        self.shortcuts = grid_keys.DEFAULTS.copy()
        self.letters = grid_keys.LETTERS.copy()
        self.help_return = ''
        self.trim_return = ''
        self.help_page = self.help_top = 0
        self.context_help = False
        self.show_notes = False
        self.connections = self.take = self.adjustment = None
        self.capturing = False
        self.device_rows = []
        self.navigator = ''
        self.nav_options = {}
        self.deferred_save = False
        self.virtual = None
        from sequence_ui import Editor
        self.sequence = Editor()
        self.sample_tools = None
        self.clip = clip_editor.Editor()
        self.live_row = 0
        self.slot_page = False
        self.store_mutes = None
        self.monitor_button = None
        self.grid_buttons = []
        self.monitor = False
        self.monitor_notice = ''
        self.monitor_offset = 0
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
        if value != 'sample_tools' and self.sample_tools is not None:
            self.sample_tools.close()
            self.sample_tools = None
        self._mode = value
        if value != 'live':
            self.store_mutes = None
        if value != 'trim':
            self.clip.join.stop(self.bank)
            self.bank.trim_lock = self.clip.locked = None
            self.clip.help = False
        self.bank.follow_trim = value == 'trim' and self.clip.locked is None

    @property
    def selected(self):
        if self.bank.key_mode_holds:
            return self.bank.grid_slot
        if self.bank.chromatic is not None:
            return self.bank.chromatic
        if self.private_slot is not None:
            return self.private_slot
        return layers.pad_number(self.bank.trim_slot) if self.mode == 'trim' else self.bank.control_slot

    @property
    def sound(self):
        return self.bank.sound_slot(self.selected)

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
        if self.mode != 'trim' and not self.envelope_preview:
            self.mode = ''
        self.until = 0

    def play_key(self, offset, identity):
        b = self.bank
        gate = (self.source, identity if self.physical_key is None else self.physical_key)
        with b.lock:
            if b.chromatic is None:
                return
            if ((b.record_button.source is not None and 0 <= offset < b.slot_count)
                    or (b.layer_holds and not b.slice_count)):
                return b.trigger(offset, key=gate)
            if self.physical_key is None and b.chords.latched(b, gate):
                return b.release_gate(gate)
            voice = b.voices.get(gate)
            if self.physical_key is None and b.layer_slot is not None:
                from key_voices import layer_key
                other = layer_key(gate)
                second = b.voices.get(other)
                if b.pads[b.layer_slot].key_gate and (
                        other in b.key_group.held or (second and second[3].release_at is None)):
                    return b.release_gate(gate)
            if (self.physical_key is None and b.pads[b.primary_sound(b.control_slot)].key_gate
                    and (gate in b.key_group.held or (voice and voice[3].release_at is None))):
                b.release_gate(gate)
            else:
                b.trigger(offset, key=gate)

    @property
    def envelope_preview(self):
        """Pad hits retarget the editor. Pitched notes keep its instrument."""
        b = self.bank
        if (b.slice_count or b.recording or b.record_button.source is not None
                or b.key_mode_holds or self.context_help or self.monitor or self.menu.open):
            return False
        if self.envelope_slot is not None:
            return b.chromatic is None or self.envelope_slot == b.chromatic
        if b.dialog_open:
            return False
        if self.mode == 'live' and self.slot_page:
            return self.live_row < len(live.MIXER) and tuple(live.MIXER)[self.live_row] in ('attack','release')
        return not self.mode and getattr(getattr(b, 'panel', None), 'editing_fade', False)

    def preview_note(self, key):
        """Play with the same gate identities as the grid, including tap-to-release."""
        if key in FUNCTIONS and FUNCTIONS[key] < self.bank.slot_count:
            self.hit_slot(FUNCTIONS[key], terminal_digit=True)
        elif not isinstance(key, str) or len(key) != 1:
            return False
        elif self.bank.pad_layout == pad_layout.PIANO and key in pad_layout.PIANO_KEYS:
            self.piano_key(pad_layout.PIANO_KEYS.index(key))
        elif self.calculator and self.keymap.get(key, '').startswith(('Page pad ', 'Play slot ')):
            self.pad(key)
        elif not self.calculator and self.shortcuts.get(key, '').startswith(('Page slot ', 'Play slot ')):
            grid_keys.run(self, self.shortcuts[key], terminal_digit=True)
        elif key in ('p', 'P', ' ') and self.bank.chromatic is not None:
            self.play_key(0, 'play')
        else:
            return False
        return True

    def library_key(self, key, keymap=None):
        """Return to the grid on a note or the shortcut that opened the library."""
        if key == ' ':
            self.command(' ')
            return True
        if key in FUNCTIONS or (self.bank.pad_layout == pad_layout.PIANO
                                and isinstance(key, str) and key in pad_layout.PIANO_KEYS):
            return self.preview_note(key)
        if not isinstance(key, str):
            return False
        mapped = calculator.terminal_button(key)
        action = self.letters.get(key.lower()) or (
            keymap.get(mapped) if keymap else self.shortcuts.get(key))
        if action == 'Sample library':
            return True
        if action == 'Play selected' or (action and action.startswith(('Page pad ', 'Page slot ', 'Play slot '))):
            if keymap and action == keymap.get(mapped):
                self.pad(mapped)
            else:
                grid_keys.run(self, action, terminal_digit=True)
            return True
        return False

    @property
    def menu_performance(self):
        """A menu may keep its cursor while the keyboard plays the selected sound."""
        b = self.bank
        panel = getattr(b, 'panel', None)
        return (not self.context_help and self.mode not in ('delete', 'quit', 'duplicate', 'paste', 'search')
                and not b.recording and b.record_button.source is None
                and getattr(panel, 'allow_performance', True))

    @property
    def menu_notes(self):
        b = self.bank
        return (self.menu_performance and not b.slice_count
                and (b.chromatic is not None or bool(b.key_mode_holds) or self.envelope_preview))

    def menu_keyboard(self, key, *, settings=False):
        """Offer unclaimed terminal keys to Key Mode, without running grid commands."""
        if not self.menu_performance:
            return False
        if self.calculator and self.keymap.get(key) in calculator.NAVIGATE:
            return False
        if self.bank.pad_ab and not settings and key in ('(', ')'):
            self.controller_notice(self.bank.select_layer('A' if key == '(' else 'B'))
            return True
        piano = self.bank.pad_layout == pad_layout.PIANO
        if ((not settings and self.calculator and self.keymap.get(key) == 'Key Mode')
                or (isinstance(key, str) and self.letters.get(key.lower()) == 'Key Mode'
                    and not (piano and key in pad_layout.PIANO_KEYS))):
            self.command('c')
            return True
        if not self.menu_notes:
            return False
        # Keep e.g. D for Default, S for Save and F for Favorite in menus.
        if settings and key not in FUNCTIONS:
            return False
        if key in ('f','F') and self.menu.open and (self.menu.group or self.menu.open == 'strip'):
            return False
        return self.preview_note(key)

    def turn_page(self):
        if self.bank.key_mode_holds:
            with self.bank.lock:
                self.bank.layer_cursor = pad_layout.grid(self.bank).turn(self.selected)
            return
        if self.bank.chromatic is not None:
            self.bank.key_octave ^= 1
            self.say(self.bank.key_status(note=''))
        else:
            self.select(pad_layout.grid(self.bank).turn(self.selected))

    @property
    def on_grid(self):
        return not (self.mode or self.menu.open or self.monitor or self.context_help or
                    self.bank.dialog_open or getattr(getattr(self.bank, 'panel', None), 'modal', False))

    @property
    def sequencer_open(self):
        panel = getattr(self.bank, 'panel', None)
        return ((self.mode == 'seq' and self.sequence.page is None) or
                getattr(getattr(panel, 'tool', None), 'kind', '') == 'steps')

    def controller_notice(self, message):
        self.say(message)
        panel = getattr(self.bank, 'panel', None)
        if panel and (not panel.modal or self.sequencer_open):
            panel.touch()
            panel.notice(message)
            panel.poll()

    def hit_slot(self, index, *, terminal_digit=False):
        b = self.bank
        if not 0 <= index < b.slot_count:
            return self.say(f'Pad {index+1} needs more Sample slots in Pad layout')
        if self.clipboard_actions:
            # Resolve the address first. Never send an edit through trigger(),
            # even for an empty slot, a recording pad or a pitched piano key.
            if len(self.clipboard_actions) != 1:
                return self.controller_notice('Hold just one')
            if b.record_button.source is not None or b.recording:
                return self.controller_notice('Exit Record')
            action = self.clipboard_actions[0]
            if action in calculator.PAIR_ACTIONS:
                return self.shortcut(calculator.PAIR_ACTIONS[action], slot=index)
            return self.shortcut(grid_keys.COMMANDS[action], slot=index)
        with b.lock:
            if b.key_mode_holds and b.record_button.source is None:
                return self.say(b.choose_layer(index))
            if b.chromatic is not None:
                return self.play_key(index, ('pad', index))
            self.select(index)
            if b.pad_ready(index) or b.record_button.source is not None or b.holding_b:
                identity = index if self.physical_key is None else self.physical_key
                gate = (self.source, identity)
                second = b.secondary_sound(index)
                if (terminal_digit and b.record_button.source is None
                        and (b.gates[index] == gate or (second is not None and b.gates[second] == gate))):
                    b.release_gate(gate)
                else:
                    b.trigger(index, key=gate)

    def pad_key(self, index):
        if index >= self.bank.slot_count:
            return self.say(f'Pad {index+1} needs more Sample slots in Pad layout')
        if self.bank.chromatic is not None:
            return self.play_key(index, ('pad', index))
        self.select(index)

    def strip_arrow(self, code, *, fine=False, held=0):
        dy, dx = ARROWS[code]
        if self.bank.modifier_arrow(dx, dy):
            self.terminal_arrow = None
            if self.bank.seq.browsed_at is not None and self.bank.tempo_holds and dy:
                self.sequence.sync_cursor(self.bank.seq)
                self.sequence.back = False
                self.until = 0
                return
            self.say(self.bank.live_notice)
            return
        if self.physical_key is None and self.source == 'terminal':
            # Curses/SSH has no release events. Only a stream of actual repeat
            # codes can accelerate a value. Never schedule an extra key press.
            now = time.monotonic()
            target = grid_keys.navigation_target(self.bank)
            last = self.terminal_arrow
            start = now
            if dy and target and last and last[:2] == (code, target) and 0 <= now-last[3] <= .15:
                start = last[2]
                held = now - start
            self.terminal_arrow = (code, target, start, now) if dy else None
        self.until = 0
        grid_keys.move_strip(self, dx, dy, fine=fine, held=held)
        # Mapped keys use Controls even without a terminal. Surface a blocked
        # edit on the physical display, just like a direct panel button.
        panel = getattr(self.bank, 'panel', None)
        if self.until and panel and not panel.modal:
            panel.notice(self.notice)

    def open_strip_menu(self):
        panel = getattr(self.bank, 'panel', None)
        if panel:
            panel.strip_until = panel.until = 0
        self.menu.group = self.menu.section = None
        self.menu.back.selected = False
        self.menu.group_row = 0
        self.menu.open, self.menu.parent = not panel, False
        if panel:
            panel.midi_menu(True)
            panel.poll()

    @property
    def piano_active(self):
        return (self.bank.pad_layout == pad_layout.PIANO and not
                (self.mode not in ('', 'delete', 'quit') or self.context_help or
                 self.menu.open or self.monitor or self.bank.dialog_open or
                 getattr(getattr(self.bank, 'panel', None), 'modal', False)))

    def piano_key(self, offset):
        if self.clipboard_actions:
            return self.hit_slot(offset)
        # Reuse the normal page actions for gate releases, armed takes, slices
        # and Key Mode. A terminal without key-up uses tap again to release.
        if self.mode in ('delete', 'quit'):
            # Plain piano keys must never confirm a shifted destructive action.
            self.mode = ''
        return grid_keys.run(self, f'Page slot {offset+1}', terminal_digit=self.physical_key is None)

    def pad(self, key, *, action=None, fine=False, held=0):
        if action is None:
            action = self.keymap[key]
        if not self.bank.pad_ab and action in layers.PAD_ACTIONS:
            return
        if action in layers.ACTIONS:
            button = (self.source, self.physical_key) if self.physical_key is not None else None
            return self.controller_notice(self.bank.select_layer(action[-1], button=button))
        if (action == 'Disabled' and key in calculator.PIANO_HID
                and (self.piano_active or (self.bank.pad_layout == pad_layout.PIANO
                                          and (self.menu_notes or self.bank.browsing_wavs)))
                and key in calculator.piano_shortcuts(self.keymap)):
            return self.piano_key(calculator.PIANO_HID[key])
        if action == 'Play selected' and self.menu_notes and self.bank.chromatic is not None:
            return self.play_key(0, 'play')
        if action == 'Sample library' and self.physical_key is not None:
            if self.on_grid:
                with self.bank.lock:
                    self.bank.library_steps.press((self.source, self.physical_key))
                panel = getattr(self.bank, 'panel', None)
                if panel:
                    panel.touch()
            return
        if action in ('Record mix to WAV', 'Sample library', 'Undo latest', 'Redo latest'):
            return grid_keys.run(self, action)
        if action in bgwxchords.ACTIONS:
            if not self.on_grid:
                return
            chords = self.bank.chords
            if self.physical_key is None:
                return self.say(chords.tap(self.bank, action))
            with self.bank.lock:
                button = (self.source, self.physical_key)
                message = chords.button(self.bank, button, bgwxchords.ACTIONS[action])
            if message:
                return self.say(message)
            return
        if action in calculator.CLIPBOARD_ACTIONS:
            panel = getattr(self.bank, 'panel', None)
            if action in ('Copy pad', 'Paste pad') and getattr(panel, 'library_open', False):
                return panel.action('Copy' if action == 'Copy pad' else 'Paste')
            if self.on_grid:
                if self.physical_key is None:
                    return self.say('Tab > Edit pad > Pad tools > Copy / paste')
                self.bank.clipboard_holds[self.source, self.physical_key] = action
                # The overlay follows the physical key. A timed notice could
                # encourage a paste even after a release or disconnect.
                if panel:
                    panel.touch()
                    panel.poll()
                return
            return
        if action == 'Tap tempo' and self.physical_key is not None:
            self.bank.tempo_button((self.source, self.physical_key), True)
            return
        if action == 'Key Mode' and self.physical_key is not None:
            self.bank.key_mode_button((self.source, self.physical_key), True)
            return
        if action in sq.ACTIONS:
            if action == sq.CLEAR and not (self.on_grid or self.sequencer_open):
                return
            button = (self.source, self.physical_key) if self.physical_key is not None else None
            result = sq.perform(self.bank, action, button=button)
            if action in (sq.UNDO, sq.CLEAR):
                return self.controller_notice(result)
            return self.say(result)
        if action in calculator.NAVIGATE:
            import pad_navigation as nav
            return self.strip_arrow(nav.CODES[calculator.NAVIGATE[action]], fine=fine, held=held)
        if action == 'Open menu':
            if not (self.mode or self.monitor or self.menu.open or
                    getattr(getattr(self.bank, 'panel', None), 'modal', False)):
                self.open_strip_menu()
            return
        if action == 'Escape':
            panel = getattr(self.bank, 'panel', None)
            if self.monitor and not self.menu.parent:
                self.monitor = False
            elif self.mode or self.menu.open or self.monitor or (panel and panel.modal):
                return self.press(chr(27), physical=False)
            return
        i = self.selected
        if action == 'Switch page' and self.bank.key_mode_holds:
            return self.turn_page()
        if self.bank.chromatic is not None:
            if action == 'Switch page':
                with self.bank.lock:
                    self.bank.key_octave ^= 1
                    self.say(self.bank.key_status(note=''))
                return
            if (not self.clipboard_actions and action.startswith(('Page pad ', 'Play slot '))
                    and pad_layout.key_target(self.bank) is not None):
                offset = int(action.split()[-1]) - 1 + (pad_layout.grid(self.bank).size if self.bank.slice_count else 12)*self.bank.key_octave
                return self.play_key(offset, ('numpad', key))
        if action == 'Switch page':
            self.select(pad_layout.grid(self.bank).turn(i))
        elif action in ('Next slot', 'Previous slot'):
            self.select((i + (1 if action == 'Next slot' else -1)) % self.bank.slot_count)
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

    def open_tools(self):
        from sample_tools import SampleTools
        try:
            self.sample_tools = SampleTools(self.bank, self.sound)
        except ValueError as exc:
            self.say(str(exc))
            return False
        self.mode = 'sample_tools'
        return True

    def trim_key(self, key):
        bank = self.bank
        if key in ('j', 'J'):
            try:
                self.clip.join.play(bank, self.sound)
                self.say('Loop join · seam only · J replay · S stop')
            except ValueError as exc:
                self.say(str(exc))
            return
        if key in ('z', 'Z', 'q', 'Q', chr(27), 'Enter', chr(10), chr(13), curses.KEY_ENTER):
            self.mode, self.trim_return = self.trim_return, ''
            if not self.mode and self.menu.parent:
                self.menu.resume(self)
            return
        with bank.lock:
            if key in ('e', 'E'):
                if bank.recording or bank.readonly:
                    self.say('Choose a writable finished clip')
                    return
                return 'sample'
            self.clip.key(self, key.lower() if isinstance(key, str) else key)

    def paste(self, dest, kind, version, *, mapped=False):
        import samples
        try:
            if kind == 'paste_both':
                import slot_presets
                return self.say(slot_presets.paste_both(self.bank, dest, version))
            samples.edit(self.bank, dest, kind, None, expected_version=version)
            self.say(f'Pasted pad {layers.label(dest)}' if mapped else f'Pasted to pad {layers.label(dest)}. U undoes.')
        except ValueError as exc:
            self.say(str(exc))

    def shortcut(self, key, *, slot=None):
        import samples
        mapped = slot is not None
        b, i = self.bank, self.bank.sound_slot(slot) if mapped else self.sound
        panel = getattr(b, 'panel', None) if mapped else None
        if panel:
            panel.touch()
        try:
            if key == 'copy_both':
                import slot_presets
                self.say(slot_presets.copy_both(b, layers.pad_number(i)))
            elif key == chr(25):
                samples.copy_slot(b, i)
                self.say(f'Copied pad {layers.label(i)}' + ('' if mapped or self.ssh else '. Ctrl+P pad / Ctrl+A sound'))
            elif key in (chr(16), chr(1), 'paste_both'):
                if key == 'paste_both':
                    import slot_presets
                    i, kind = layers.pad_number(i), key
                    occupied, version = slot_presets.pair_request(b, i)
                else:
                    if not b.clipboard:
                        raise ValueError('Copy a pad first' if mapped or self.ssh else 'Copy a pad with Ctrl+Y first')
                    kind = 'paste' if key == chr(16) else 'paste_audio'
                    with b.lock:
                        occupied, version = bool(b.lengths[i]), b.version
                if b.confirm_paste and occupied:
                    if panel:
                        # Both the display and the TUI can answer this prompt.
                        panel.confirm = (kind, i, version)
                        panel.poll()
                    else:
                        self.paste_request = i, kind, version
                        self.mode = 'paste'
                    return
                self.paste(i, kind, version, mapped=mapped)
            elif key in (chr(14), chr(18)):
                owner = 'resample' if key == chr(18) else 'terminal'
                if b.recording and b.owner == owner:
                    b.release(owner)
                    return
                slot = b.record_empty(owner, i)
                label = 'Resampling' if owner == 'resample' else 'Recording'
                self.say(f'{label} pad {layers.label(b.sound_slot(slot))}. R finishes.')
            else:
                return 'next_bank' if key == '}' else 'previous_bank'
        except (ValueError, OSError) as exc:
            self.say(str(exc))
        if panel:
            panel.notice(self.notice)
            panel.poll()

    def press(self, key, *, physical=True, keyboard=None):
        # Resolve letter actions once. Menu commands, controller bindings and
        # text editors must retain their canonical keys even with a custom map.
        if keyboard is None:
            keyboard = physical and self.source == 'terminal'
        if keyboard and key in ('+', '-') and (
                self.mode in ('', 'live', 'help', 'inputs', 'sample_tools', 'search') or
                (self.mode == 'seq' and self.sequence.page is not None)):
            # Normalize before repeat tracking so + and Up accelerate alike.
            # Keep custom numpad bindings and leave actual HID events to Router.
            from pad_navigation import CODES, SIGN_ARROWS
            binding = self.keymap.get(key) if physical and self.calculator else None
            if binding in calculator.NAVIGATE:
                key = CODES[calculator.NAVIGATE[binding]]
            elif binding is None or binding == calculator.DEFAULTS[key] or not self.on_grid:
                key = SIGN_ARROWS[key]
        if key not in ARROWS and not (self.calculator and self.keymap.get(key) in calculator.NAVIGATE):
            self.terminal_arrow = None
        # Only a literal local Ctrl shortcut may edit directly. SSH, a mapped
        # letter or a digit cannot demonstrate a physical button overlap.
        local_clipboard = keyboard and not self.ssh and key in grid_keys.CLIPBOARD_KEYS
        store_mutes, self.store_mutes = self.store_mutes, None
        if key == chr(12) and terminal_size.size(self.terminal_options):
            self.fit_terminal = not self.fit_terminal
            return
        if terminal_size.blocked_editor(self):
            # Never dispatch a hidden edit or reset, including on resize between frames.
            if key in (27, chr(27), 'Enter', chr(10), chr(13), curses.KEY_ENTER,
                       curses.KEY_LEFT, 'q', 'Q'):
                self.context_help = self.monitor = False
                if self.mode == 'trim':
                    return self.trim_key(chr(27))
                self.mode = ''
                if self.menu.parent:
                    self.menu.resume(self)
            elif key in ('s', 'S'):
                # Keep the performance stop available without leaving the editor.
                editor = self.mode
                self.command('s')
                self.mode = editor
            return
        if keyboard and self.bank.tempo_holds and self.sequencer_open:
            # A mapped controller can hold Tempo while the terminal supplies
            # the direction. Without that hold the step editor owns +/-.
            from pad_navigation import CODES, tempo_arrow
            mapping = self.keymap if physical and self.calculator else calculator.DEFAULTS
            direction = calculator.tempo_direction(key, mapping.get(key))
            if direction or key in ARROWS:
                return tempo_arrow(self, CODES[direction] if direction else key)
        if keyboard and not store_mutes and self.envelope_preview and self.preview_note(key):
            return
        if self.bank.pad_ab and keyboard and self.on_grid and key in ('(', ')'):
            return self.controller_notice(self.bank.select_layer('A' if key == '(' else 'B'))
        if keyboard and isinstance(key, str) and len(key) == 1 and self.piano_active:
            if key == chr(5):  # Ctrl+E opens the sequencer when semicolon is a pad.
                return self.command(';')
            if key == '"':  # Shift+quote keeps monitoring one key away.
                return self.command("'")
            if key in pad_layout.PIANO_KEYS:
                return self.piano_key(pad_layout.PIANO_KEYS.index(key))
        if (keyboard and isinstance(key, str) and key.lower() in self.letters and
                self.mode in ('', 'delete', 'quit') and not (self.monitor or self.menu.open or
                getattr(getattr(self.bank, 'panel', None), 'modal', False))):
            action = self.letters[key.lower()]
            if action not in grid_keys.COMMANDS:
                self.mode = ''
                return grid_keys.run(self, action, terminal_digit=True)
            key = grid_keys.COMMANDS[action]
            physical = False
        if (key in ('Enter', chr(10), chr(13), chr(27)) and not self.mode and not self.monitor
                and not self.menu.open and not getattr(getattr(self.bank, 'panel', None), 'modal', False)):
            if key == chr(27):
                if self.bank.chord_strip:
                    return grid_keys.adjust_strip(self, 1, key=key_strip.CHORD_BACK)
            elif not self.calculator and grid_keys.strip_key(self.bank) in ('menu', *key_strip.PAGES):
                return grid_keys.adjust_strip(self, 1)
        panel = getattr(self.bank, 'panel', None)
        if getattr(panel, 'library_open', False):
            from sample_library import next_page
            keymap = self.keymap if physical and self.calculator else None
            if keyboard and self.library_key(key, keymap):
                panel.midi_menu(False)
                return
            if keymap and keymap.get(key) in ('Copy pad', 'Paste pad'):
                return self.pad(key)
            if keyboard and (keymap or self.shortcuts).get(key) == 'Switch page':
                panel.touch()
                return next_page(self.bank)
            if key in ('c', 'C', chr(25)):
                return panel.action('Copy')
            if key in ('v', 'V', chr(22)):
                return panel.action('Paste')
        directional = (self.monitor or self.context_help or
                       self.mode in ('inputs', 'help', 'sample_tools', 'paste', 'duplicate', 'quit', 'delete'))
        if physical and self.calculator and (directional or self.menu.open or (panel and panel.modal)):
            from pad_navigation import menu_code
            code = menu_code(self.keymap, key, panel=not self.menu.open)
            if code is not None:
                return self.press(chr(code) if code < 256 else code, physical=False)
        if (keyboard and (self.menu.open or (panel and panel.modal))
                and self.menu_keyboard(key)):
            return
        if physical and self.calculator and key in (chr(8), chr(127)) and self.keymap.get('Backspace') == 'Escape' and self.mode != 'trim':
            return self.pad('Backspace')
        if physical and self.calculator and self.keymap.get(key) == 'Escape':
            return self.pad(key)
        if panel:
            panel.touch()
            if not (self.mode or self.menu.open or self.monitor):
                if key in (chr(7), chr(9)):
                    if panel.modal:
                        panel.midi_menu(False)
                    else:
                        self.open_strip_menu()
                    return
                if panel.modal:
                    from panel_controls import BUTTON
                    direction = {curses.KEY_LEFT:'Left', curses.KEY_RIGHT:'Right',
                                 curses.KEY_UP:'Up', curses.KEY_DOWN:'Down', 'Enter':'OK',
                                 curses.KEY_ENTER:'OK', chr(10):'OK', chr(13):'OK',
                                 chr(27):'Back', 27:'Back'}.get(key)
                    if direction:
                        panel.navigate(BUTTON[direction])
                        panel.poll()
                        return
                    if keyboard:
                        if key in ('q','Q'):
                            panel.navigate('A')
                        return
        if self.mode in ('paste', 'duplicate', 'quit', 'delete'):
            if key == curses.KEY_LEFT:
                key = chr(27)
            elif key in (curses.KEY_RIGHT, curses.KEY_ENTER, 'Enter', chr(10), chr(13)):
                key = {'quit': 'q', 'delete': 'd'}.get(self.mode, 'Enter')
        if self.mode == 'paste':
            dest, kind, version = self.paste_request
            self.mode = ''
            if key not in ('Enter', chr(10), chr(13)):
                return self.say('Paste cancelled')
            if kind != 'paste_both' and version != self.bank.version:
                return self.say('Project changed. Paste again.')
            return self.paste(dest, kind, version)
        if not (self.mode or self.menu.open or self.monitor) and key in (
                *grid_keys.CLIPBOARD_KEYS, chr(14), chr(18), '{', '}'):
            if key in grid_keys.CLIPBOARD_KEYS and not local_clipboard:
                return self.say('Tab > Edit pad > Pad tools > Copy / paste')
            return self.shortcut(key)
        if key == curses.KEY_MOUSE:
            try:
                _, x, y, _, state = curses.getmouse()
                if isinstance(getattr(self, 'win', None), terminal_size.Canvas):
                    top, left = self.win.origin
                    y, x = y-top, x-left
            except curses.error:
                return
            if not self.on_grid or not state & curses.BUTTON1_PRESSED:
                return
            if self.monitor_button:
                row, start, end = self.monitor_button
                if row == y and start <= x < end:
                    return self.toggle_input()
            for row, start, end, action in self.grid_buttons:
                if row == y and start <= x < end:
                    if action in ('A','B','A+B'):
                        return self.controller_notice(self.bank.select_layer(action))
                    return self.strip_arrow(action)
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
        if self.mode == 'sample_tools':
            result = self.sample_tools.press(key)
            if result is not None:
                self.mode = ''
                if self.menu.parent:
                    self.menu.resume(self)
                if result:
                    self.say(result)
            return
        if self.mode == 'seq':
            if key in FUNCTIONS and self.bank.record_button.source is None:
                self.hit_slot(FUNCTIONS[key])
                self.mode = 'seq'
                return
            return self.sequence.key(self, key)
        if self.mode == 'help' and key == curses.KEY_LEFT:
            key = chr(27)
        if (self.context_help or self.monitor) and key in (curses.KEY_LEFT, curses.KEY_RIGHT, chr(27)):
            key = 'Enter'
        if (self.context_help or self.monitor or self.mode == 'help') and key in ('Enter', chr(10), chr(13), curses.KEY_ENTER):
            key = chr(27) if self.context_help else 'q'
        if self.context_help:
            self.context_help = False
            return
        if key in ('h','H','?') and (self.mode == 'live' or self.monitor):
            self.context_help = True
            return
        if key == '?' and self.mode in ('', 'help'):
            self.search_return = self.mode
            self.mode, self.query, self.result = 'search', '', 0
            return
        if self.mode == 'live' and self.live_row == len(live.MIXER if self.slot_page else live.SESSION):
            if key in ('Enter', chr(10), chr(13), curses.KEY_ENTER, curses.KEY_RIGHT, curses.KEY_LEFT):
                self.live_row = 0
                key = chr(27)
        returning = (key in (chr(27), 'q', 'Q') or
                     (self.mode == 'help' and key in ('h', 'H')) or
                     (self.mode == 'live' and key in (':', 'v', 'V')) or
                     (self.monitor and key in ('w', 'W')))
        if self.menu.parent and self.mode != 'trim' and returning and not self.help_return:
            self.mode, self.monitor = '', False
            self.menu.resume(self)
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
            return self.open_strip_menu()
        if self.mode == 'trim':
            if key in FUNCTIONS:
                return self.pad_key(FUNCTIONS[key])
            if self.calculator and physical and isinstance(key, str) and key in '0123456789' and key in self.keymap:
                return self.pad(key)
            return self.trim_key(key)
        if self.mode == 'live':
            if self.slot_page and key in ('g', 'G'):
                if not store_mutes:
                    self.store_mutes = self.bank.seq
                return
            if self.slot_page and key in ('1', '2', '3', '4'):
                try:
                    with self.bank.lock:
                        if store_mutes and self.bank.seq is not store_mutes:
                            raise ValueError('Project changed. Select the group again.')
                        self.say(self.bank.mute_group(int(key)-1, store=bool(store_mutes)))
                except ValueError as exc:
                    self.say(str(exc))
                return
            if key in (':', 'v', 'V', 'q', 'Q', chr(27)):
                self.mode = ''
                return
            if key == chr(9):
                self.slot_page = not self.slot_page
                self.live_row = 0
                return
            if key in ('Enter', chr(10), chr(13), curses.KEY_ENTER):
                if self.slot_page:
                    self.selected = self.bank.control_slot
                    self.trim_return, self.mode = 'live', 'trim'
                elif live.session_field(self.live_row):
                    return 'session_setting'
                return
            if self.slot_page and key in ('z', 'Z'):
                with self.bank.lock:
                    self.bank.mute.clear()
                    self.bank.solo.clear()
                return
            if key in ARROWS:
                fields = live.MIXER if self.slot_page else live.SESSION
                dy, dx = ARROWS[key]
                self.live_row = (self.live_row + dy) % (len(fields)+1)
                with self.bank.lock:
                    self.bank.live_notice = ''
                    if dx:
                        name = list(fields)[self.live_row]
                        value = live.step_value(self.bank, name, dx)
                        self.bank.live_notice = live.apply(self.bank, name, value, relative=True)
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
            if key in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE,
                       curses.KEY_NPAGE, curses.KEY_HOME, curses.KEY_END):
                step = max(1, self.win.getmaxyx()[0] - 3) if self.win else 10
                if key == curses.KEY_HOME:
                    self.monitor_offset = 0
                elif key == curses.KEY_END:
                    self.monitor_offset = 1000000  # Drawing clamps to the last page.
                else:
                    self.monitor_offset = max(0, self.monitor_offset + {
                        curses.KEY_UP: -1, curses.KEY_DOWN: 1,
                        curses.KEY_PPAGE: -step, curses.KEY_NPAGE: step}[key])
                return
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
        if not self.mode and not self.monitor and key == chr(11):
            return 'layer'
        if not self.mode and not self.monitor and key == chr(6):
            return grid_keys.run(self, 'Performance view')
        if not self.mode and not self.monitor and key == curses.KEY_HOME:
            return grid_keys.reset_strip(self)
        if not self.mode and not self.monitor and key in ('<','>'):
            return grid_keys.adjust_strip(self, 1 if key == '>' else -1, fine=True)
        if key in ARROWS and not self.mode and not self.monitor:
            return self.strip_arrow(key)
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
            mapped = calculator.terminal_button(key)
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
        i = self.sound
        if key == "'":
            self.toggle_input()
        elif key == ';':
            self.mode = 'seq'
            self.sequence.lane = self.selected
            self.sequence.page = None
            self.sequence.back = False
            self.sequence.sync_cursor(self.bank.seq)
        elif key == 'z':
            self.mode = 'trim'
        elif key == 'v':
            return 'settings'
        elif key == ':':
            self.slot_page, self.live_row = False, 0
            self.mode = 'live'
            bank.live_notice = ''
        elif key == 'o':
            if getattr(bank, 'inputs', None):
                self.input_row = 0
                self.input_choice = bank.inputs.mode
                self.input_edit = False
                self.mode = 'inputs'
                return
            if self.virtual:
                return 'routes'
            self.say('Start with sampi --virtual-input to route apps')
        elif key in ('e', 'y', 'g'):
            if bank.recording or bank.pedal:
                self.say('Release pedal and finish recording')
            elif bank.readonly and key != 'y':
                self.say('Read-only project')
            else:
                return {'e': 'sample', 'y': 'effects', 'g': 'banks'}[key]
        elif key in ('m','a'):
            if bank.recording:
                self.say('Finish recording before configuration')
            else:
                return 'audio' if key == 'a' else 'midi'
        elif key == 'd':
            with bank.lock:
                # MIDI/HID can switch pads or sides between the two D presses.
                i = self.sound
                target = (bank.load_generation, bank.version, i, bank.layers_linked)
                if bank.pads[i].locked:
                    self.say(f'Sample #{layers.label(i, padded=False)} locked. Unlock in Shortcuts.')
                elif prior == 'delete' and self.delete_target == target:
                    self.say('Deleted' if bank.edit(i, 'delete') else 'Cannot delete')
                else:
                    self.delete_target = target
                    self.mode = 'delete'
        elif key in ('[', ']'):
            try:
                i = bank.setting_slot(i)
                value = bank.change_level(i, 5 if key == ']' else -5)
                if bank.linked_pair(i):
                    self.say('A+B level ' + grid_keys.strip_parts(self, 'level')[-1])
                else:
                    self.say(f'Slot {layers.label(i, padded=False)} volume {value}%')
            except ValueError as exc:
                self.say(str(exc))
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
                self.say(f'{bank.tempo} BPM' if len(bank.taps) > 1 else grid_keys.hints(self,'Tap B again'))
        elif key == 'h':
            self.help_page = self.help_top = 0
            self.mode = '' if prior == 'help' else 'help'
        elif key == 'q':
            import project_settings
            project_settings.observe(bank)
            if bank.version == self.saved or bank.autosave or prior == 'quit':
                return 'quit'
            self.mode = 'quit'
        elif key == '\x1b':
            bank.stop()
        elif key == 'r':
            with bank.lock:
                if bank.readonly:
                    self.say(bank.no_record_input())
                elif bank.record_button.source == 'hat-latch' and getattr(bank, 'panel', None):
                    # The shared menu can arm a take from the terminal or HID.
                    # Finish it using the same owner the LCD assigned.
                    bank.panel.action('Record')
                elif bank.owner in ('terminal', 'resample') and owner == 'terminal':
                    bank.release(bank.owner)
                else:
                    source = (self.source, self.physical_key)
                    self.say(bank.record_button.press(bank, source, self.physical_key is not None))
        elif key == 'l':
            if bank.chromatic is not None:
                self.say('Loop disabled in Key Mode')
            elif not bank.control_loop(i):
                self.say('Choose a recorded slot')
        elif key in ('p', ' '):
            if bank.chromatic is not None:
                return self.play_key(0, 'play')
            # SSH terminals have no portable key-up event. Tap again to release.
            gate = (self.source, self.selected if self.physical_key is None else self.physical_key)
            if self.physical_key is None and any(bank.gates[j] == gate for j in bank.sounds(self.selected)):
                bank.release_gate(gate)
            elif (bank.looping[i] and bank.pads[i].mode != 'loop'
                  and bank.record_button.source is None and not bank.holding_b):
                # P/Space is an explicit audition, separate from hitting a pad.
                bank.preview(i, key=gate)
            else:
                bank.trigger(self.selected, key=gate)
        elif key == 's':
            with bank.lock:
                if layers.pad_number(bank.target) == self.selected:
                    if bank.owner == owner:
                        bank.release(owner)
                    else:
                        self.say('Release the recording control first')
                else:
                    for j in bank.sounds(self.selected):
                        bank.forget_voices(j)
                        bank._remove_loop(j)
                        bank.positions[j] = bank.lengths[j]
        elif key == 't':
            if not bank.set_sync(not bank.sync):
                self.say('Stop loops before switching sync')
        elif key in ('+', '=', '-'):
            try:
                self.gain.level = adjust_master(self.gain, '-' if key == '-' else '+', step=1)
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
            voices = {layers.pad_number(v[0]) for v in b.voices.values()}
            for i in range(b.slot_count):
                size = b.lengths[b.display_sound(i)]
                state = 'READY' if size else 'EMPTY'
                if i == layers.pad_number(b.target):
                    state = 'ARM' if b.armed else 'REC'
                    size = b.lengths[b.target]
                elif i in b.seq.launches:
                    state = 'WAIT'
                elif any(b.looping[j] for j in b.sounds(i)):
                    state = 'LOOP' if any(b.looping[j] and (b.starts[j] is None or b.starts[j] <= b.clock)
                                          for j in b.sounds(i)) else 'WAIT'
                elif i in voices or any(b.display_position(j) < b.lengths[j] for j in b.sounds(i)):
                    state = 'PLAY'
                pads.append((state, size))
            return pads, self.selected, b.sync, b.clock, b.cycle, b.pedal, b.peak, b.version


def configure(win, action, bank, controls):
    from midi_settings import Editor
    try:
        with Editor(bank) as editor:
            return _configure(win, action, bank, controls, editor)
    except ValueError as exc:
        controls.say(str(exc))


def _draw_mapping(win, editor, values, fields, row, warning):
    import midi_settings
    height, width = win.getmaxyx()
    active, status, details = editor.activity(values)
    dirty = '*' if values != editor.bank.mapping else ''
    title = 'Sampi / MIDI' if width >= 40 else 'MIDI'
    lines = [f'{title}{dirty}  |  Triggers paused', status,
             details or 'Listening on all inputs']
    first = len(lines)
    help_line = ('L Learn  F Find  D Defaults  Enter Save  Esc Back' if width >= 50
                 else 'L Learn  F Find  D Reset' if width >= 25 else 'L Learn  F Find')
    guide = '← back  → menu  +/- move  Enter save  Esc back'
    count = max(1, height - first - 2)
    start = max(0, row - count + 1)
    for k in (fields + [None])[start:start+count]:
        if k is None:
            lines.append('  Back (discard edits)')
            continue
        value = values[k]
        if k in ('play', 'loop'):
            size = editor.bank.slot_count
            first_note, loop_note = midi_settings.note_ranges(values, size)
            actual = first_note if k == 'play' else loop_note
            number = f'N{actual}-{actual+size-1}'
            if actual != value:
                number += f' ({value})'
        elif k == 'root':
            number = f'N{value}'
        else:
            number = f'CC {value}'
        marker = '?' if editor.field == k else '>' if active == k else ' '
        label = midi_settings.LABELS[k].removesuffix(' CC')
        lines.append(f'{marker} {number:8} {label}')
    lines.extend((help_line, warning or guide))
    win.erase()
    for i, line in enumerate(lines[:height]):
        if width > 1:
            style = curses.A_REVERSE if i == row - start + first else 0
            if line.startswith('>') or (i == 1 and editor.latest):
                style |= curses.A_BOLD
            win.addnstr(i, 0, line, width - 1, style)
    win.refresh()
    return active


def _configure(win, action, bank, controls, editor):
    import midi_settings
    import audio_settings as settings
    import config_schema
    from sampi_config import adjust_number, choose
    from sampler_menu import navigation_key
    fields = midi_settings.mapping_fields(midi_settings.DEFAULTS, bank.pad_ab)
    options = {k:list(range(113 if k in ('play','loop') else 128)) for k in fields}
    values = bank.mapping.copy()

    def assign(key, number):
        proposal = midi_settings.menu_assign(win, choose, values, key, number)
        if proposal is None:
            return False
        values.update(proposal)
        return True

    row, warning = 0, ''
    while True:
        learned = editor.take()
        if learned:
            field, number = learned
            if number in options[field]:
                warning = (f'Learned {number}. Enter saves, Esc cancels.'
                           if assign(field, number) else 'Mapping unchanged.')
            else:
                warning = 'Choose a first note from 0 to 112.'
        active = _draw_mapping(win, editor, values, fields, row, warning)
        code = navigation_key(win.getch(), horizontal=False)
        if code == curses.KEY_LEFT:
            code = 27
        elif code == curses.KEY_RIGHT:
            if row == len(fields):
                return
            editor.arm(None)
            field = fields[row]
            choice = choose(win, midi_settings.LABELS[field], [
                'Adjust number', 'Learn', 'Save mapping', 'Find active control', 'Use defaults'])
            if choice is None:
                continue
            if choice == 0:
                try:
                    spec = config_schema.FIELDS['midi_' + field]
                    value = adjust_number(win, spec, values[field])
                    spec.check(value)
                    if value != values[field]:
                        assign(field, value)
                    warning = ''
                except ValueError as exc:
                    warning = str(exc)
                continue
            code = (None, ord('l'), 10, ord('f'), ord('d'))[choice]
        if code in (ord('f'), ord('F')):
            editor.arm(None)
            if active:
                row = fields.index(active)
                warning = 'Editing the global map' if editor.latest[2] and editor.latest[2].get('mapping') else ''
            else:
                warning = 'No matching assignment'
            continue
        if row == len(fields):
            if code in (10, 13, curses.KEY_ENTER, 27, ord('q')):
                return
            if code in (curses.KEY_UP, curses.KEY_DOWN):
                row = len(fields)-1 if code == curses.KEY_UP else 0
            continue
        key = fields[row]
        if code in (27,ord('q')):
            return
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
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            editor.arm(None)
            warning = ''
        if code in (10, 13, curses.KEY_ENTER) and (editor.field or editor.pending):
            continue
        if code in (curses.KEY_UP,curses.KEY_DOWN):
            row = (row+(1 if code==curses.KEY_DOWN else -1)) % (len(fields)+1)
        if code in (10,13,curses.KEY_ENTER):
            try:
                import json
                midi_settings.validate(values)
                with bank.lock:
                    if bank.recording or bank.pedal or bank.sustain:
                        raise ValueError('Release pedals and finish recording')
                settings.save('midi.json',json.dumps(values))
                with bank.lock:
                    bank.mapping = values
                    bank.pickup_state.clear()
                controls.say('MIDI mapping saved')
                return
            except (ValueError,OSError) as exc:
                warning = str(exc)


def run(bank, rate, active, glitches, project, gain, midi, *,
        calculator_mode=False, keymap=None, device='', virtual=None, exclusive=False, extras=(), interface_settings=None):
    controls = Controls(bank, gain, calculator_mode, keymap)

    if getattr(bank,'panel',None):
        bank.panel.controls = controls
    controls.virtual = virtual
    controls.saved_launch_keys = set()
    opts = interface_settings or {}
    controls.nav_options = opts
    controls.terminal_options = {key: opts[key] for key in
                                 ('terminal_size','terminal_columns','terminal_rows') if key in opts}
    controls.view = opts.get('view', 'auto')
    controls.shortcuts.update(opts.get('shortcuts', {}))
    controls.letters.update(opts.get('letters', {}))
    controls.sequence.keys.update(opts.get('sequence_keys', {}))
    controls.show_notes = opts.get('show_notes', False)
    start = 'pads' if getattr(getattr(bank, 'panel', None),'modal', False) else opts.get('startup_view', 'pads')
    if start == 'menu':
        controls.open_strip_menu()
    if start == 'mixer':
        controls.slot_page, controls.mode = True, 'live'
    elif start == 'trim':
        controls.mode = 'trim'
    bank.meter_enabled = True
    from controllers import Hub
    auto_hid = bool(getattr(bank, 'hid_discovery', None))
    local = Hub(controls, device, exclusive, extras) if device or extras or auto_hid else None
    exclusive = bool(local and local.exclusive)
    bank.project = project

    def session(win):
        nonlocal local, exclusive
        if hasattr(curses, 'mousemask'):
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
        from pad_navigation import Router, Window, PollingWindow, NavigationLost
        from sample_library import LibraryClosed
        router = Router(local, opts) if local else None
        screen = win
        current_size = None
        controls.win = win
        controls.colors = interface.palette(opts.get('theme', 'studio'), opts.get('screen_theme', 'Mint'))
        win.keypad(True)
        panel = getattr(bank, 'panel', None)
        revision = None
        win.timeout(10 if local or panel else 25)
        pending = None
        next_draw = 0
        offered = ()
        load_generation = bank.load_generation
        with ThreadPoolExecutor(max_workers=1) as worker:
            while active():
                if load_generation != bank.load_generation:
                    load_generation = bank.load_generation
                    controls.mode = controls.trim_return = controls.help_return = ''
                    controls.monitor = controls.menu.open = controls.menu.parent = False
                    next_draw = 0
                if panel and panel.restart_request and not pending:
                    request = panel.take_restart()
                    if request:
                        return request
                pads = getattr(bank, 'available_pads', ())
                idle = not (local or bank.recording or controls.mode or controls.monitor or
                            controls.menu.open or (panel and panel.modal))
                if idle and offered != pads:
                    offered = pads
                    if pads:
                        controls.say('Numpad detected | Ctrl+B to use')
                dimensions = None if controls.fit_terminal else terminal_size.size(controls.terminal_options)
                if dimensions != current_size:
                    win = terminal_size.Canvas(screen, dimensions) if dimensions else screen
                    controls.win = win
                    current_size = dimensions
                    next_draw = 0
                if getattr(bank, 'lcd_menu', None) and getattr(bank, 'inputs', None):
                    controls.virtual = bank.inputs.virtual if bank.inputs.mode != 'Mic' else None
                if bank.saved_version == bank.version:
                    controls.saved = bank.version
                if pending and pending.done():
                    try:
                        controls.saved = pending.result()
                        controls.say('Project saved')
                    except Exception as error:
                        controls.say(f'Save failed: {error}')
                    pending = None
                now = time.monotonic()
                changed = panel is not None and panel.revision != revision
                if now >= next_draw or (changed and not controls.monitor):
                    revision = panel.revision if panel else None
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
                        from bluetooth_dashboard import dashboard
                        rows.extend(dashboard.read(controls.bank))
                        controls.device_rows = rows
                        controls.menu.device_row = min(controls.menu.device_row, 1 + len(rows))
                    display = win
                    if router and router.owner and controls.menu.open:
                        display = Window(win, router, active)
                    elif router:
                        router.mirror(None)
                    draw(display, controls, rate, glitches, midi, pending is not None)
                    if getattr(bank,'boot_marker',None):
                        import boot_guard
                        boot_guard.ready(bank.boot_marker)
                        bank.boot_marker = None
                    next_draw = now + (.25 if controls.monitor else 1/bank.tui_fps)
                reading_pads = local and (auto_hid or controls.calculator)
                event = local.poll() if reading_pads else None
                if reading_pads:
                    controls.pad_status = local.status()
                from_menu = bool(controls.menu.open or (panel and panel.modal))
                # SSH is a separate terminal, never a local HID echo.
                physical = not exclusive and not (auto_hid and local.remote)
                if controls.deferred_save and not pending and not event:
                    controls.deferred_save = False
                    action = controls.command('k')
                else:
                    action = router.handle(event, time.monotonic()) if reading_pads else None
                    if not event and action is None:
                        key = terminal_key(win, controls.calculator and physical)
                        if key is None or (reading_pads and local.terminal_echo(echo_keys(key))):
                            continue
                        if idle and key == chr(2):
                            action = 'detect_keypad'
                        else:
                            was_calculator = controls.calculator
                            action = controls.press(key, physical=physical, keyboard=True)
                            if local and not auto_hid and was_calculator and not controls.calculator:
                                router.reset()
                                local.close()
                next_draw = 0
                settings = action in ('settings','audio','record_settings','chord_settings','session_setting')
                menu = settings or action in ('midi','layer','sample','empty_pad','slot_presets','effects','banks','routes',
                                              'detect_keypad')
                if menu:
                    bindings = controls.keymap if physical and controls.calculator else None
                    dialog = (Window(win, router, active, bindings) if reading_pads
                              else PollingWindow(win, active, bindings))
                    dialog.performance = controls
                    bank.dialog_open = True
                try:
                    if action == 'detect_keypad':
                        import controller_discovery
                        import sampi_config
                        choice = dict(keypad_device='', extra_pads=[])
                        if not pads:
                            controls.say('No dedicated numpad found')
                        elif controller_discovery.offer(dialog, choice, sampi_config.choose, pads):
                            path = choice['keypad_device']
                            if calculator.dedicated(path):
                                exclusive = choice['exclusive_numpad']
                                local = Hub(controls, path, exclusive, ())
                                router = Router(local, opts)
                                controls.calculator = True
                                controls.say('Numpad enabled for this session')
                            else:
                                controls.say('Keypad disconnected')
                        continue
                    if action in ('previous_bank', 'next_bank'):
                        import sampler_menu
                        if pending or not bank.project:
                            controls.say('Wait for a saved project')
                            continue
                        try:
                            storage.adjacent(bank, rate, 1 if action == 'next_bank' else -1)
                            controls.saved = bank.version
                            controls.say('Opened ' + bank.project.name)
                        except sampler_menu.ERRORS as exc:
                            controls.say(str(exc))
                        continue
                    if settings:
                        import sampi_config
                        from runtime_config import Runtime
                        if pending:
                            controls.say('Waiting for project save')
                            continue
                        entry = {'record_settings':'seconds', 'chord_settings':'chord_enabled'}.get(action)
                        if action == 'session_setting':
                            entry = live.session_field(controls.live_row)
                        request = sampi_config.menu(dialog, running=True, runtime=Runtime(controls, glitches),
                                                   category='Audio' if action == 'audio' else None,
                                                   entry_key=entry)
                        if request:
                            from runtime_config import ready_to_restart
                            if not ready_to_restart(bank):
                                controls.say('Settings saved. Project changed. Save it before relaunching.')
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
                    elif action in ('sample', 'empty_pad', 'slot_presets', 'effects', 'banks', 'layer'):
                        import sampler_menu
                        if pending:
                            controls.say('Waiting for save')
                            continue
                        try:
                            if action == 'effects':
                                sampler_menu.edit_menu(dialog, controls, master=True)
                            elif action == 'layer':
                                controls.say(sampler_menu.pick_layer(dialog, bank))
                            elif action == 'empty_pad':
                                sampler_menu.empty_sample(dialog, bank, controls.sound, from_menu=True)
                            elif action == 'slot_presets':
                                from preset_menu import SlotPresets, terminal
                                form = SlotPresets(bank, controls.sound)
                                result = terminal(dialog, form)
                                if result:
                                    controls.say(result)
                                if form.direct:
                                    from_menu = False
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
                        if bank.project:
                            pending = worker.submit(storage.save_current, bank, rate, bank.project)
                        else:
                            controls.say('Temporary project. Choose a project file first.')
                except LibraryClosed:
                    controls.menu.open = controls.menu.parent = False
                    controls.mode = ''
                    if router:
                        router.reset()
                    continue
                except NavigationLost:
                    router.lost = False
                    continue
                finally:
                    if menu:
                        with bank.lock:
                            bank.dialog_open = False
                            bank.arrow_holds.clear()
                            bank.strip_moves.clear()
                    if menu and router:
                        router.mirror(None)
                    if menu and getattr(bank, 'joystick', None):
                        bank.joystick.events.clear()
                if (from_menu and menu and not bank.record_button.source
                        and bank.load_generation == load_generation):
                    controls.menu.resume(controls)
                if router and router.owner and not (controls.menu.open or controls.mode or controls.monitor or (panel and panel.modal)):
                    router.reset()
                if menu and router:
                    router.last = time.monotonic()
                    router.repeat = None
                    if router.owner and not (controls.menu.open or controls.mode or (panel and panel.modal)):
                        router.reset()
            raise RuntimeError('Audio stream stopped')

    try:
        return curses.wrapper(session)
    finally:
        pairing = getattr(controls, 'pair_session', None)
        if pairing:
            pairing.stop()
            pairing.join()
        if local:
            local.close()
