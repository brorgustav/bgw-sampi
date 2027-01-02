"""Standalone editor for the same per-user settings as sampi-config."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import partial
import os
from pathlib import Path
import subprocess
import time

import audio_settings
import calculator
import config_schema as schema
import controller_setup
import controllers
import keypad_config
import keyboard_setup
import hardware_setup as support
import midi_settings as midi
import numpad_maps
import preferences as prefs
import sound_layers
from sequence_controls import STEP_HELP
from panel_forms import Form, Item, show
from runtime_config import Runtime, AutoSave, defer_restart, draft_settings, saved_keys
from ui_errors import explain

DEVICES = ('input','output','bluetooth_adapter','keypad_device','clock_output','led_output','port')
PRESETS = {'block': (64,128,256,512,1024,2048), 'rate': audio_settings.AUTO_RATES}


def panel_runtime(panel):
    if not getattr(panel, 'controls', None):
        from terminal_ui import Controls
        opts = getattr(panel, 'interface', {})
        mode = getattr(panel.b,'launch_settings',{}).get('calculator',False)
        panel.controls = Controls(panel.b, panel.gain, getattr(panel.b, 'calculator_mode', mode))
        panel.controls.view = opts.get('view', 'auto')
        panel.controls.show_notes = opts.get('show_notes', False)
    return Runtime(panel.controls, panel.monitor)


def startup(mode):
    args = ['bash', str(Path(__file__).with_name('enable-startup.sh')), mode]
    if mode != 'status':
        args.append('--next-boot')
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            timeout=15, env=dict(os.environ,SYSTEMD_PAGER='cat'))
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'Could not change startup mode')
    return result.stdout.strip()


def write(draft, saved):
    """No privilege prompt on hardware. Revert the radio on a failed write."""
    from sampi_config import conflicts
    if problem := conflicts(draft):
        raise ValueError(problem)
    if draft['bluetooth_enabled'] == saved['bluetooth_enabled']:
        prefs.save(draft, saved)
        return True
    import bluetooth_power
    try:
        bluetooth_power.set_radio(draft['bluetooth_enabled'])
        try:
            prefs.save(draft, saved)
        except (ValueError, OSError):
            bluetooth_power.set_radio(saved['bluetooth_enabled'])
            raise
    except subprocess.SubprocessError as exc:
        raise ValueError('Check radio permission in local sampi-config.') from exc
    return True


class Status(Form):
    """Browse live readings without changing their values or polling hardware."""
    def __init__(self, panel, key):
        super().__init__()
        self.panel = panel
        self.next_check = 0.
        title, rows = {
            'audio_status': ('Audio status', panel.audio_details),
            'connections': ('Connections', self.connections),
            'midi_status': ('MIDI activity', self.notes),
        }[key]
        self.push(title, lambda: [Item(text, self.back, 'Read only') for text in rows()])

    def connections(self):
        from plug_detect import connections
        from version import VERSION
        b = self.panel.b
        return (*connections(b, self.panel.monitor), f'Sync loops  {"On" if b.sync else "Off"}',
                *('Override '+flag for flag in getattr(b, 'launch_flags', ())), f'Sampi {VERSION}')

    def notes(self):
        b = self.panel.b
        with b.lock:
            note = b.last_midi_note
            first, loop = midi.note_ranges(b.last_device_map or b.mapping, b.slot_count)
        rows = [f'Last note {note[2]}' if note else 'No notes yet', f'Pad 1 note {first}', f'Loop 1 note {loop}']
        if note:
            rows.extend((f'Channel {note[1]}', note[0]))
        lights = getattr(b, 'pad_lights', None)
        if lights:
            rows.extend(('Pad lights ' + lights.status, lights.target))
        if b.channel_split:
            keys = f'ch{b.keyboard_channel}' if b.keyboard_channel else 'all others'
            rows.extend((f'Pads ch{b.pad_channel}', f'Keys {keys}',
                         f'Key pad {b.split_slot+1:02}' if b.key_slot is not None else 'Play a pad'))
        return rows

    def screen(self):
        now = time.monotonic()
        if now >= self.next_check:
            self.next_check = now + .25
            selected_back = self.page.index == len(self.page.items)-1
            previous = self.changed_at
            self.refresh()
            if selected_back:
                self.page.index = len(self.page.items)-1
            self.changed_at = previous
        return super().screen()


class Settings(Form):
    def __init__(self, panel, *, entry_key=None, category=None):
        super().__init__()
        self.panel = panel
        self.menu = schema.menu_for(panel)
        self.runtime = panel_runtime(panel)
        self.saved = prefs.read_all()
        prefs.validate(self.saved)
        self.original = self.runtime.snapshot(self.saved)
        self.autosave = AutoSave(self.runtime, self.saved, self.original, write)
        self.values = deepcopy(self.original)
        self.notice = ""
        self.pool = self.job = self.operation = None
        if category == 'Connections':
            pages = tuple(self.menu.get('Connectivity', ()))
            pages += (schema.path_for('route')[1],)
            self.push('Connections', partial(self.category, pages, 'Connections'))
        elif category == 'Audio':
            self.push(category, partial(self.category, self.menu[category], category))
        elif category == 'Controllers':
            pages = {p.title: p for p in self.menu['MIDI & Controllers']}
            hid, gamepad = pages.pop(calculator.MENU_TITLE), pages.pop('Gamepad')
            midi = schema.Page('MIDI', children=tuple(pages.values()))
            # Use only the already open HID readers here. All settings also
            # lets the player configure an unplugged or disabled gamepad.
            router = getattr(self.panel.controls, 'keypad_router', None)
            items = (hid, midi, gamepad) if router and router.hub.gamepad_label() else (hid, midi)
            self.push(category, partial(self.category, items))
        elif entry_key:
            _, page = schema.path_for(entry_key)
            self.push(page.title, partial(self.fields, page), kind='fields')
        else:
            self.push(category or 'Settings', self.root)

    @property
    def changes(self):
        return schema.pending(self.original, self.values)

    def root(self):
        changes = self.changes
        for title, pages in self.menu.items():
            keys = {k for page in pages for k in page.all_keys}
            if 'calculator' in keys:
                keys.update(('extra_pads','midi_devices'))
            mark = '* ' if schema.dirty(keys, changes) else ''
            yield Item(mark+title, partial(self.push, title, partial(self.category, pages, title)),
                       schema.CATEGORY_HELP[title], opens_page=True)
        if changes:
            yield Item(f'Unsaved ({len(changes)})', self.review)
            yield Item('Revert unsaved', lambda: self.confirm('Revert unsaved?', 'Revert', self.revert))
        elif self.restart_pending:
            yield Item('Restart Sampi', self.ask_exit, 'Settings already saved')

    def action(self, key, *, checked=False):
        self.autosave.check_action(key, self.changes)
        if not checked and key in ('pair_phone', 'bt_input') and support.on_pi():
            self.setup({'receiver'}, partial(self.action, key, checked=True))
            return
        self.panel.open_action(key)
        if key == 'bt_input':
            self.autosave.refresh_input(self.values)

    def worker(self, title, run, done, failed=None):
        """Keep subprocesses and device checks out of the panel polling loop."""
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi setup')
        self.progress = lambda: getattr(run, 'progress', 'Working...')
        self.operation = done, self.pool.submit(run), failed
        self.push(title, lambda: [Item('Working...', lambda: None, 'Please wait')], kind='working')

    def finish_operation(self):
        (done, task, failed), self.operation = self.operation, None
        operation = self.page.title
        self.progress = None
        self.pop()
        try:
            result = task.result()
        except Exception as exc:
            if failed:
                failed()
            title = 'Setup failed' if failed else 'Startup failed' if operation == 'Startup mode' else operation+' failed'
            self.message(title, explain(exc))
            return
        try:
            done(result)
        except (ValueError, RuntimeError, OSError, ImportError, subprocess.SubprocessError) as exc:
            self.message('Check settings', explain(exc))

    def check_support(self, *, speaker=False):
        if self.changes:
            raise ValueError('Save or revert changes first.')
        if not support.on_pi():
            raise ValueError('Run this check on the Raspberry Pi.')
        current = prefs.read_all()
        prefs.validate(current)
        self.setup(support.speaker_features(current) if speaker else support.requested(current))

    def setup(self, features, done=None, *, saving=False):
        """Offer a non-interactive install with an explicit confirmation on the display."""
        self.notice = ''

        def cancel():
            if saving:
                self.revert()

        def ready(plan):
            if plan.reboot:
                self.runtime.bank.hardware_reboot = True
            if done:
                done()
            if plan.reboot:
                self.notice = ''
                self.message('Reboot required', 'Reboot the Pi to use this hardware.')
            elif not done:
                self.message('Hardware', 'Support installed.' if plan.needed else plan.ready_message)

        def review(plan):
            if not plan.needed:
                ready(plan)
                return

            def install():
                self.pop()  # Back cancels the draft. Accept must retain it.
                run = partial(support.execute, plan, background=True)
                self.worker('Installing', run, lambda result: ready(plan), cancel)

            def rows():
                yield Item('Cancel', self.back, plan.summary())
                yield Item('Install + save' if saving else 'Install support', install, plan.summary())
                for line in plan.details():
                    yield Item(line, partial(self.message, 'Setup details', line))

            self.push('Install support?', rows, kind='confirm')
            self.page.on_back = cancel

        self.worker('Check hardware', partial(support.inspect, features), review, cancel)

    def updates(self):
        from update_menu import Updates
        if self.changes:
            raise ValueError('Save or revert your settings before updating.')
        Updates(self, self.autosave).open()

    def reboot(self):
        import pi_power
        if self.changes:
            raise ValueError('Save or revert your settings before rebooting.')
        save = pi_power.Save.capture(self.runtime.bank)

        def finish(saved):
            pi_power.request('reboot', saved)
            self.message('Project saved', 'Rebooting Pi')

        self.worker('Saving project', save.write, finish)

    def restart_menu(self):
        from restart_menu import RestartMenu
        if self.changes:
            raise ValueError('Save or revert your settings before restarting.')
        if getattr(self.runtime.bank, 'hardware_reboot', False):
            raise ValueError('Reboot the Pi to use the new hardware.')
        RestartMenu(self, self.autosave, panel=self.panel).open()

    def startup(self,mode):
        if self.changes:
            raise ValueError('Save or revert your edits before changing startup.')
        self.worker('Startup mode', partial(startup, mode),
                    partial(self.finish_startup, mode))

    def finish_startup(self, mode, status):
        if mode != 'status':
            self.back()
            self.message('Next startup',mode+' selected. Current session stays open.')
            return
        def rows():
            for value, label, title in [('headless','Headless MIDI','Enable linger?'),
                                        ('tui','Local login TUI','Add login hook?'),
                                        ('console','Console only','Disable boot?')]:
                yield Item(('* ' if value==status else '')+label,
                           partial(self.confirm,title,label,partial(self.startup,value),'Next boot only'))
        self.push('Startup mode',rows)

    def category(self, pages, title=None):
        for page in pages:
            if page.children:
                mark = '* ' if schema.dirty(page.all_keys, self.changes) else ''
                hint = schema.HID_HELP.get(page.title, ', '.join(child.title for child in page.children[:2]))
                yield Item(mark+page.title, partial(self.push, page.title, partial(self.category, page.children)),
                           hint, opens_page=True)
            elif page is schema.SPEAKER:
                mark = '* ' if schema.dirty(page.keys, self.changes) else ''
                label = f'{mark}{page.title}  {audio_settings.speaker_label(self.values)}'
                yield Item(label, partial(self.edit, 'audio'), audio_settings.route_hint('audio', self.values))
            elif page.action in schema.SESSION_ACTIONS:
                hint = schema.SESSION_ACTIONS[page.action][1]
                yield Item(page.title, partial(self.action, page.action), hint)
            elif page.action in ('Audio status', 'Audio diagnostics'):
                yield Item(page.title, partial(self.action, 'audio_status'), 'Rate, channels and gaps')
            elif page.action == 'System diagnostics':
                yield Item(page.title, partial(self.action, 'connections'), 'Devices and version')
            elif page.action in ('Hardware tests', 'Calibration', 'Audio tools'):
                # Offline tools take exclusive ownership of GPIO or audio.
                title = page.title
                hint = 'Close Sampi first'
                lines = ['Run sampi-config', 'Advanced settings', title, *schema.TOOL_GROUPS[title]]
                yield Item(title + '  Offline', partial(self.push, title, partial(self.offline_tools, lines)), hint)
            elif page.action == 'Chord presets':
                yield Item(page.title, self.chord_presets, 'Save, load or set default')
            elif page.action == 'System overview':
                yield Item('Connections', partial(self.action, 'connections'), 'Devices and version')
            elif page.action == 'Speaker setup':
                if self.values['audio'] in audio_settings.SPEAKER_PROFILES:
                    yield Item(page.title, partial(self.check_support, speaker=True), 'Check speaker driver')
                else:
                    yield Item(page.title, partial(self.edit, 'audio'), 'Choose external hardware')
            elif page.action == 'Check hardware support':
                yield Item(page.title, self.check_support, 'Check saved hardware')
            elif page.action == 'Update Sampi':
                yield Item(page.title, self.updates, 'Current or development')
            elif page.action == 'Wi-Fi':
                from wifi_menu import open_wifi
                yield Item(page.title, partial(open_wifi, self), 'Saved or new network')
            elif page.action == 'Reboot Pi':
                yield Item(page.title, partial(self.confirm, 'Reboot Pi?', 'Save & reboot',
                           self.reboot, 'Disconnects SSH'), 'Save project and reboot')
            elif page.action == 'Startup mode':
                yield Item(page.title, partial(self.startup, 'status'), 'Applies separately')
            elif page.action == 'Restart Sampi':
                yield Item(page.title, self.restart_menu, 'Clean up / reset USB audio')
            elif page.title == calculator.MENU_TITLE:
                yield Item(page.title, partial(self.push, page.title, partial(self.category,schema.CALCULATOR)),
                           'Keyboards and numpads', opens_page=True)
            elif page.action == 'Controllers':
                yield Item('MIDI profiles', partial(self.push,'MIDI profiles',self.midi_profiles))
            elif page.action in ('Map keyboard', 'Saved keyboards', 'Check a key'):
                yield Item(page.title, partial(self.keyboard, page.action == 'Saved keyboards',
                                               page.action == 'Check a key'),
                           schema.HID_HELP[page.action], opens_page=True)
            elif page.action == 'Learn by action':
                yield Item(page.title, partial(self.push, page.title, self.learn_rows, kind='fields'),
                           schema.HID_HELP[page.action], opens_page=True)
            elif page.action == 'Learn all sample slots':
                yield Item(page.title, self.learn_slots, schema.HID_HELP[page.action], opens_page=True)
            elif page.action == 'Remove duplicates':
                yield Item(page.title, self.remove_duplicates, schema.HID_HELP[page.action], opens_page=True)
            elif page.action == 'Save keymap':
                yield Item(page.title, self.save_keymap, schema.HID_HELP[page.action], opens_page=True)
            elif page.action == 'Saved keymaps':
                yield Item(page.title, partial(self.push, page.title, self.saved_keymaps),
                           schema.HID_HELP[page.action], opens_page=True)
            elif page.action == 'Devices and pairing':
                yield Item('More numpads', partial(self.push,'More numpads',self.pads))
            elif page.keys:
                mark = '* ' if schema.dirty(page.keys,self.changes) else ''
                hint = schema.HID_HELP.get(page.title, '')
                yield Item(mark+page.title, partial(self.push,page.title,partial(self.fields,page),kind='fields'),
                           hint, opens_page=True)

    def offline_tools(self, lines):
        for line in lines:
            yield Item(line, self.back, 'Close Sampi first')

    def fields(self, page):
        changes = self.changes
        automatic = schema.automatic_key_labels(self.values, page.keys)
        for key in page.visible(self.values):
            field = schema.FIELDS[key]
            value = schema.read(self.values, key)
            mark = '* ' if schema.dirty((key,),changes) else ''
            scope = schema.scope(key, self.original, self.values, True, self.panel.b)
            hint = 'Auto-save / ' + ('Restart Sampi' if scope == 'Restart' else scope)
            if key == 'monitoring':
                hint = 'Session only'
            elif key == 'tempo_steps':
                hint = STEP_HELP[value]
            elif key == 'screen_font':
                hint = 'Live / Display text size'
            elif key in schema.SPLIT_HELP:
                hint = schema.SPLIT_HELP[key]
            elif key in schema.CHORD_KEYS:
                hint = schema.bgwxchords.hint(key, self.values)
            elif key in ('audio', 'output'):
                hint = audio_settings.route_hint(key, self.values)
            elif key == 'alsa_link':
                hint = 'Restart Sampi / ALSA or software'
            elif key == 'led_output':
                hint = 'LED port only / no synth'
            elif key == 'pad_slots':
                bank = self.panel.b
                hint = (f'Project keeps {bank.file_slots} pads' if bank.file_slots > bank.requested_slots
                        else 'Reopen for fewer pads' if bank.slot_count > bank.requested_slots
                        else 'Auto 16 / Piano 19' if not value else 'Also sets wizard size')
            elif key == 'piano_start':
                hint = schema.piano_warning(self.values, self.panel.b) or 'Auto follows Key Mode root'
            elif key == 'piano_transposed':
                hint = 'Show tuning on the grid' if value else 'Keep keys in place'
            elif key == 'pirate_buttons' and not self.values['pirate_audio']:
                hint = 'Enable Pirate LCD to use'
            elif key == 'led_base':
                hint = '-1 first pad note or CC0'
            elif key == 'input_mode':
                hint = 'Restart for playback only'
            elif key == 'bluetooth_enabled':
                hint = 'Whole Pi, including keyboards'
            elif key == 'pad_ab':
                hint = 'Off uses one sound per pad. Restart Sampi.'
            if scope == 'Project':
                hint = ('Project / Auto-save' if self.panel.b.autosave else 'Project / Save to keep')
            label = automatic.get(key) or show(field.label(value))
            yield Item(f'{mark}{field.title}  {label}', partial(self.edit,key),
                       'Not saved' if mark else hint)
        if not page.visible(self.values):
            yield Item('No active fields', self.back, 'Enable the device first')

    def keyboard(self, saved=False, check=False):
        keyboard_setup.Wizard(self, self.values, self.commit, self.panel.b, saved=saved, check=check)

    @property
    def key_prompt(self):
        if self.kind == 'learn_key' and isinstance(self.learn_action, keyboard_setup.Wizard):
            button = ''
            if getattr(self.panel.b, 'launch_settings', {}).get('pirate_buttons'):
                from panel_controls import directions
                button = next(k for k, v in directions(self.panel.options).items() if v == 'B')
            return self.learn_action.prompt(panel_button=button)

    def edit(self, key):
        if key == 'keyboard_maps':
            return self.keyboard()
        if key in schema.KEYPAD_BINDINGS:
            return keyboard_setup.action_picker(self, self.values, schema.KEYPAD_BINDINGS[key],
                                                partial(self.assign, key))
        field = schema.editor_field(key, self.values, self.panel.b)
        value = schema.read(self.values,key)
        apply = partial(self.assign, key)
        if key in DEVICES:
            self.device(key,field.title,value,apply)
        elif field.choices:
            title = schema.SPEAKER.title if key == 'audio' else field.title
            self.choices(title,field.choices,value,apply,labels=field.labels)
        elif type(value) is bool:
            self.choices(field.title,(False,True),value,apply)
        elif field.limits:
            self.number(field.title,field.limits,value,apply,presets=PRESETS.get(key,()))
        else:
            self.text(field.title,value,apply)

    def commit(self, after=None, *, checked=False):
        try:
            if not checked and support.requested(self.values, self.original) and support.on_pi():
                from sampi_config import conflicts
                changes = self.changes
                current = self.autosave.current(saved_keys(changes), self.values)
                draft = draft_settings(current, changes, self.values)
                if problem := conflicts(draft):
                    raise ValueError(problem)
                self.runtime.prepare(changes, draft, None)
                features = support.requested(draft, current)
                if features:
                    # Revalidate and recheck for concurrent edits when setup finishes.
                    self.setup(features, partial(self.commit, after, checked=True), saving=True)
                    return
            self.notice = self.autosave.commit(self.values)
            if after:
                after()
        except Exception:
            # A failed radio change requires another explicit confirmation.
            self.values['bluetooth_enabled'] = self.original['bluetooth_enabled']
            self.notice = ''
            raise
        finally:
            self.refresh()

    def assign(self, key, value):
        if key in prefs.SECTIONS['MIDI assignments']:
            def update(mapping):
                self.values.update({'midi_'+k:v for k,v in mapping.items()})
                self.commit()
            self.map_number(self.global_map(),key[5:],value,update)
        elif key == 'bluetooth_enabled' and value != self.values[key]:
            self.confirm('All Bluetooth', 'Enable radio' if value else 'Disconnect all',
                         partial(self.set_field,key,value), 'Affects the whole Pi')
        else:
            self.set_field(key,value)

    def set_field(self, key, value):
        schema.set_value(self.values,key,value)
        self.commit()

    def global_map(self):
        return {k:self.values['midi_'+k] for k in midi.DEFAULTS}

    def map_number(self, mapping, key, value, update):
        warnings = []
        proposal = midi.assign(mapping,key,value,lambda title,detail: warnings.append((title,detail)) or True)
        if warnings:
            self.confirm(warnings[0][0], 'Swap CCs', partial(update,proposal), warnings[0][1])
        else:
            update(proposal)

    def device(self, key, title, value, apply, adding=False, *, checked=False):
        from sampi_config import device_names
        feature = support.DEVICE_FEATURES.get(key)
        if not checked and feature and support.on_pi():
            if feature == 'bluez' and not self.saved['bluetooth_enabled']:
                raise ValueError('Enable Bluetooth power first.')
            self.setup({feature}, partial(self.device, key, title, value, apply, adding, checked=True))
            return
        found = []
        def select(name):
            self.pop()
            apply(name)
        def keep(name):
            nonlocal value
            value = name
            apply(name)
        def rows():
            if not adding:
                label = {'clock_output':'Clock off', 'led_output':'Lights off'}.get(key, 'Use default')
                yield self.option(label, '', value, apply)
            yield Item('Type name or ID', lambda: self.text(title, value, select, on_back=False if adding else keep))
            if self.job:
                yield Item('Scanning...',lambda: None)
            for name in found:
                yield Item(name, partial(select, name)) if adding else self.option(name, name, value, apply)
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix='Sampi device list')
        self.job = self.pool.submit(device_names,key),found
        self.push(title, rows, kind='devices')

    def chord_presets(self):
        from preset_menu import ChordPresets
        self.autosave.check_action('Chord presets', self.changes)
        self.panel.open_tool(ChordPresets(self.panel.b, self.values, self.original))

    def learn_rows(self, group=None):
        for label, hint, action, child in keypad_config.learn_menu(self.values, group):
            if child:
                yield Item(label, partial(self.push, child, partial(self.learn_rows, child), kind='fields'),
                           hint, opens_page=True)
            else:
                yield Item(label, partial(self.start_learn, action), hint)

    def remove_duplicates(self):
        draft = keypad_config.DuplicateKeys(self.values, self.panel.b)
        if not draft.groups:
            return self.message('Keys', 'No duplicates')

        def select(action):
            keys, labels, index = draft.options(action)
            def keep(key):
                draft.keep[action] = key
                self.pop()
            self.push(action, lambda: [Item(label, partial(keep, key), 'B Choose / A Back')
                                       for label, key in zip(labels, keys)], index)

        def preset(one):
            draft.keep = draft.first.copy() if one else dict.fromkeys(draft.groups)
            self.refresh()

        def apply(edits):
            self.values.update(edits)
            self.pop()
            self.commit()

        def review():
            rows = list(draft.rows())
            yield Item(rows[0][0], partial(preset, True), rows[0][1])
            yield Item(rows[1][0], partial(preset, False), rows[1][1])
            for action, (label, hint) in zip(draft.groups, rows[2:-1]):
                yield Item(label, partial(select, action), hint)
            if edits := draft.edits():
                label, hint = rows[-1]
                yield Item(label, partial(self.confirm, label+'?', 'Unassign', partial(apply, edits), hint),
                           'Check keys above first')
            else:
                yield Item('No changes', self.back, 'Use One per action')
        self.push('Remove duplicates', review, kind='fields')

    def learn_slots(self):
        self.learn_batch = object()
        self.learn_action = keypad_config.SlotLearner(self.values, self.panel.b)
        self.push(self.learn_action.title, self.slot_rows, kind='learn_key')
        self.slot_prompt()

    def slot_rows(self):
        draft = self.learn_action
        if draft.state == 'press':
            yield Item(draft.notice or 'Press a key', partial(self.capture_key, keypad_config.PAUSE),
                       'B Options / Esc maps')
            if draft.last_key:
                yield Item('Undo ' + draft.last_key, partial(self.slot_choice, 'undo'),
                           'Repeat previous slot')
        else:
            for label, action in draft.choices(self.values):
                hint = 'B Redo this slot' if type(action) is int else ''
                if action == 'apply':
                    hint = 'Replace listed keys'
                yield Item(label, partial(self.slot_choice, action), draft.notice or hint)

    def slot_prompt(self):
        draft = self.learn_action
        self.page.title = draft.title
        self.page.index = 0
        self.page.kind = 'learn_key' if draft.state == 'press' else 'list'
        self.learn_deadline = time.monotonic() + keypad_config.LEARN_TIMEOUT
        self.refresh()

    def slot_choice(self, action):
        if action == 'cancel':
            return self.back()
        if action == 'apply':
            self.values.update(self.learn_action.edits())
            self.pop()
            return self.commit()
        self.learn_batch = object()  # Ignore queued taps from before pause or review.
        self.learn_action.choose(action)
        self.slot_prompt()

    def start_learn(self, action):
        self.learn_batch = None
        self.learn_action = action
        self.learn_deadline = time.monotonic() + keypad_config.LEARN_TIMEOUT
        self.push('Press a key', lambda: [Item(action, self.back, 'Numpad or keyboard / A Cancel')],
                  kind='learn_key')

    def capture_key(self, key, keyboard=None):
        """The normal HID poll supplies one press. Never wait here for input."""
        if self.kind != 'learn_key':
            return
        if time.monotonic() >= self.learn_deadline:
            key = None
        if isinstance(self.learn_action, keyboard_setup.Wizard):
            self.learn_action.press(key, keyboard)
            return
        if isinstance(self.learn_action, keypad_config.SlotLearner):
            self.learn_action.press(key)
            self.slot_prompt()
            return
        self.pop()
        if key is None:
            self.message('No key received', f'Check {calculator.MENU_TITLE} > Input options > Setup.')
            return
        action = self.learn_action
        field = calculator.field(key)
        previous = self.values[field]
        edits = keypad_config.learned_bindings(self.values, key, action, self.panel.b)

        def apply():
            self.values.update(edits)
            self.commit()

        if not edits:
            self.notice = f'{keypad_config.key_name(key)} already set to {action}'
        elif previous not in ('Disabled', action):
            self.confirm(f'{keypad_config.key_name(key)} / {previous}', 'Replace with ' + action,
                         apply, f'{previous} -> {action}')
        else:
            try:
                apply()
            except (ValueError, RuntimeError, OSError, ImportError, subprocess.SubprocessError) as exc:
                self.message('Check settings', explain(exc))

    def screen(self):
        if self.kind == 'learn_key' and time.monotonic() >= self.learn_deadline:
            self.capture_key(None)
        if self.operation:
            if not self.operation[1].done():
                return self.page.title, (self.progress(),), 0, 'Please wait'
            self.finish_operation()
        if self.kind == 'devices' and self.job and self.job[0].done():
            (task, found), self.job = self.job, None
            try:
                found.extend(dict.fromkeys(task.result()))
                self.refresh()
                if not found:
                    self.message('No devices','Connect a device or enter its name.')
            except Exception as exc:
                self.refresh()
                self.message('Device list',explain(exc))
        detail = super().screen()
        if self.notice and self.kind not in ('confirm', 'working'):
            return (*detail[:3], self.notice)
        return detail

    def key(self,key):
        self.notice = ''
        if not self.operation:
            return super().key(key)

    def pop(self):
        if self.kind == 'devices' and self.job:
            self.job[0].cancel()
            self.job = None
        super().pop()

    def close(self):
        if self.pool:
            self.pool.shutdown(wait=False,cancel_futures=True)

    def midi_profiles(self):
        yield Item('Add MIDI input', lambda: self.device('port','MIDI input','',self.open_profile,True))
        for name,profile in self.values['midi_devices'].items():
            yield Item(profile['alias'] or name,partial(self.open_profile,name))

    def open_profile(self,name):
        name = controller_setup.port_id(name)
        if not name:
            raise ValueError('Choose a MIDI input.')
        profiles = self.values['midi_devices']
        if name not in profiles:
            profiles[name] = dict(alias='',role='Normal',channel=0,mapping=None)
            self.commit()
        profile = profiles[name]
        def assign(key,value):
            profile[key] = value
            self.commit()
        def mappings():
            mapping = profile['mapping'] or self.global_map()
            yield Item('Use global map',partial(assign,'mapping',None))
            def edit_number(k):
                self.number(midi.LABELS[k], schema.FIELDS['midi_'+k].limits, mapping[k],
                            lambda v: self.map_number(mapping,k,v,partial(assign,'mapping')))
            for k in midi.mapping_fields(midi.DEFAULTS, self.values['pad_ab']):
                yield Item(f'{midi.LABELS[k]}  {mapping[k]}',partial(edit_number,k))
        def remove():
            del profiles[name]
            self.back()
            self.commit()
        def rows():
            yield Item('Name  '+(profile['alias'] or name),lambda: self.text('Name',profile['alias'],partial(assign,'alias')))
            yield Item('Role  '+profile['role'],lambda: self.choices('Role',controller_setup.ROLES,profile['role'],partial(assign,'role')))
            yield Item('Channel  '+str(profile['channel'] or 'All'), lambda: self.number('Channel (0 all)',(0,16),profile['channel'],partial(assign,'channel')))
            yield Item('Map  '+('Custom' if profile['mapping'] else 'Global'),partial(self.push,'Assignments',mappings))
            yield Item('Remove profile',lambda: self.confirm('Remove profile?', 'Remove', remove))
        self.push(name,rows)

    def save_keymap(self):
        fallback = numpad_maps.suggestion()

        def save(value):
            name = value.strip() or fallback
            numpad_maps.save(name, self.values)
            self.pop()
            self.message('Saved keymap', name)

        self.push('Save keymap', lambda: [
            Item('Save as '+fallback, partial(save, fallback), 'Copy current keys'),
            Item('Enter name', lambda: self.text('Keymap name', '', save, on_back=False),
                 'Use up to 32 characters')])

    def saved_keymaps(self):
        names = numpad_maps.names()
        if not names:
            yield Item('No saved keymaps', self.back, 'Choose Save keymap first')
        for name in names:
            yield Item(name, partial(self.keymap, name), 'Load, replace or delete')

    def keymap(self, name):
        def load():
            edits = numpad_maps.differences(name, self.values)
            if not edits:
                return self.message('Already using', name)
            def apply():
                self.values.update(edits)
                self.commit()
                self.pop()
                self.message('Loaded '+name, self.notice)
            self.confirm('Load '+name+'?', 'Load', apply, f'Change {len(edits)} assignments')

        def replace():
            numpad_maps.save(name, self.values, replace=True)
            self.pop()
            self.message('Replaced keymap', name)

        def delete():
            numpad_maps.delete(name)
            self.pop()
            self.message('Deleted keymap', name)

        def actions():
            yield Item('Load', load, 'Use this keymap')
            yield Item('Replace', partial(self.confirm, 'Replace '+name+'?', 'Replace', replace,
                                          'Overwrite with current keys'))
            yield Item('Delete', partial(self.confirm, 'Delete '+name+'?', 'Delete', delete,
                                         'Keep current assignments'))
        self.push(name, actions)

    def pads(self):
        yield Item('Add numpad', lambda: self.device('keypad_device','Numpad','',self.add_pad,True))
        for pad in self.values['extra_pads']:
            yield Item(pad['name'] or pad['path'],partial(self.pad,pad))

    def add_pad(self, path):
        pads = self.values['extra_pads']
        pad = controllers.profile(path)
        controllers.validate(self.values['keypad_device'], [*pads,pad])
        pads.append(pad)
        self.commit(partial(self.pad, pad))

    def pad(self,pad):
        def set_key(key,value):
            if value in ('Use shared map', 'Unassigned'):
                pad['keys'].pop(key,None)
            else:
                pad['keys'][key] = value
            self.commit()
        def mappings():
            empty = 'Unassigned' if pad['keys'] else 'Use shared map'
            for key in calculator.DEFAULTS:
                name = calculator.LABELS.get(key,key)
                value = pad['keys'].get(key,empty)
                actions = sound_layers.available_actions(calculator.ACTIONS, self.values, value)
                yield Item(name+'  '+value,partial(self.choices,name,(empty,*actions),
                                                   value,partial(set_key,key)), 'Only assigned keys work')
        def assign(key,value):
            pad[key] = value
            self.commit()
        def remove():
            self.values['extra_pads'].remove(pad)
            self.back()
            self.commit()
        def rows():
            yield Item('Name  '+show(pad['name']),lambda: self.text('Name',pad['name'],partial(assign,'name')))
            for name in ('enabled','isolated','independent'):
                yield Item(name.title()+'  '+show(pad[name]),partial(self.choices,name.title(),(False,True),
                                                                    pad[name],partial(assign,name)))
            yield Item('Key mappings',partial(self.push,'Key mappings',mappings))
            yield Item('Remove numpad',lambda: self.confirm('Remove numpad?', 'Remove', remove))
        self.push(pad['path'],rows)

    @property
    def restart_pending(self):
        return bool(self.autosave.restart and not getattr(self.runtime.bank, 'hardware_reboot', False))

    def leave(self):
        if self.changes or (self.restart_pending and self.autosave.offer_restart):
            return self.ask_exit(leaving=True)
        return ''

    def can_close(self):
        """A direct return to the pads keeps an edit and never confirms a prompt."""
        if self.operation:
            return False
        if self.kind == 'confirm' and self.page.on_back:
            self.back()
            return True  # Later or cancel hardware setup
        if self.kind == 'text' and self.stack[-2].kind == 'text':
            self.pop()  # character picker
        if self.page.on_back:
            self.key('A')
            if self.operation or self.kind == 'confirm' or self.page.title == 'Check settings':
                return False
        return self.leave() is not None

    def ask_exit(self, *, leaving=False):
        if self.changes:
            if self.kind != 'exit':
                self.push('Unsaved changes',lambda: [
                    Item('Keep editing',self.back),
                    Item('Review & retry',self.review),
                    Item('Discard unsaved',self.discard)],kind='exit')
        elif self.restart_pending and self.page.title != 'Restart Sampi?':
            b = self.panel.b
            dirty = not b.readonly and b.version != b.saved_version
            label = 'Save project + restart' if dirty else 'Restart now'

            def later():
                defer_restart(b)
                # A manual Restart opens from Settings or System. Back there
                # returns one level. A prompt on exit completes that exit.
                return '' if leaving else None

            self.push('Restart Sampi?', lambda: [
                Item('Later', self.back, 'Saved for next launch'),
                Item(label, partial(self.restart, dirty), 'Stops playback')], kind='confirm')
            self.page.on_back = later

    def discard(self):
        # Remove pages whose callbacks still reference the discarded draft.
        del self.stack[1:]
        self.revert()
        return self.leave()

    def restart(self, allow_bank_save):
        # A failed restart must leave the safe exit highlighted.
        self.page.index = 0
        self.panel.restart_request = self.autosave.request_restart(allow_bank_save)
        return 'Restarting'

    def revert(self):
        self.values = deepcopy(self.original)
        self.refresh()

    def review(self):
        changes = self.changes
        if not changes:
            self.message('All settings','No changes.')
            return
        def rows():
            yield Item('Retry save',self.retry,'Review below')
            for k in changes:
                if k in schema.INPUT_KEYS:
                    continue
                title = schema.FIELDS[k].title
                if k in ('midi_devices','extra_pads','keyboard_maps'):
                    detail = 'Device settings changed'
                else:
                    label = schema.FIELDS[k].label
                    detail = show(label(self.original[k]))+' -> '+show(label(self.values[k]))
                yield Item(title+'  '+detail, partial(self.message,title,detail),detail)
            if set(changes).intersection(schema.INPUT_KEYS):
                detail = schema.input_mode(self.original)+' -> '+schema.input_mode(self.values)
                yield Item('Input  '+detail,partial(self.message,'Input mode',detail))
        self.push('Review changes',rows)

    def retry(self):
        self.back()
        if self.kind == 'exit':
            self.back()
        self.commit()
