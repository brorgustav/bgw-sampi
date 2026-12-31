"""MIDI event routing and controller lifetime for Bank."""
import time
from dataclasses import dataclass
import grid_keys
import live_controls as live
import performance_cc
import bgwxchords
import sequence_controls as sq
import midi_pickup
from key_voices import layer_key
from midi_settings import ARROW_PRESS_MIN, ARROW_RELEASE_MAX, note_ranges
from midi_settings import ARROWS, STRIP_ARROWS, CC_PRESS_MIN, PAD_CHANNEL, validate_channels

HOLD_SECONDS = 0.6
KEYS = '1234qwerasdfzxcv'


@dataclass(frozen=True)
class StripValue:
    raw: int
    slot: int
    recording_strip: bool
    button: tuple = ()


OPPOSITE = {'up': 'down', 'down': 'up', 'strip_up': 'strip_down', 'strip_down': 'strip_up'}


@dataclass
class ArrowHold:
    direction: str
    start: float
    deadline: float
    target: tuple | None = None


@dataclass(frozen=True)
class StripReset:
    target: tuple


@dataclass(frozen=True)
class StripRepeat:
    target: tuple
    direction: str
    held: float


class MidiRouting:
    def configure_split(self, enabled, pad_channel=PAD_CHANNEL, keyboard_channel=0):
        """Change future Note Ons without rerouting releases of already held keys."""
        validate_channels(pad_channel, keyboard_channel)
        with self.lock:
            self.channel_split = enabled
            self.pad_channel = pad_channel
            self.keyboard_channel = keyboard_channel

    def note_route(self, channel):
        """Incoming MIDI channels are zero-based, user preferences are 1–16."""
        if not self.channel_split:
            return 'keys' if self.chromatic is not None else 'pads'
        if channel + 1 == self.pad_channel:
            return 'pads'
        if self.keyboard_channel in (0, channel + 1):
            return 'keys'
        return 'ignore'

    def disconnect(self, source):
        with self.lock:
            if self.seq.source == source:
                self.seq.stop()
            if self.key_flash and self.key_flash[2] == source:
                self.key_flash = None
            if self.chords.enabled or self.chords.buttons:
                self.chords.disconnect(self, source)
            self.seq.finish(source=source)
            self.key_group.disconnect(source, self.pads, self.sample_rate)
            for key in self.gates.copy():
                if key is not None and key[0] == source:
                    self.release_gate(key)
            for button in tuple(self.arrow_holds):
                if button[0] == source:
                    del self.arrow_holds[button]
            self.held_cc = {key for key in self.held_cc if key[0] != source}
            self.cancel_modifiers(source)
            recorder = self.record_button
            recorder.cancel_chord(source)
            if (recorder.source == source
                    or (isinstance(recorder.source, tuple) and recorder.source[0] == source)
                    or (recorder.pad_key is not None and recorder.pad_key[0] == source)):
                self.release(self.record_button.owner)
                self.record_button.reset()
            self.pedals.discard(source)
            self.sustain = {k for k in self.sustain if k[0] != source}
            self.deferred_off = {k for k in self.deferred_off if k[0] != source}
            for state in (self.bends, self.pickup_state):
                for key in tuple(state):
                    if key[0] == source:
                        del state[key]
            if isinstance(self.owner, tuple) and self.owner[0] == source:
                self.release(self.owner)

    def _arrow_release(self, button):
        hold = self.arrow_holds.pop(button, None)
        if hold and self.midi_editor is None:
            if hold.direction in ('left', 'right'):
                # A release can arrive before a delayed control-loop tick.
                self.strip_moves.append(hold.direction if time.monotonic() >= hold.deadline
                                        else ARROWS[hold.direction])

    def _arrow_press(self, button, arrow, mapping):
        now = time.monotonic()
        hold = ArrowHold(arrow, now, now + HOLD_SECONDS)
        if arrow in OPPOSITE and not self.dialog_open:
            hold.target = grid_keys.navigation_target(self)
            peer = (*button[:2], mapping.get(OPPOSITE[arrow]))
            first = self.arrow_holds.get(peer)
            if (first and first.direction == OPPOSITE[arrow] and hold.target is not None
                    and first.target == hold.target):
                # Stop both repeats. If the first step is still queued, replace
                # it so a simultaneous pair never plays an intermediate pitch.
                del self.arrow_holds[peer]
                if self.strip_moves and self.strip_moves[-1] is first:
                    self.strip_moves.pop()
                self.strip_moves.append(StripReset(hold.target))
                return
        self.arrow_holds[button] = hold
        if arrow not in ('left', 'right'):
            self.strip_moves.append(hold)

    def poll_navigation(self, menu):
        """Resolve gestures under the bank lock, then run UI actions outside it."""
        if not self.strip_moves and not self.arrow_holds:
            return
        with self.lock:
            if menu is None or self.dialog_open or self.midi_editor is not None:
                self.arrow_holds.clear()
                self.strip_moves.clear()
                return
            moves = list(self.strip_moves)
            self.strip_moves.clear()
            if self.arrow_modifier and not getattr(menu, 'modal', menu.open):
                # Chords resolve on a fresh press in midi(). A previous arrow
                # or repeat must not become a chord when this queue drains.
                self.arrow_holds.clear()
                moves = [m for m in moves if isinstance(m, StripValue) or m == (0, 0)]
            origin = grid_keys.navigation_target(self)
            origin_slot = self.edit_slot
            now = time.monotonic()
            for button, hold in tuple(self.arrow_holds.items()):
                if now < hold.deadline:
                    continue
                if hold.direction in ('left', 'right'):
                    moves.append(hold.direction)
                    del self.arrow_holds[button]
                    continue
                elapsed = now - hold.start
                if ((hold.target is not None and hold.target != origin) or
                        elapsed >= grid_keys.MAX_REPEAT_SECONDS):
                    del self.arrow_holds[button]
                    continue
                browsing = hold.direction in ('strip_left', 'strip_right')
                if hold.target is not None or browsing:
                    # A late first poll must not issue both the tap and a repeat.
                    if not any(move is hold for move in moves):
                        moves.append(hold.direction if browsing else
                                     StripRepeat(hold.target, hold.direction, elapsed))
                    interval = grid_keys.repeat_interval(elapsed, browsing=browsing)
                else:
                    # Inside a menu, keep the normal navigation cadence.
                    moves.append(hold.direction)
                    interval = max(.055, .18 - .08 * (elapsed-HOLD_SECONDS))
                hold.deadline = now + interval
        for move in moves:
            if isinstance(move, StripRepeat):
                if (move.target == grid_keys.navigation_target(self)
                        and move.target[2] not in grid_keys.SINGLE_PRESS):
                    delta = ARROWS.get(move.direction) or STRIP_ARROWS[move.direction]
                    menu.move(*delta, held=move.held)
                continue
            if isinstance(move, (StripReset, ArrowHold)):
                if move.target is not None:
                    # An earlier Left/Right in this same batch may have selected
                    # the next control. Never carry a gesture to another pad.
                    current = grid_keys.navigation_target(self)
                    if (move.target != origin or current is None or current[1] != origin[1]
                            or (current[0] is not None and current[0] != origin_slot)):
                        continue
                    if isinstance(move, StripReset):
                        if not menu.open:
                            if current[2] == 'menu':
                                menu.move(0, -1)  # No value here. Up still opens Menu.
                            else:
                                grid_keys.reset_strip(menu, slot=current[0])
                        continue
                    move.target = current
                move = ARROWS.get(move.direction, move.direction)
            if isinstance(move, StripValue):
                # Respect arrow/knob order even when both arrived in one tick.
                if getattr(menu, 'modal', False):
                    menu.menu_knob(move.raw)
                elif (not menu.open and move.slot == self.edit_slot
                      and move.recording_strip == self.record_button.strip):
                    with self.lock:
                        accept = midi_pickup.allow(self, move.button, grid_keys.strip_key(self),
                                                   move.raw, strip=True)
                    if accept:
                        grid_keys.set_strip_value(menu, move.raw)
            elif move in STRIP_ARROWS:
                # Dedicated buttons must never confirm a menu prompt.
                if getattr(menu, 'modal', False) or menu.open:
                    grid_keys.move_strip(menu, *STRIP_ARROWS[move])
                else:
                    menu.move(*STRIP_ARROWS[move])
            elif isinstance(move, tuple):
                menu.move(*move)
            elif move in ('left', 'right'):
                if hasattr(menu, 'midi_menu'):
                    menu.midi_menu(move == 'right')
                else:
                    menu.move(*ARROWS[move])
            elif not hasattr(menu, 'repeat_allowed') or menu.repeat_allowed():
                menu.move(*ARROWS[move])

    def first_play_note(self, channel, mapping=None):
        return note_ranges(mapping or self.mapping, self.slot_count)[0]

    def _cc_switch(self, button, value, current):
        if self.cc_mode == 'value':
            return value >= CC_PRESS_MIN
        if value < CC_PRESS_MIN or button in self.held_cc:
            return None
        self.held_cc.add(button)
        return not current

    def midi(self, msg, source='MIDI', profile=None):
        mapping = self.mapping
        if profile and profile['role'] == 'Disabled':
            return
        if msg.type in ('start', 'continue', 'stop', 'clock'):
            with self.lock:
                self.seq.midi(self, source, msg.type)
            return
        if not self.device_maps:
            profile = None
        if profile:
            role = profile['role']
            channel = profile['channel']
            if channel and getattr(msg, 'channel', -1) != channel-1:
                return
            if role == 'Controls only' and msg.type not in ('control_change','program_change'):
                return
            if role == 'Notes only' and msg.type not in ('note_on','note_off','pitchwheel'):
                return
            mapping = profile['mapping'] or mapping
        with self.lock:
            self.midi_activity = getattr(self,'midi_activity',0)+1
            channel_key = (source, getattr(msg, 'channel', 0))
            if msg.type == 'note_off' or (msg.type == 'note_on' and not msg.velocity):
                key = (*channel_key, msg.note)
                # Sustain can keep the voice sounding, but a trim preview
                # should only retrigger keys the performer is still holding.
                self.key_group.down.pop(key, None)
                second = layer_key(key)
                self.key_group.down.pop(second, None)
                # The record pad must always end a held take immediately.
                if (channel_key in self.sustain and key != self.record_button.pad_key
                        and (self.chords.sustain(self, key) or self.key_group.owns(key)
                             or self.key_group.owns(second) or key in self.gates)):
                    self.deferred_off.add(key)
                else:
                    self.release_gate(key)
                self.release(key)
                return
            if msg.type == 'control_change':
                button = (source, getattr(msg, 'channel', 0), msg.control)
                # Releases also rearm buttons while MIDI Learn owns the input.
                arrow = next((key for key in ARROWS if mapping[key] == msg.control), None)
                if not arrow:
                    arrow = next((k for k in STRIP_ARROWS if mapping.get(k) == msg.control), None)
                if msg.control == mapping.get('panel_menu'):
                    arrow = 'panel_menu'
                # A centered joystick must release a held arrow. Ignore jitter
                # between the release and press thresholds.
                arrow_move = ARROWS.get(arrow) or STRIP_ARROWS.get(arrow)
                release_max = ARROW_RELEASE_MAX if arrow_move else CC_PRESS_MIN - 1
                if msg.value <= release_max:
                    self.held_cc.discard(button)
                    self._arrow_release(button)
                    if msg.value < CC_PRESS_MIN:
                        if button in self.layer_holds:
                            self.release_layer(button)
                        if self.chords.buttons:
                            self.chords.button_up(self, button)
                        self.record_button.release(self, button)
                if (msg.control == mapping['pedal'] and self.pedal_action == 'Sustain'
                        and msg.value < CC_PRESS_MIN):
                    self.sustain.discard(channel_key)
                    for key in tuple(self.deferred_off):
                        if key[:2] == channel_key:
                            self.deferred_off.remove(key)
                            self._release_gate(key)
            if self.midi_editor is not None:
                self.midi_editor.receive(msg, source, profile)
                return
            if msg.type == 'program_change':
                if self.bank_program != 'Off' and not self.dialog_open:
                    self.program_request = (msg.program, self.version, self.project)
                return
            if msg.type == 'pitchwheel':
                if self.bend_range and msg.pitch:
                    span = 8192 if msg.pitch < 0 else 8191
                    self.bends[channel_key] = 2 ** (self.bend_range * msg.pitch / (12*span))
                else:
                    self.bends.pop(channel_key, None)
                return
            if msg.type == 'note_on':
                self.last_midi_note = (str(source), channel_key[1] + 1, msg.note)
                self.last_device_map = profile['mapping'] if profile else None
                self.last_note_channel = channel_key[1]
                route = self.note_route(self.last_note_channel)
                if route == 'ignore':
                    return
                key = (*channel_key, msg.note)
                self.deferred_off.discard(key)
                first, loop = note_ranges(mapping, self.slot_count)
                if (self.key_mode_holds and self.record_button.source is None
                        and (not self.channel_split or route == 'pads')
                        and first <= msg.note < first + self.slot_count):
                    self.choose_layer(msg.note - first)
                    return
                if route == 'keys':
                    offset = msg.note - mapping['root']
                    if not self.channel_split:
                        return self.trigger(offset, msg.velocity, key, midi_note=msg.note)
                    # Keyboard notes never stand in for pad presses while armed.
                    slot = self.split_slot
                    if self.pad_ready(slot) and self.record_button.source is None:
                        self.record_button.strip = False
                    return self._pitch(offset, msg.velocity, key, msg.note, slot=slot)
                if self.chromatic is not None and (first <= msg.note < first + self.slot_count
                        or loop <= msg.note < loop + self.slot_count):
                    # A split pad hit exits a local Key/Slice lock. Held notes
                    # still belong to their original pad until their Note Off.
                    self.key_mode(False)
                    self.key_octave = 0
            if msg.type == 'control_change' and msg.control in (mapping['layer_a'], mapping['layer_b']):
                if self.pad_ab and msg.value >= CC_PRESS_MIN and button not in self.held_cc:
                    self.held_cc.add(button)
                    self.select_layer('A' if msg.control == mapping['layer_a'] else 'B', button=button)
                return
            if msg.type == 'control_change' and msg.control == mapping['sync']:
                enabled = self._cc_switch(button, msg.value, self.sync)
                if enabled is not None:
                    self.set_sync(enabled)
            elif msg.type == 'control_change' and msg.control == mapping['pedal']:
                if self.pedal_action != 'Record':
                    if self.pedal_action == 'Sustain' and msg.value >= CC_PRESS_MIN:
                        self.sustain.add(channel_key)
                    return
                if msg.value >= CC_PRESS_MIN:
                    self.pedals.add(source)
                    self.live_notice = self.record_button.press(self, button)
                else:
                    self.pedals.discard(source)
            elif msg.type == 'control_change' and msg.control in (
                    mapping['seq_play'], mapping['seq_record'], mapping['seq_undo']):
                if msg.control == mapping['seq_undo']:
                    # Undo is a single press, even for value-mode switches.
                    if msg.value < CC_PRESS_MIN or button in self.held_cc:
                        return
                    self.held_cc.add(button)
                    action, enabled = sq.UNDO, None
                else:
                    play = msg.control == mapping['seq_play']
                    action = sq.PLAY if play else sq.RECORD
                    current = self.seq.running if play else self.seq.overdub
                    enabled = self._cc_switch(button, msg.value, current)
                    if play and self.cc_mode == 'value' and enabled:
                        # A fresh high can join an already playing pattern.
                        # Repeated high values must not renew the chord window.
                        if current and button in self.held_cc:
                            return
                        self.held_cc.add(button)
                    elif enabled is None or enabled == current:
                        return
                press = button if action == sq.PLAY and msg.value >= CC_PRESS_MIN else None
                self.live_notice = sq.perform(self, action, enabled, button=press)
                if self.meter_enabled:
                    self.last_adjustment = (time.monotonic(), self.live_notice)
            elif msg.type == 'control_change' and msg.control == mapping['key_mode']:
                if self.cc_mode == 'value':
                    # A latching switch has no separate physical release event.
                    self.live_notice = self.key_mode(msg.value >= CC_PRESS_MIN)
                else:
                    self.key_mode_button(button, msg.value >= CC_PRESS_MIN)
            elif msg.type == 'control_change':
                if self.chords.enabled or msg.control == mapping.get('chord_enabled'):
                    chord = next((k for k in bgwxchords.CC if mapping.get(k) == msg.control), None)
                    if chord:
                        return self.chords.control(self, button, chord, msg.value, CC_PRESS_MIN)
                if msg.control == mapping.get('strip_knob'):
                    # Collapse a sweep between navigation events to its final value.
                    event = StripValue(msg.value, self.edit_slot, self.record_button.strip, button)
                    if (not self.knob_pickup and self.strip_moves and isinstance(self.strip_moves[-1], StripValue)):
                        self.strip_moves[-1] = event
                    else:
                        self.strip_moves.append(event)
                    return
                if arrow:
                    press_min = ARROW_PRESS_MIN if arrow_move else CC_PRESS_MIN
                    if msg.value >= press_min and button not in self.held_cc:
                        self.held_cc.add(button)
                        # Resolve chords before queuing. Both releases can arrive
                        # before the next panel tick. Never repeat into the strip.
                        panel = getattr(self, 'panel', None)
                        if (arrow_move and not self.dialog_open
                                and (not getattr(panel, 'modal', False) or
                                     (self.tempo_holds and getattr(getattr(panel, 'tool', None), 'kind', '') == 'steps'))
                                and self.modifier_arrow(*arrow_move)):
                            return
                        if arrow == 'panel_menu':
                            self.strip_moves.append((0, 0))
                        else:
                            self._arrow_press(button, arrow, mapping)
                    return
                for key in performance_cc.FIELDS:
                    if msg.control == mapping[key]:
                        if not midi_pickup.allow(self, button, key, msg.value):
                            return
                        self.live_notice = performance_cc.apply(self, key, button, msg.value)
                        return
                for key, spec in live.CONTROLS.items():
                    if msg.control == mapping[key]:
                        if not midi_pickup.allow(self, button, key, msg.value):
                            return
                        if spec.low == 0 and spec.high == 1:
                            value = self._cc_switch(button, msg.value, live.read(self, key))
                            if value is None:
                                return
                        else:
                            value = spec.decode(msg.value, slot_count=self.slot_count)
                        self.live_notice = live.apply(self, key, value)
                        if self.meter_enabled:
                            self.last_adjustment = (time.monotonic(), self.live_notice or
                                                    f'{spec.label}  {spec.format(live.read(self, key))}')
                        break
            elif msg.type == 'note_on' and loop <= msg.note < loop + self.slot_count and msg.velocity:
                slot = msg.note - loop
                i = self.sound_slot(slot)
                self._count_trigger(i, stopping=self.looping[i] or slot in self.seq.launches)
                if self.pads[i].velocity:
                    self.toggle_loop(i, msg.velocity)
                else:
                    self.toggle_loop(i)
                if slot in self.seq.launches:
                    self.seq.launches[slot].key = key
                elif self.looping[i]:
                    self.envelopes[i].midi_channel = channel_key
            elif msg.type == 'note_on' and first <= msg.note < first + self.slot_count:
                slot = msg.note - first
                previous = self.envelopes[slot]
                other = self.secondary_sound(slot)
                previous_b = self.envelopes[other] if other is not None else None
                self.trigger(slot, msg.velocity, key)
                if self.envelopes[slot] is not previous:
                    self.envelopes[slot].midi_channel = channel_key
                if other is not None and self.envelopes[other] is not previous_b:
                    self.envelopes[other].midi_channel = channel_key
