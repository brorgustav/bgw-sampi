"""Optional BCM controls. GPIO callbacks only post events to the control thread."""
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
from queue import SimpleQueue
import time
import audio_settings
import sequence_controls as sq
import sound_layers as layers

ENCODERS = ('encoder', 'encoder2')
MODES = ('Navigate', 'Adjust', 'Volume', 'Pad', 'Tempo')
PEDALS = ('Record', 'Hold to record pad', 'Play', 'Loop', 'Stop', *layers.ACTIONS, *sq.ACTIONS, 'Monitor', 'Menu')
LIGHTS = ('Record', 'Arm', 'Play', 'Loop', 'Beat', 'Clip', 'Monitor', 'Low battery', 'Ready', *layers.ACTIONS)
OUTPUTS = ('led1', 'led2', 'led3')
LAYER_PINS = {'layer_a_pin': layers.LAYER_A, 'layer_b_pin': layers.LAYER_B}
FOOT_KEY = ('footswitch', 'play')


def fields(field, number):
    def pin(name):
        return number(name + ' (0 off)', 0, 0, 27)

    options = {'footswitch': pin('Footswitch BCM'), 'foot_action': field('Foot action', 'Record', PEDALS)}
    for key, action in LAYER_PINS.items():
        options[key] = pin(action + ' button BCM')
    for n, key in enumerate(ENCODERS, 1):
        for suffix in ('a', 'b', 'press'):
            options[f'{key}_{suffix}'] = pin(f'Knob {n} {suffix.upper()} BCM')
        options[key+'_mode'] = field(f'Knob {n} action', MODES[n-1], MODES)
        options[key+'_reverse'] = field(f'Reverse knob {n}', False)
    for n, key in enumerate(OUTPUTS, 1):
        options[key] = pin(f'LED {n} BCM')
        options[key+'_role'] = field(f'LED {n} shows', LIGHTS[n-1], LIGHTS)
    return options


def active_pins(options):
    """Resolve saved GPIO assignments before reserving pins or counting controllers."""
    if options.get('pad_ab', True):
        return options
    result = dict(options)
    for key in LAYER_PINS:
        result[key] = 0
    if options.get('foot_action') in layers.ACTIONS:
        result['footswitch'] = 0
    for key in OUTPUTS:
        if options.get(key+'_role') in layers.ACTIONS:
            result[key] = 0
    return result


def _has_inputs(options):
    return (any(options[k+'_a'] for k in ENCODERS) or bool(options['footswitch'])
            or any(options.get(k) for k in LAYER_PINS))


def controls(options):
    return _has_inputs(active_pins(options))


def enabled(options):
    options = active_pins(options)
    return _has_inputs(options) or any(options[k] for k in OUTPUTS)


@lru_cache(maxsize=1)
def bonnet_shutdown_pins(root=Path('/proc/device-tree')):
    """An existing driver may manage SD_MODE. Sampi's no-sdmode overlay does not."""
    pins = []
    for node in ('max98357a', 'voicehat-codec'):
        try:
            cells = (root / node / 'sdmode-gpios').read_bytes()
        except OSError:
            continue
        # The Pi overlays store three big-endian cells: controller, BCM pin, flags.
        if len(cells) == 12:
            pins.append(int.from_bytes(cells[4:8], 'big'))
    return tuple(pins)


def control_pins():
    return ('footswitch', *OUTPUTS, *LAYER_PINS,
            *(f'{key}_{suffix}' for key in ENCODERS for suffix in ('a', 'b', 'press')))


def check_amplifier(options, gpio):
    """A fitted Pirate speaker can still be present with the display disabled."""
    if 25 in (gpio or ()) or any(options.get(k) == 25 for k in control_pins()) or 25 in bonnet_shutdown_pins():
        raise ValueError('Pirate speaker needs GPIO 25. Check button, LED and driver assignments.')


