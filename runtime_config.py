"""Translate saved changes to live engine operations or a clean TUI relaunch."""
from dataclasses import dataclass
import os
from pathlib import Path
import sys
import wave
import zipfile

import config_schema as schema
import live_controls as live
import storage
import preferences


@dataclass(frozen=True)
class Restart:
    changed: frozenset
    project: object


def launch_args(argv, request):
    """Retain unrelated launch overrides, including flags with attached values."""
    changed = set(request.changed)
    if 'auto_rate' in changed:
        changed.add('rate')
    if 'performance' in changed:
        changed.update(('voices','block'))
    if 'keypad_device' in changed:
        changed.add('exclusive_numpad')
    for group in (set(schema.INPUT_KEYS) | {'input'}, {'route','port','usb_filter'}):
        if changed & group:
            changed.update(group)
    if 'play_only' in request.changed:
        changed.add('autosave')
    if 'route' in changed:
        changed.update(('midi','usb_midi'))
    if 'keypad_device' in changed:
        changed.add('numpad')
    if 'chromatic' in changed:
        changed.add('key_mode')
    if request.project:
        changed.add('project')
    out = []
    skipping = False
    for word in argv:
        if word.startswith('--'):
            name = word.split('=',1)[0][2:].removeprefix('no-').replace('-', '_')
            skipping = name in changed
        if not skipping:
            out.append(word)
    if request.project:
        out.extend(('--project', str(request.project)))
    return out


def relaunch(request):
    args = launch_args(sys.argv[1:], request)
    if '--no-defaults' in args:
        keys = set(request.changed)
        for word in args.copy():
            if word.startswith('--resume-settings='):
                keys.update(word.split('=', 1)[1].split(','))
                args.remove(word)
        if keys.intersection(('auto_rate', 'rate')):
            keys.update(('auto_rate', 'rate'))
        if keys.intersection(schema.INPUT_KEYS):
            keys.update(schema.INPUT_KEYS)
        if keys & preferences.OPTIONS:
            args.append('--resume-settings=' + ','.join(sorted(keys & preferences.OPTIONS)))
    if os.environ.get('ALSA_CONFIG_PATH') == str(Path(__file__).resolve().with_name('sampi-alsa.conf')):
        os.environ.pop('ALSA_CONFIG_PATH')
    os.execv(sys.executable, [sys.executable, str(Path(__file__).with_name('sampler.py')), *args])


