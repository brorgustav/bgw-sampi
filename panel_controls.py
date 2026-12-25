"""Physical gestures delivered by the main loop, never by the render callback."""
import time

PAGES = ('Pads', 'Waveform', 'Mixer', 'Sequence', 'Recording')
TAPS = dict(A='Previous', B='Next', X='Increase', Y='Decrease')
HOLDS = dict(A='Shift', B='Menu', X='Repeat', Y='Repeat')
DOUBLES = dict(A='Previous page', B='Next page', X='Loop', Y='Monitor')
CHORDS = dict(AB='Next page', AX='Play', AY='Record', XY='Stop', BX='Copy', BY='Paste')
GESTURES = {**TAPS, **{'hold_'+k:v for k,v in HOLDS.items()},
            **{'double_'+k:v for k,v in DOUBLES.items()}, **CHORDS}
ACTIONS = (*TAPS.values(), 'Menu', 'Next page', 'Previous page', 'Page lock',
           'Wave editor', 'Play', 'Record', 'Stop', 'Loop', 'Monitor', 'Copy',
           'Paste', 'Next pad', 'Previous pad', 'Sequencer', 'Off')
IMMEDIATE = ('Play','Record','Stop')


def pages(settings):
    enabled = [p for p in PAGES if settings.get('page_'+p.lower(), 1)]
    return sorted(enabled, key=lambda p: settings.get('page_'+p.lower(), PAGES.index(p)+1))


class Gestures:
    """Require neutral per key. A chord consumes both singles until released."""
    def __init__(self, panel):
        self.panel = panel
        self.ready = set()
        self.down = {}
        self.up = {}
        self.used = set()
        self.repeat = {}
        self.pending = {}
        self.releases = {}

    def binding(self, name):
        return self.panel.options.get('hat_'+name, GESTURES[name])

    def fire(self, action, keys):
        self.panel.action(action)
        if action in ('Record', 'Play'):
            self.releases[keys] = action

    def update(self, pressed, now=None):
        now = time.monotonic() if now is None else now
        panel = self.panel
        self.ready.update(set(TAPS)-pressed)
        window = panel.options.get('double_ms', 230)/1000
        hold = panel.options.get('hold_ms', 450)/1000
        for key in list(self.pending):
            if panel.modal:
                self.pending.clear()
                break
            if now >= self.pending[key]:
                del self.pending[key]
                self.fire(self.binding(key), key)
                self.release(key)
        for key in list(self.down):
            if key in pressed:
                self.up.pop(key, None)
                continue
            if now-self.up.setdefault(key, now) < .02:
                continue
            if now-self.down[key] >= hold and self.binding('hold_'+key) == 'Shift':
                self.used.add(key)
            del self.down[key], self.up[key]
            self.repeat.pop(key, None)
            self.release(key)
            if key not in self.used and not panel.modal:
                if self.binding('double_'+key) != 'Off':
                    self.pending[key] = now + window
                else:
                    self.fire(self.binding(key), key)
                    self.release(key)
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
                panel.navigate(key)
                if key in 'XY' and panel.modal:
                    if panel.editor is None or panel.wave_index < 5:
                        self.repeat[key] = now+hold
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
            elif self.binding(key) in IMMEDIATE:
                self.used.add(key)
                self.fire(self.binding(key), key)
        for key, start in list(self.down.items()):
            if key not in pressed:
                continue
            if key in self.repeat:
                if now >= self.repeat[key]:
                    self.repeat[key] = now+.12
                    if panel.modal:
                        panel.navigate(key)
                    else:
                        panel.action(self.binding(key))
            elif key not in self.used and now-start >= hold and not panel.modal:
                action = self.binding('hold_'+key)
                if action == 'Shift':
                    # Leave the modifier available for a later chord.
                    self.pending.pop(key, None)
                    continue
                if action == 'Off':
                    continue
                self.used.add(key)
                if action == 'Repeat':
                    self.repeat[key] = now+.12
                    action = self.binding(key)
                self.fire(action, key)

    def release(self, key):
        for keys in list(self.releases):
            if key in keys:
                self.panel.release(self.releases.pop(keys))
