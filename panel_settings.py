"""Standalone editor for the same per-user settings as sampi-config."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import partial
import os
from pathlib import Path
import subprocess

import calculator
import config_schema as schema
import controller_setup
import controllers
import midi_settings as midi
import preferences as prefs
from panel_forms import Form, Item, show
from runtime_config import Runtime, persist, draft_settings
from ui_errors import explain

DEVICES = ('input','output','bluetooth_adapter','keypad_device','clock_output','port')
PRESETS = {'block': (64,128,256,512,1024,2048), 'rate': (44100,48000,88200,96000)}


def panel_runtime(panel):
    if not getattr(panel, 'controls', None):
        from terminal_ui import Controls
        opts = getattr(panel, 'interface', {})
        mode = getattr(panel.b,'launch_settings',{}).get('calculator',False)
        panel.controls = Controls(panel.b, panel.gain, getattr(panel.b, 'calculator_mode', mode))
        panel.controls.view = opts.get('view', 'auto')
        panel.controls.show_notes = opts.get('show_notes', False)
    return Runtime(panel.controls, panel.monitor)


def startup(mode, route):
    args = ['bash', str(Path(__file__).with_name('enable-startup.sh')), mode]
    if mode != 'status':
        args.append('--next-boot')
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            timeout=15, env=dict(os.environ,SAMPI_MIDI_ROUTE=route,SYSTEMD_PAGER='cat'))
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'Could not change startup mode')
    return result.stdout.strip()


def write(draft, saved):
    """No privilege prompt on hardware. Revert the radio on a failed write."""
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


class Settings(Form):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.runtime = panel_runtime(panel)
        self.saved = prefs.read_all()
        prefs.validate(self.saved)
        self.original = self.runtime.snapshot(self.saved)
        self.values = deepcopy(self.original)
        self.pool = self.job = self.operation = None
        self.push('Settings', self.root)

    @property
    def changes(self):
        return schema.pending(self.original, self.values)

    def root(self):
        changes = self.changes
        for title, pages in schema.MENU.items():
            if title == 'System':
                yield Item(title,partial(self.push,title,self.system),'Next startup and review')
                continue
            keys = {k for page in pages for k in page.keys}
            if 'calculator' in keys:
                keys.update(('extra_pads','midi_devices'))
            mark = '* ' if schema.dirty(keys, changes) else ''
            yield Item(mark+title, partial(self.push, title, partial(self.category, pages, title)),
                       schema.CATEGORY_HELP[title])
        yield Item(f'Review & save ({len(changes)})', self.review)
        yield Item('Revert edits', lambda: self.confirm('Revert edits?', 'Revert', self.revert))

    def live(self, category):
        if self.changes:
            raise ValueError('Save or revert your edits before using live controls.')
        self.panel.open_live(category)

    def system(self):
        yield Item('Live controls', partial(self.live, 'System'), 'Status, recovery and power')
        yield Item('Startup mode',partial(self.startup,'status'),'Applies separately')
        yield Item('Review & save',self.review)

    def startup(self,mode):
        if self.changes:
            raise ValueError('Save or revert your edits before changing startup.')
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix='Sampi setup')
        self.operation = mode, self.pool.submit(startup,mode,self.saved['route'])
        self.push('Startup mode',lambda: [Item('Working...',lambda:None,'Please wait')],kind='working')

    def finish_startup(self):
        (mode, task), self.operation = self.operation, None
        super().back()
        try:
            status = task.result()
        except Exception as exc:
            self.message('Startup failed',explain(exc))
            return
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
            if page.title == 'Numpad':
                yield Item(page.title, partial(self.push, page.title, partial(self.category,schema.CALCULATOR)))
            elif page.action == 'Controllers':
                yield Item('MIDI profiles', partial(self.push,'MIDI profiles',self.midi_profiles))
            elif page.action == 'Devices and pairing':
                yield Item('More numpads', partial(self.push,'More numpads',self.pads))
            elif page.keys:
                mark = '* ' if schema.dirty(page.keys,self.changes) else ''
                yield Item(mark+page.title, partial(self.push,page.title,partial(self.fields,page),kind='fields'))

        if title in self.panel.live_groups:
            yield Item('Live controls', partial(self.live, title), 'Applies immediately')

    def fields(self, page):
        changes = self.changes
        for key in page.visible(self.values):
            field = schema.FIELDS[key]
            value = schema.read(self.values, key)
            mark = '* ' if schema.dirty((key,),changes) else ''
            hint = 'Live on save' if key in schema.LIVE else 'Restart on save'
            if key == 'input_mode':
                hint = 'Restart for playback only'
            elif key == 'bluetooth_enabled':
                hint = 'Whole Pi, including keyboards'
            yield Item(f'{mark}{field.title}  {show(value)}', partial(self.edit,key), hint)
        if not page.visible(self.values):
            yield Item('No active fields', self.back, 'Enable the device first')

    def edit(self, key):
        field = schema.FIELDS[key]
        value = schema.read(self.values,key)
        apply = partial(self.assign, key)
        if key in DEVICES:
            self.device(key,field.title,value,apply)
        elif field.choices:
            self.choices(field.title,field.choices,value,apply)
        elif type(value) is bool:
            self.choices(field.title,(False,True),value,apply)
        elif field.limits:
            self.number(field.title,field.limits,value,apply,presets=PRESETS.get(key,()))
        else:
            self.text(field.title,value,apply)

    def assign(self, key, value):
        if key in prefs.SECTIONS['MIDI assignments']:
            def update(mapping):
                self.values.update({'midi_'+k:v for k,v in mapping.items()})
                self.refresh()
            self.map_number(self.global_map(),key[5:],value,update)
        else:
            schema.set_value(self.values,key,value)
            self.refresh()

    def global_map(self):
        return {k:self.values['midi_'+k] for k in midi.DEFAULTS}

    def map_number(self, mapping, key, value, update):
        warnings = []
        proposal = midi.assign(mapping,key,value,lambda title,detail: warnings.append((title,detail)) or True)
        if warnings:
            self.confirm(warnings[0][0], 'Swap CCs', partial(update,proposal), warnings[0][1])
        else:
            update(proposal)

    def device(self, key, title, value, apply, adding=False):
        from sampi_config import device_names
        found = []
        def select(name):
            self.back()
            apply(name)
        def rows():
            if not adding:
                label = 'Clock off' if key == 'clock_output' else 'Use default'
                yield Item(label,partial(select,''))
            yield Item('Type name or ID', lambda: self.text(title,value,select))
            if self.job:
                yield Item('Scanning...',lambda: None)
            for name in found:
                yield Item(name,partial(select,name))
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix='Sampi device list')
        self.job = self.pool.submit(device_names,key),found
        self.push(title, rows, kind='devices')

    def screen(self):
        if self.operation and self.operation[1].done():
            self.finish_startup()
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
        return super().screen()

    def key(self,key):
        if not self.operation:
            return super().key(key)

    def back(self):
        if self.kind == 'devices' and self.job:
            self.job[0].cancel()
            self.job = None
        return super().back()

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
        profile = profiles[name]
        def assign(key,value):
            profile[key] = value
            self.refresh()
        def mappings():
            mapping = profile['mapping'] or self.global_map()
            yield Item('Use global map',partial(assign,'mapping',None))
            def edit_number(k):
                self.number(midi.LABELS[k], schema.FIELDS['midi_'+k].limits, mapping[k],
                            lambda v: self.map_number(mapping,k,v,partial(assign,'mapping')))
            for k in midi.DEFAULTS:
                yield Item(f'{midi.LABELS[k]}  {mapping[k]}',partial(edit_number,k))
        def remove():
            del profiles[name]
            self.back()
        def rows():
            yield Item('Name  '+(profile['alias'] or name),lambda: self.text('Name',profile['alias'],partial(assign,'alias')))
            yield Item('Role  '+profile['role'],lambda: self.choices('Role',controller_setup.ROLES,profile['role'],partial(assign,'role')))
            yield Item('Channel  '+str(profile['channel'] or 'All'), lambda: self.number('Channel (0 all)',(0,16),profile['channel'],partial(assign,'channel')))
            yield Item('Map  '+('Custom' if profile['mapping'] else 'Global'),partial(self.push,'Assignments',mappings))
            yield Item('Remove profile',lambda: self.confirm('Remove profile?', 'Remove', remove))
        self.push(name,rows)

    def pads(self):
        yield Item('Add numpad', lambda: self.device('keypad_device','Numpad','',self.add_pad,True))
        for pad in self.values['extra_pads']:
            yield Item(pad['name'] or pad['path'],partial(self.pad,pad))

    def add_pad(self, path):
        pads = self.values['extra_pads']
        pad = controllers.profile(path)
        controllers.validate(self.values['keypad_device'], [*pads,pad])
        pads.append(pad)
        self.pad(pad)

    def pad(self,pad):
        def set_key(key,value):
            if value == 'Use main map':
                pad['keys'].pop(key,None)
            else:
                pad['keys'][key] = value
            self.refresh()
        def mappings():
            for key in calculator.DEFAULTS:
                name = calculator.LABELS.get(key,key)
                value = pad['keys'].get(key,'Use main map')
                yield Item(name+'  '+value,partial(self.choices,name,('Use main map',*calculator.ACTIONS),
                                                   value,partial(set_key,key)))
        def assign(key,value):
            pad[key] = value
            self.refresh()
        def remove():
            self.values['extra_pads'].remove(pad)
            self.back()
        def rows():
            yield Item('Name  '+show(pad['name']),lambda: self.text('Name',pad['name'],partial(assign,'name')))
            for name in ('enabled','isolated','independent'):
                yield Item(name.title()+'  '+show(pad[name]),partial(self.choices,name.title(),(False,True),
                                                                    pad[name],partial(assign,name)))
            yield Item('Key mappings',partial(self.push,'Key mappings',mappings))
            yield Item('Remove numpad',lambda: self.confirm('Remove numpad?', 'Remove', remove))
        self.push(pad['path'],rows)

    def leave(self):
        if not self.changes:
            return ''
        self.ask_exit()

    def ask_exit(self):
        if self.kind != 'exit':
            self.push('Unsaved changes',lambda: [
                Item('Keep editing',self.back),
                Item('Review & save',self.review),
                Item('Discard & exit',lambda: '')],kind='exit')

    def revert(self):
        self.values = deepcopy(self.original)
        self.refresh()

    def review(self):
        changes = self.changes
        if not changes:
            self.message('All settings','No changes.')
            return
        def rows():
            yield Item('Save changes',self.verify,'Review below')
            for k in changes:
                if k in schema.INPUT_KEYS:
                    continue
                title = schema.FIELDS[k].title
                if k in ('midi_devices','extra_pads'):
                    detail = 'Device settings changed'
                else:
                    detail = show(self.original[k])+' -> '+show(self.values[k])
                yield Item(title+'  '+detail, partial(self.message,title,detail),detail)
            if set(changes).intersection(schema.INPUT_KEYS):
                detail = schema.input_mode(self.original)+' -> '+schema.input_mode(self.values)
                yield Item('Input  '+detail,partial(self.message,'Input mode',detail))
        self.push('Review changes',rows)

    def verify(self):
        changes = self.changes
        draft = draft_settings(self.saved,changes,self.values)
        from sampi_config import conflicts
        if problem := conflicts(draft):
            raise ValueError(problem)
        bank = self.panel.b
        dirty = not bank.readonly and bank.version != bank.saved_version
        def ask():
            if self.runtime.needs_restart(changes,draft):
                self.confirm('Stop playback?', 'Save bank + restart' if dirty else 'Save + restart',
                             partial(self.save,dirty),'Applies on relaunch')
            else:
                self.confirm('Apply live?', 'Save & apply',partial(self.save,False))
        if 'bluetooth_enabled' in changes:
            self.confirm('All Bluetooth', 'Enable radio' if draft['bluetooth_enabled'] else 'Disconnect all',
                         ask,'Affects the whole Pi')
        else:
            ask()

    def save(self,allow_bank_save):
        if prefs.read_all() != self.saved:
            raise ValueError('Settings changed elsewhere. Reopen All settings.')
        request = persist(self.runtime, self.saved, self.original, self.values, self.changes,
                          lambda dirty: not dirty or allow_bank_save, write)
        if request:
            self.panel.restart_request = request
            return 'Restarting'
        return 'Settings saved'
