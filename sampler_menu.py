"""Terminal sample, effects and bank menus."""
import curses
from dataclasses import replace
from pathlib import Path
import wave
import zipfile

from effects import FX
import samples
import storage


ENTER = (10, 13, curses.KEY_ENTER)
CANCEL = (27, ord('q'), ord('Q'))
ERRORS = (ValueError, OSError, EOFError, wave.Error, zipfile.BadZipFile, RuntimeError)


def screen(win, title, rows, selected=0, message=''):
    height, width = win.getmaxyx()
    win.erase()
    visible = max(1, height-4)
    start = max(0, selected-visible+1)

    def line(y, text, attr=0):
        if 0 <= y < height and width > 1:
            win.addnstr(y, 0, text, width-1, attr)

    line(0, title, curses.A_BOLD)
    for i, row in enumerate(rows[start:start+visible], start):
        line(1+i-start, row, curses.A_REVERSE if i == selected else 0)
    line(height-2, message)
    line(height-1, 'Up/down select  Enter choose  Esc back')
    win.refresh()


def prompt(win, label, initial='', hint=''):
    value = str(initial)
    while True:
        width = max(1, win.getmaxyx()[1]-4)
        screen(win, label, ['> ' + value[-width:]], message=hint or 'Backspace edit | Ctrl+U clear | Enter apply')
        code = win.getch()
        if code == 27:
            return None
        if code in ENTER:
            return value.strip()
        if code in (8, 127, curses.KEY_BACKSPACE):
            value = value[:-1]
        elif code == 21:
            value = ''
        elif 32 <= code < 127 and len(value) < 1024:
            value += chr(code)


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


def sample_action(win, bank, i, key):
    pad = bank.pads[i]
    if key == 'trim':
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


SAMPLE = dict(name='Name', mode='Mode', velocity='MIDI velocity', attack='Attack ms (0–5000)',
              release='Release ms (0–5000)', pan='Pan (-100 L to 100 R)', trim='Trim start / end',
              copy='Copy to slot', move='Move to slot', **{'import': 'Import WAV', 'export': 'Export WAV'})
MASTER = dict(reverb='Reverb send %', delay='Delay send %', delay_ms='Delay ms (10–2000)',
              feedback='Feedback % (0–90)', highpass='High-pass Hz (0–20000)',
              lowpass='Low-pass Hz (0–20000)', compressor='Compression %',
              limiter='Limiter ceiling %', reset='Bypass all effects')


def edit_menu(win, controls, master=False):
    bank, i = controls.bank, controls.selected
    fields = MASTER if master else SAMPLE
    index, message = 0, ''
    while True:
        settings = bank.bus.fx if master else bank.pads[i]
        rows = []
        for field, label in fields.items():
            value = getattr(settings, field, '')
            if isinstance(value, bool):
                value = 'on' if value else 'off'
            rows.append(f'{label:26} {value}')
        title = 'Master FX | 0 = off' if master else f'Slot {i+1} | {bank.lengths[i]/bank.sample_rate:.3f}s'
        hint = 'P preview | S stop | K saves after leaving menu'
        if bank.readonly:
            hint = 'P preview | S stop | Changes are temporary'
        screen(win, title, rows, index, message or hint)
        code = win.getch()
        if code in CANCEL:
            return
        if code == ord('p'):
            bank.preview(i)
        if code == ord('s'):
            controls.press('s')
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            index = (index + (1 if code == curses.KEY_DOWN else -1)) % len(fields)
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
                sample_action(win, bank, i, key)
            message = ''
        except ERRORS as error:
            message = str(error) or 'Invalid file'


def banks(win, controls, rate):
    bank = controls.bank
    folder = Path(bank.project).parent
    choices = sorted(folder.glob('*.zip'))
    index, message = 0, ''
    while True:
        rows = ['+ New empty bank'] + [path.name for path in choices]
        screen(win, 'Current bank: ' + Path(bank.project).name, rows, index, message)
        code = win.getch()
        if code in CANCEL:
            return
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            index = (index + (1 if code == curses.KEY_DOWN else -1)) % len(rows)
            message = ''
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
                storage.switch(bank, rate, path, create=index == 0)
                controls.saved, controls.selected = bank.version, 0
                controls.say('Opened ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Invalid bank'