class Runtime:
    def __init__(self, controls, glitches):
        self.controls = controls
        self.bank = controls.bank
        self.glitches = glitches

    def snapshot(self, defaults):
        c, b = self.controls, self.bank
        values = defaults.copy()
        values.update(getattr(b, 'launch_settings', {}))
        values.update(getattr(c, 'terminal_options', {}))
        with b.lock:
            for key in ('sample_dir','normalize','gate_ms','trigger_db','trim_db','preroll_ms','cc_mode','sync'):
                values[key] = getattr(b, key)
            values.update(pad_layout=b.pad_layout, pad_origin=b.pad_origin, gain=b.input_gain, volume=c.gain.level, view=c.view, calculator=c.calculator,
                          show_notes=c.show_notes, monitoring='Off')
            values['lcd_view'] = getattr(b, 'lcd_view', values['lcd_view'])
            if values['rgb'] or values['lcd'] or values['pirate_audio'] or values['oled']:
                values.update(rgb_mode=live.MODES[b.rgb_mode], rgb_brightness=b.rgb_brightness)
            inputs = getattr(b, 'inputs', None)
            if inputs:
                mode = {'Mic':'Microphone','Apps':'Application','Bluetooth':'Bluetooth + apps','Mix':'Mixed'}.get(inputs.mode)
                if mode == 'Mixed':
                    values['bluetooth_audio'] = bool(inputs.virtual and inputs.virtual.bluetooth)
                if mode:
                    schema.set_value(values, 'input_mode', mode)
                if inputs.level:
                    values['monitoring'] = 'Record only' if inputs.record_only else 'Live'
            elif b.readonly and not b.names:
                schema.set_value(values, 'input_mode', 'Disabled')
        return values

    def can_switch(self, values):
        return bool(getattr(self.bank, 'inputs', None)) and not values['play_only']

    def prepare(self, changes, values, confirm):
        b = self.bank
        restart = set(changes) - schema.LIVE
        if set(changes).intersection(preferences.SECTIONS['MIDI assignments']) and (b.pedal or b.recording):
            raise ValueError('Release pedals and finish recording before changing MIDI mappings.')
        switching = restart.intersection(schema.INPUT_KEYS) and self.can_switch(values)
        if switching:
            restart.difference_update(schema.INPUT_KEYS)
        if 'monitoring' in changes and (restart or not getattr(b, 'inputs', None)):
            raise ValueError('Set session monitoring after opening the new input.')
        if 'sync' in changes and any(b.looping):
            raise ValueError('Stop loops before changing sync.')
        if not restart:
            if switching and (b.recording or b.pedal):
                raise ValueError('Finish recording and release the pedal before switching inputs.')
            return None
        if b.recording or b.pedal or any(b.pending_take):
            raise ValueError('Finish the take and release the pedal before restarting.')
        if b.names:
            raise ValueError('Exit the demo before changing launch settings.')
        path = b.project
        if 'project' in changes:
            path = Path(values['project']).expanduser() if values['project'] else Path.home()/'Sampi/bank.zip'
        if path and Path(path).exists() and restart.intersection(('rate','seconds','project')):
            seconds = values['seconds'] if 'seconds' in changes else b.audio.shape[1]/b.sample_rate
            try:
                with zipfile.ZipFile(path) as archive:
                    for i in range(16):
                        with archive.open(storage.name(i)) as f, wave.open(f) as wav:
                            if wav.getnframes() > round(seconds * wav.getframerate()):
                                raise ValueError('Seconds per pad is too short for this bank.')
            except (KeyError, wave.Error, EOFError, zipfile.BadZipFile) as exc:
                raise ValueError('Check the selected bank before restarting.') from exc
        dirty = not b.readonly and b.version != b.saved_version
        if dirty and not b.project:
            raise ValueError('Choose a path and save your bank before restarting.')
        if dirty and path == b.project:
            if 'seconds' in changes and max(b.lengths) > b.sample_rate*values['seconds']:
                raise ValueError('Seconds per pad is too short for this bank.')
        if values['play_only'] and not (dirty and path == b.project) and (not path or not Path(path).is_file()):
            raise ValueError('Playback only needs an existing bank. Save with K first.')
        if not confirm(dirty):
            raise ValueError('Restart cancelled. Changes are still pending.')
        if dirty:
            self.controls.saved = storage.save(b, b.sample_rate, b.project)
        if b.recording or b.pedal or any(b.pending_take) or (not b.readonly and b.version != b.saved_version):
            raise ValueError('Bank changed. Finish recording and try again.')
        return Restart(frozenset(changes).union(getattr(self.controls, 'saved_launch_keys', ())), path)

    def switch(self, values):
        mode = {'Microphone':'Mic','Application':'Apps','Bluetooth + apps':'Bluetooth','Mixed':'Mix'}[schema.input_mode(values)]
        inputs = self.bank.inputs
        inputs.switch(mode)
        if mode == 'Mix':
            inputs.virtual.set_bluetooth(values['bluetooth_audio'])
        self.controls.virtual = inputs.virtual if mode != 'Mic' else None

    def apply(self, changes, values):
        c, b = self.controls, self.bank
        c.saved_launch_keys = getattr(c, 'saved_launch_keys', set()).union(changes)
        with b.lock:
            if set(changes).intersection(preferences.SECTIONS['MIDI assignments']):
                b.mapping = {k[5:]:values[k] for k in preferences.SECTIONS['MIDI assignments']}
            if any(k.startswith('quick_') for k in changes) and getattr(b,'panel',None):
                b.panel.set_quick(values)
            for key in changes:
                value = values[key]
                if key == 'volume':
                    c.gain.level = value
                elif key.startswith('strip_'):
                    import grid_keys
                    current = grid_keys.control_items(b)[b.strip_index]
                    b.strip = grid_keys.strip_order(values)
                    b.strip_index = b.strip.index(current) if current in b.strip else 0
                elif key in ('pad_layout', 'pad_origin', 'lcd_view'):
                    setattr(b, key, value)
                elif key.startswith('color_'):
                    b.pad_colors = preferences.palette(values)
                elif key in ('terminal_size','terminal_columns','terminal_rows'):
                    c.terminal_options[key] = value
                    c.fit_terminal = False
                elif key in ('view','show_notes'):
                    setattr(c, key, value)
                elif key == 'theme':
                    import interface
                    c.colors = interface.palette(value)
                elif key.startswith('grid_'):
                    c.shortcuts[key[5:]] = value
                elif key.startswith('letter_'):
                    c.letters[key[7:]] = value
                elif key.startswith('quick_'):
                    continue
                elif key == 'sync':
                    b.set_sync(value)
                elif key in ('tui_fps','cc_mode','gate_ms','sample_dir'):
                    setattr(b, key, value)
                elif key != 'monitoring' and key not in schema.INPUT_KEYS and not key.startswith('midi_'):
                    live.apply(b, 'input_gain' if key == 'gain' else key,
                               live.MODES.index(value) if key == 'rgb_mode' else value)
        # Router capture takes the router lock before bank.lock.
        if 'monitoring' in changes:
            r = b.inputs
            mode = values['monitoring']
            r.set_monitor(0 if mode == 'Off' else r.last_level, mode == 'Record only')
