"""Terminal sample, effects and bank menus."""
import curses
import textwrap
from dataclasses import replace
from pathlib import Path
import wave
import zipfile

from effects import FX
import samples
import storage


ENTER = (10, 13, curses.KEY_ENTER)
CANCEL = (27, ord('q'), ord('Q'))
from ui_errors import ERRORS, explain


NAV = (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_HOME, curses.KEY_END,
       curses.KEY_PPAGE, curses.KEY_NPAGE)


def navigate(win, code, index, size):
    if code in (curses.KEY_UP, curses.KEY_DOWN):
        return (index + (1 if code == curses.KEY_DOWN else -1)) % size
    if code in (curses.KEY_HOME, curses.KEY_END):
        return 0 if code == curses.KEY_HOME else size - 1
    step = max(1, win.getmaxyx()[0] - 6)
    return max(0, min(size - 1, index + (step if code == curses.KEY_NPAGE else -step)))


def shorten(text, width):
    if width <= 0:
        return ''
    if len(text) <= width:
        return text
    if width < 7:
        return text[:width]
    tail = width // 3
    return text[:width-tail-3] + '...' + text[-tail:]


def columns(win, label, value):
    width = max(1, win.getmaxyx()[1] - 4)
    if not value:
        return shorten(label, width)
    left = min(28, max(width // 2, width - len(value) - 2))
    return shorten(label, left).ljust(left) + '  ' + shorten(value, width-left-2)


def screen(win, title, rows, selected=0, message='', *, footer=None, text_entry=False, dim=()):
    from pad_navigation import Window
    if isinstance(win, Window) and win.router.owner:
        guide = win.router.guide(title, rows, selected, text_entry)
        if not text_entry and win.router.last_key:
            title = win.router.last_key + '  |  ' + title
        footer = guide + '  ' + (footer or '')
    import terminal_style as style
    height, width = win.getmaxyx()
    style.background(win,style.current)
    win.erase()
    width = max(0, width-1)

    def line(y, text, attr=0):
        if 0 <= y < height and width:
            try:
                win.addnstr(y, 0, text, width, attr)
            except curses.error:
                pass  # Terminal resized between measuring and drawing.

    if height < 4 or width < 12:
        line(0, 'Enlarge terminal')
        win.refresh()
        return
    counter = f'{selected+1}/{len(rows)}' if len(rows) > 1 else ''
    header = shorten(title, width-len(counter)-1)
    line(0, header.ljust(width-len(counter)) + counter, curses.A_BOLD | style.menu('header'))
    hints = textwrap.wrap(message, width)[:2 if height >= 8 else 1]
    top = 2 if height >= 12 else 1
    visible = max(1, height-top-len(hints)-1)
    start = min(max(0, len(rows)-visible), max(0, selected-visible//2))
    for i, row in enumerate(rows[start:start+visible], start):
        active = i == selected
        prefix = '' if text_entry else ('> ' if active else '  ')
        text = prefix + shorten(row, width-len(prefix))
        line(top+i-start, text.ljust(width) if active else text,
             (style.menu('focus',curses.A_REVERSE) | curses.A_BOLD) if active else
             style.menu('muted',curses.A_DIM) if i in dim else style.menu('warn') if row.startswith('*') else 0)
    for n, hint in enumerate(hints):
        line(height-1-len(hints)+n, hint, style.menu('section'))
    if footer is None:
        footer = 'Enter select   Esc back   Up/Down move   PgUp/PgDn jump'
    shortcuts = []
    for shortcut in footer.split('  '):
        candidate = shortcuts + [shortcut.strip()]
        if len('  '.join(candidate)) <= width:
            shortcuts = candidate
    line(height-1, '  '.join(shortcuts).ljust(width), curses.A_BOLD | style.menu('footer'))
    win.refresh()


class BackRow:
    """Extra menu choice that never becomes an index into application data."""
    def __init__(self):
        self.selected = False

    def draw(self, win, title, rows, selected=0, message='', **kwargs):
        if self.selected:
            selected, message = len(rows), 'Enter returns to the previous screen.'
        screen(win, title, [*rows, 'Back'], selected, message, **kwargs)

    def handle(self, code, index, size):
        if self.selected:
            if code == -1:
                return None
            self.selected = False
            if code in ENTER or code in (curses.KEY_LEFT, curses.KEY_RIGHT):
                return 27
            if code in (curses.KEY_UP, curses.KEY_DOWN):
                return curses.KEY_END if code == curses.KEY_UP else curses.KEY_HOME
            if code in CANCEL or code in NAV or code == 9:
                return code
            self.selected = True
            return None
        if ((code == curses.KEY_UP and index == 0) or
                (code == curses.KEY_DOWN and index == size-1)):
            self.selected = True
            return None
        return code


def menu_key(win, title, rows, selected=0, message='', *, read=None, browse=False, **kwargs):
    """Read one menu command, keeping Back outside the caller's row model."""
    back = BackRow()
    while True:
        back.draw(win, title, rows, selected, message, **kwargs)
        code = read(win) if read else win.getch()
        while code == -1:
            code = read(win) if read else win.getch()
        # Only pure navigation pages opt in. Right must never confirm a
        # destructive choice or take over a slider/text cursor.
        if browse:
            code = {curses.KEY_LEFT: 27, curses.KEY_RIGHT: 10}.get(code, code)
        result = back.handle(code, selected, len(rows))
        if result is not None:
            return result


def prompt(win, label, initial='', hint=''):
    value = str(initial)
    pos = len(value)
    back = False
    while True:
        width = max(1, win.getmaxyx()[1]-5)
        start = max(0, pos-width+1)
        shown = value[:pos] + '|' + value[pos:]
        screen(win, label, ['> ' + shown[start:start+width], 'Back'], int(back),
               message=hint or 'Left/Right move cursor   Backspace delete',
               footer='Enter apply   Esc cancel   Ctrl+U clear', text_entry=True)
        from pad_navigation import Window
        if isinstance(win, Window):
            win.typing = True
        try:
            code = win.getch()
        finally:
            if isinstance(win, Window):
                win.typing = False
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            back = not back
            continue
        if code == 27 or (back and code in ENTER):
            return None
        if back:
            continue
        if code in ENTER:
            return value.strip()
        if code in (8, 127, curses.KEY_BACKSPACE) and pos:
            value = value[:pos-1] + value[pos:]
            pos -= 1
        elif code == curses.KEY_DC:
            value = value[:pos] + value[pos+1:]
        elif code == 21:
            value, pos = '', 0
        elif code == curses.KEY_LEFT:
            pos = max(0, pos-1)
        elif code == curses.KEY_RIGHT:
            pos = min(len(value), pos+1)
        elif code == curses.KEY_HOME:
            pos = 0
        elif code == curses.KEY_END:
            pos = len(value)
        elif 32 <= code < 127 and len(value) < 1024:
            value = value[:pos] + chr(code) + value[pos:]
            pos += 1


def trim(win, bank, i):
    size = bank.lengths[i]
    if not size:
        raise ValueError('Choose a recorded slot')
    def frame(label, default):
        text = prompt(win, label, default, f'0 to {size} frames | or enter seconds, e.g. 0.125s')
        if text is None:
            return None
        if text.endswith('s'):
            seconds = float(text[:-1])
            if not 0 <= seconds <= size / bank.sample_rate:
                raise ValueError('Time outside sample')
            return round(seconds * bank.sample_rate)
        return int(text)
    start = frame('Start frame (included)', 0)
    if start is not None:
        end = frame('End frame (excluded)', size)
        if end is not None:
            samples.edit(bank, i, 'trim', (start, end))


def pick_sample(win, bank):
    try:
        return browse_sample(win, bank)
    finally:
        with bank.lock:
            bank.library_preview = None


def browse_sample(win, bank):
    files = samples.library_files(bank)
    if not files:
        raise ValueError(f'No WAV files in {samples.library_path(bank)}. Save a pad or change the library folder in Sampi Config > Storage.')
    labels = [p.name for p in files]
    index = 0
    previous = None
    while True:
        if index != previous:
            error = ''
            try:
                audio = samples.read_wav(files[index], bank.sample_rate, bank.audio.shape[1])
            except ERRORS as exc:
                audio = None
                error = str(exc)
            with bank.lock:
                bank.library_preview = audio
                bank.library_position = 0
            previous = index
        code = menu_key(win, 'Load sample', labels, index, error or str(samples.library_path(bank)),
               footer='Arrows audition  P replay  Enter load  Esc cancel')
        if code in CANCEL:
            return None
        if code in (ord('p'), ord('P')):
            previous = None
        if code in ENTER:
            return files[index]
        if code in NAV:
            index = navigate(win, code, index, len(files))


def sample_action(win, bank, i, key):
    pad = bank.pads[i]
    if key == 'slices':
        value = prompt(win, 'Slices (4, 8 or 16)', bank.slice_count or 8)
        if value is None:
            return
        count = int(value)
        with bank.lock:
            start, end = bank.bounds(i)
            if count not in (4, 8, 16) or end-start < count or bank.target == i:
                raise ValueError('Choose a finished sample and 4, 8 or 16 slices')
            bank.key_mode(False)
            bank.select_slot(i)
            bank.key_mode(True)
            bank.slice_count = count
        return bank.key_status()
    if key == 'clipboard':
        samples.copy_slot(bank, i)
        return f'Copied slot {i+1}. Select a destination and use E then V.'
    if key == 'save_sample':
        name = prompt(win, 'Save WAV as', pad.name or f'Slot {i+1:02}')
        if name is not None:
            return 'Saved ' + str(samples.save_sample(bank, i, name))
        return
    if key in ('paste', 'paste_audio', 'load_sample'):
        if key != 'load_sample' and bank.clipboard is None:
            raise ValueError('Copy a slot first')
        path = pick_sample(win, bank) if key == 'load_sample' else None
        if key == 'load_sample' and path is None:
            return
        if bank.lengths[i] and prompt(win, f'Replace slot {i+1}? Type yes') != 'yes':
            return 'Cancelled'
        samples.edit(bank, i, 'import' if path else key, path)
        return f'Updated slot {i+1}. U on grid undoes. K saves bank.'
    if key == 'stretch':
        value = prompt(win, 'Duration % (50–200). Replaces audio with stretched trim', 100)
        if value is not None:
            if getattr(bank, 'stretch_job', None) is not None:
                return 'A stretch is pending. Return to the grid for its result.'
            bank.stretch_job = bank.processing.submit(samples.edit, bank, i, key, int(value), bank.version)
            return 'Stretching. Return to the grid for the result.'
    elif key == 'trim':
        trim(win, bank, i)
    elif key in ('copy', 'move'):
        slot = prompt(win, 'Empty destination slot (1–16)')
        if slot is not None:
            samples.edit(bank, i, key, int(slot)-1)
    elif key in ('import', 'export'):
        path = prompt(win, 'WAV path (e.g. ~/Sampi/kick.wav)')
        if path:
            if key == 'export':
                samples.export_wav(bank, i, path)
            else:
                if bank.lengths[i] and prompt(win, 'Replace this take? Type yes') != 'yes':
                    return
                samples.edit(bank, i, key, path)
    else:
        value = getattr(pad, key)
        if key == 'mode':
            modes = ('one-shot', 'gate', 'loop')
            value = modes[(modes.index(value)+1) % len(modes)]
        elif key == 'velocity':
            value = not value
        else:
            value = prompt(win, SAMPLE[key], value)
            if value is None:
                return
            if key != 'name':
                value = int(value)
        samples.edit(bank, i, 'settings', {key: value})


SAMPLE = dict(stretch='Time stretch', random_pitch='Random pitch ± cents (0–100)',
              random_velocity='Random velocity reduction % (0–100)', slices='Play as slices', clipboard='Copy slot to clipboard (C)', paste='Paste slot from clipboard (V)', paste_audio='Paste audio only',
              save_sample='Save sample to library', load_sample='Load sample from library', name='Name', mode='Mode', velocity='MIDI velocity',
              pitch='Slot pitch (-24 to 24)', fine='Slot cents (-100 to 100)',
              transpose='Key Mode semitones (-24 to 24)', cents='Key Mode cents (-100 to 100)',
              choke='Choke group (0 off, 1–16)', crossfade='Loop crossfade ms (0–100)',
              attack='Attack ms (0–5000)',
              release='Release ms (0–5000)', pan='Pan (-100 L to 100 R)', trim='Trim start / end',
              copy='Copy directly to empty slot', move='Move to empty slot', **{'import': 'Import WAV by path', 'export': 'Export WAV by path'})
TABS = {
    'Playback': ('name', 'mode', 'velocity', 'pan', 'choke', 'crossfade'),
    'Envelope': ('attack', 'release'),
    'Pitch': ('pitch', 'fine', 'transpose', 'cents', 'random_pitch', 'random_velocity'),
    'Tools': ('trim','stretch','slices','copy','move','import','export'),
    'Library': ('clipboard','paste','paste_audio','save_sample','load_sample'),
}
MASTER = dict(reverb='Reverb send %', delay='Delay send %', delay_ms='Delay ms (10–2000)',
              feedback='Feedback % (0–90)', highpass='High-pass Hz (0–20000)',
              lowpass='Low-pass Hz (0–20000)', compressor='Compression %',
              limiter='Limiter ceiling %', crusher='Bitcrusher %', saturation='Saturation %', reset='Bypass all effects')


def empty_sample(win, bank, slot, *, from_menu=False):
    """Keep the library and paste paths available on an unrecorded pad."""
    choices = [('Back', None), ('Record a sample', 'record'),
               ('Load from library', 'load_sample'), ('Import WAV', 'import')]
    if bank.clipboard:
        choices.extend([('Paste sample', 'paste'), ('Paste audio only', 'paste_audio')])
    if from_menu:
        choices.append(choices.pop(0))
    index = 0
    title = f'Pad {slot+1:02} / Empty' if from_menu else 'ERROR 404'
    message = 'Record arms the input. Press a pad to start.' if from_menu else f'Pad {slot+1:02} is empty.'
    while not bank.lengths[slot]:
        screen(win, title, [item[0] for item in choices], index,
               message if from_menu else 'SAMPLE NOT FOUND  ' + message,
               footer='Enter select  Esc back  L library' + ('  V paste' if bank.clipboard else ''))
        code = win.getch()
        if code in CANCEL:
            return False
        if code in NAV:
            index = navigate(win, code, index, len(choices))
            continue
        if code in ENTER:
            action = choices[index][1]
            if action is None:
                return False
        elif code in (ord('L'), ord('l')):
            action = 'load_sample'
        elif code in (ord('V'), ord('v')):
            action = 'paste'
        else:
            continue
        if action == 'record':
            with bank.lock:
                if bank.record_button.source is not None:
                    message = 'Finish or cancel the current recording first.'
                    continue
                bank.select_slot(slot)
                message = bank.record_button.press(bank, ('terminal', None), False)
                if bank.record_button.source is not None:
                    return False
            continue
        try:
            sample_action(win, bank, slot, action)
        except ERRORS as exc:
            message = explain(exc)
    return True


def edit_menu(win, controls, master=False):
    bank, i = controls.bank, controls.selected
    if controls.mode == 'trim' and controls.clip.locked is not None:
        i = controls.clip.locked
    index, message = 0, ''
    tab = 0
    while True:
        if not master and not bank.lengths[i] and not empty_sample(win, bank, i):
            return
        title_tab = list(TABS)[tab]
        fields = MASTER if master else {k:SAMPLE[k] for k in TABS[title_tab]}
        settings = bank.bus.fx if master else bank.pads[i]
        rows = []
        for field, label in fields.items():
            value = getattr(settings, field, '')
            if isinstance(value, bool):
                value = 'on' if value else 'off'
            rows.append(columns(win, label, str(value)))
        title = 'Bank / Master FX | 0 = off' if master else f'Bank / Pad {i+1:02} / {title_tab}  {tab+1}/{len(TABS)}  {bank.lengths[i]/bank.sample_rate:.3f}s'
        import grid_keys
        hint = grid_keys.hints(controls, 'K on the grid saves this bank.')
        if bank.readonly:
            hint = 'Read-only bank. Changes are temporary.'
        if title_tab == 'Library' and not master:
            hint = str(samples.library_path(bank))
        key = list(fields)[index]
        detail = {
            'paste_audio': 'Use copied trim. Keep destination settings and reset ranges.',
            'paste': 'Includes audio and slot settings. U on grid undoes.',
            'save_sample': 'Saves trimmed audio only. K saves settings in the bank.',
            'load_sample': 'Loads WAV audio into this slot. U on grid undoes.',
            'choke': 'A hit stops other pads in the same group. 0 disables it.',
            'crossfade': 'Blend loop edges without changing duration. Try 5 ms.',
            'pitch': 'All triggers. +12 doubles playback speed. P previews.',
            'fine': 'Fine tune this slot. 100 cents = one semitone.',
            'transpose': 'Key Mode notes only. 12 semitones = one octave.',
            'cents': 'Fine tune Key Mode. 100 cents = one semitone.',
            'mode': 'Enter cycles One Shot (play through), Gate (hold) and Loop (toggle).',
            'trim': 'Cuts the recording. Use Z on the grid for reversible trim.',
            'release': 'Fade after release. Set 0 for an immediate stop in Gate mode.',
            'velocity': 'Use MIDI key strength to control playback volume.',
            'reset': 'Enter switches off all master effects.',
        }.get(key, '')
        footer = 'Enter edit  Esc back  P preview  S stop'
        if not master:
            footer = 'Enter edit  Esc back  Tab next  L library  C copy  V paste  H help'
        code = menu_key(win, title, rows, index, message or detail or hint, footer=footer)
        if code in (ord('h'), ord('H'), ord('?')):
            screen(win, 'Sample editor help' if not master else 'Effects help',
                   ['Tab / arrows change tab', 'Enter edits the selected item',
                    'C copy, V paste, L library', 'P preview, S stop',
                    grid_keys.hints(controls, 'Esc returns. K on the grid saves the bank.')],
                   footer='Any key returns')
            win.getch()
            continue
        if not master and code in (ord('l'), ord('L')):
            tab, index, message = list(TABS).index('Library'), 0, ''
            continue
        if not master and code in (ord('c'), ord('C'), ord('v'), ord('V')):
            try:
                action = 'clipboard' if chr(code).lower() == 'c' else 'paste'
                message = sample_action(win, bank, i, action) or ''
            except ERRORS as error:
                message = str(error)
            continue
        if not master and code in (9, curses.KEY_BTAB, curses.KEY_LEFT, curses.KEY_RIGHT):
            tab = (tab + (1 if code in (9, curses.KEY_RIGHT) else -1)) % len(TABS)
            index, message = 0, ''
            continue
        if not master and code in (ord('z'), ord('Z')):
            if controls.clip.locked is None:
                controls.selected = i
            controls.mode = 'trim'
            return 'waveform'
        if code in CANCEL:
            return
        if code in (ord('p'), ord('P')):
            bank.preview(i)
        if code in (ord('s'), ord('S')):
            previous = controls.private_slot
            controls.private_slot = i
            try:
                controls.command('s')
            finally:
                controls.private_slot = previous
        if code in NAV:
            index = navigate(win, code, index, len(fields))
            message = ''
        if code not in ENTER:
            continue
        key = list(fields)[index]
        try:
            if master:
                if key == 'reset':
                    bank.set_effects(FX())
                else:
                    value = prompt(win, fields[key], getattr(settings, key))
                    if value is not None:
                        bank.set_effects(replace(settings, **{key: int(value)}))
            else:
                message = sample_action(win, bank, i, key) or ''
                continue
            message = ''
        except ERRORS as error:
            message = explain(error)


def confirm_bank_switch(win, bank, controls, rate):
    """Ask before discarding and guard against edits made during the prompt."""
    with bank.lock:
        if bank.recording or any(bank.pending_take):
            raise ValueError('Finish recording before switching banks')
        version = bank.version
        dirty = version != bank.saved_version
    if not dirty:
        return True, None
    from sampi_config import choose
    choice = choose(win, 'Unsaved bank: ' + Path(bank.project).name,
                    ['Cancel', 'Save and open', 'Discard and open'],
                    message='Your current bank has unsaved edits.')
    if choice == 1:
        controls.saved = storage.save(bank, rate, bank.project)
        return True, None
    if choice == 2:
        return True, version
    return False, None


def banks(win, controls, rate):
    bank = controls.bank
    if not bank.project:
        raise ValueError('Temporary bank. Select a bank file in Settings > Storage first.')
    folder = Path(bank.project).parent
    choices = sorted(folder.glob('*.zip'))
    index, message = 0, ''
    while True:
        rows = ['+ New empty bank'] + [path.name for path in choices]
        hint = 'Enter creates a new bank.' if index == 0 else 'Enter open   D delete'
        if bank.version != bank.saved_version:
            hint = 'Unsaved edits. S saves before switching. ' + hint
        code = menu_key(win, 'Current bank: ' + Path(bank.project).name, rows, index, message or ('S save bank   A save as   H history   U import USB   ' + hint))
        if code in CANCEL:
            return
        if code in NAV:
            index = navigate(win, code, index, len(rows))
            message = ''
        if code in (ord('s'), ord('S')):
            try:
                controls.saved = storage.save(bank, rate, bank.project)
                message = 'Bank saved: ' + Path(bank.project).name
            except ERRORS as error:
                message = str(error) or 'Could not save bank'
            continue
        if code in (ord('a'), ord('A')):
            try:
                name = prompt(win, 'Save bank as', '', 'A new filename. Existing banks are never overwritten.')
                if not name:
                    continue
                if '/' in name or chr(92) in name or name.startswith('.'):
                    raise ValueError('Use a filename without folders')
                path = folder / (name if name.lower().endswith('.zip') else name + '.zip')
                controls.saved = storage.save_as(bank, rate, path)
                controls.say('Saved bank as ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Could not save bank'
            continue
        if code in (ord('h'), ord('H')):
            from sampi_config import choose
            try:
                versions = storage.history(bank.project)
                if not versions:
                    message = 'No previous saves for this bank'
                    continue
                pick = choose(win, 'Open previous save as a new bank',
                              [p.stem[5:] for p in versions])
                if pick is not None:
                    storage.restore_copy(bank, rate, versions[pick])
                    controls.saved = bank.version
                    controls.say('Restored copy: ' + bank.project.name)
                    return
            except ERRORS as error:
                message = str(error)
            continue
        if index and code in (ord('d'), ord('D')):
            path = choices[index-1]
            if path == Path(bank.project):
                message = 'Open another bank before deleting this one'
                continue
            screen(win, 'Delete saved bank?', [path.name], 0,
                   'Move this bank to .trash?', footer='Y delete   Any other key cancels')
            answer = win.getch()
            while answer == -1:
                answer = win.getch()
            if answer not in (ord('y'), ord('Y')):
                message = 'Cancelled'
                continue
            try:
                storage.trash_bank(bank, path)
                choices.pop(index-1)
                index = min(index, len(choices))
                message = 'Moved to trash: ' + path.name
            except ERRORS as error:
                message = str(error) or 'Cannot delete bank'
            continue
        if code in (ord('u'), ord('U')):
            import usb_bank
            try:
                drives = usb_bank.volumes()
                if not drives:
                    raise ValueError('Mount a USB drive with 01.wav to 16.wav first')
                drive = 0
                if len(drives) > 1:
                    from sampi_config import choose
                    drive = choose(win, 'USB drive', list(map(str, drives)))
                    if drive is None:
                        continue
                name = prompt(win, 'Import 16 WAVs as', 'USB', 'Enter saves and opens a new bank')
                if not name:
                    continue
                if '/' in name or name.startswith('.'):
                    raise ValueError('Use a filename without folders')
                path = folder / (name if name.endswith('.zip') else name + '.zip')
                screen(win, 'Importing USB bank', [path.name], 0, 'Keep the drive connected')
                usb_bank.import_bank(bank, rate, drives[drive], path)
                controls.saved, controls.selected = bank.version, 0
                controls.say('Imported ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Invalid USB bank'
                choices = sorted(folder.glob('*.zip'))
                index = min(index, len(choices))
            continue
        if code in ENTER:
            try:
                if index:
                    path = choices[index-1]
                else:
                    name = prompt(win, 'New bank name')
                    if not name:
                        continue
                    if '/' in name or name.startswith('.'):
                        raise ValueError('Use a filename without folders')
                    path = folder / (name if name.endswith('.zip') else name + '.zip')
                proceed, discard_version = confirm_bank_switch(win, bank, controls, rate)
                if not proceed:
                    continue
                storage.switch(bank, rate, path, create=index == 0, discard_version=discard_version)
                controls.saved, controls.selected = bank.version, 0
                controls.say('Opened ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Invalid bank'
