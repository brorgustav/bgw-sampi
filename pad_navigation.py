"""One local keypad navigates, other devices keep playing."""
import curses
import time
import calculator
import bgwxchords
import gamepad
import grid_keys
from grid_keys import MAX_REPEAT_SECONDS, STRIP_DELAY
import hid_shutdown
import sequence_controls as sq
import sound_layers as layers

CODES = {'Up':curses.KEY_UP, 'Down':curses.KEY_DOWN, 'Left':curses.KEY_LEFT,
         'Right':curses.KEY_RIGHT, 'OK':10, 'Back':27}
SIGN_ARROWS = {'+': curses.KEY_UP, '-': curses.KEY_DOWN}
# In menus the two horizontal directions are the panel's Back and OK buttons.
# Keep the raw arrow codes for the performance and recording strips.
MENU_ACTIONS = {action: {'Left':'Back', 'Right':'OK'}.get(direction, direction)
                for action, direction in calculator.NAVIGATE.items()}
SHIFT = {'1':'z','2':'v','3':'e','4':'l','5':'p','6':'s','7':'u','8':'k','9':'c',
         '+':'+','-':'-','Enter':chr(27)}
HOLD_SECONDS = .55
REPEATABLE = (curses.KEY_UP, curses.KEY_DOWN)


def menu_code(keymap, key, *, panel=False):
    # Keep physical directions for the panel and use OK/Back in nested dialogs.
    actions = calculator.NAVIGATE if panel else MENU_ACTIONS
    return CODES.get(actions.get(keymap.get(calculator.terminal_button(key))))


def tempo_arrow(controls, code):
    """Keep the sequencer cursor and the panel in sync for a Tempo chord."""
    controls.strip_arrow(code)
    panel = getattr(controls.bank, 'panel', None)
    if panel:
        panel.touch()
        panel.poll()


