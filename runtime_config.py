"""Translate saved changes to live engine operations or a clean TUI relaunch."""
from copy import deepcopy
from dataclasses import dataclass
import os
from pathlib import Path
import sys
import wave
import zipfile

import config_schema as schema
import input_modes
import live_controls as live
import storage
import preferences
import project_settings


MIDI_ROUTE = {'route', 'port', 'usb_filter', 'ble'}


@dataclass(frozen=True)
class Restart:
    changed: frozenset
    project: object
    usb_card: object = None
    unattended_usb: bool = False


def launch_args(argv, request):
    """Retain unrelated launch overrides, including flags with attached values."""
    changed = set(request.changed) | {'startup', 'recovery'}
    if 'all_keyboards' in changed:
        changed.add('auto_hid')
    if 'auto_rate' in changed:
        changed.add('rate')
    if 'performance' in changed:
        changed.update(('voices','block'))
    if 'keypad_device' in changed:
        changed.add('exclusive_numpad')
    inputs = set(schema.INPUT_KEYS) | {'input'}
    if changed & inputs:
        changed.update(inputs)
    if 'play_only' in request.changed:
        changed.add('autosave')
    if changed & MIDI_ROUTE:
        # Any explicit input route bypasses the whole saved MIDI selection.
        # An address edit alone can keep the current BLE name and MIDI ports.
        changed.update(MIDI_ROUTE, ('midi','usb_midi','reconnect'))
    if 'keypad_device' in changed:
        changed.add('numpad')
    if 'chromatic' in changed:
        changed.add('key_mode')
    if 'chord_enabled' in changed:
        changed.add('chords')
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
    # The sampler's ExitStack has now closed audio, MIDI, GPIO and the TUI.
    if request.usb_card is not None:
        import usb_audio_reset
        if request.unattended_usb:
            # A connected terminal does not mean someone is there to type a
            # password or press Enter. Report the result on the new display.
            os.environ['SAMPI_USB_RESULT'] = usb_audio_reset.unattended(request.usb_card)
        else:
            usb_audio_reset.confirmed(request.usb_card, restart=True)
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
        if keys.intersection(MIDI_ROUTE):
            keys.update(MIDI_ROUTE, ('reconnect',))
        if keys & preferences.OPTIONS:
            args.append('--resume-settings=' + ','.join(sorted(keys & preferences.OPTIONS)))
    if os.environ.get('ALSA_CONFIG_PATH') == str(Path(__file__).resolve().with_name('sampi-alsa.conf')):
        os.environ.pop('ALSA_CONFIG_PATH')
    os.execv(sys.executable, [sys.executable, str(Path(__file__).with_name('sampler.py')), *args])


def busy(bank):
    return (bank.recording or bank.pedal or any(bank.pending_take)
            or getattr(bank.record_button, 'source', None)
            or bank.seq.overdub or bank.loop_pass is not None or bank.loop_review is not None
            or getattr(getattr(bank, 'mix_writer', None), 'active', False))


def ready_to_restart(bank):
    with bank.lock:
        project_settings.observe(bank)
        return not busy(bank) and (bank.readonly or bank.version == bank.saved_version)


def saved_keys(changes):
    """Fields a save can replace. The input selector writes one logical group."""
    keys = set(changes).intersection(preferences.FIELDS)
    if keys.intersection(schema.INPUT_KEYS):
        keys.update(schema.INPUT_KEYS)
    return keys


def draft_settings(saved, pending, values):
    # Never promote CLI overrides, MIDI movements or temporary monitoring
    # to saved defaults when the user changes an unrelated setting.
    draft = dict(saved or preferences.defaults())
    draft.update({k: values[k] for k in saved_keys(pending)})
    preferences.validate(draft)
    return draft


def project_keys(runtime, changes):
    return schema.project_keys(runtime.bank if runtime else None, changes)


