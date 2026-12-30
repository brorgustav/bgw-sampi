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
        self.shared = None
        self.bound = None
        self.timing_seed = 0x4D35
        self.reset()

    def reset(self):
        self.cache = {}
        self.held = {}       # Physical identity -> original pad, root and tuning
        self.playing = {}    # A CC-triggered chord can outlive its physical keys
        self.owners = {}     # Generated key -> set of contributing physical keys
        self.labels = {}     # Show the chord name without hiding individual pitches
        self.capacity = ''   # Only when the foreground chord hit the voice limit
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

    @property
    def project_settings(self):
        return self.settings if self.shared is None else self.shared

    def follow(self, bank):
        """Switch the chord generator only when the controlling sample changes."""
        slot = bank.primary_sound(bank.control_slot)
        setup = bank.pads[slot].chord_setup
        if not setup and self.bound is None:
            return
        if setup and self.bound == (slot, setup):
            return
        if setup and self.shared is None:
            self.shared = self.settings.copy()
        values = dict(setup) if setup else self.shared
        self.bound = (slot, setup) if setup else None
        if not setup:
            self.shared = None
        self._apply(bank, values)

    def configure(self, bank, changes):
        self._apply(bank, changes)
        if self.bound is not None and not bank.readonly:
            slot, setup = self.bound
            current = tuple(self.settings.items())
            if current != setup:
                bank.pads[slot] = replace(bank.pads[slot], chord_setup=current)
                self.bound = (slot, current)
                bank.version += 1

    def _apply(self, bank, changes):
        changes = {k: v for k, v in changes.items() if v != self.settings[k]}
        if not changes:
            return
        if 'chord_enabled' in changes or 'chord_preset' in changes:
            self.stop(bank)
            self.reset()
        self.settings.update(changes)
        if bgw.TIMING.issuperset(changes):
            return  # Edits apply to the next dispatch, never restart an active chord.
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
            self.release(bank, key, tap=True)

    def latched(self, bank, key):
        root = self.held.get(key)
        return bool(root and (self.preset in bgw.TRIGGERED or bank.pads[root.slot].key_gate
                              or root.layer is not None and bank.pads[root.layer].key_gate))

    def release(self, bank, key, *, tap=False):
        if self.held.pop(key, None) is None:
            return
        if self.preset not in bgw.TRIGGERED:
            root = self.playing.pop(key, None)
            if root is not None:
                self._sync(bank, released=root if self.preset == 'Korg' else None, tap=tap)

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

    @staticmethod
    def _label(chord, pad):
        if chord.suffix and pad.key_voice == 'poly':
            return bgw.TONICS[(chord.root+pad.transpose) % 12] + chord.suffix
        return ''

    def _plan(self, bank, attack, edit, released):
        """Reserve low notes of the newest roots first, keeping layers together."""
        wanted, owners = {}, {}
        self.capacity = ''
        limit = bank.max_voices
        if limit == 1 and any(root.layer is not None for root in self.playing.values()):
            limit = 2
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
            foreground = not wanted
            admitted = 0
            limited = False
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
                            limited = True
                            break
                        # Do not reattack a stolen poly voice on someone else's
                        # Note Off. Chord mono deliberately recalls older roots.
                        if (not edit and not mono and root.key not in attack
                                and key not in self.owners and pad.key_voice == 'poly'
                                and not (resume and pad.key_gate)):
                            break
                        wanted[key] = (root, i, pitch, self._label(chord, pad), primary)
                        owners[key] = {root.key}
                    primary = key
                if primary is not None:
                    admitted += 1
            # Count planned pitches, including shared and delayed voices.
            # Deliberately mono instruments never request the remaining tones.
            if foreground and limited and admitted < len(chord.notes):
                self.capacity = f'{admitted}/{len(chord.notes)}'
        return wanted, owners

    def _rolled_tones(self, wanted, owners, attack):
        for key, (root, _, note, _, _) in wanted.items():
            if owners[key].isdisjoint(attack):
                continue
            # The library plays the optional bass with the first chord tone.
            if self.settings['chord_bass'] and note == self._harmony(root).root - 12:
                continue
            yield key

    def _timing(self, bank, keys, *, release=False):
        # A pitch and its optional second layer share one position.
        tones = dict.fromkeys(source_key(key) for key in keys)
        delays = bgw.timing(self.settings, len(tones), self.timing_seed, release=release, tempo=bank.tempo)
        return dict(zip(tones, delays))

    def _sync(self, bank, *, attack=(), edit=False, discard=False, released=None, tap=False):
        """Diff note ownership. A shared pitch stops only on the last release."""
        wanted, owners = self._plan(bank, attack, edit, released)
        if attack and bank.layer_slot is not None:
            # Keep only the pitches actually allocated to the latest attack.
            # Shared tones can belong to both the new root and an older one.
            notes = tuple((i, pitch-root.base, pitch, root.velocity)
                          for key, (root, i, pitch, _, _) in wanted.items()
                          if root.layer == bank.layer_slot and root.slot == bank.chromatic
                          and not owners[key].isdisjoint(attack))
            if notes:
                bank.balance_preview.clear()
                bank.last_layer_notes = notes
        hid_up = (released is not None and len(released.key) == 2
                  and str(released.key[0]).startswith('pad:'))
        onsets = endings = None
        if self.settings['chord_timing'] != 'Off' and not discard:
            if self.settings['chord_timing'] == 'Humanize':
                self.timing_seed = (self.timing_seed * 109 + 89) & 0xffff
            if attack:
                onsets = self._timing(bank, self._rolled_tones(wanted, owners, attack))
            elif not edit and self.settings['chord_timed_release']:
                endings = self._timing(bank, (k for k in self.owners if k not in owners), release=True)
        for key, old in self.owners.items():
            if key not in owners:
                stolen = (not edit and bool(attack) and not old.isdisjoint(self.playing)
                          and not (self.preset in bgw.SCALED and self.settings['chord_mono']))
                if stolen and bank.key_group.owns(key):
                    bank.key_voice_steals += 1
                delay = round(endings[source_key(key)] * bank.sample_rate / 1000) if endings else 0
                if hid_up and released.key in old:
                    # A tap entirely between callbacks still gets a 10 ms
                    # gate. Send that same duration to the sequencer.
                    slot = released.slot if key is source_key(key) else released.layer
                    group = bank.key_group.groups.get(slot)
                    voice = group.voices.get(key) if group else None
                    if voice and not voice[3].age and voice[3].delay is None:
                        delay = max(delay, round(bank.sample_rate * .010))
                if bank.seq.pending:
                    bank.seq.release(key, delay=delay, tap=tap)
                bank.key_group.release(key, bank.pads, bank.sample_rate,
                                       immediate=edit or stolen or discard, delay=delay, tap=tap, stolen=stolen)

        # A released one-shot may still be playing. Retain its identity only
        # while a voice remains, independently of the physical key lifetime.
        self.labels = {k: v for k, v in self.labels.items()
                       if k not in wanted and bank.key_group.owns(k)}
        capture = None
        for key, (root, i, note, label, protect) in wanted.items():
            self.labels[key] = label, root.note
            if key not in self.owners or any(k in attack for k in owners[key]):
                delay = onsets.get(source_key(key), 0) if onsets else 0
                # A rolled replacement must not cut a shared pitch to
                # silence while the other root is still physically held.
                group = bank.key_group.groups.get(i) if delay and key in self.owners else None
                voice = group.voices.get(key) if group else None
                tied = (voice and voice[3].delay is None and voice[3].release_at is None
                        and any(k in self.playing and k not in attack for k in self.owners[key]))
                if not tied:
                    capture = bank._pitch_voice(i, note-root.base, root.velocity, key, note,
                                                protect=protect, label=label, delay_ms=delay,
                                                capture=capture if protect is not None else None)
            if bank.deferred_off and owners[key] <= bank.deferred_off:
                bank.key_group.down.pop(key, None)
        self.owners = owners

    def refresh_labels(self, bank):
        """Reflect new layer transposes without reattacking or changing ownership."""
        for key, owners in self.owners.items():
            if not self.labels.get(key, ('',))[0]:
                continue
            root = next((r for k, r in reversed(self.playing.items()) if k in owners), None)
            if root is not None:
                slot = root.slot if key is source_key(key) else root.layer
                self.labels[key] = self._label(self._harmony(root), bank.pads[slot]), root.note

    def name(self, key, fallback):
        info = self.labels.get(key)
        return info[0] if info and info[0] else fallback

    def focus(self, voices):
        """The pressed input can differ from every generated pitch in Korg."""
        for key, (slot, _, _, env) in reversed(voices.items()):
            if key in self.labels and env.release_at is None:
                return slot, self.labels[key][1]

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
            if action == 'chord_mono':
                return bgw.CHORD_VOICES[self.settings[action]]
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
            if key == 'chord_mono':
                notice = bgw.CHORD_VOICES[value]
            elif key in ('chord_enabled', 'chord_preset'):
                notice = self.status()
            else:
                notice = f'{bgw.OPTIONS[key][0]} {value}'
        if notice:
            bank.live_notice = notice
            bank.last_adjustment = (time.monotonic(), notice)
