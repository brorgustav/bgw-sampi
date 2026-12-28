"""One local keypad navigates, other devices keep playing."""
import curses
import time
import calculator
import grid_keys
import sequence_controls as sq

DEFAULTS = {'8':'Up', '2':'Down', '4':'Left', '6':'Right', '0':'Back', '5':'OK',
            'Enter':'OK', 'Return':'OK', '7':'Home', '9':'End', '1':'Page up', '3':'Page down',
            '+':'Fine', '-':'Back', '.':'Reset', '/':'Preview', '*':'Stop', 'Escape':'Back', 'Backspace':'Back'}
DEFAULTS.update({k:'Disabled' for k in calculator.KEYS if k not in DEFAULTS})
CODES = {'Up':curses.KEY_UP, 'Down':curses.KEY_DOWN, 'Left':curses.KEY_LEFT,
         'Right':curses.KEY_RIGHT, 'Home':curses.KEY_HOME, 'End':curses.KEY_END,
         'Page up':curses.KEY_PPAGE, 'Page down':curses.KEY_NPAGE,
         'OK':10, 'Back':27, 'Reset':ord('d'), 'Preview':ord('p'),
         'Stop':ord('s'), 'Save':ord('s'), 'Tab':9, 'Disabled':None, 'Fine':None}
SHIFT = {'1':'z','2':'v','3':'e','4':'l','5':'p','6':'s','7':'u','8':'k','9':'c',
         '+':'+','-':'-','Enter':chr(27)}
HOLD_SECONDS = .55
STRIP_DELAY = .36
SINGLE_PRESS = {'menu', 'mode', 'velocity', 'mute', 'solo', 'loop', 'free_loop', 'input_source', 'normalize'}
ARROWS = (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_LEFT,curses.KEY_RIGHT)


def field(key):
    return 'nav_' + calculator.field(key)


def menu_bindings(options, keymap):
    # Explicit navigation remaps win. Keep normal arrows as secondary keys.
    base = {key: options.get(field(key), default) for key, default in DEFAULTS.items()}
    arrows = {key: calculator.NAVIGATE[action] for key, action in keymap.items()
             if action in calculator.NAVIGATE and key in base and base[key] == DEFAULTS[key]}
    effective = {**arrows, **{k:v for k,v in base.items() if k not in arrows}}
    for action in ('Back', 'OK', 'Up', 'Down'):
        if action not in effective.values():
            for key, old in base.items():
                if old == action:
                    effective[key] = old
    return effective


