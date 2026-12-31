"""Small-screen actions shared by the HAT, terminal and MIDI navigation."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import subprocess
import time
import wave
import zipfile

import numpy as np

import bluetooth_audio as bt
import sound_layers as layers
import pad_layout
import preferences
import rgb_matrix
import samples
import storage
import project_settings
import sequence_controls as sq
from sequence_notes import PAGE, LENGTHS
from ui_errors import ERRORS, explain

TOOLS = {'edit_history': 'Edit history', 'mute_groups': 'Mute groups', 'usb_files': 'USB samples', 'library': 'Sample files', 'browse': 'Project files', 'new_bank': 'New project', 'slices': 'Slice to pads',
         'steps': 'Edit steps', 'devices': 'Devices', 'bt_live': 'Live connections', 'power': 'Battery & power', 'style': 'Pad appearance',
         'open_project': 'Open project', 'project_templates': 'Templates', 'export_project': 'Export ZIP',
         'import_usb': 'Import USB WAVs'}

PREVIEW_DELAY = .08


def bank_preview(path, rate, *, pad_ab=False):
    """Audition up to two seconds of the first occupied slot without switching."""
    with zipfile.ZipFile(path) as archive:
        for filename in storage.archive_sounds(archive, include_b=pad_ab):
            try:
                with archive.open(filename) as stream, wave.open(stream, 'rb') as wav:
                    if not wav.getnframes():
                        continue
                    if wav.getparams()[:3] != (1, 2, rate):
                        raise ValueError('Different project format')
                    return np.frombuffer(wav.readframes(rate*2), dtype='<i2')
            except KeyError as exc:
                raise ValueError('Invalid project') from exc
    raise ValueError('Empty project')


def split(bank, source, count, first, version):
    """Split the trimmed region as a single undoable edit."""
    with bank.lock:
        if bank.readonly or bank.recording or bank.version != version:
            raise ValueError('Project busy or changed')
        if not (2 <= count < bank.slot_count and 0 <= first <= bank.slot_count-count):
            raise ValueError('Invalid pad range')
        first += layers.row_start(source)
        targets = range(first, first+count)
        if source in targets or any(bank.lengths[i] or bank.pads[i].locked for i in targets):
            raise ValueError('Need empty unlocked pads')
        a,z = bank.bounds(source)
        if z-a < count:
            raise ValueError('Sample too short')
        parts = np.array_split(bank.audio[source,a:z], count)
        bank.remember_edit([samples.snapshot(bank,i) for i in targets])
        for n,(i,data) in enumerate(zip(targets,parts),1):
            pad = replace(bank.default_pad, name=f'{bank.pads[source].name[:26] or "Slice"} {n:02}')
            samples.put(bank,i,data,pad,bank.levels[source])
        bank.version += 1


def device_action(action, address):
    if action == 'Reconnect audio':
        bt.request_audio_profile(address)
        return 'Audio connected'
    if action == 'Disconnect':
        bt.query('bluetoothctl','disconnect',address)
        return 'Disconnected'
    if action != 'Forget':
        raise ValueError('Unknown action')
    result = bt.query('bluetoothctl','remove',address)
    if 'Failed' in result or 'not available' in result:
        raise RuntimeError(result)
    path = bt.reconnect_path()
    if path.exists() and path.read_text().strip().lower() == address.lower():
        path.unlink()
    return 'Device forgotten'


# Keep the transport at the end so two Up presses from step 1 still reach it.
STEP_CONTROLS = ('tempo', 'click', 'sync', 'overdub')
LENGTH_ROW = PAGE + len(STEP_CONTROLS)
PAGE_ROW = LENGTH_ROW + 1
LOCKS_ROW = PAGE_ROW + 1
SONG_ROW = LOCKS_ROW + 1
REDO_ROW = SONG_ROW + 1
UNDO_ROW = REDO_ROW + 1
PAD_ROW = UNDO_ROW + 1
PATTERN_ROW = PAD_ROW + 1
TRANSPORT_ROW = PATTERN_ROW + 1


class Tools:
    def __init__(self, bank, kind):
        self.b = bank
        self.slot = bank.edit_slot if kind in ('slices','library','usb_files') else bank.control_slot
        self.stack = []
        self.index = 0
        self.job = self.pool = None
        self.preview = self.wav = self.library = None
        self.highlight = self.preview_job = self.preview_token = None
        self.preview_error = ''
        self.direct = self.copied = False
        self.field = None
        self.kind = kind
        self.version = bank.version
        self.project = bank.project
        self.part = 0
        self.step = 0
        if kind == 'steps':
            self.focus_cursor()
        self.count = 2
        start = layers.row_start(self.slot)
        self.first = next((i-start for i in range(start, start+bank.slot_count-1) if not any(bank.lengths[i:i+2])
                           and not any(p.locked for p in bank.pads[i:i+2])),0)
        if kind == 'slices' and not bank.lengths[self.slot]:
            raise ValueError('Select a loaded pad')
        if kind == 'new_bank':
            self.prepare_new()
        if kind in ('browse', 'open_project'):
            if not self.project:
                raise ValueError('No project folder')
            self.files = sorted((p for p in Path(self.project).parent.glob('*.zip')
                                 if p.is_file() and not p.is_symlink()),key=lambda p:p.name.casefold())
        self.job_title = 'USB samples' if kind == 'usb_files' else 'Bluetooth'
        if kind == 'project_templates':
            self.templates = storage.templates(self.project)
            self.kind = 'templates'
        if kind == 'export_project':
            self.kind = 'confirm'
            self.question, self.execute = 'Export ZIP copy?', self.copy_bank
        if kind == 'import_usb':
            self.scan_drives()
        if kind == 'usb_files':
            from usb_bank import loose_samples
            self.run(loose_samples)
        if kind == 'library':
            from sample_library import Library
            self.library = Library(bank)
            self.files = self.library.files
            if self.library.cursor is not None:
                self.index = self.library.cursor + 1  # Save is row zero.
        if kind == 'devices':
            self.run(bt.paired_devices)

    def submit(self, fn, *args):
        if not self.pool:
            self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix='Panel tools')
        return self.pool.submit(fn,*args)

    def run(self, fn, *args):
        self.job = self.submit(fn, *args)

    def close(self):
        self.silence()
        if self.pool:
            self.pool.shutdown(wait=False,cancel_futures=True)

    def silence(self):
        self.preview_token = None
        if self.preview_job is not None:
            self.preview_job.cancel()
            self.preview_job = None
        if self.preview is not None:
            self.b.stop_preview(self.preview)
            self.preview = None

    def poll_library(self, now):
        """Only the current highlight can publish audio. Workers just read WAVs."""
        self.library.follow_pad()
        path = None
        if self.kind == 'library' and 1 <= self.index <= len(self.files):
            path = self.files[self.index-1]
        elif self.kind == 'file':
            path = self.path
        if path != self.highlight:
            self.silence()
            self.highlight, self.wav, self.preview_error = path, None, ''
            if path and self.b.sample_preview:
                self.preview_due = now + PREVIEW_DELAY
                self.preview_token = self.b.preview_token()
        if self.preview_token is None or now < self.preview_due:
            return
        if not self.b.sample_preview or self.b.preview_token() != self.preview_token:
            self.silence()
            return
        if self.preview_job is None:
            self.preview_job = self.submit(samples.WavPreview.browse, self.b, path)
        if not self.preview_job.done():
            return
        job, token = self.preview_job, self.preview_token
        self.preview_job = self.preview_token = None
        try:
            wav = job.result()
            if self.b.audition_library(wav.audio, token):
                self.wav, self.preview = wav, wav.audio
        except ERRORS as error:
            self.preview_error = explain(error)

    def focus_cursor(self):
        self.index = self.step = self.b.seq.cursor % PAGE

    def select_row(self, index):
        self.index = index
        if self.kind == 'steps' and index < PAGE:
            # Passing through the other cells on the way to Step settings
            # must leave its target on the last toggled or jumped-to step.
            with self.b.lock:
                self.b.seq.cursor = self.b.seq.page*PAGE + index

    def push(self, kind):
        self.stack.append((self.kind,self.index))
        self.kind,self.index = kind,0

    def prepare_new(self):
        b = self.b
        with b.lock:
            project_settings.observe(b)
            if b.readonly or not self.project:
                raise ValueError('Choose a writable project first')
            if b.recording or any(b.pending_take):
                raise ValueError('Finish recording first')
            self.discard_version = b.version if b.version != b.saved_version else None
        self.new_path = storage.new_bank_path(self.project)

    def scan_drives(self):
        import usb_bank
        self.prepare_new()
        if self.discard_version is not None:
            raise ValueError('Save project before importing')
        self.job_title = 'USB drives'
        if self.kind == 'browse':
            self.push('usb_projects')
        else:
            self.kind = 'usb_projects'
        self.run(usb_bank.volumes, False)

    def rows(self):
        if self.library:
            self.slot = self.b.edit_slot
        b,i = self.b,self.slot
        k = self.kind
        if k == 'power':
            import textwrap
            from power_monitor import lines
            rows = [part for row in lines(b) for part in textwrap.wrap(row,16)]
            self.index = min(self.index, len(rows))
            return 'Power', rows
        if k == 'bt_live':
            import textwrap
            from bluetooth_dashboard import dashboard
            rows = [part for row in dashboard.read(b) for part in textwrap.wrap(row, 16)]
            self.index = min(self.index, len(rows))
            return 'Bluetooth', rows
        if k == 'devices':
            return 'Paired devices', [f'{addr[-5:]} {name}' for addr,name in self.devices.items()] or ['No paired devices']
        if k == 'device':
            return self.address[-8:], ['Reconnect audio','Disconnect','Forget']
        if k == 'confirm':
            return self.question, ['Cancel', 'Confirm']
        if k == 'edit_history':
            rows = b.history_rows()
            self.index = min(self.index, len(rows))
            return 'Edit history', rows
        if k == 'mute_groups':
            return 'Mute groups', [*(f'{n} {label}' for n, label in enumerate(b.mute_labels(), 1)),
                                   *(f'Store group {n}' for n in range(1, 5)), 'Clear mute/solo']
        if k == 'bank_changes':
            return 'Unsaved project', ['Cancel', 'Save and open', 'Discard and open']
        if k == 'usb_files':
            return f'USB > pad {layers.label(i)}', [f'{p.stem} / {p.parent.name}' for p in self.files]
        if k == 'browse':
            return 'Project files', ['Save project', 'New project', *(p.stem for p in self.files),
                                  'Copy current', 'Templates', 'Import USB WAVs']
        if k == 'open_project':
            return 'Open project', [p.stem for p in self.files]
        if k == 'usb_projects':
            return 'Import USB WAVs', [str(drive) for drive in self.drives]
        if k == 'new_bank':
            title = 'Create ' + self.new_path.stem + '?'
            if self.discard_version is not None:
                return title, ['Cancel', 'Save and open', 'Discard and open']
            return title, ['Cancel', 'Create and open']
        if k == 'templates':
            return 'Templates', ['Save template', *(p.stem for p in self.templates)]
        if k == 'library':
            group = self.library.filters[self.library.index]
            return f'Pad {layers.label(i)}  {group}', [
                f'Save pad {layers.label(i)} WAV', *self.library.labels, 'Filter files']
        if k == 'filters':
            return 'Show samples', self.library.filters
        if k == 'file':
            rows = ['Preview', 'Load project' if self.is_bank else f'Load to pad {layers.label(i)}']
            if self.library:
                rows.append('Remove favorite' if self.library.starred(self.path) else 'Add favorite')
                rows.append('Copy sound')
            return (f'Pad {layers.label(i)}  {self.path.stem}' if self.library else self.path.stem), rows
        if k == 'steps':
            q = b.seq
            with b.lock:
                base = q.page*PAGE
                bar = q.bars[q.edit][base:base+PAGE]
                page = f'{q.page+1}/{q.length//PAGE}'
                def hit_label(j, row):
                    count = len(q.notes.get((q.edit, j, i), ()))
                    hit = row.get(i)
                    if not hit:
                        return '---'
                    if hit.ratchets > 1 or hit.chance < 100:
                        return f'{hit.chance}% x{hit.ratchets}'
                    return f'{count} notes' if count > 1 else 'HIT'
                return f'P{q.edit+1} Pad {layers.label(i)} {page}', [
                    f'{j+1:02}  {hit_label(j, row)}'+
                    ('  >' if q.running and q.pattern==q.edit and q.step==j else '')
                    for j,row in enumerate(bar, base)] + [
                    f'{b.panel.title(key)}  {b.panel.value(key)}' for key in STEP_CONTROLS
                ] + [f'Length  {q.length} steps', f'Page  {page}',
                     f'Step settings {base+self.step+1:02}', 'Song arranger', 'Sequencer redo', 'Sequencer undo',
                     f'Pad {layers.label(i)}', f'Pattern {q.edit+1}', 'Stop' if q.running else 'Start']
        if k == 'slices':
            return f'Slice pad {layers.label(i)}', [f'Slices   {self.count}',f'First pad  {self.first+1:02}',
                    f'Listen {self.part+1:02} / {self.count:02}',
                    f'Write {self.first+1:02}-{self.first+self.count:02}']
        name = next((n for n,c in rgb_matrix.COLORS.items() if c==b.pad_colors.get(f'pad_{i+1}')),'Default')
        first = b.pad_origin
        if b.pad_layout == pad_layout.PIANO:
            first = 'Pad 1 note ' + preferences.FIELDS['piano_start'].label(b.piano_start)
        return 'Pad appearance', [f'Layout {b.pad_layout}', first, f'Pad {layers.label(i)} {name}', 'Save defaults']

    def layout_key(self):
        if self.field == 0:
            return 'pad_layout'
        return 'piano_start' if self.b.pad_layout == pad_layout.PIANO else 'pad_origin'

    def screen(self):
        if self.library:
            self.poll_library(time.monotonic())
        if self.job:
            if not self.job.done():
                return self.job_title,('Working...',),0,'A Back'
            future,self.job = self.job,None
            try:
                result = future.result()
            except ERRORS + (subprocess.SubprocessError,) as exc:
                result = explain(exc)
            if self.kind == 'usb_projects':
                if isinstance(result, list) and result:
                    self.drives = result
                elif self.stack:
                    self.kind, self.index = self.stack.pop()
                    self.b.panel.notice(result or 'No mounted USB drive')
                else:
                    self.kind, self.result = 'result', result or 'No mounted USB drive'
                return self.screen()
            if self.kind == 'usb_files' and isinstance(result, list):
                if result:
                    self.files = result
                    return self.screen()
                result = 'No WAVs on mounted USB drives'
            if isinstance(result,dict):
                self.devices = result
            else:
                self.index = 0
                self.result = result
                self.kind = 'result'
        if self.kind == 'result':
            import textwrap
            lines = textwrap.wrap(self.result,16) or ['Failed']
            return self.job_title,tuple(lines)+('Back',),self.index,'A Back'
        title,rows = self.rows()
        hint = 'X/Y adjust  B OK' if self.field is not None else 'B Toggle' if self.kind=='steps' and self.index<PAGE else 'A Back  B Open'
        if self.kind == 'browse' and self.index == len(self.files)+2:
            hint = 'B Export ZIP to project folder'
        elif self.kind == 'open_project' and not self.files:
            hint = 'No projects saved here'
        elif self.kind == 'usb_projects':
            hint = 'B Import 16 or 19 numbered WAVs'
        if self.library and self.kind in ('library','file'):
            hint = 'Play exits  Paste loads'
            if self.preview_error:
                title, hint = 'Preview failed', self.preview_error
        return title,tuple(rows)+('Back',),self.index,hint

    def ask(self,question,fn):
        self.question,self.execute = question,fn
        self.push('confirm')

    def knob(self, raw):
        """Move the highlight without executing the highlighted action."""
        if self.job:
            return
        if self.field is None:
            # Do not publish a completed audition for the previous knob position.
            if self.library:
                count = len(self.rows()[1])
            else:
                count = PAGE if self.kind == 'steps' else len(self.screen()[1])-1
            self.select_row(min(count-1, raw*count//128))
            return
        if self.kind == 'steps':
            if self.field < LENGTH_ROW:
                self.b.panel.edit_knob(STEP_CONTROLS[self.field-PAGE], raw)
                return
            q = self.b.seq
            if self.field == LENGTH_ROW:
                current, count = LENGTHS.index(q.length), len(LENGTHS)
            elif self.field == PAGE_ROW:
                current, count = q.page, q.length//PAGE
            else:
                current, count = (self.slot,self.b.slot_count) if self.field == PAD_ROW else (q.edit,4)
        elif self.kind == 'slices':
            current, count = ((self.count-2,self.b.slot_count-2), (self.first,self.b.slot_count+1-self.count),
                              (self.part,self.count))[self.field]
        elif self.field == 2:
            colors = (None,*rgb_matrix.COLORS.values())
            current = colors.index(self.b.pad_colors.get(f'pad_{self.slot+1}'))
            count = len(colors)
        else:
            key = self.layout_key()
            choices = preferences.FIELDS[key].choices
            current = choices.index(getattr(self.b, key))
            count = len(choices)
        delta = raw*count//128-current
        if delta:
            self.adjust(delta)

    def adjust(self,d):
        b,i = self.b,self.slot
        if self.kind=='steps':
            if self.field < LENGTH_ROW:
                b.panel.adjust(STEP_CONTROLS[self.field-PAGE], d)
                return
            with b.lock:
                if self.field == LENGTH_ROW:
                    index = min(len(LENGTHS)-1, max(0, LENGTHS.index(b.seq.length)+d))
                    b.seq.set_length(b, LENGTHS[index])
                elif self.field == PAGE_ROW:
                    b.seq.page += d
                elif self.field == PAD_ROW:
                    self.slot = (self.slot+d)%b.slot_count
                elif not b.readonly:
                    b.seq.edit = (b.seq.edit+d)%4
                    self.step = b.seq.cursor % PAGE
                    b.version += 1
            return
        if self.kind == 'slices':
            if self.field == 0:
                self.count = max(2,min(b.slot_count-1,self.count+d))
                self.part = 0
            elif self.field == 2:
                self.part = (self.part+d)%self.count
                self.listen()
            else:
                self.first = max(0,self.first+d)
            self.first = min(b.slot_count-self.count,self.first)
            return
        key = f'color_pad_{i+1}' if self.field == 2 else self.layout_key()
        with b.lock:
            if self.field==2:
                names = ('Default',*rgb_matrix.COLORS)
                colors = b.pad_colors.copy()
                old = next((n for n,c in rgb_matrix.COLORS.items() if c==colors.get(key[6:])),'Default')
                value = names[(names.index(old)+d)%len(names)]
                if value=='Default':
                    colors.pop(key[6:],None)
                else:
                    colors[key[6:]] = rgb_matrix.COLORS[value]
                b.pad_colors = colors
            else:
                choices = preferences.FIELDS[key].choices
                value = choices[(choices.index(getattr(b,key))+d)%len(choices)]
                if key == 'pad_layout' and pad_layout.should_reset_origin(b.pad_layout, value):
                    b.pad_origin = 'Bottom left'
                setattr(b,key,value)


    def listen(self):
        b,i = self.b,self.slot
        with b.lock:
            a,z = b.bounds(i)
            if b.recording or b.version != self.version or z-a < self.count:
                raise ValueError('Sample changed or too short')
            segment = np.array_split(b.audio[i,a:z],self.count)[self.part]
            self.preview = segment.copy()
            b.start_preview(self.preview)

    def key(self,key):
        """Return a notice when the tool should close. None keeps it open."""
        if self.library:
            self.slot = self.b.edit_slot
        b,i,k,j = self.b,self.slot,self.kind,self.index
        if k == 'usb_projects' and self.job and key == 'A':
            self.job.cancel()
            self.job = None
            if not self.stack:
                return ''
            self.kind, self.index = self.stack.pop()
            return
        if self.job or k=='result':
            if k=='result' and key in 'XY':
                self.index = (j+(1 if key=='Y' else -1))%len(self.screen()[1])
            return '' if key=='A' or (k=='result' and key=='B' and j==len(self.screen()[1])-1) else None
        if k in ('bt_live','power') and key == 'B':
            return ''
        if k not in ('style','devices','device','bt_live') and b.project != self.project:
            return 'Project changed'
        if self.field is not None:
            if key in 'AB':
                self.silence()
                self.field = None
            else:
                self.adjust(1 if key=='X' else -1)
            return
        if key=='A' or (key=='B' and j==len(self.rows()[1])):
            self.silence()
            if k == 'file' and not self.library:
                self.wav = None
            if not self.stack:
                return ''
            self.kind,self.index = self.stack.pop()
            return
        if key in 'XY':
            self.select_row((j+(1 if key=='Y' else -1))%(len(self.rows()[1])+1))
            return
        if k=='confirm':
            if not j:
                return self.key('A')
            return self.execute()
        if k == 'new_bank':
            if not j:
                return self.key('A')
            if j == 1 and self.discard_version is not None:
                self.save_bank()
            storage.switch(b, b.sample_rate, self.new_path, create=True, expected=self.project,
                           discard_version=self.discard_version if j == 2 else None)
            from runtime_config import defer_restart
            defer_restart(b)
            return 'Opened ' + self.new_path.name
        if k == 'bank_changes':
            if not j:
                return self.key('A')
            if j == 1:
                self.save_bank()
                return self.load()
            return self.load(discard_version=self.discard_version)

        if k == 'edit_history':
            if j < 2:
                b.panel.notice(b.latest_edit(bool(j)))
            return
        if k == 'mute_groups':
            if j < 4:
                return b.mute_group(j)
            if j < 8:
                self.ask(f'Store group {j-3}?', lambda: b.mute_group(j-4, store=True))
            else:
                with b.lock:
                    b.mute.clear()
                    b.solo.clear()
                return 'Mute/solo clear'
        elif k=='devices' and self.devices:
            self.address = tuple(self.devices)[j]
            self.push('device')
        elif k=='device':
            action = self.rows()[1][j]
            if j:
                self.ask(action+' '+self.address[-5:],lambda:self.run(device_action,action,self.address))
            else:
                self.run(device_action,action,self.address)
        elif k=='steps':
            with b.lock:
                if j == TRANSPORT_ROW:
                    sq.perform(b, sq.PLAY)
                    return
                if j in (LOCKS_ROW, SONG_ROW):
                    from sequence_pages import Step, Song
                    b.panel.open_tool(Song(b) if j == SONG_ROW else Step(b, i, b.seq.page*PAGE+self.step))
                    return
                if j == REDO_ROW:
                    b.panel.notice(b.seq.redo(b))
                    return
                if j == UNDO_ROW:
                    b.panel.notice(sq.perform(b, sq.UNDO))
                    return
                if PAGE <= j <= PAD_ROW:
                    if j == LENGTH_ROW and b.readonly:
                        raise ValueError('Read-only project')
                    self.field = j
                    return
                if b.readonly or b.project != self.project:
                    raise ValueError('Read only or project changed')
                if j == PATTERN_ROW:
                    self.field = j
                    return
                self.select_row(j)
                self.step = j
                b.seq.toggle_hit(b, b.seq.page*PAGE + j, i)
        elif k=='style':
            if j<3:
                self.field = j
            else:
                old = preferences.read_all()
                changes = dict(pad_layout=b.pad_layout, pad_origin=b.pad_origin, piano_start=b.piano_start)
                names = {code:name for name,code in rgb_matrix.COLORS.items()}
                for n in range(1,b.slot_count+1):
                    changes[f'color_pad_{n}'] = names.get(b.pad_colors.get(f'pad_{n}'),'Default')
                preferences.save(dict(old,**changes),old)
                return 'Appearance saved'
        elif k=='slices':
            if j<3:
                if j==2:
                    self.listen()
                self.field = j
            else:
                split(b,i,self.count,self.first,self.version)
                return 'Slices created'
        elif k == 'usb_files':
            self.wav = None
            self.is_bank = False
            self.path = self.files[j]
            self.push('file')
        elif k == 'browse' and j == 1:
            self.prepare_new()
            self.push('new_bank')
        elif k == 'browse' and j == len(self.files)+2:
            self.ask('Copy current?', self.copy_bank)
        elif k == 'browse' and j == len(self.files)+3:
            self.templates = storage.templates(self.project)
            self.push('templates')
        elif k == 'browse' and j == len(self.files)+4:
            self.scan_drives()
        elif k == 'usb_projects':
            self.ask('Open ' + self.new_path.stem + '?', lambda: self.import_usb(self.drives[j]))
        elif k == 'templates':
            if not j:
                self.ask('Save template?', lambda: self.copy_bank(template=True))
            else:
                source = self.templates[j-1]
                self.ask('New from ' + source.stem + '?', lambda: self.copy_bank(source=source))
        elif k == 'filters':
            self.library.select(j)
            self.files = self.library.files
            self.kind, _ = self.stack.pop()
            self.index = 1 if self.files else 0
        elif k in ('library','browse','open_project'):
            if k == 'library' and j == len(self.files)+1:
                self.push('filters')
                self.index = self.library.index
            elif not j and k != 'open_project':
                if k=='browse':
                    self.ask('Save project?',self.save_bank)
                else:
                    path = samples.save_sample(b, i, time.strftime(f'Pad-{layers.label(i)}-%Y%m%d-%H%M%S'),
                                               category=self.library.category)
                    return path.name
            else:
                self.is_bank = k != 'library'
                self.path = self.files[j - {'browse': 2, 'open_project': 0, 'library': 1}[k]]
                if self.wav is not None and self.wav.path != self.path:
                    self.wav = None
                self.push('file')
        elif k=='file':
            if j == 1 and self.library:
                return self.paste_sound()
            if j == 3 and self.library:
                return self.copy_sound()
            if j == 2 and self.library:
                self.library.toggle(self.path)
                self.files = self.library.files
                self.stack[-1] = ('library', min(len(self.files), self.stack[-1][1]))
            elif j:
                self.silence()
                if self.is_bank:
                    project_settings.observe(b)
                if self.is_bank and b.version != b.saved_version:
                    with b.lock:
                        if b.recording or any(b.pending_take):
                            raise ValueError('Finish recording first')
                        self.discard_version = b.version
                    self.push('bank_changes')
                else:
                    self.ask('Load project?' if self.is_bank else f'Replace pad {layers.label(i)}?',self.load)
            else:
                if self.is_bank:
                    self.preview = bank_preview(self.path, b.sample_rate, pad_ab=b.pad_ab)
                elif self.library:
                    # Explicit replay also works when auto-preview is off.
                    self.silence()
                    self.highlight = self.path
                    self.wav = self.wav or samples.WavPreview.browse(b, self.path)
                    b.audition_library(self.wav.audio)
                    self.preview, self.preview_error = self.wav.audio, ''
                    return
                else:
                    if self.wav is None:
                        self.wav = samples.WavPreview.read(b, self.path)
                    self.preview = self.wav.audio
                b.start_preview(self.preview)

    def highlighted_wav(self):
        if self.kind == 'file' and self.library:
            path = self.path
        elif self.kind == 'library' and 1 <= self.index <= len(self.files):
            path = self.files[self.index-1]
        else:
            raise ValueError('Choose a WAV first')
        if self.wav is not None and self.wav.path == path:
            return self.wav
        return samples.WavPreview.read(self.b, path)

    def paste_sound(self):
        slot = self.b.edit_slot
        message = self.library.load(slot, self.highlighted_wav())
        self.silence()
        return message

    def copy_sound(self):
        message = self.library.copy(self.highlighted_wav())
        self.silence()
        self.copied = True
        return message

    def import_usb(self, drive):
        import usb_bank
        project_settings.observe(self.b)
        usb_bank.import_bank(self.b, self.b.sample_rate, drive, self.new_path)
        return 'Opened ' + self.new_path.name

    def copy_bank(self, **options):
        def write():
            path = storage.copy_bank(self.b, self.b.sample_rate, self.project, **options)
            return 'Created ' + path.name + '. Current project stays open.'
        self.job_title = 'Templates' if 'template' in options or 'source' in options else 'Copy project'
        self.run(write)

    def save_bank(self):
        if self.b.readonly or self.b.recording or self.b.project != self.project:
            raise ValueError('Project busy or changed')
        storage.save_current(self.b,self.b.sample_rate,self.project)
        return 'Project saved'

    def load(self, discard_version=None):
        if self.b.project != self.project:
            raise ValueError('Project changed')
        if self.is_bank:
            storage.switch(self.b,self.b.sample_rate,self.path, discard_version=discard_version)
            return 'Project loaded'
        samples.edit(self.b, self.slot, 'import', self.wav or self.path, expected_version=self.version)
        return 'Sample loaded'