def validate(options, *, gpio=(), pirate=False, profile='auto', spi=False, i2c=False, rgb=False):
    """Check both saved options and effective CLI overrides before opening any pins."""
    options = active_pins(options)
    for key in ENCODERS:
        a, b, press = (key+'_'+suffix for suffix in ('a','b','press'))
        if bool(options[a]) != bool(options[b]) or (options[press] and not options[a]):
            raise ValueError('Set both A and B pins for each encoder')
    used = {0:'ID EEPROM', 1:'ID EEPROM'}
    if profile in audio_settings.SPEAKER_PROFILES:
        # The Pi muxes GPIO 18-21 as one I2S bus, including its unused data-in.
        bonnet = profile == audio_settings.BONNET
        label = 'Adafruit Speaker Bonnet' if bonnet else 'Pirate DAC'
        reserved = (18, 19, 20, 21, *(bonnet_shutdown_pins() if bonnet else (25,)))
        conflict = set(gpio or ()).intersection(reserved)
        if conflict:
            raise ValueError(f'{label} reserves GPIO {min(conflict)}. Choose another button pin.')
        used.update(dict.fromkeys(reserved, label))
    for active, reserved, label in (
            (True, gpio or (), 'record / play buttons'),
            (pirate, (5,6,7,8,9,10,11,13,16,18,19,20,21,24,25), 'Pirate Audio'),
            (spi, range(7,12), 'CrowPi SPI'), (i2c, (2,3), 'I2C display'), (rgb, (12,), 'RGB matrix')):
        if active:
            used.update(dict.fromkeys(reserved, label))
    for key in control_pins():
        pin = options.get(key, 0)
        if pin:
            if pin in used:
                raise ValueError(f'BCM {pin} already used by {used[pin]}')
            used[pin] = key.replace('_', ' ')


def indicators(bank, now):
    from record_feedback import warning
    seq = bank.seq
    return {'Record': bank.recording and not bank.armed,
            'Arm': bank.armed or bool(bank.record_button.source and not bank.record_button.used),
            'Play': bool(bank.active_voices), 'Loop': any(bank.looping),
            'Beat': seq.running and seq.step >= 0 and seq.step % 4 == 0,
            'Clip': bool(warning(bank, now)),
            'Monitor': bool(getattr(getattr(bank, 'inputs', None), 'level', 0)),
            'Low battery': bool(getattr(getattr(bank, 'power', None), 'low', False)),
            'Ready': True, layers.LAYER_A: bank.pad_ab and (bank.layers_linked or bank.edit_layer == 'A'),
            layers.LAYER_B: bank.pad_ab and (bank.layers_linked or bank.edit_layer == 'B')}


