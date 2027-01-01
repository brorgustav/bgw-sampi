"""Physical gestures delivered by the main loop, never by the render callback."""
import re
import time
import grid_keys
import sequence_controls as sq
import sound_layers as layers
import bgwxchords

PAGES = ('Pads', 'Waveform', 'Mixer', 'Sequence', 'Recording', 'Dashboard')
TAPS = dict(A='Previous', B='Next', X='Increase', Y='Decrease')
HOLDS = dict(A='Shift', B='Menu', X='Repeat', Y='Repeat')
DOUBLES = dict(A='Previous page', B='Next page', X='Loop', Y='Monitor')
CHORDS = dict(AB='Next page', AX='Play', AY='Record', XY='Stop', BX='Copy', BY='Paste')
GESTURES = {**TAPS, **{'hold_'+k:v for k,v in HOLDS.items()},
            **{'double_'+k:v for k,v in DOUBLES.items()}, **CHORDS}
ACTIONS = (*TAPS.values(), 'Menu', 'Next page', 'Previous page', 'Page lock',
           'Wave editor', 'Play', 'Record', 'Stop', 'Loop', 'Monitor', 'Copy',
           'Paste', 'Undo latest', 'Redo latest', 'Next pad', 'Previous pad', 'Sample library', 'Record mix to WAV', *layers.ACTIONS, *sq.ACTIONS, *bgwxchords.TAPS, 'Off')
IMMEDIATE = ('Play','Record','Stop', *layers.ACTIONS)

# A/B/X/Y are logical directions after the display rotation is applied.
CONFIRM_PAGES = ('confirm', 'bank_changes', 'new_bank')
BUTTON = {'Up':'X', 'Down':'Y', 'Left':'A', 'Right':'B', 'OK':'B', 'Back':'A'}


def directions(options):
    """Map physical HAT buttons to logical directions after screen rotation."""
    turns = (options.get('screen_rotate', 90) - 90) // 90
    ring = 'AXBY'  # left, up, right, down
    return {key: ring[(i + turns) % 4] for i, key in enumerate(ring)}


def menu_keys(panel):
    """Use the active controller's buttons without changing the shared menu model."""
    router = getattr(panel.controls, 'keypad_router', None)
    if router and router.owner:
        if router.owner.startswith('gamepad:'):
            return dict(A='Right face', B='Bottom', X='Up', Y='Down')
        return {BUTTON[action]: key for action, key in router.menu_labels().items()}
    return {logical: physical for physical, logical in directions(panel.options).items()}


def button_hint(hint, keys):
    # Only action hints begin with a button. "Layer B empty" and "Record to A"
    # describe sounds and must survive keyboard and keypad translation intact.
    if not re.match(r'[ABXY](?:/[ABXY])? ', hint):
        return hint
    return re.sub(r'(?<!\S)[ABXY](?=[ /])|(?<=/)[ABXY](?= )',
                  lambda token: keys.get(token[0], token[0]), hint)


def menu_detail(detail, keys):
    title, rows, selected, hint = detail
    return title, rows, selected, button_hint(hint, keys)


def menu_buttons(kind, hint, keys):
    """Keep button names separate from their actions for the color LCD."""
    back, select = keys.get('A',''), keys.get('B','')
    if kind == 'decision':
        return ((back,'Back'), (select,'Yes'))
    if kind in CONFIRM_PAGES and all(keys.get(key) for key in 'ABXY'):
        return ((back,'Back'), (keys['X']+'/'+keys['Y'],'Move'), (select,'Choose'))
    if kind in ('list','devices','options','checklist','exit','text','number') and all(keys.get(key) for key in 'ABXY'):
        verb = 'Adjust' if kind == 'number' else 'Move'
        return ((back,'Back'), (keys['X']+'/'+keys['Y'],verb), (select,'OK'))
    if kind not in ('root','sections','fields','edit'):
        return ()
    action = {'A Back  B adjust':'Adjust', 'B adjust':'Adjust',
              'A Back  B Open':'Open', 'B Return':'Return', 'B Layer pads':'Layer',
              'X/Y adjust  B done':'Done', 'X/Y adjust  B apply':'Apply'}.get(hint)
    if kind in ('root','sections'):
        action = action or ('OK' if kind == 'sections' else 'Open')
    if not action or not all(keys.get(key) for key in 'ABXY'):
        return ()  # Keep more specific instructions and partial keymaps intact.
    move = 'Adjust' if kind == 'edit' else 'Move'
    return ((back,'Back'), (keys['X']+'/'+keys['Y'],move), (select,action))


def keyboard_menu(detail):
    """Use the same selection and actions as the small display, with keyboard labels."""
    return menu_detail(detail, dict(A='Esc', B='Enter', X='Up', Y='Down'))


def confirming(panel):
    """Block held-button repeats and knob input in a decision."""
    return bool(panel.confirm or panel.pairing or getattr(panel.tool, 'kind', '') in CONFIRM_PAGES)