class Router:
    def __init__(self, hub, options, *, headless=False):
        self.hub, self.c = hub, hub.controls
        self.options = self.c.nav_options = options
        self.headless = self.c.headless = headless
        hub.on_disconnect = self.disconnect
        self.menu_keys = {}
        self.owner = self.held = self.repeat = self.last_tap = None
        self.fine = False
        self.strip_repeat = self.strip_press = None
        self.menu_hold = None
        self.last = 0
        self.activity = {}
        self.lost = False
        self.last_key = ''

    def disconnect(self, src):
        if self.strip_press and self.strip_press[0] == src:
            self.strip_press = None
        if self.strip_repeat and self.strip_repeat[0][2] == src:
            self.strip_repeat = None
        if self.menu_hold and self.menu_hold[0][2] == src:
            self.menu_hold = None
        if self.owner == src:
            self.reset()
            self.lost = True
            self.c.menu.open = self.c.menu.parent = self.c.monitor = False
            self.c.mode = ''
            self.c.say('Navigation pad disconnected. Returning to grid.')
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

    def guide(self, title, rows, selected, typing):
        if typing:
            self.mirror(('Text entry', ('Use terminal',), 0, 'Enter OK / Back'))
            return 'Enter apply  / cancel  * clear  - delete'
        keys = {}
        # Prefer compact keypad labels over duplicate keyboard arrows.
        mapping = self.menu_map()
        for key in sorted(mapping,key=lambda k:k not in calculator.PAD_KEYS):
            keys.setdefault(mapping[key], key)
        labels = [f'{keys[a]} {a}' for a in ('Up','Down','OK','Back','Left','Right','Fine')
                  if a in keys]
        hint = ' '.join(labels[:4])
        heading = self.last_key or title.split(' / ')[-1]
        if rows and 0 <= selected < len(rows):
            items = tuple(' '.join(row.split()) for row in rows)
            self.mirror((heading, items, selected, hint))
        else:
            self.mirror(None)
        return '  '.join(labels)

    def reset(self):
        panel = getattr(self.c.bank, 'panel', None)
        if self.owner and getattr(panel, 'modal', False):
            panel.midi_menu(False)
        self.last_key = ''
        self.strip_repeat = self.strip_press = None
        self.menu_hold = None
        self.mirror(None)
        self.menu_keys = {}
        self.owner = self.held = self.repeat = self.last_tap = None
        self.fine = False

    def send(self, code, nested=False):
        if code is None:
            return
        if nested:
            return code
        if code == 27 and not (self.c.menu.open or self.c.mode or self.c.monitor):
            self.reset()
            return
        if self.c.mode == 'quit' and code == 10:
            return self.c.press('q')
        if self.c.mode == 'trim' and self.fine and code in ARROWS[2:]:
            code = ord(',' if code == curses.KEY_LEFT else '.')
        result = self.c.press(chr(code) if code < 256 else code, physical=False)
        if not (result or self.c.menu.open or self.c.mode or self.c.monitor):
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
        action = config['keys'].get(key, self.c.keymap.get(key, ''))
        return action.startswith(('Page pad ', 'Play slot ')) or action == 'Play selected'

    def strip_target(self):
        b = self.c.bank
        if (self.owner or self.c.mode or self.c.menu.open or self.c.monitor or
                getattr(getattr(b, 'panel', None), 'modal', False)):
            return None
        return (b.control_slot, b.record_button.strip, grid_keys.strip_key(b))

    def open_from_hold(self, event, now):
        _, config, src = event
        self.open(src, now)
        self.menu_keys = config['keys']

    def check_menu_hold(self, now, released=False):
        event, target, deadline = self.menu_hold
        if target != self.strip_target():
            self.menu_hold = None
        elif now >= deadline:
            self.open_from_hold(event, now)
        elif released:
            self.menu_hold = None
            self.hub.dispatch(event)

    def repeat_strip(self, now):
        event, target, browsing, started, deadline = self.strip_repeat
        if target is None or self.strip_target() != target or (not browsing and self.c.bank.key_mode_holds):
            self.strip_repeat = None
        elif now >= deadline:
            # One step per poll. A delayed frame must never produce a burst.
            fast = now - started >= 1.2
            interval = (.14 if fast else .21) if browsing else (.065 if fast else .13)
            fine = not browsing and target[2] in ('level', 'input_gain', 'monitor', 'crossfade')
            self.hub.dispatch(event, fine=fine)
            self.strip_repeat = (event, self.strip_target(), browsing, started, now + interval)

    def handle(self, event, now, nested=False, typing=False):
        if not event:
            return self.tick(now, nested)
        key, config, src = event
        self.activity[src] = now
        previous_press = self.strip_press
        if previous_press and (nested or not isinstance(key, calculator.KeyUp)
                               or previous_press[:2] == (src, key.key)):
            self.strip_press = None
        if self.strip_repeat:
            previous = self.strip_repeat[0]
            if (nested or not isinstance(key, calculator.KeyUp) or
                    (src == previous[2] and key.key == previous[0])):
                self.strip_repeat = None
        panel = getattr(self.c.bank, 'panel', None)
        in_menu = nested or self.c.menu.open or self.c.mode or self.c.monitor or (panel and panel.modal)
        if not self.owner and in_menu and not typing and not isinstance(key, calculator.KeyUp):
            if config['keys'].get(key, self.c.keymap.get(key)) in calculator.NAVIGATE:
                self.owner, self.last = src, now
                self.lost = False
        if self.owner == src:
            self.menu_keys = config['keys']
        if self.menu_hold:
            previous = self.menu_hold[0]
            if nested or not isinstance(key, calculator.KeyUp):
                self.menu_hold = None
            elif src == previous[2] and key.key == previous[0]:
                self.check_menu_hold(now, released=True)
                return
        if not nested and not isinstance(key, calculator.KeyUp):
            mapped = config['keys'].get(key, self.c.keymap.get(key))
            shift = (config['isolated'] and self.options.get('nav_enabled')
                     and key == self.options.get('nav_hold', '0'))
            if not self.owner and not self.held and mapped in calculator.NAVIGATE:
                direction = calculator.NAVIGATE[mapped]
                transposing = bool(self.c.bank.key_mode_holds) and direction in ('Up', 'Down')
                if direction in ('Up', 'Down') and not in_menu and not transposing:
                    b = self.c.bank
                    slot = self.hub.slots.get(src, 0) if config['independent'] and b.chromatic is None else b.control_slot
                    target = grid_keys.navigation_target(b, slot)
                    if target and target[2] != 'menu':
                        # Keep a press separate from auto-repeat, including toggles
                        # that never repeat. Releasing either key cannot resume a hold.
                        if (previous_press and previous_press[0] == src and previous_press[1] != key
                                and previous_press[2] != direction and previous_press[3] == target):
                            return grid_keys.reset_strip(self.c, slot=slot)
                        self.strip_press = (src, key, direction, target)
                result = self.perform(event, nested)
                if transposing:
                    return result  # Exactly one semitone, even if the modifier is released first.
                # Up on Menu hands navigation to this device. The initiating
                # key must never repeat into the newly opened menu.
                if self.c.menu.open or getattr(panel, 'modal', False):
                    self.owner, self.last, self.menu_keys = src, now, config['keys']
                    self.lost = False
                    return result
                target = self.strip_target()
                browsing = direction in ('Left', 'Right')
                if target and (browsing or target[2] not in SINGLE_PRESS):
                    self.strip_repeat = (event, target, browsing, now, now + STRIP_DELAY)
                return result
            if not self.owner and not self.held and mapped == 'Switch page' and not shift:
                target = self.strip_target()
                if target:
                    self.menu_hold = (event, target, now + HOLD_SECONDS)
                    return
                return self.perform(event, nested)
            if not self.owner and not in_menu and mapped == 'Open menu':
                self.open(src, now)
                self.menu_keys = config['keys']
                return
        if self.owner != src and (not config['isolated'] or not self.options.get('nav_enabled')):
            return self.perform(event, nested)
        if isinstance(key, calculator.KeyUp):
            self.hub.dispatch(event)  # Release gates, recording and Key Mode even inside menus.
            if self.repeat and self.repeat[:2] == (src, key.key):
                self.repeat = None
            if self.held and self.held[0] == src and self.held[1][0] == key.key:
                _, down, started = self.held
                self.held = None
                if now-started >= HOLD_SECONDS:
                    self.open_from_hold(down, now)
                elif self.options.get('nav_double'):
                    if self.last_tap and self.last_tap[0] == src and now-self.last_tap[2] <= .28:
                        self.open_from_hold(down, now)
                    else:
                        self.last_tap = (src, down, now)
                elif not self.plays_sample(down):
                    self.hub.dispatch(down)
                    self.c.bank.release_gate((src,key.key))
            if self.owner == src and self.binding(key.key) == 'Fine':
                self.fine = False
            return
        if self.owner == src:
            self.last = now
            if hasattr(self.c.bank, 'panel'):
                self.c.bank.panel.touch()
            if typing:
                return {'Enter':10, 'Escape':27, 'Backspace':127, '/':27, '*':21, '-':127}.get(key, ord(key) if isinstance(key,str) and len(key)==1 else None)
            action = self.binding(key)
            self.last_key = f'{key}  {action}' if action else ''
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
            if action == 'Fine':
                self.fine = True
                return
            code = CODES.get(action)
            if action == 'Reset' and not nested:
                code = 127 if self.c.mode == 'trim' else None
            if code in ARROWS:
                self.repeat = (src, key, code, now+.43)
            return self.send(code, nested)
        panic = self.held and src == self.held[0] and key == 'Enter'
        if (not self.owner and not nested and not panic
                and config['keys'].get(key, self.c.keymap.get(key)) in ('Record / finish', 'Key Mode', sq.PLAY)):
            return self.perform(event, nested)
        if not self.owner and not nested and key == self.options.get('nav_hold', '0'):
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

    def menu_map(self):
        return menu_bindings(self.options, self.c.keymap | self.menu_keys)

    def binding(self, key):
        return self.menu_map().get(key)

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
        if nested:
            self.strip_repeat = self.strip_press = None
        elif self.strip_repeat:
            self.repeat_strip(now)
        if nested:
            self.menu_hold = None
        elif self.menu_hold:
            self.check_menu_hold(now)
        if self.held and now-self.held[2] >= HOLD_SECONDS:
            self.open_from_hold(self.held[1], now)
        if self.last_tap and now-self.last_tap[2] > .28:
            src, down, _ = self.last_tap
            self.last_tap = None
            if not self.plays_sample(down):
                self.hub.dispatch(down)
                self.c.bank.release_gate((src,down[0]))
        if self.headless and self.owner and not self.c.bank.panel.modal:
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
                self.repeat = (src,key,code,now+(.18 if self.fine else .08))
                panel = getattr(self.c.bank, 'panel', None)
                if not nested and getattr(panel,'modal',False) and not self.c.menu.open:
                    if code in ARROWS[:2] and panel.repeat_allowed():
                        panel.navigate('X' if code == curses.KEY_UP else 'Y')
                    else:
                        self.repeat = None
                    return
                return self.send(code, nested)


class PollingWindow:
    """One maintenance tick per timed key read, including nested dialogs."""
    def __init__(self, win, active):
        self.win, self.active = win, active

    def __getattr__(self, name):
        return getattr(self.win, name)

    def getch(self):
        if not self.active():
            raise RuntimeError('Audio stream stopped')
        return self.read()

    def read(self):
        return self.win.getch()


class Window(PollingWindow):
    """The keypad-aware variant also translates nested navigation events."""
    def __init__(self, win, router, active):
        super().__init__(win, active)
        self.router = router
        self.typing = False
        router.lost = False

    def read(self):
        code = self.router.handle(self.router.hub.poll(), time.monotonic(), True, self.typing)
        if self.router.lost:
            # Leave nested dialogs without accepting prompts or changing settings.
            raise NavigationLost()
        return self.win.getch() if code is None else code



class NavigationLost(Exception):
    pass