class Router:
    def __init__(self, hub, options, *, headless=False):
        self.hub, self.c = hub, hub.controls
        self.c.keypad_router = self
        self.options = self.c.nav_options = options
        self.headless = self.c.headless = headless
        hub.on_disconnect = self.disconnect
        self.power = hid_shutdown.Hold(hub)
        self.device_keys = {}
        self.owner = self.held = self.repeat = self.last_tap = None
        self.strip_repeat = self.strip_press = None
        self.menu_hold = self.shortcut_hold = None
        self.last = 0
        self.activity = {}
        self.lost = False
        self.capturing_keys = False
        self.last_key = ''

    def disconnect(self, src):
        self.power.disconnect(src, time.monotonic())
        self.cancel_holds(src)
        if self.owner == src:
            panel = getattr(self.c.bank, 'panel', None)
            if self.capturing_keys or getattr(panel, 'learning_key', False):
                # Disconnect drops held controls, not the wizard's partial
                # map. It still checks the keyboard ID at every press.
                self.reset(keep_panel=True)
                return
            self.reset()
            self.lost = True
            self.c.menu.open = self.c.menu.parent = self.c.monitor = False
            self.c.mode = ''
            self.c.say('Navigation pad disconnected. Returning to grid.')

    def cancel_holds(self, src):
        """A remapped device must not repeat actions from its previous map."""
        self.c.bank.library_steps.cancel(src)
        if self.strip_press and self.strip_press[0] == src:
            self.strip_press = None
        if self.strip_repeat and self.strip_repeat[0][2] == src:
            self.strip_repeat = None
        if self.menu_hold and self.menu_hold[0][2] == src:
            self.menu_hold = None
        if self.shortcut_hold and self.shortcut_hold[0] == src:
            self.shortcut_hold = None
        if self.repeat and self.repeat[0] == src:
            self.repeat = None
        if self.held and self.held[0] == src:
            self.held = None
        if self.last_tap and self.last_tap[0] == src:
            self.last_tap = None

    def mirror(self, detail):
        bank = self.c.bank
        if getattr(bank, 'keypad_menu', None) != detail:
            bank.keypad_menu = detail
            if hasattr(bank, 'lcd_wake'):
                bank.lcd_wake.set()

    def menu_labels(self):
        assigned = calculator.navigation_keys(self.c.keymap, self.device_keys)
        arrows = {'Up':'^', 'Down':'v', 'Left':'<', 'Right':'>'}
        return {MENU_ACTIONS[a]: arrows.get(k, k) for a, k in assigned.items()}

    def guide(self, title, rows, selected, typing):
        if typing:
            self.mirror(('Text entry', ('Use terminal',), 0, 'Enter OK / Back'))
            return 'Enter apply  / cancel  * clear  - delete'
        keys = self.menu_labels()
        labels = [f'{keys[a]} {a}' for a in ('Up','Down','OK','Back') if a in keys]
        if self.owner and self.owner.startswith('gamepad:'):
            labels = ['D-pad move', 'Bottom OK', 'Right face Back']
        hint = ' '.join(labels)
        heading = self.last_key or title.split(' / ')[-1]
        if rows and 0 <= selected < len(rows):
            items = tuple(' '.join(row.split()) for row in rows)
            self.mirror((heading, items, selected, hint))
        else:
            self.mirror(None)
        return '  '.join(labels)

    def reset(self, *, keep_panel=False):
        panel = getattr(self.c.bank, 'panel', None)
        self.c.bank.library_steps.stop_repeat()
        if not keep_panel and self.owner and getattr(panel, 'modal', False):
            panel.midi_menu(False)
        self.last_key = ''
        self.strip_repeat = self.strip_press = None
        self.menu_hold = self.shortcut_hold = None
        self.mirror(None)
        self.device_keys = {}
        self.owner = self.held = self.repeat = self.last_tap = None

    def send(self, code, nested=False):
        if code is None:
            return
        if nested:
            return code
        if code == 27 and not (self.c.menu.open or self.c.mode or self.c.monitor):
            self.reset()
            return
        # Source selection distinguishes opening the editor from the legacy
        # Enter-to-retry shortcut. Keep Right as a direction on these pages.
        if code == 10 and self.c.mode in ('inputs', 'help'):
            code = curses.KEY_RIGHT
        result = self.c.press(chr(code) if code < 256 else code, physical=False)
        if not (result or self.c.menu.open or self.c.mode or self.c.monitor
                or getattr(getattr(self.c.bank, 'panel', None), 'modal', False)):
            self.reset()
        return result

    def open(self, source, now):
        self.reset()
        self.lost = False
        self.owner, self.last = source, now
        if hasattr(self.c.bank, 'panel'):
            self.c.bank.panel.touch()
        self.c.mode, self.c.monitor = '', False
        self.c.menu.open = self.c.menu.parent = False
        self.c.open_strip_menu()

    def plays_sample(self, event):
        key, config, _ = event
        action = (config['keys'] or self.c.keymap).get(key, '')
        return (isinstance(key, int) or action.startswith(('Page pad ', 'Play slot '))
                or action == 'Play selected' or (config.get('gamepad') and action in gamepad.GROUP)
                or (action == 'Disabled' and key in calculator.PIANO_HID and self.c.piano_active
                    and key in calculator.piano_shortcuts(self.c.keymap, config['keys'])))

    def strip_target(self):
        b = self.c.bank
        if (self.owner or self.c.mode or self.c.menu.open or self.c.monitor or
                getattr(getattr(b, 'panel', None), 'modal', False)):
            return None
        return grid_keys.navigation_target(b)

    def open_from_event(self, event, now):
        _, config, src = event
        self.open(src, now)
        self.device_keys = config['keys']

    def check_menu_hold(self, now, released=False):
        event, target, deadline = self.menu_hold
        if target != self.strip_target():
            self.menu_hold = None
        elif now >= deadline:
            if released or self.hub.key_held(event[2], event[0]):
                self.open_from_event(event, now)
            else:
                self.menu_hold = None
        elif released:
            self.menu_hold = None
            self.hub.dispatch(event)

    def check_shortcuts(self, now, released=False):
        """A tap opens Menu immediately. Only an untouched root may change on hold."""
        src, key, deadline, group = self.shortcut_hold
        panel = getattr(self.c.bank, 'panel', None)
        if (self.owner != src or not panel or not panel.at_root or panel.back_selected
                or panel.group != group):
            self.shortcut_hold = None
        elif now >= deadline:
            self.shortcut_hold = None
            if released or self.hub.key_held(src, key):
                panel.open_quick()
                self.last = now
        elif released:
            self.shortcut_hold = None

    def repeat_strip(self, now):
        event, target, browsing, started, deadline = self.strip_repeat
        if target is None or self.strip_target() != target or self.c.bank.arrow_modifier:
            self.strip_repeat = None
        elif now >= deadline:
            if now - started >= MAX_REPEAT_SECONDS or not self.hub.key_held(event[2], event[0]):
                self.strip_repeat = self.strip_press = None
                return
            held = now - started
            interval = grid_keys.repeat_interval(held, browsing=browsing)
            fine = not browsing and target[2] in grid_keys.FINE_HOLD_LIMITS
            self.hub.dispatch(event, fine=fine, held=held)
            self.strip_repeat = (event, self.strip_target(), browsing, started, now + interval)

    def menu_active(self, nested):
        return (nested or self.c.menu.open or self.c.mode or self.c.monitor or
                getattr(getattr(self.c.bank, 'panel', None), 'modal', False))

    def handle(self, event, now, nested=False, typing=False):
        if event or self.power.active:
            panel = getattr(self.c.bank, 'panel', None)
            blocked = (nested or typing or not self.c.on_grid or getattr(panel, 'learning_key', False)
                       or self.c.bank.arrow_modifier)
            if self.power.poll(event, now, blocked=blocked):
                self.strip_press = self.strip_repeat = self.repeat = None
                self.menu_hold = self.held = self.last_tap = None
                return
        if not event:
            return self.tick(now, nested)
        key, config, src = event
        steps = self.c.bank.library_steps
        if steps.repeat_key and (nested or not isinstance(key, calculator.KeyUp)
                                 or steps.repeat_key == (src, key.key)):
            steps.stop_repeat()
        if self.shortcut_hold:
            if nested or not isinstance(key, calculator.KeyUp):
                self.shortcut_hold = None
            elif (src, key.key) == self.shortcut_hold[:2]:
                self.check_shortcuts(now, released=True)
        self.activity[src] = now
        previous_press = self.strip_press
        # A note is independent of a held value adjustment. repeat_strip
        # checks that the destination still matches before applying each step.
        audition = (self.strip_repeat and not self.strip_repeat[2] and not nested
                    and not isinstance(key, calculator.KeyUp) and self.plays_sample(event))
        if previous_press and not audition and (nested or not isinstance(key, calculator.KeyUp)
                               or previous_press[:2] == (src, key.key)):
            self.strip_press = None
        if self.strip_repeat and not audition:
            previous = self.strip_repeat[0]
            if (nested or not isinstance(key, calculator.KeyUp) or
                    (src == previous[2] and key.key == previous[0])):
                self.strip_repeat = None
        panel = getattr(self.c.bank, 'panel', None)
        if (not nested and getattr(panel, 'learning_key', False)
                and not config.get('gamepad') and not isinstance(key, calculator.KeyUp)):
            # An already mapped key must not browse, play, or arm Record here.
            self.repeat = self.held = self.menu_hold = self.last_tap = None
            self.last = now
            panel.touch()
            panel.tool.capture_key(key, self.hub.keyboard_for(src))
            return
        in_menu = self.menu_active(nested)
        if in_menu:
            self.c.bank.clipboard_holds.clear()
        if self.owner and not in_menu:
            # Another controller can leave the menu between two HID events.
            self.reset()
        face = gamepad.MENU.get(key) if config.get('gamepad') else None
        mapped = (config['keys'] or self.c.keymap).get(key)
        if in_menu and not typing and config['keys'] and mapped == 'Escape':
            face = 'Back'
        # Consume this chord before the menu translates Left/Right to Back/OK.
        # It is one step per press, with no pending repeat after either release.
        b = self.c.bank
        if (b.tempo_holds and not nested and not typing and not isinstance(key, calculator.KeyUp)
                and (not in_menu or self.c.sequencer_open) and (src, key) not in b.tempo_holds
                and (direction := calculator.tempo_direction(key, mapped))):
            self.last, self.repeat, self.menu_hold = now, None, None
            return tempo_arrow(self.c, CODES[direction])
        library = self.c.bank.browsing_wavs if nested else getattr(panel, 'library_open', False)
        if library and not typing and not isinstance(key, calculator.KeyUp):
            from sample_library import LibraryClosed, slot_for_key
            self.last, self.repeat = now, None
            if mapped in ('Copy pad', 'Paste pad'):
                if nested:
                    return 25 if mapped == 'Copy pad' else 22  # Ctrl+Y or Ctrl+V
                panel.action('Copy' if mapped == 'Copy pad' else 'Paste')
                if not panel.modal:
                    self.reset()
                return
            if not face and mapped == 'Switch page':
                from sample_library import next_page
                next_page(self.c.bank)
                if panel:
                    panel.touch()
                return
            plays = not face and ((config.get('gamepad') and mapped in gamepad.GROUP) or
                                  slot_for_key(self.c.bank, key, mapped, self.c.keymap,
                                               config['keys']) is not None)
            if mapped == 'Sample library' or plays:
                # Dispatch the original event once with its real key-up identity.
                # This keeps Key Mode, chords, octave and gates on the grid path.
                if not nested:
                    panel.midi_menu(False)
                self.reset()
                if plays:
                    self.perform(event, nested)
                if nested:
                    raise LibraryClosed()
                return
        if not nested and getattr(panel, 'confirm', None) and panel.confirm[0] in ('paste', 'paste_audio', 'paste_both'):
            # Enter normally arms recording. In this prompt it confirms, just
            # like the TUI. Keep explicitly learned navigation keys intact.
            if mapped == 'Escape':
                face = 'Back'
            elif key in ('Enter', 'Return') and mapped in ('Record / finish', 'Disabled'):
                face = 'OK'
        # Even the keypad that owns navigation can play Key Mode notes.
        # Keep all gates, layer selection and releases on the normal HID path.
        if (in_menu and not typing and not face and not isinstance(key, calculator.KeyUp)
                and self.hub.menu_performance(config, key)):
            self.last, self.repeat = now, None
            if panel:
                panel.touch()
            return self.perform(event, nested)
        if not self.owner and in_menu and not isinstance(key, calculator.KeyUp):
            if face or mapped in calculator.NAVIGATE:
                self.owner, self.last = src, now
                self.lost = False
        if self.owner == src:
            self.device_keys = config['keys']
        if self.menu_hold:
            previous = self.menu_hold[0]
            if nested or not isinstance(key, calculator.KeyUp):
                self.menu_hold = None
            elif src == previous[2] and key.key == previous[0]:
                self.check_menu_hold(now, released=True)
                return
        if not nested and not isinstance(key, calculator.KeyUp):
            if self.held and not self.hub.key_held(self.held[0], self.held[1][0]):
                self.held = None
            if (button := steps.button) and not in_menu:
                # Don't risk a pad overwrite after a missed release. An evdev
                # packet may contain both the chord and the matching key-up.
                if button[0] != 'hat' and not self.hub.key_held(*button):
                    steps.cancel(button[0])
                else:
                    code = CODES.get(calculator.NAVIGATE.get(mapped))
                    if key in SIGN_ARROWS and mapped == calculator.DEFAULTS[key]:
                        code = SIGN_ARROWS[key]
                    if code in REPEATABLE:
                        # The WAV reader paces these repeats. Never arm a
                        # strip adjustment with the same physical key.
                        delta = 1 if code == curses.KEY_UP else -1
                        steps.hold(b, (src, key), delta, now)
                        self.c.terminal_arrow = None
                        return self.c.say('Next WAV' if delta > 0 else 'Previous WAV')
            shift = (not config['keys'] and config['isolated'] and self.options.get('nav_enabled')
                     and key == self.options.get('nav_hold', '0'))
            if not self.owner and not self.held and mapped in calculator.NAVIGATE:
                direction = calculator.NAVIGATE[mapped]
                if self.c.bank.arrow_modifier:
                    # The other modifiers stay single-step. Never start a strip
                    # repeat when the modifier is released before the arrow.
                    return self.perform(event, nested)
                if direction == 'Right' and not in_menu and getattr(panel, 'offline_menu', False):
                    # Only a fresh press on the idle offline screen opens the
                    # menu. A held key must never repeat into Settings.
                    self.open_from_event(event, now)
                    return
                if direction in ('Up', 'Down') and not in_menu:
                    b = self.c.bank
                    slot = self.hub.slots.get(src, 0) if config['independent'] and b.chromatic is None else b.control_slot
                    target = grid_keys.navigation_target(b, slot)
                    if target and target[2] != 'menu':
                        # Keep a press separate from auto-repeat, including toggles
                        # that never repeat. Releasing either key cannot resume a hold.
                        if (previous_press and previous_press[0] == src and previous_press[1] != key
                                and previous_press[2] != direction and previous_press[3] == target
                                and self.hub.key_held(src, previous_press[1])):
                            return grid_keys.reset_strip(self.c, slot=slot)
                        self.strip_press = (src, key, direction, target)
                result = self.perform(event, nested)
                # Up on Menu hands navigation to this device. The initiating
                # key must never repeat into the newly opened menu.
                if self.c.menu.open or getattr(panel, 'modal', False):
                    self.owner, self.last, self.device_keys = src, now, config['keys']
                    self.lost = False
                    return result
                target = self.strip_target()
                browsing = direction in ('Left', 'Right')
                if target and (browsing or target[2] not in grid_keys.SINGLE_PRESS):
                    self.strip_repeat = (event, target, browsing, now, now + STRIP_DELAY)
                return result
            if not self.owner and not self.held and mapped == 'Switch page' and not shift:
                target = self.strip_target()
                if target:
                    self.menu_hold = (event, target, now + HOLD_SECONDS)
                    return
                return self.perform(event, nested)
            if not self.owner and not in_menu and mapped == 'Open menu':
                self.open_from_event(event, now)
                if panel and panel.at_root:
                    self.shortcut_hold = (src, key, now + HOLD_SECONDS, panel.group)
                return
        if self.owner != src and (config['keys'] or not config['isolated'] or not self.options.get('nav_enabled')):
            return self.perform(event, nested)
        if isinstance(key, calculator.KeyUp):
            self.hub.dispatch(event)  # Release gates, recording and Key Mode even inside menus.
            if self.repeat and self.repeat[:2] == (src, key.key):
                self.repeat = None
            if self.held and self.held[0] == src and self.held[1][0] == key.key:
                _, down, started = self.held
                self.held = None
                if now-started >= HOLD_SECONDS:
                    self.open_from_event(down, now)
                elif self.options.get('nav_double'):
                    if self.last_tap and self.last_tap[0] == src and now-self.last_tap[2] <= .28:
                        self.open_from_event(down, now)
                    else:
                        self.last_tap = (src, down, now)
                elif not self.plays_sample(down):
                    self.hub.dispatch(down)
                    self.c.bank.release_gate((src,key.key))
            return
        if self.owner == src:
            # A new press ends the previous hold before it can scroll a submenu.
            self.repeat = None
            self.last = now
            if hasattr(self.c.bank, 'panel'):
                self.c.bank.panel.touch()
            if typing:
                if face:
                    return CODES[face]
                if mapped in calculator.NAVIGATE:
                    return CODES[calculator.NAVIGATE[mapped]]
                return {'Enter':10, 'Escape':27, 'Backspace':127, '/':27, '*':21, '-':127}.get(key, ord(key) if isinstance(key,str) and len(key)==1 else None)
            action = face or MENU_ACTIONS.get(mapped)
            if not action:
                return
            name = gamepad.label(key) if config.get('gamepad') else key
            self.last_key = f'{name}  {action}'
            if self.headless or (getattr(panel, 'modal', False) and not nested and not self.c.menu.open):
                panel = self.c.bank.panel
                from panel_controls import BUTTON
                button = BUTTON.get(action)
                if button and panel.modal:
                    panel.navigate(button)
                    if button in ('X','Y') and panel.modal and panel.repeat_allowed():
                        self.repeat = (src, key, CODES[action], now+.43)
                if not panel.modal:
                    self.reset()
                return
            code = CODES[action]
            if code in REPEATABLE:
                self.repeat = (src, key, code, now+.43)
            return self.send(code, nested)
        panic = self.held and src == self.held[0] and key == 'Enter'
        if (not self.owner and not nested and not panic
                and (mapped in ('Record / finish', 'Key Mode', 'Tap tempo', 'Sample library',
                                sq.PLAY, sq.UNDO, sq.CLEAR, *layers.ACTIONS, *calculator.CLIPBOARD_ACTIONS, *bgwxchords.ACTIONS)
                     or (self.c.bank.tempo_holds and mapped in sq.TEMPO_ACTIONS))):
            return self.perform(event, nested)
        if not self.owner and not nested and key == self.options.get('nav_hold', '0'):
            # A learned note on the old menu hold key must sustain. The
            # dedicated page/menu action remains available on other buttons.
            if self.c.bank.chromatic is not None and self.plays_sample(event):
                return self.hub.dispatch(event)
            self.held = (src,event,now)
            if self.plays_sample(event):
                return self.hub.dispatch(event)
            return
        if self.held and src == self.held[0] and key in SHIFT:
            self.held = None
            if key == 'Enter':
                self.c.bank.stop()
                self.c.say('All sounds stopped')
                return
            if self.headless:
                return self.perform(event, nested)
            self.owner, self.last = src, now
            return self.send(ord(SHIFT[key]))
        return self.perform(event, nested)

    def perform(self, event, nested):
        # Keep the navigator's editor visible while a second keypad plays.
        mode = self.c.mode
        result = self.hub.dispatch(event)
        if mode == 'seq' or (self.owner and mode in ('live', 'help')):
            self.c.mode = mode
        if nested:
            if result == 'save':
                self.c.deferred_save = True
            return
        return result

    def tick(self, now, nested=False):
        steps = self.c.bank.library_steps
        arrow, button = steps.repeat_key, steps.button
        if arrow and arrow[0] != 'hat':
            if not button or self.menu_active(nested) or not self.hub.key_held(*arrow):
                steps.stop_repeat()
            elif button[0] != 'hat' and not self.hub.key_held(*button):
                steps.cancel(button[0])
            else:
                steps.repeat(self.c.bank, now)
        if nested:
            self.shortcut_hold = None
        elif self.shortcut_hold:
            self.check_shortcuts(now)
        if nested:
            self.strip_repeat = self.strip_press = None
        elif self.strip_repeat:
            self.repeat_strip(now)
        if nested:
            self.menu_hold = None
        elif self.menu_hold:
            self.check_menu_hold(now)
        if self.held and now-self.held[2] >= HOLD_SECONDS:
            if self.hub.key_held(self.held[0], self.held[1][0]):
                self.open_from_event(self.held[1], now)
            else:
                self.held = None
        if self.last_tap and now-self.last_tap[2] > .28:
            src, down, _ = self.last_tap
            self.last_tap = None
            if not self.plays_sample(down):
                self.hub.dispatch(down)
                self.c.bank.release_gate((src,down[0]))
        if self.owner and not self.menu_active(nested):
            self.reset()
        if self.owner:
            timeout = self.options.get('nav_timeout', 60)
            if timeout and now-self.last > timeout and not nested:
                self.reset()
                self.c.menu.open = self.c.menu.parent = self.c.monitor = False
                self.c.mode = ''
                return
            if self.repeat and now >= self.repeat[3]:
                src, key, code, _ = self.repeat
                if now - self.last >= MAX_REPEAT_SECONDS or not self.hub.key_held(src, key):
                    self.repeat = None
                    return
                self.repeat = (src,key,code,now+.08)
                panel = getattr(self.c.bank, 'panel', None)
                if not nested and getattr(panel,'modal',False) and not self.c.menu.open:
                    if code in REPEATABLE and panel.repeat_allowed():
                        panel.navigate('X' if code == curses.KEY_UP else 'Y')
                    else:
                        self.repeat = None
                    return
                return self.send(code, nested)