def keyboard_footer(panel):
    # Put the four navigation keys first so they fit a 25-column terminal.
    if panel.confirm and not panel.open:
        return '← cancel  → yes  Enter yes'
    if confirming(panel):
        return '← back  → OK  +/- choose  Enter confirm'
    if (panel.inside and not panel.tool and not panel.edit
            and not panel.back_selected and panel.key in panel.branches):
        return '← back  → open  +/- move  Tab close'
    if panel.at_root:
        return '← back  → open  +/- move  Tab close  Enter open'
    if (getattr(panel.tool, 'editing', False) or getattr(panel.tool, 'kind', '') == 'number'
            or (panel.edit and not panel.tool)):
        if not panel.tool and panel.key == 'input':
            return '← back  → apply  +/- set'
        return '← back  → done  +/- edit'
    return '← back  → pick  +/- move  Enter select  Esc back'


def pages(settings):
    enabled = [p for p in PAGES if settings.get('page_'+p.lower(), 1)]
    return sorted(enabled, key=lambda p: settings.get('page_'+p.lower(), PAGES.index(p)+1))


class Gestures:
    """Require neutral per key. A chord consumes both singles until released."""
    def __init__(self, panel):
        self.panel = panel
        # ST7789 rotates the image counterclockwise. Rotate physical
        # directions clockwise relative to the standard 90-degree mount.
        self.directions = directions(panel.options)
        self.actions = {TAPS[k]: TAPS[v] for k, v in self.directions.items()}
        self.ready = set()
        self.down = {}
        self.up = {}
        self.used = set()
        self.repeat = {}
        self.strip_targets = {}
        self.pending = {}
        self.releases = {}
        self.library_key = None

    def binding(self, name):
        options = self.panel.options
        if name.startswith('double_') and not options.get('hat_double_tap', True):
            return 'Off'
        action = options.get('hat_'+name, GESTURES[name])
        if action in layers.PAD_ACTIONS and not self.panel.b.pad_ab:
            return 'Off'
        return self.actions.get(action, action)

    def fire(self, action, keys):
        if action in layers.ACTIONS:
            self.panel.action(action, layer_button=('hat', keys))
            self.releases[keys] = action
            return
        self.panel.action(action)
        if action in ('Record', 'Play', sq.PLAY):
            self.releases[keys] = action

    def tap(self, key):
        action = self.binding(key)
        if action == sq.PLAY:
            # The key is already up. Record may have been pressed later,
            # while we were still waiting for a possible double tap.
            self.panel.action(action, released=True)
        else:
            self.fire(action, key)
            self.release(key)

    def update(self, pressed, now=None):
        now = time.monotonic() if now is None else now
        panel = self.panel
        self.ready.update(set(TAPS)-pressed)
        window = panel.options.get('double_ms', 230)/1000
        hold = panel.options.get('hold_ms', 450)/1000
        modified = not panel.modal and bool(panel.b.arrow_modifier)
        steps = panel.b.library_steps
        if self.library_key and (arrow := steps.repeat_key) and arrow[0] == 'hat':
            if panel.modal or arrow[1] not in pressed or self.library_key not in pressed:
                steps.stop_repeat()
            else:
                steps.repeat(panel.b, now)
        if modified:
            # A tap waiting for a double click, or a button already repeating,
            # predates this modifier. Only a fresh press may change pitch or tempo.
            for key in self.pending.keys() | self.down.keys():
                if self.binding(key) in TAPS.values():
                    self.pending.pop(key, None)
                    self.repeat.pop(key, None)
                    if key in self.down:
                        self.used.add(key)
        for key in list(self.pending):
            if panel.modal:
                self.pending.clear()
                break
            if now >= self.pending[key]:
                del self.pending[key]
                self.tap(key)
        for key in list(self.down):
            if key in pressed:
                self.up.pop(key, None)
                continue
            if now-self.up.setdefault(key, now) < .02:
                continue
            if key == self.library_key:
                self.library_key = None
                with panel.b.lock:
                    if not panel.b.library_steps.release(('hat', key)):
                        self.used.add(key)
            elif now-self.down[key] >= hold and self.binding('hold_'+key) == 'Shift':
                self.used.add(key)
            del self.down[key], self.up[key]
            self.repeat.pop(key, None)
            self.strip_targets.pop(key, None)
            self.release(key)
            if key not in self.used and not panel.modal:
                if self.binding('double_'+key) != 'Off':
                    self.pending[key] = now + window
                else:
                    self.tap(key)
            self.used.discard(key)
        for key in TAPS:
            if key not in pressed or key not in self.ready or key in self.down:
                continue
            self.down[key] = now
            asleep = panel.sleeping is True
            panel.touch()
            if asleep:
                self.used.add(key)
                continue
            if panel.modal:
                self.used.add(key)
                if panel.library_open and self.binding(key) == 'Sample library':
                    panel.action('Sample library')
                    continue
                panel.navigate(self.directions[key])
                if self.directions[key] in 'XY' and panel.modal:
                    if panel.editor is None or panel.wave_index < 5:
                        self.repeat[key] = now+hold
                continue
            tap_action = self.binding(key)
            if tap_action == 'Sample library' and not modified and key not in self.pending:
                # Keep the tap/double-tap path but reserve the hold for stepping.
                self.library_key = key
                with panel.b.lock:
                    panel.b.library_steps.press(('hat', key))
                modified = True
                continue
            if modified and tap_action in TAPS.values():
                # Only a fresh Library + direction chord may start a WAV repeat.
                self.used.add(key)
                if (self.library_key in pressed and tap_action in ('Increase', 'Decrease')
                        and self.binding('hold_'+key) == 'Repeat'):
                    steps.hold(panel.b, ('hat', key), 1 if tap_action == 'Increase' else -1, now)
                else:
                    self.fire(tap_action, key)
                continue
            # Two dedicated transport buttons take precedence over a generic
            # A/B/X/Y shortcut. Start with Record to preserve a running pattern.
            keys = {self.binding(k): k for k in TAPS if k in pressed and k in self.ready
                    and (k not in self.used or self.releases.get(k) == 'Record')}
            if 'Record' in keys and sq.PLAY in keys and key in (keys['Record'], keys[sq.PLAY]):
                for action in ('Record', sq.PLAY):
                    k = keys[action]
                    if k not in self.used:
                        self.down[k] = now
                        self.pending.pop(k, None)
                        self.used.add(k)
                        self.fire(action, k)
                continue
            if (tap_action in layers.ACTIONS and
                    all(action in keys for action in layers.ACTIONS)):
                # Two assigned layer buttons beat the HAT's default pair
                # gesture, including when both downs arrive in one poll.
                for action in layers.ACTIONS:
                    k = keys[action]
                    self.down[k] = now
                    self.pending.pop(k, None)
                    self.used.add(k)
                    self.fire(action, k)
                continue
            chord = next((c for c in CHORDS if key in c and set(c) <= pressed
                          and set(c) <= self.ready and not (set(c) & self.used)
                          and self.binding(c) != 'Off'), None)
            if chord:
                for k in chord:
                    self.down[k] = now
                    self.pending.pop(k, None)
                    self.used.add(k)
                self.fire(self.binding(chord), chord)
            elif key in self.pending:
                del self.pending[key]
                self.used.add(key)
                self.fire(self.binding('double_'+key), key)
            elif tap_action in IMMEDIATE:
                self.used.add(key)
                self.fire(tap_action, key)
        shift = None
        for key, start in list(self.down.items()):
            if key not in pressed or key == self.library_key:
                continue
            # A footswitch or another controller can supply Record. Otherwise
            # preserve the Play key's usual tap, double-tap and hold bindings.
            if (key not in self.used and not panel.modal and self.binding(key) == sq.PLAY
                    and panel.b.record_button.down is not None and not panel.b.record_button.used):
                self.used.add(key)
                self.fire(sq.PLAY, key)
            if key in self.repeat:
                if now >= self.repeat[key]:
                    self.repeat[key] = now+.12
                    if key in self.strip_targets:
                        if (panel.modal or self.strip_targets[key] != grid_keys.navigation_target(panel.b)
                                or now-start >= grid_keys.MAX_REPEAT_SECONDS):
                            self.repeat.pop(key)
                            continue
                        elapsed = now - start
                        self.repeat[key] = now + grid_keys.repeat_interval(elapsed)
                        panel.action(self.binding(key), held=elapsed)
                    elif panel.modal:
                        if self.directions[key] in 'XY' and panel.repeat_allowed():
                            panel.navigate(self.directions[key])
                    elif self.binding(key) in ('Previous', 'Next'):
                        self.repeat[key] = now + grid_keys.repeat_interval(now-start, browsing=True)
                        panel.action(self.binding(key))
                    else:
                        panel.action(self.binding(key))
            elif key not in self.used and now-start >= hold and not panel.modal:
                action = self.binding('hold_'+key)
                if action == 'Shift':
                    # Leave the modifier available for a later chord.
                    shift = key
                    self.pending.pop(key, None)
                    continue
                if action == 'Off':
                    continue
                self.used.add(key)
                if action == 'Repeat':
                    self.repeat[key] = now+.12
                    action = self.binding(key)
                    if action in ('Increase', 'Decrease'):
                        self.strip_targets[key] = grid_keys.navigation_target(panel.b)
                self.fire(action, key)

        if shift:
            from controller_hints import hat_shift
            panel.hat_hint = hat_shift(self, shift, CHORDS)
        else:
            panel.hat_hint = None

    def release(self, key):
        for keys in list(self.releases):
            if key in keys:
                action = self.releases.pop(keys)
                if action in layers.ACTIONS:
                    self.panel.b.release_layer(('hat', keys))
                else:
                    self.panel.release(action)
