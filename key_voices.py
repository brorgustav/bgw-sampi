"""One pad's pitched voices, shared by live controllers and sequencer playback."""
from effects import Envelope


# Preserve the controller and MIDI channel prefix for disconnects and bends.
# The audio renderer still receives ordinary per-pad voices.
_LAYER = object()


def layer_key(key):
    return (*key, _LAYER)


def source_key(key):
    return key[:-1] if isinstance(key, tuple) and key and key[-1] is _LAYER else key


class Group:
    def __init__(self):
        self.voices = {}
        # Last pressed wins in mono and legato. Remember earlier held keys
        # by controller identity so releasing one device never silences another.
        self.held = {}

    def clear(self):
        self.voices.clear()
        self.held.clear()

    def press(self, slot, pad, key, speed, velocity, name, rate, limit, *, restart=False, delay=0):
        voices = self.voices
        mono = pad.key_voice != 'poly'
        if mono and pad.key_gate:
            self.held.pop(key, None)
            self.held[key] = (speed, velocity, name)
        stolen = None
        if mono and voices:
            previous = voices.popitem()[1]
            voices.clear()
        else:
            previous = voices.pop(key, None)
            if len(voices) >= limit:
                def priority(k):
                    env = voices[k][3]
                    return env.release_at is None, -env.age
                stolen = min(voices, key=priority)
                # The replacement inherits the outgoing sample's last value.
                # Use the same short transition as a retrigger, without
                # spending an extra voice or delaying the new note.
                previous = voices.pop(stolen)
        # A faster gesture can replace a pending restart. Keep just the
        # playhead that is actually sounding, never a chain of old voices.
        if previous and previous[3].overlap is not None:
            previous = previous[3].overlap
        old = previous[3] if previous else None
        connected = mono and not restart and old is not None and old.key_down and old.release_at is None
        if connected and pad.key_voice == 'legato':
            pos, env = previous[1], old
            env.velocity = velocity
        else:
            pos, env = 0., Envelope(velocity, None if delay else old)
            if delay:
                env.delay = delay
                if (old and not mono and stolen is None and old.delay is None
                        and old.release_at is None and old.key_down):
                    env.overlap = previous
        if connected and pad.glide:
            initial = old.glide_speed if old.glide_left else previous[2]
            env.glide_speed = initial
            env.glide_left = round(pad.glide * rate / 1000) if initial != speed else 0
        else:
            env.glide_left = 0
        env.key_name = name
        env.key_down = True
        voices[key] = (slot, pos, speed, env)
        return stolen

    def release(self, key, pad, rate, *, immediate=False, delay=0, tap=False):
        self.held.pop(key, None)
        voice = self.voices.get(key)
        if not voice:
            return
        slot, _, _, env = voice
        if self.held:
            fallback = next(reversed(self.held))
            self.press(slot, pad, fallback, *self.held[fallback], rate, 1)
        else:
            env.key_down = False
            if (immediate or (env.delay is not None and not tap)
                    or (pad.key_gate and not pad.release and not delay)):
                del self.voices[key]
            elif pad.key_gate and env.release_at is None:
                env.release_at = env.age + delay

    def disconnect(self, source, pad, rate):
        for key in tuple(self.held):
            if key[0] == source:
                del self.held[key]
        for key in tuple(self.voices):
            if key[0] == source:
                self.release(key, pad, rate, immediate=True)

    def rebase(self, old, start, end):
        for key, (slot, pos, speed, env) in self.voices.items():
            if env.overlap is not None:
                i, prior, step, held = env.overlap
                absolute = old + prior
                env.overlap = (i, absolute-start if start <= absolute < end else 0., step, held)
            absolute = old + pos
            offset = absolute-start if start <= absolute < end else 0.
            self.voices[key] = (slot, offset, speed, env)


