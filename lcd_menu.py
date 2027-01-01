"""CrowPi2 16x2 menu. Button events are consumed by the control loop."""
from dataclasses import replace
from queue import SimpleQueue
import time

import live_controls as live
import pad_layout
import grid_keys
import sound_layers as layers
import performance_cc
import sequence_controls as sq

GROUPS = {
    'Sound': ('volume', 'input', 'monitor', 'input_gain'),
    'Sample': (*live.MIXER, 'mode', 'loop_launch', 'pitch', 'fine', 'trim_start', 'trim_end'),
    'Recording': ('gate_ms', 'normalize', 'trigger_db', 'preroll_ms', 'trim_db'),
    'Performance': ('keys', 'loop', 'sync', 'tempo', 'sequence', 'click'),
    'Effects': (*performance_cc.FX, 'crusher', 'saturation'),
    'Lights': ('rgb_mode', 'rgb_brightness'),
    'Save': ('save_bank', 'save_defaults'),
    'Key Mode': grid_keys.KEY_CONTROLS,
}
LIMITS = {'pitch': (-24, 24, 1), 'fine': (-100, 100, 1), 'gate_ms': (0, 60000, 100),
          'delay_ms': (10, 2000, 10), 'feedback': (0, 90, 5),
          'lowpass': (0, 20000, 100), 'highpass': (0, 20000, 100)}
LABELS = {**{k:grid_keys.strip_label(k) for k in grid_keys.KEY_CONTROLS}, 'gate_ms': 'Gate from ms', 'pitch': 'Semitones', 'fine': 'Cents',
          'keys': 'Key mode', 'sequence': 'Sequencer', 'click': 'Metronome', 'loop_launch': 'Loop launch',
          'save_defaults': 'Save rec prefs', 'delay_ms': 'Delay ms'}


