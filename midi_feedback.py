"""Opt-in MIDI pad lights. Only the feedback worker opens or writes a port."""
import threading
import time

from controller_setup import port_id
from midi_settings import note_ranges
from pad_layout import MAX_SLOTS

# Values are palette indexes on some controllers, intensity on others.
STATES = {'loaded': 12, 'selected': 48, 'playing': 96, 'muted': 3,
          'armed': 64, 'recording': 127}
PULSE = .075


def destinations(mido):
    return [name for name in mido.get_output_names()
            if not name.startswith(('Midi Through', 'Virtual: Sampi Clock'))
            and 'Sampi Clock' not in name]


def resolve(mido, target):
    matches = [name for name in destinations(mido) if port_id(name) == port_id(target)]
    if not matches:
        raise OSError('Waiting for controller')
    if len(matches) != 1:
        raise OSError('Ambiguous LED port')
    return matches[0]


class Feedback:
    """Keep the last frame for one specific port. Never broadcast feedback."""
    def __init__(self, bank, options):
        self.bank = bank
        self.target = options['led_output']
        self.identity = port_id(self.target)
        self.notes = options['led_message'] == 'Note'
        self.channel = options['led_channel'] - 1
        self.base = options['led_base']
        self.values = {k: options['led_'+k] for k in STATES}
        self.status = 'Opening' if self.target else 'Off'
        self.frame = {}
        self.generation = None
        self.until = [0.] * MAX_SLOTS
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, name='Sampi pad lights', daemon=True)

    def snapshot(self, now):
        """Take only a short state snapshot. Format and send events afterwards."""
        b = self.bank
        with b.lock:
            count = b.slot_count
            if self.generation != b.load_generation:
                self.generation = b.load_generation
                self.until = [0.] * MAX_SLOTS
            base = self.base
            if base < 0:
                profile = b.midi_devices.get(self.identity) if b.device_maps else None
                mapping = (profile or {}).get('mapping') or b.mapping
                base = note_ranges(mapping, count)[0] if self.notes else 0
            rendered = b.led_hits or 0
            if b.led_hits is not None:
                b.led_hits = 0
            selected, layer = b.grid_slot, b._legacy_layer
            target, armed = b.target, b.armed
            if b.loop_pass and target is None:
                target = b.loop_pass.source.slot
                armed = bool(b.loop_pass.wait)
            from sound_layers import pad_number
            target = pad_number(target)
            loaded = tuple(b.pad_ready(i) for i in range(count))
            muted, solo = b.mute.copy(), b.solo.copy()
            loops = tuple(any(b.looping[j] for j in b.sounds(i)) for i in range(count))
        # A saved high base can fit the old keyboard but not a larger project.
        # Preserve its valid lights. Never send channel-mode CCs 120–127.
        count = min(count, (128 if self.notes else 120) - base)
        if base < 0 or count <= 0:
            raise ValueError('LED range exceeds note or controller limits')
        result = {}
        for i in range(count):
            if rendered & (1 << i):
                self.until[i] = now + PULSE
            if i == target:
                state = 'armed' if armed else 'recording'
            elif loaded[i] and (i in muted or (solo and i not in solo)):
                state = 'muted'
            elif loaded[i] and (loops[i] or now < self.until[i]):
                state = 'playing'
            elif i == selected or i == layer:
                state = 'selected'
            elif loaded[i]:
                state = 'loaded'
            else:
                state = None
            result[base+i] = self.values.get(state, 0)
        return result

    def send(self, mido, port, frame):
        # Clear obsolete notes on a bank resize or live MIDI map change.
        for key in self.frame.keys() - frame.keys():
            if self.frame[key]:
                self.write(mido, port, key, 0)
            del self.frame[key]
        for key, value in frame.items():
            if self.frame.get(key) != value:
                self.write(mido, port, key, value)
                # Retain exactly what reached the port, even on a partial send.
                self.frame[key] = value

    def write(self, mido, port, key, value):
        if self.notes:
            message = mido.Message('note_on', channel=self.channel, note=key, velocity=value)
        else:
            message = mido.Message('control_change', channel=self.channel, control=key, value=value)
        port.send(message)

    def connected(self, mido, port, name):
        self.frame = {}
        self.status = 'Ready'
        next_check = time.monotonic() + 2
        try:
            while not self.done.is_set():
                now = time.monotonic()
                # ALSA can silently discard messages after a USB unplug.
                if now >= next_check:
                    if port.closed or resolve(mido, self.target) != name:
                        raise OSError('Controller changed')
                    next_check = now + 2
                self.send(mido, port, self.snapshot(now))
                self.done.wait(.03)
        finally:
            if not port.closed:
                self.send(mido, port, {})

    def run(self):
        try:
            import mido
        except ImportError:
            self.status = 'MIDI unavailable'
            return
        while not self.done.is_set():
            try:
                name = resolve(mido, self.target)
                with mido.open_output(name) as port:
                    self.connected(mido, port, name)
            except Exception as exc:
                # RtMidi backends have their own port-disappeared exceptions.
                # A failed controller must never stop sampling or clock output.
                self.status = 'Retrying: ' + (str(exc) or type(exc).__name__)[:64]
                self.done.wait(2)

    def start(self):
        if self.target:
            with self.bank.lock:
                self.bank.led_hits = 0
            self.thread.start()
        return self

    def close(self):
        self.done.set()
        if self.thread.ident is not None:
            self.thread.join(2)
        with self.bank.lock:
            self.bank.led_hits = None
        self.status = 'Off'