class Controls:
    def __init__(self, bank, panel, options):
        self.b, self.panel, self.options = bank, panel, options
        self.events = SimpleQueue()
        self.lights = []
        self.down = {}
        self.mode = {key: options[key+'_mode'] for key in ENCODERS}
        self.last = {}
        self.closing = False

    def button(self, pins, key, pin):
        from gpiozero import Button
        button = pins.enter_context(Button(pin, pull_up=True, bounce_time=.015))
        button.when_pressed = lambda: self.events.put((key, 'down', time.monotonic()))
        button.when_released = lambda: self.events.put((key, 'up', time.monotonic()))

    def encoder(self, stack, key):
        from gpiozero import RotaryEncoder
        with ExitStack() as pins:
            device = pins.enter_context(RotaryEncoder(self.options[key+'_a'], self.options[key+'_b'],
                                                         max_steps=0))
            sign = -1 if self.options[key+'_reverse'] else 1
            def turn(step):
                if self.events.qsize() < 128:
                    self.events.put((key, step, time.monotonic()))
            device.when_rotated_clockwise = lambda: turn(sign)
            device.when_rotated_counter_clockwise = lambda: turn(-sign)
            if self.options[key+'_press']:
                self.button(pins, key, self.options[key+'_press'])
            stack.callback(pins.pop_all().close)

    def led(self, stack, key):
        from gpiozero import LED
        light = stack.enter_context(LED(self.options[key], initial_value=False))
        self.lights.append((light, self.options[key+'_role']))

    def start(self, stack, status):
        for key in ENCODERS:
            if self.options[key+'_a']:
                status.attempt(key.title(), lambda: self.encoder(stack, key))
        if self.options['footswitch']:
            status.attempt('Footswitch', lambda: self.button(stack, 'footswitch', self.options['footswitch']))
        for key, action in LAYER_PINS.items():
            if self.b.pad_ab and self.options.get(key):
                status.attempt(action, lambda k=key: self.button(stack, k, self.options[k]))
        for key in OUTPUTS:
            if self.options[key]:
                status.attempt(key.upper(), lambda: self.led(stack, key))
        stack.callback(self.close)
        return self

    def close(self):
        self.closing = True
        if 'footswitch' in self.down:
            self.foot(False)
        for key in LAYER_PINS:
            if key in self.down:
                self.b.release_layer(('GPIO', key))
        for light, _ in self.lights:
            try:
                light.off()
            except (OSError, RuntimeError):
                pass

    def foot(self, pressed):
        action, b = self.options['foot_action'], self.b
        if action == 'Play':
            b.play_selected(FOOT_KEY) if pressed else b.release_gate(FOOT_KEY)
        elif action in layers.ACTIONS:
            button = ('footswitch', 'layer')
            if pressed:
                self.panel.action(action, layer_button=button)
            else:
                b.release_layer(button)
        elif action == 'Record':
            if pressed:
                b.live_notice = b.record_button.press(b, 'footswitch')
            else:
                b.record_button.release(b, 'footswitch')
        elif action == sq.PLAY:
            if pressed:
                self.panel.notice(sq.perform(b, action, button='footswitch'))
            else:
                b.record_button.release(b, 'footswitch')
        elif action == 'Hold to record pad':
            if pressed:
                with b.lock:
                    if b.readonly or b.input_offline:
                        raise ValueError(b.no_record_input())
                    if b.record_button.source or b.recording:
                        raise ValueError('Recorder busy')
                    b.record(b.control_slot, 'footswitch')
            else:
                b.release('footswitch')
        elif pressed:
            self.panel.action(action)

    def turn(self, key, direction):
        panel = self.panel
        panel.touch()
        if panel.modal:
            tool = getattr(panel, 'tool', None)
            editing = (getattr(panel, 'edit', False) or getattr(tool, 'kind', '') == 'number'
                       or getattr(tool, 'field', None) is not None)
            panel.navigate('X' if (direction > 0) == editing else 'Y')
            return
        mode = self.mode[key]
        if mode == 'Navigate':
            panel.move(direction, 0)
        elif mode == 'Adjust':
            panel.move(0, -direction)
        elif mode == 'Pad':
            panel.action('Next pad' if direction > 0 else 'Previous pad')
        elif mode == 'Tempo':
            panel.adjust('tempo', direction)
            panel.notice(f'{self.b.tempo} BPM')
        else:
            with self.b.lock:
                pending = self.b.pending_cc
                value = min(100, max(0, pending.get('master', panel.gain.level) + direction))
                pending['master'] = value
            panel.notice(f'Volume {value}%')

    def switch(self, key, held):
        panel = self.panel
        panel.touch()
        if panel.modal:
            panel.navigate('A' if held else 'B')
        elif held or self.mode[key] not in ('Navigate', 'Adjust'):
            panel.enter()
        else:
            self.mode[key] = 'Adjust' if self.mode[key] == 'Navigate' else 'Navigate'
            panel.notice(self.mode[key] + ' strip')

    def poll(self):
        if self.closing:
            return
        for _ in range(32):
            if self.events.empty():
                break
            key, change, now = self.events.get_nowait()
            try:
                if change == 'down':
                    if key not in self.down:
                        self.down[key] = now
                        if key == 'footswitch':
                            self.panel.touch()
                            self.foot(True)
                        elif key in LAYER_PINS:
                            self.panel.action(LAYER_PINS[key], layer_button=('GPIO', key))
                elif change == 'up':
                    pressed = self.down.pop(key, None)
                    if pressed is not None:
                        if key == 'footswitch':
                            self.foot(False)
                        elif key in LAYER_PINS:
                            self.b.release_layer(('GPIO', key))
                        else:
                            self.switch(key, now-pressed >= .6)
                else:
                    self.turn(key, change)
            except (ValueError, RuntimeError, OSError) as exc:
                self.panel.notice(exc)
        if self.lights:
            state = indicators(self.b, time.monotonic())
            for light, role in self.lights[:]:
                if self.last.get(light) != state[role]:
                    try:
                        light.value = state[role]
                        self.last[light] = state[role]
                    except (OSError, RuntimeError) as exc:
                        self.lights.remove((light, role))
                        self.b.hardware_status.failed(role+' LED', exc)