def persist(runtime, saved, original, values, pending, confirm, write, preflight=None):
    draft = draft_settings(saved, pending, values)
    request = runtime.prepare(pending, draft, confirm) if runtime else None
    local = project_keys(runtime, pending)
    for key in local:
        draft[key] = saved[key]
    need_write = bool(saved_keys(pending) - local)
    # A new source may need PipeWire or BlueZ before even the first live switch.
    if preflight and need_write:
        preflight(draft, saved)
    # An imported profile or a previously invalid pair of fields may contain
    # both live and restart-only edits. Apply the live part after one write.
    applying = [k for k in pending if not request or k not in request.changed]
    switch = runtime and set(applying).intersection(schema.INPUT_KEYS)
    if switch:
        runtime.switch(draft)
    try:
        if need_write and not write(draft, saved):
            raise ValueError('Setup cancelled.' if confirm is None else 'Setup cancelled. Changes are still pending.')
    except Exception:
        if switch:
            runtime.switch(original)
        raise
    if runtime and applying:
        runtime.apply(applying, values)
    return request


def defer_restart(bank):
    """Dismiss the automatic question, keeping the edits available for restart."""
    bank.deferred_restart = set(getattr(bank, 'restart_settings', ()))


class AutoSave:
    """Commit accepted in-app edits, independently of stopping the sampler.

    The running snapshot includes temporary overrides. Only keys the player
    changed may become defaults. Keep the pre-edit values of deferred keys on
    the running bank so both interfaces can offer one restart on exit.
    """

    def __init__(self, runtime, saved, original, write, preflight=None):
        self.runtime, self.saved, self.original = runtime, saved, original
        self.write = write
        self.preflight = preflight
        bank = runtime.bank
        if not hasattr(bank, 'restart_settings'):
            bank.restart_settings = {}
        self.restart = bank.restart_settings
        if not hasattr(bank, 'deferred_restart'):
            bank.deferred_restart = set()
        for key, before in list(self.restart.items()):
            if key not in saved or saved[key] == before:
                del self.restart[key]
            else:
                original[key] = deepcopy(saved[key])
        bank.deferred_restart.intersection_update(self.restart)

    @property
    def offer_restart(self):
        # Both settings editors share a session. A new launch-only edit,
        # including a new value for a deferred key, gets a fresh question.
        return bool(self.restart.keys() - self.runtime.bank.deferred_restart)

    def current(self, keys, values=None):
        """Use fresh defaults while protecting the values being edited."""
        latest = preferences.read_all()
        for key in sorted(keys):
            if latest[key] == self.saved[key] or (values is not None and latest[key] == values[key]):
                continue
            title = 'Input mode' if key in schema.INPUT_KEYS else preferences.FIELDS[key].title
            help_text = 'Choose Later.' if values is None else 'Discard the unsaved edit or reopen Settings.'
            raise ValueError(f'{title} changed elsewhere. Newer setting kept. {help_text}')
        return latest

    def commit(self, values):
        changes = schema.pending(self.original, values)
        if not changes:
            return ''
        local = project_keys(self.runtime, changes)
        keys = saved_keys(changes) - local
        session_only = not keys
        current = self.current(keys, values) if keys else self.saved
        # Validate restart settings now, but leave playback and the current
        # bank alone until the user actually chooses to restart.
        request = persist(self.runtime, current, self.original, values, changes, None, self.write, self.preflight)
        if keys:
            # Keep the original baseline for unedited fields still visible in
            # this menu. An unrelated save must not mask a later collision.
            saved = preferences.read_all()
            self.saved.update({k: saved[k] for k in keys})
        for key in changes:
            if key in preferences.FIELDS:
                self.runtime.bank.deferred_restart.discard(key)
                if request and key in request.changed:
                    self.restart.setdefault(key, deepcopy(self.original.get(key)))
                    if self.restart[key] != values[key]:
                        continue
                self.restart.pop(key, None)
        self.original.clear()
        self.original.update(deepcopy(values))
        if session_only and local:
            return 'Project updated.' if self.runtime.bank.autosave else 'Applied. Save project to keep.'
        if session_only:
            return 'Session only. Monitoring applied.'
        return 'Saved. Restart needed.' if self.offer_restart else 'Saved.'

    def check_action(self, action, changes):
        if changes and action not in schema.READ_ONLY and action != 'stop_all':
            raise ValueError('Retry or revert unsaved settings first.')
        if action in ('devices', 'pair_phone', 'bt_input') and not self.saved['bluetooth_enabled']:
            raise ValueError('Enable Bluetooth power first.')

    def refresh_input(self, values):
        """Show the session source after a shortcut without writing it to defaults."""
        current = self.runtime.snapshot(self.saved)
        for key in schema.INPUT_KEYS:
            if key not in self.restart and values[key] == self.original[key]:
                values[key] = self.original[key] = current[key]

    def request_restart(self, allow_bank_save, *, usb_card=None):
        """A confirmed manual restart also works with no pending settings."""
        current = self.current(saved_keys(self.restart))
        preferences.validate(current)
        def confirm(dirty):
            if dirty and not allow_bank_save:
                raise ValueError('Project changed. Confirm again to save it.')
            return True
        return self.runtime.prepare(set(self.restart), current, confirm, usb_card=usb_card, manual=True)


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
        panel = getattr(b, 'panel', None)
        if panel:
            values.update({k: panel.options[k] for k in schema.DISPLAY_KEYS if k in panel.options})
            values['lock_screen'] = panel.locked
        with b.lock:
            for key in ('sample_dir','sample_autosave','sample_preview','tempo_steps','normalize','gate_ms','trigger_db','trim_db','silence_ms','preroll_ms','cc_mode','sync','muted_choke','confirm_paste',*schema.SPLIT_KEYS):
                values[key] = getattr(b, key)
            values.update(b.chords.settings)
            if project_keys(self, ('chromatic',)):
                values['chromatic'] = b.chromatic + 1 if b.chromatic is not None else 0
            values.update(pad_ab=b.pad_ab, pad_layout=b.pad_layout, pad_slots=b.pad_slots, pad_origin=b.pad_origin,
                          piano_start=b.piano_start, piano_transposed=b.piano_transposed,
                          gain=b.input_gain, volume=c.gain.level, view=c.view, calculator=c.calculator,
                          show_notes=c.show_notes, monitoring='Off')
            values['lcd_view'] = getattr(b, 'lcd_view', values['lcd_view'])
            if values['rgb'] or values['lcd'] or values['pirate_audio'] or values['oled']:
                values.update(rgb_mode=live.MODES[b.rgb_mode], rgb_brightness=b.rgb_brightness)
            inputs = getattr(b, 'inputs', None)
            if inputs:
                mode = {'Mic':'Microphone','Apps':'Application','Bluetooth':'Bluetooth + apps'}.get(inputs.mode)
                if inputs.mode in input_modes.MIXED:
                    schema.set_value(values, 'input_mode', 'Mixed')
                    values['bluetooth_audio'] = inputs.mode == input_modes.MIX_BT
                elif mode:
                    schema.set_value(values, 'input_mode', mode)
                if inputs.level:
                    values['monitoring'] = 'Record only' if inputs.record_only else 'Live'
            elif b.readonly and not b.names:
                schema.set_value(values, 'input_mode', 'Disabled')
        return values

    def can_switch(self, values):
        return bool(getattr(self.bank, 'inputs', None)) and not values['play_only']

    def restart_keys(self, changes, values):
        restart = set(changes) - schema.LIVE - project_keys(self, changes)
        if self.can_switch(values):
            restart.difference_update(schema.INPUT_KEYS)
        return restart

    def needs_restart(self, changes, values):
        return bool(self.restart_keys(changes, values))

    def prepare(self, changes, values, confirm, *, usb_card=None, manual=False):
        b = self.bank
        restart = self.restart_keys(changes, values)
        routing = set(changes).intersection(schema.SPLIT_KEYS)
        if (routing or set(changes).intersection(preferences.SECTIONS['MIDI assignments'])) and (
                b.pedal or b.sustain or b.recording):
            raise ValueError('Release pedals and finish recording before changing MIDI mappings.')
        switching = set(changes).intersection(schema.INPUT_KEYS) and self.can_switch(values)
        if 'monitoring' in changes and not self.can_switch(values):
            raise ValueError('Set session monitoring after opening the new input.')
        if 'sync' in changes and any(b.looping):
            raise ValueError('Stop loops before changing sync.')
        if 'chromatic' in project_keys(self, changes):
            slot = values['chromatic'] - 1
            if b.recording or b.record_button.source is not None:
                raise ValueError('Finish recording before changing Key Mode.')
            if slot >= 0 and (slot >= b.slot_count or not b.pad_ready(slot)):
                raise ValueError('Choose a recorded pad for Key Mode.')
        if not restart or confirm is None:
            if {'sample_autosave', 'sample_dir'}.intersection(changes) and b.recording:
                raise ValueError('Finish recording before changing library settings.')
            if 'sample_autosave' in changes and values['sample_autosave']:
                if b.readonly:
                    raise ValueError('Open a writable project to auto-save recordings.')
                b.prepare_library()
            if switching and (b.recording or b.pedal):
                raise ValueError('Finish recording and release the pedal before switching inputs.')
        if not restart and usb_card is None and not manual:
            return None
        if busy(b):
            raise ValueError('Finish recording and release the pedal before restarting.')
        if b.names:
            raise ValueError('Exit the demo before changing launch settings.')
        # Multiple accepted edits can target one future launch. Validate
        # against the chosen bank and capacity, even before a restart.
        launch = set(changes)
        if confirm is None:
            launch.update(getattr(b, 'restart_settings', ()))
        path = b.project
        if 'project' in launch:
            path = Path(values['project']).expanduser() if values['project'] else Path.home()/'Sampi/bank.zip'
        if path and Path(path).exists() and set(changes).intersection(('rate','seconds','project')):
            seconds = values['seconds'] if 'seconds' in launch else b.audio.shape[1]/b.sample_rate
            try:
                with zipfile.ZipFile(path) as archive:
                    for filename in storage.archive_sounds(archive):
                        with archive.open(filename) as f, wave.open(f) as wav:
                            if wav.getnframes() > round(seconds * wav.getframerate()):
                                raise ValueError('Seconds per pad is too short for this project.')
            except (KeyError, wave.Error, EOFError, zipfile.BadZipFile) as exc:
                raise ValueError('Check the selected project before restarting.') from exc
        project_settings.observe(b)
        dirty = not b.readonly and b.version != b.saved_version
        if dirty and not b.project:
            raise ValueError('Choose a path and save your project before restarting.')
        if dirty and path == b.project:
            if 'seconds' in launch and max(b.lengths) > b.sample_rate*values['seconds']:
                raise ValueError('Seconds per pad is too short for this project.')
        if values['play_only'] and not (dirty and path == b.project) and (not path or not Path(path).is_file()):
            raise ValueError('Playback only needs an existing project. Save with K first.')
        if confirm is None:
            return Restart(frozenset(restart), path)
        if not confirm(dirty):
            raise ValueError('Restart cancelled. Changes are still pending.')
        if dirty:
            self.controls.saved = storage.save_current(b, b.sample_rate, b.project)
        if not ready_to_restart(b):
            raise ValueError('Project changed. Finish recording and try again.')
        keys = frozenset(changes).union(getattr(self.controls, 'saved_launch_keys', ()))
        return Restart(keys, path, usb_card)

    def switch(self, values):
        mode = input_modes.route(values['virtual_input'], values['bluetooth_audio'], values['mixed_input'])
        inputs = self.bank.inputs
        inputs.switch(mode)
        self.controls.virtual = inputs.virtual if mode != 'Mic' else None

    def apply(self, changes, values):
        c, b = self.controls, self.bank
        c.saved_launch_keys = getattr(c, 'saved_launch_keys', set()).union(changes)
        bindings = {schema.KEYPAD_BINDINGS[k]: values[k] for k in changes if k in schema.KEYPAD_BINDINGS}
        if 'keyboard_maps' in changes:
            b.keyboard_maps = deepcopy(values['keyboard_maps'])
        if bindings or 'keyboard_maps' in changes:
            # The terminal menu and HID router keep references to the shared map.
            hub = getattr(b, 'pad_hub', None)
            if hub and hub.controls is c:
                hub.remap(bindings)
            else:
                c.keymap.update(bindings)
        if 'sample_autosave' in changes:
            b.set_sample_autosave(values['sample_autosave'])
        if 'mix_dir' in changes and getattr(b, 'mix_writer', None):
            from performance_wave import folder
            b.mix_writer.directory = folder(values['mix_dir'])
        display = schema.DISPLAY_KEYS.intersection(changes)
        if display and getattr(b, 'panel', None):
            b.panel.apply_display({k: values[k] for k in display})
        with b.lock:
            if 'chromatic' in project_keys(self, changes):
                slot = values['chromatic']
                if slot:
                    b.set_key_layers(slot-1)
                else:
                    b.key_mode(False)
                b.version += 1
            chord_changes = set(changes).intersection(schema.CHORD_KEYS)
            if chord_changes:
                b.chords.configure(b, {k: values[k] for k in chord_changes})
            if set(changes).intersection(schema.SPLIT_KEYS):
                b.configure_split(values['channel_split'], values['pad_channel'], values['keyboard_channel'])
            if 'cc_mode' in changes or 'midi_key_mode' in changes:
                b.key_mode_holds.clear()
            if {'cc_mode', 'midi_seq_play', 'midi_pedal', 'pedal_action'}.intersection(changes):
                b.record_button.cancel_chord()
            if set(changes).intersection(preferences.SECTIONS['MIDI assignments']):
                b.mapping = {k[5:]:values[k] for k in preferences.SECTIONS['MIDI assignments']}
                b.pickup_state.clear()
            if any(k.startswith('quick_') for k in changes) and getattr(b,'panel',None):
                b.panel.set_quick(values)
            for key in changes:
                value = values[key]
                if key in schema.KEYPAD_BINDINGS or key in chord_changes or key in ('chromatic', 'keyboard_maps'):
                    continue
                if key == 'volume':
                    c.gain.level = value
                elif key.startswith('strip_'):
                    import grid_keys
                    current = grid_keys.control_items(b)[b.strip_index]
                    b.strip = grid_keys.strip_order(values)
                    items = grid_keys.control_items(b)
                    b.strip_index = grid_keys.strip_position(items, current)
                elif key in ('pad_layout', 'pad_slots', 'pad_origin', 'piano_start', 'piano_transposed', 'lcd_view'):
                    setattr(b, key, value)
                elif key.startswith('color_'):
                    b.pad_colors = preferences.palette(values)
                elif key in ('terminal_size','terminal_columns','terminal_rows'):
                    c.terminal_options[key] = value
                    c.fit_terminal = False
                elif key in ('view','show_notes'):
                    setattr(c, key, value)
                elif key in ('theme', 'screen_theme'):
                    if key == 'screen_theme' and getattr(b, 'panel', None):
                        b.panel.options[key] = value
                        b.panel.refresh_pending = True
                elif key.startswith('grid_'):
                    c.shortcuts[key[5:]] = value
                elif key.startswith('letter_'):
                    c.letters[key[7:]] = value
                elif key in preferences.SECTIONS['Sequencer keys']:
                    c.sequence.keys[key] = value
                elif key in schema.SPLIT_KEYS or key in display or key in ('sample_autosave', 'mix_dir') or key.startswith('quick_'):
                    continue
                elif key == 'sync':
                    b.set_sync(value)
                elif key in ('tui_fps','cc_mode','gate_ms','silence_ms','sample_dir','sample_preview','tempo_steps','muted_choke','confirm_paste'):
                    setattr(b, key, value)
                elif key != 'monitoring' and key not in schema.INPUT_KEYS and not key.startswith('midi_'):
                    live.apply(b, 'input_gain' if key == 'gain' else key,
                               live.MODES.index(value) if key == 'rgb_mode' else value)
            project_settings.observe(b)
        if ('theme' in changes or 'screen_theme' in changes) and getattr(c, 'win', None) is not None:
            import interface
            c.colors = interface.palette(values['theme'], values['screen_theme'])
        # Router capture takes the router lock before bank.lock.
        if 'monitoring' in changes:
            r = b.inputs
            mode = values['monitoring']
            r.set_monitor(0 if mode == 'Off' else r.last_level, mode == 'Record only')