class LiveKeys:
    """Independent instruments, one voice budget. Keys retain their original pad."""
    def __init__(self):
        self.groups = {}
        # A two-layer or chord replacement can retire voices before the
        # corresponding new notes are allocated. Keep only the last samples
        # until this dispatch reaches the mixer.
        self.transitions = {}
        # Physical presses can outlive short clips. Keep the actual randomized
        # speed and velocity for trim auditions, separate from sounding voices.
        self.down = {}
        # Refresh the iteration snapshot only when a pad gains its first key
        # or loses its last. The renderer can retire groups during traversal.
        self.active = ()

    def _combined(self, field):
        # The control loop and displays use a flat view. Rendering always
        # consumes the original per-pad dictionaries, including in split mode.
        active = self.active
        if len(active) == 1:
            return getattr(active[0][1], field)
        return {key: value for _, group in active
                for key, value in getattr(group, field).items()}

    @property
    def voices(self):
        return self._combined('voices')

    @property
    def held(self):
        return self._combined('held')

    @property
    def count(self):
        active = self.active
        if len(active) == 1:
            return len(active[0][1].voices)
        return sum(len(group.voices) for _, group in active)

    def owns(self, key):
        return any(key in group.voices or key in group.held for _, group in self.active)

    def retire(self, slot):
        """The audio ended. A physical note can still be down."""
        if self.groups.pop(slot, None) is not None:
            self.active = tuple(self.groups.items())

    def clear(self, slot=None):
        if slot is None:
            self.down.clear()
            self.groups.clear()
            self.transitions.clear()
            self.active = ()
        else:
            self.transitions.pop(slot, None)
            for key, note in tuple(self.down.items()):
                if note[0] == slot:
                    del self.down[key]
            self.retire(slot)

    def group(self, slot):
        if slot not in self.groups:
            self.groups[slot] = Group()
            self.active = tuple(self.groups.items())
        return self.groups[slot]

    def retrigger(self, slots, pads, rate, limit):
        """Restart held notes without stealing another instrument's voices.

        A short sound may already have ended on both layers, while its keys
        are still down. Budget the most recent complete pairs first. Starting
        all of A before considering B can leave the audible layer silent.
        """
        roots = {}
        for key, (slot, speed, velocity, name) in self.down.items():
            if slot in slots:
                roots.setdefault(source_key(key), []).append((slot, key, speed, velocity, name))
        # A terminal has no physical key-up. Convert only currently sounding
        # taps when the loop is switched on, never a tap that already ended.
        for slot, extra in slots.items():
            for key, speed, velocity, name in extra:
                roots.setdefault(source_key(key), []).append((slot, key, speed, velocity, name))
        if not roots:
            return False

        room = limit - self.count
        reserved = set()
        play = []
        for notes in reversed(roots.values()):
            needed = set()
            for slot, key, *_ in notes:
                group = self.groups.get(slot)
                if pads[slot].key_voice == 'poly':
                    if not group or key not in group.voices:
                        needed.add((slot, key))
                elif not group or not group.voices:
                    needed.add((slot, None))
            cost = len(needed - reserved)
            if cost <= room:
                room -= cost
                reserved.update(needed)
                play.append(notes)
            else:
                # A mixed poly/mono instrument can remember older keys on
                # its mono side at no voice cost, even when poly is full.
                recall = [note for note in notes if pads[note[0]].key_voice != 'poly'
                          and ((note[0], None) in reserved or note[0] in self.groups)]
                if recall:
                    play.append(recall)
        # Reconstruct the original key order for mono/legato fallback.
        for notes in reversed(play):
            for slot, key, speed, velocity, name in notes:
                self.group(slot).press(slot, pads[slot], key, speed, velocity, name,
                                       rate, limit, restart=True)
        return True

    def remember_transition(self, slot, voice):
        if voice is not None and voice[3].last is not None:
            self.transitions.setdefault(slot, []).append(voice[3].last)

    def release(self, key, pads, rate, *, except_slot=None, immediate=False, delay=0, tap=False, stolen=False):
        self.down.pop(key, None)
        for slot, group in self.active:
            if slot != except_slot and (key in group.voices or key in group.held):
                if stolen:
                    self.remember_transition(slot, group.voices.get(key))
                group.release(key, pads[slot], rate, immediate=immediate or except_slot is not None,
                              delay=delay, tap=tap)
                if not group.voices:
                    self.retire(slot)
                return

    def disconnect(self, source, pads, rate):
        for key in tuple(self.down):
            if key[0] == source:
                del self.down[key]
        for slot, group in self.active:
            group.disconnect(source, pads[slot], rate)
            if not group.voices:
                self.retire(slot)

    def press(self, slot, pads, key, speed, velocity, name, rate, limit, *, protect=None, delay=0):
        # A second Note On for the same source/channel/note takes ownership
        # even if sustain kept the first sample alive across a pad change.
        if len(self.groups) > 1 or slot not in self.groups:
            self.release(key, pads, rate, except_slot=slot)
        # Raw terminal taps and internal auditions have no physical key-up.
        if key[0] not in ('internal', 'terminal'):
            self.down.pop(key, None)
            self.down[key] = (slot, speed, velocity, name)
        group = self.group(slot)
        stolen = group.press(slot, pads[slot], key, speed, velocity, name, rate, limit, delay=delay)
        if len(self.groups) > 1 and self.count > limit:
            def priority(candidate):
                i, k = candidate
                env = self.groups[i].voices[k][3]
                return env.release_at is None, -env.age
            candidates = ((i, k) for i, g in self.groups.items() for k in g.voices
                          if k != key and k != protect)
            i, stolen = min(candidates, key=priority)
            group = self.groups[i]
            outgoing = group.voices.pop(stolen)
            if not group.voices:
                self.clear(i)
            self.remember_transition(i, outgoing)
        if stolen is not None:
            self.down.pop(stolen, None)
        if not delay and self.transitions.get(slot):
            env = self.groups[slot].voices[key][3]
            if not env.age and env.transition is None:
                env.last = env.transition = self.transitions[slot].pop()
        return stolen


def glide(env, step, bend, pos, frames, points):
    """Integrate a linear speed ramp, independent of the callback block size."""
    n = len(frames)
    ramp = min(n, env.glide_left)
    initial = env.glide_speed
    slope = (step-initial) / env.glide_left
    # Position at frame t is the integral of speed over [0, t).
    if points is not None:
        part = points[:ramp]
        part[:] = frames[:ramp]
        part *= .5 * slope
        part += initial
        part *= frames[:ramp]
        part *= bend
        part += pos
    distance = (initial + slope*ramp*.5) * ramp
    env.glide_speed = initial + slope*ramp
    env.glide_left -= ramp
    if n > ramp and points is not None:
        tail = points[ramp:n]
        tail[:] = frames[:n-ramp]
        tail *= step*bend
        tail += pos + distance*bend
    return pos + (distance + step*(n-ramp))*bend
