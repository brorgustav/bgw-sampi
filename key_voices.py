"""One pad's pitched voices, shared by live controllers and sequencer playback."""
from effects import Envelope


class Group:
    def __init__(self):
        self.voices = {}
        # Last pressed wins in mono and legato. Remember earlier held keys
        # by controller identity so releasing one device never silences another.
        self.held = {}

    def clear(self):
        self.voices.clear()
        self.held.clear()

    def press(self, slot, pad, key, speed, velocity, name, rate, limit):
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
                del voices[stolen]
        old = previous[3] if previous else None
        connected = mono and old is not None and old.key_down and old.release_at is None
        if connected and pad.key_voice == 'legato':
            pos, env = previous[1], old
            env.velocity = velocity
        else:
            pos, env = 0., Envelope(velocity, old)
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

    def release(self, key, pad, rate, *, immediate=False):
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
            if immediate or (pad.key_gate and not pad.release):
                del self.voices[key]
            elif pad.key_gate and env.release_at is None:
                env.release_at = env.age

    def disconnect(self, source, pad, rate):
        for key in tuple(self.held):
            if key[0] == source:
                del self.held[key]
        for key in tuple(self.voices):
            if key[0] == source:
                self.release(key, pad, rate, immediate=True)

    def rebase(self, old, start, end):
        for key, (slot, pos, speed, env) in self.voices.items():
            absolute = old + pos
            offset = absolute-start if start <= absolute < end else 0.
            self.voices[key] = (slot, offset, speed, env)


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
