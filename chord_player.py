"""Route BGWxChords performance events into the sampler's existing Key Mode.

All entry points run under Bank.lock on a control thread. A physical key owns
a root, not a particular generated pitch. Multiple roots can share a pitch.
The renderer and the sequencer only ever see ordinary pitched sample voices.
"""
from dataclasses import dataclass, replace
import time

import bgwxchords as bgw
from key_voices import layer_key, source_key


@dataclass(frozen=True)
class Tone:
    slot: int
    layer: int | None
    base: int
    pitch: int


@dataclass(frozen=True)
class Root:
    key: tuple
    slot: int
    layer: int | None
    note: int
    base: int
    velocity: int
    shapes: tuple = ()
    extensions: int = 0


class ChordPlayer:
    def __init__(self):
        self.settings = bgw.DEFAULTS.copy()
        self.reset()

    def reset(self):
        self.cache = {}
        self.held = {}       # Physical identity -> original pad, root and tuning
        self.playing = {}    # A CC-triggered chord can outlive its physical keys
        self.owners = {}     # Generated key -> set of contributing physical keys
        self.labels = {}     # Show the chord name without hiding individual pitches
        self.buttons = {}    # Physical button -> chord control, in press order
        self.last = None
        self.trigger_types = ()
        self.trigger_source = None

    @property
    def enabled(self):
        return self.settings['chord_enabled']

    @property
    def preset(self):
        return self.settings['chord_preset']

    def status(self):
        if not self.enabled:
            return 'Chords off'
        if self.preset in bgw.SCALED:
            return f"{self.preset} {self.settings['chord_tonic']} {self.settings['chord_scale']}"
        return f"{self.preset} {self.settings['chord_shape']}"

    def configure(self, bank, changes):
        changes = {k: v for k, v in changes.items() if v != self.settings[k]}
        if not changes:
            return
        if 'chord_enabled' in changes or 'chord_preset' in changes:
            self.stop(bank)
            self.reset()
        self.settings.update(changes)
        if 'chord_shape' in changes:
            self.trigger_types = ()
        self.cache.clear()
        if self.playing:
            if {'chord_shape', 'chord_tonic', 'chord_scale'}.intersection(changes):
                # Respect a type button that is still physically down.
                shapes = self._shapes()
                self.playing = {k: replace(root, shapes=shapes) for k, root in self.playing.items()}
            self._sync(bank, edit=True)

    def _shapes(self):
        types = tuple(bgw.TYPES[k] for k in self.buttons.values() if k in bgw.TYPES)
        return tuple(dict.fromkeys(types)) if self.preset == 'CC Hold' else types[-1:]

    def _extensions(self):
        return sum(1 << i for i, key in enumerate(bgw.EXTENSIONS) if key in self.buttons.values())

    def press(self, bank, key, slot, layer, note, base, velocity):
        root = Root(key, slot, layer, note, base, velocity, self._shapes(), self._extensions())
        self.held.pop(key, None)
        if len(self.held) >= 32:  # Same limit as the controller library.
            oldest = next(iter(self.held))
            del self.held[oldest]
            if self.preset not in bgw.TRIGGERED:
                self.playing.pop(oldest, None)
        self.held[key] = self.last = root
        if self.preset in bgw.TRIGGERED:
            return
        self.playing.pop(key, None)
        self.playing[key] = root
        self._sync(bank, attack=(key,))
        # A terminal tap has no physical key-up. Let a one-shot decay without
        # accumulating roots that a future setting edit could bring back.
        if key[0] in ('internal', 'terminal') and not self.latched(bank, key):
            self.release(bank, key)

    def latched(self, bank, key):
        root = self.held.get(key)
        return bool(root and (self.preset in bgw.TRIGGERED or bank.pads[root.slot].key_gate
                              or root.layer is not None and bank.pads[root.layer].key_gate))

    def release(self, bank, key):
        if self.held.pop(key, None) is None:
            return
        if self.preset not in bgw.TRIGGERED:
            root = self.playing.pop(key, None)
            if root is not None:
                self._sync(bank, released=root if self.preset == 'Korg' else None)

    def sustain(self, bank, key):
        """A sustained root can ring, but cannot retrigger on a trim edit."""
        if key not in self.held or self.preset in bgw.TRIGGERED:
            return False
        bank.deferred_off.add(key)
        # Include older roots that share the last available voice, even
        # when the pedal was pressed after the voice budget was exhausted.
        self._sync(bank)
        return True

    def stop(self, bank):
        """Stop just the generator. Keep selected roots for the next CC trigger."""
        self.playing.clear()
        self.trigger_source = None
        self._sync(bank, edit=True)
        # One-shots and envelope tails can outlive their owners. Never stop
        # unrelated pads or ordinary Key Mode voices when clearing those.
        for key in tuple(bank.voices):
            if isinstance(source_key(key)[-1], Tone):
                bank.key_group.release(key, bank.pads, bank.sample_rate, immediate=True)
        if self.enabled:
            bank.key_flash = None

    def forget(self, bank, matches):
        """Remove only affected roots on unplug, pad replacement or Key Mode exit."""
        previous = len(self.playing)
        for roots in (self.held, self.playing):
            for key, root in tuple(roots.items()):
                if matches(root):
                    del roots[key]
        if self.last and matches(self.last):
            self.last = None
        if previous != len(self.playing):
            # An unplug must retire its own voices immediately without
            # reattacking poly notes stolen from another controller.
            self._sync(bank, discard=True)

    def disconnect(self, bank, source):
        for button in tuple(self.buttons):
            if button[0] == source:
                self.button_up(bank, button)
        if self.trigger_source == source:
            self.stop(bank)
        self.forget(bank, lambda root: root.key[0] == source)

    def _active_roots(self):
        """Newest first. Korg's melody is independent of mono chord selection."""
        mono = self.preset in bgw.SCALED and self.settings['chord_mono']
        found = False
        for root in reversed(self.playing.values()):
            if mono and not (self.preset == 'Korg' and bgw.melody_key(root.note)):
                if found:
                    continue
                found = True
            yield root

    def _harmony(self, root):
        key = root.note, root.shapes, root.extensions
        if key not in self.cache:
            if len(self.cache) >= 128:
                self.cache.clear()
            self.cache[key] = bgw.harmony(root.note, self.settings, root.shapes, root.extensions)
        return self.cache[key]

    def _plan(self, bank, attack, edit, released):
        """Reserve low notes of the newest roots first, keeping layers together."""
        wanted, owners = {}, {}
        limit = bank.max_voices
        mono = self.preset in bgw.SCALED and self.settings['chord_mono']
        for root in self._active_roots():
            if len(wanted) == limit and not bank.deferred_off:
                break
            chord = self._harmony(root)
            if not chord.notes:
                continue
            # A full Korg chord can displace an entire held chord. Restore
            # its missing gated pitches only on this instrument's own key-up.
            resume = (released is not None and root.key[:-1] == released.key[:-1]
                      and root.slot == released.slot and root.layer == released.layer
                      and root.key not in bank.deferred_off)
            slots = (root.slot,) if root.layer is None or limit < 2 else (root.slot, root.layer)
            for n, note in enumerate(chord.notes):
                # Respect each pad's mono/legato setting even in a mixed layer.
                active = slots if not n else tuple(i for i in slots if bank.pads[i].key_voice == 'poly')
                if not active:
                    break
                primary = None
                for i in active:
                    pad = bank.pads[i]
                    pitch = note if pad.key_voice == 'poly' else chord.root
                    # Keep MIDI source/channel for pitch bend and disconnect.
                    # Slot and tuning separate the instruments in a split.
                    key = (*root.key[:-1], Tone(root.slot, root.layer, root.base, pitch))
                    if i == root.layer:
                        key = layer_key(key)
                    if key in owners:
                        owners[key].add(root.key)
                    else:
                        if len(wanted) >= limit or (primary is None and len(wanted)+len(active) > limit):
                            break
                        # Do not reattack a stolen poly voice on someone else's
                        # Note Off. Chord mono deliberately recalls older roots.
                        if (not edit and not mono and root.key not in attack
                                and key not in self.owners and pad.key_voice == 'poly'
                                and not (resume and pad.key_gate)):
                            break
                        label = ''
                        if chord.suffix and pad.key_voice == 'poly':
                            label = bgw.TONICS[(chord.root+pad.transpose) % 12] + chord.suffix
                        wanted[key] = (root, i, pitch, label, primary)
                        owners[key] = {root.key}
                    primary = key
        return wanted, owners

    def _sync(self, bank, *, attack=(), edit=False, discard=False, released=None):
        """Diff note ownership. A shared pitch stops only on the last release."""
        wanted, owners = self._plan(bank, attack, edit, released)
        hid_up = (released is not None and len(released.key) == 2
                  and str(released.key[0]).startswith('pad:'))
        for key, old in self.owners.items():
            if key not in owners:
                stolen = (not edit and bool(attack) and not old.isdisjoint(self.playing)
                          and not (self.preset in bgw.SCALED and self.settings['chord_mono']))
                if stolen and bank.key_group.owns(key):
                    bank.key_voice_steals += 1
                bank.seq.release(key)
                bank.key_group.release(key, bank.pads, bank.sample_rate,
                                       immediate=edit or stolen or discard,
                                       guard_tap=hid_up and released.key in old)

        # A released one-shot may still be playing. Retain its identity only
        # while a voice remains, independently of the physical key lifetime.
        self.labels = {k: v for k, v in self.labels.items()
                       if k not in wanted and bank.key_group.owns(k)}
        for key, (root, i, note, label, protect) in wanted.items():
            self.labels[key] = label, root.note
            if key not in self.owners or any(k in attack for k in owners[key]):
                bank._pitch_voice(i, note-root.base, root.velocity, key, note,
                                  protect=protect, label=label)
            if bank.deferred_off and owners[key] <= bank.deferred_off:
                bank.key_group.down.pop(key, None)
        self.owners = owners

    def name(self, key, fallback):
        info = self.labels.get(key)
        return info[0] if info and info[0] else fallback

    def focus(self, group):
        """The pressed input can differ from every generated pitch in Korg."""
        if group:
            for key, (_, _, _, env) in reversed(group.voices.items()):
                if key in self.labels and env.release_at is None:
                    return self.labels[key][1]

    def tap(self, bank, action):
        # A menu or terminal action has no distinct physical release.
        with bank.lock:
            control = bgw.ACTIONS[action]
            if (self.enabled and self.preset == 'CC Gate'
                    and control in (*bgw.TYPES, *bgw.EXTENSIONS)):
                return 'CC Gate needs a held button. Try CC Hold in the terminal.'
            button = ('shortcut', action)
            notice = self.button(bank, button, control)
            self.button_up(bank, button)
            return notice

    def button_up(self, bank, button):
        action = self.buttons.pop(button, None)
        if self.preset == 'Keys' and action in bgw.TYPES and (shapes := self._shapes()):
            # A previously held button now selects the NEXT key. Do not
            # change a chord already sounding when the newer button lifted.
            self.settings['chord_shape'] = shapes[-1]
            self.cache.clear()
        if (self.preset == 'CC Gate' and action in (*bgw.TYPES, *bgw.EXTENSIONS)
                and not (self._shapes() or self._extensions())):
            self.stop(bank)

    def button(self, bank, button, action):
        """One press per edge. A type or extension can come from a different HID."""
        if button in self.buttons:
            return
        if not self.enabled and action != 'chord_enabled':
            return 'Enable chords'
        if action in bgw.SWITCHES:
            self.configure(bank, {action: not self.settings[action]})
            self.buttons[button] = action
            return self.status()
        if action == 'chord_next':
            self.configure(bank, {'chord_preset': bgw.PRESETS[(bgw.PRESETS.index(self.preset)+1)
                                                              % len(bgw.PRESETS)]})
            self.buttons[button] = action
            return self.status()
        self.buttons[button] = action
        if action == 'chord_stop':
            self.stop(bank)
            return 'Chords stopped'
        if self.preset == 'Korg' and action in bgw.TYPES:
            return 'Korg uses scale chords'
        shapes, extensions = self._shapes(), self._extensions()
        if action in bgw.TYPES and self.preset not in bgw.SCALED:
            self.settings['chord_shape'] = bgw.TYPES[action]
            self.cache.clear()
        if self.preset in bgw.TRIGGERED:
            if action in bgw.TYPES:
                self.trigger_types = shapes
            if not self.last:
                return 'Play a root key'
            roots = self.held or {self.last.key: self.last}
            self.playing = {k: replace(root, shapes=self.trigger_types, extensions=extensions)
                            for k, root in roots.items()}
            self.trigger_source = button[0]
        elif action in bgw.TYPES:
            # A type button can sound keys still down after Stop chords.
            self.playing = {k: replace(root, shapes=shapes, extensions=extensions)
                            for k, root in self.held.items()}
        else:
            # Editing a chord keeps the type captured at the last attack, even
            # if an earlier button is now the only one physically held.
            self.playing = {k: replace(root, extensions=extensions) for k, root in self.playing.items()}
        attack = tuple(k for k, r in self.playing.items()
                       if self.preset != 'Korg' or not bgw.melody_key(r.note))
        self._sync(bank, attack=attack, edit=True)
        return bgw.CC[action][1]

    def control(self, bank, button, key, raw, minimum):
        if key != 'chord_enabled' and not self.enabled:
            return
        if key in bgw.BUTTONS:
            if raw < minimum:
                return
            notice = self.button(bank, button, key)
        else:
            value = (bank._cc_switch(button, raw, self.settings[key]) if key in bgw.SWITCHES
                     else bgw.knob(key, raw))
            if value is None or value == self.settings[key]:
                return
            self.configure(bank, {key: value})
            notice = self.status() if key in ('chord_enabled', 'chord_preset') else (
                f'{bgw.OPTIONS[key][0]} {value}')
        if notice:
            bank.live_notice = notice
            bank.last_adjustment = (time.monotonic(), notice)