class Menu:
    groups = GROUPS

    def __init__(self, bank, gain, project):
        self.b, self.gain, self.project = bank, gain, project
        self.events = SimpleQueue()
        self.open = self.inside = self.edit = False
        self.bank = bank
        self.until = 0
        self.home()

    @property
    def selected(self):
        return self.b.control_slot

    def home(self):
        button = self.bank.record_button
        target = self.bank.target
        _, slot, label, value = grid_keys.strip_parts(self)
        sound = self.bank.sound_slot(slot-1)
        status = 'Setup' if button.strip else ''
        if button.source is not None and not button.used:
            status = 'LATCH' if button.latched else 'ARM'
        elif target is not None:
            import record_feedback
            take = record_feedback.snapshot(self.bank)
            if take:
                status = 'CLIP' if take.clipped else 'WAIT' if self.bank.armed else f'{take.percent}%'
        if not status:
            status = 'SQ REC' if self.bank.seq.overdub else self.bank.loop_label(sound, compact=True).replace('Rest ', '+')
        if button.source is None and target is None:
            if self.bank.pads[sound].locked:
                status = ('LOCK ' + status).rstrip()
            reduction = self.bank.gain_label(short=True)
            if reduction:
                status = (reduction + ' ' + status).rstrip()
            note = self.bank.key_note
            if note:
                status = (note + ' ' + status).rstrip()
            elif (not status and self.bank.pad_layout == pad_layout.PIANO
                  and self.bank.chromatic is None):
                status = pad_layout.octave(self.bank.piano_root, self.bank.slot_count).notes[slot-1]
        if getattr(getattr(self.bank, 'mix_writer', None), 'active', False):
            status = ('WAV REC ' + status).rstrip()
        side = self.bank.layer_label if self.bank.has_b or self.bank.layers_linked else ''
        heading = f'Sample #{slot}{side} {status}'.rstrip()
        if len(heading) > 16:
            heading = f'#{slot}{side} {status}'
        if self.bank._legacy_layer is not None:
            heading = f'K {self.bank.key_pad_label()} {status}'.rstrip()
        elif self.bank.has_b or self.bank.layers_linked:
            prefix = 'K' if self.bank.chromatic is not None else 'Pad'
            heading = f'{prefix} {slot:02} {side} {status or self.bank.layer_title(side)}'.rstrip()
        if button.source is not None and not button.used:
            heading = status + '  Choose pad' if status == 'ARM' else 'LATCH  Tap pad'
        if (button.source is not None and getattr(self.bank, 'lcd_view', 'text') == 'text'
                and time.monotonic() >= getattr(self, 'strip_until', 0)):
            import record_feedback
            if not button.used:
                heading = 'LATCH' if button.latched else 'ARMED'
            self.display = (heading, record_feedback.instruction(self.bank, getattr(self, 'controls', None)))
            return
        # Reserve room for the value even on the two-line character LCD.
        if label == 'Layer balance':
            label = 'Blend'
        if self.bank.layers_linked and len(label) + len(value) > 15:
            label = {'Attack':'Atk', 'Release':'Rel', 'Crossfade':'Fade'}.get(label, label)
        self.display = (heading, f'{label} {value}')

    def open_strip_menu(self):
        if not self.open:
            self.enter()

    def say(self, text):
        self.notice(text)

    def move(self, dx, dy, *, held=0):
        if self.open or dx == dy == 0:
            return  # Matrix-only actions cannot be driven by the stick.
        self.until = 0
        grid_keys.move_strip(self, dx, dy, held=held)
        self.poll()
        if not hasattr(self.b, 'panel') and hasattr(self.b, 'lcd_wake'):
            self.b.lcd_wake.set()

    def enter(self):
        self.group = self.row = 0
        self.inside = self.edit = False
        self.until = 0
        self.refresh()
        self.open = True

    def notice(self, text):
        self.display = (str(text)[:16], str(text)[16:32])
        self.until = time.monotonic() + 1.6

    def poll(self):
        if power := getattr(self.b, 'power_notice', None):
            self.display = power.title, power.detail
            return
        if not self.open:
            if time.monotonic() >= self.until:
                self.home()
            return
        try:
            while not self.events.empty():
                self.until = 0
                self.press(self.events.get_nowait())
                if not self.open:
                    return
            if time.monotonic() >= self.until:
                self.refresh()
        except (ValueError, RuntimeError, OSError, ImportError) as exc:
            self.notice(str(exc) or 'Action failed')

    @property
    def category(self):
        return tuple(self.groups)[self.group]

    @property
    def key(self):
        return self.groups[self.category][self.row]

    def value(self, k):
        b = self.b
        i = b.setting_slot()
        if k == 'loop_launch':
            return b.loop_launch[b.control_slot]
        if k == 'loop' and b.control_slot in b.seq.launches:
            return 'Queued'
        if k in layers.LINK_CONTROLS and (pair := b.linked_pair(i)):
            return layers.pair_text(k, b.layer_values(k, pair))
        if k in live.TRIM:
            frame = b.bounds(b.trim_slot)[int(k == 'trim_end')]
            return f'{frame} fr'
        if k in live.CONTROLS:
            return live.CONTROLS[k].format(live.read(b, k))
        if k in grid_keys.KEY_CONTROLS:
            return grid_keys.strip_parts(self, k)[-1]
        if k in ('pitch', 'fine', 'mode'):
            return str(getattr(b.pads[i], k))
        if k in GROUPS['Effects']:
            return str(getattr(b.bus.fx, k))
        if k in ('monitor', 'input'):
            r = getattr(b, 'inputs', None)
            if not r:
                return 'Disabled'
            if k == 'monitor':
                return r.monitor_label
            import input_modes
            # Sample settings renders all rows while only the selected row has a draft.
            if self.edit and self.key == 'input':
                return input_modes.label(self.input_choice, compact=True)
            return 'Offline' if r.error or b.input_offline else input_modes.label(r.mode, compact=True)
        if k == 'volume':
            return f'{self.gain.level}%'
        if k == 'gate_ms':
            return str(b.gate_ms or 'Off')
        if k in GROUPS['Save']:
            return '4 confirm' if self.edit else '4 select'
        on = dict(keys=b.chromatic is not None, loop=b.looping[i], sync=b.sync,
                  sequence=b.seq.running, click=b.seq.metronome)
        return 'On' if on[k] else 'Off'

    def refresh(self):
        target = self.b.target
        if target is not None and self.b.owner == ('record-button', 'lcd'):
            state = 'ARM' if self.b.armed else 'REC'
            self.display = (f'{state} slot {layers.label(target)}', '5 Finish')
            return
        if not self.inside:
            self.display = (f'{self.group+1}/{len(self.groups)} {self.category}', '1< 2- 3+ 4Open')
            return
        k = self.key
        label = live.CONTROLS[k].label if k in live.CONTROLS else LABELS.get(k, k.title())
        with self.b.lock:
            slot = self.b.edit_slot
            value = self.value(k)
        self.display = (f'{layers.label(slot)} {label}'[:16], (('-+ ' if self.edit else '> ') + value)[:16])

    def press(self, pad):
        b = self.b
        if b.recording and b.owner == ('record-button', 'lcd') and pad not in (4, 6):
            return
        if pad == 0:
            if self.edit:
                self.edit = False
            elif self.inside:
                self.inside = False
            else:
                self.open = False
                self.home()
                while not self.events.empty():
                    self.events.get_nowait()
            return
        if pad in (1, 2):
            d = 1 if pad == 2 else -1
            if self.edit:
                self.adjust(self.key, d)
            elif self.inside:
                self.row = (self.row+d) % len(self.groups[self.category])
            else:
                self.group = (self.group+d) % len(self.groups)
            return
        if pad == 3:
            if not self.inside:
                self.inside, self.row = True, 0
            elif self.key == 'input':
                r = getattr(b, 'inputs', None)
                if not r:
                    raise ValueError('Input disabled')
                if self.edit:
                    r.switch(self.input_choice)
                else:
                    self.input_choice = r.mode
                self.edit = not self.edit
            elif self.edit and self.key in GROUPS['Save']:
                self.edit = False
                self.save(self.key)
            else:
                self.edit = not self.edit
            return
        if pad == 7:
            self.group = tuple(self.groups).index('Save')
            self.inside, self.row, self.edit = True, 0, False
            return
        with b.lock:
            if pad == 4:
                self.notice(b.record_button.press(b, 'lcd', release_events=False))
            elif pad == 5:
                b.preview(b.edit_slot)
            elif pad == 6:
                if b.recording and b.owner != ('record-button', 'lcd'):
                    raise ValueError('Other recorder')
                b.stop()
                self.notice('Stopped')

    def adjust(self, k, d):
        b = self.b
        if k == 'loop_launch':
            return b.change_loop_launch(b.control_slot, d)
        if k in grid_keys.KEY_CONTROLS:
            return grid_keys.adjust_strip(self, d, key=k)
        if k == 'volume':
            from audio_settings import adjust_master
            self.gain.level = adjust_master(self.gain, '+' if d > 0 else '-')
            return
        if k in ('input', 'monitor'):
            r = getattr(b, 'inputs', None)
            if not r:
                raise ValueError('Input disabled')
            if k == 'input':
                self.input_choice = r.modes[(r.modes.index(self.input_choice)+d) % len(r.modes)]
            else:
                r.change_monitor_mode(d)
            return
        if k in GROUPS['Effects']:
            fx = b.bus.fx
            low, high, step = LIMITS.get(k, (0, 100, 5))
            b.set_effects(replace(fx, **{k: max(low, min(high, getattr(fx,k)+d*step))}))
            return
        with b.lock:
            i = b.setting_slot()
            if k in live.TRIM:
                error = live.move_trim(b, i if b.layers_linked else b.trim_slot, k, d)
                if error:
                    raise ValueError(error)
            elif k in live.CONTROLS:
                value = live.step_value(b, k, d)
                error = live.apply(b, k, value, relative=True)
                if error:
                    raise ValueError(error)
            elif k in ('mode', 'pitch', 'fine'):
                from samples import edit
                pad = b.pads[i]
                if k == 'mode':
                    modes = ('one-shot', 'gate', 'loop')
                    value = modes[(modes.index(pad.mode)+d) % 3]
                else:
                    low, high, step = LIMITS[k]
                    if pair := b.linked_pair(i):
                        return b.shift_layers(k, pair, d*step, low, high)
                    value = max(low, min(high, getattr(pad,k)+d*step))
                edit(b, i, 'settings', {k:value})
            elif k == 'gate_ms':
                b.gate_ms = max(0, min(60000, b.gate_ms+d*100))
            elif k == 'keys':
                if (b.chromatic is not None) != (d > 0):
                    self.notice(b.key_mode(d > 0))
            elif k == 'loop':
                if not b.control_loop(i, d > 0):
                    raise ValueError('Loop unavailable')
            elif k == 'sync' and not b.set_sync(d > 0):
                raise ValueError('Stop loops first')
            elif k in ('sequence', 'click'):
                sq.perform(b, sq.PLAY if k == 'sequence' else sq.CLICK, d > 0)

    def save(self, k):
        b = self.b
        if b.recording:
            raise ValueError('Finish recording')
        if k == 'save_bank':
            import storage
            path = getattr(b, 'project', None) or self.project
            if b.readonly or not path:
                raise ValueError('No writable project')
            storage.save(b, b.sample_rate, path)
            self.notice('Project saved')
        else:
            import preferences
            old = preferences.read_all()
            with b.lock:
                values = dict(old, gain=b.input_gain, **{k:getattr(b,k) for k in GROUPS['Recording']})
            preferences.save(values, old)
            self.notice('Rec prefs saved')