class PollingWindow:
    """One maintenance tick per timed key read, including nested dialogs."""
    def __init__(self, win, active, keymap=None):
        self.win, self.active = win, active
        self.keymap = keymap
        self.performance = None
        self.typing = False

    def __getattr__(self, name):
        return getattr(self.win, name)

    def getch(self):
        if not self.active():
            raise RuntimeError('Audio stream stopped')
        return self.read()

    def read(self):
        from terminal_ui import terminal_code
        return self.translate(terminal_code(self.win))

    def translate(self, code):
        if self.typing or code < 0:
            return code
        if self.keymap:
            # Editors can give Right a directional picker and Enter a typing
            # shortcut. Keep them distinct until the active menu reads them.
            mapped = menu_code(self.keymap, terminal_button(code), panel=True)
            if mapped is not None:
                return mapped
        # In a pad editor the two signs adjust the selected envelope directly.
        if code in (ord('+'), ord('-')) and not getattr(self.performance, 'envelope_preview', False):
            return SIGN_ARROWS[chr(code)]
        return code


def terminal_button(code):
    from terminal_ui import PAD_CODES
    if code == curses.KEY_BACKSPACE:
        return chr(127)
    return chr(code) if 0 <= code < 128 else PAD_CODES.get(code, code)


class Window(PollingWindow):
    """The keypad-aware variant also translates nested navigation events."""
    def __init__(self, win, router, active, keymap=None):
        super().__init__(win, active, keymap)
        self.router = router
        self.performance = router.c
        router.lost = False

    def read(self):
        hub = self.router.hub
        event = hub.poll(typing=True) if self.typing else hub.poll()
        code = self.router.handle(event, time.monotonic(), True, self.typing)
        if self.router.lost:
            # Leave nested dialogs without accepting prompts or changing settings.
            raise NavigationLost()
        if code is not None:
            if not self.typing and code == 10:
                return curses.KEY_RIGHT
            return code
        from terminal_ui import terminal_code
        raw = terminal_code(self.win)
        if raw >= 0 and not self.typing:
            from terminal_ui import echo_keys
            if hub.terminal_echo(echo_keys(terminal_button(raw))):
                return -1
        return self.translate(raw)


class NavigationLost(Exception):
    pass
