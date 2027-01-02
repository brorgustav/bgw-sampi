"""Terminal sample, effects and bank menus."""
import curses
import textwrap
from dataclasses import replace
from pathlib import Path
import wave
import zipfile

from effects import FX
import sound_layers as layers
import samples
import storage
import project_settings


ENTER = (10, 13, curses.KEY_ENTER)
CANCEL = (27, ord('q'), ord('Q'))
from ui_errors import ERRORS, explain


NAV = (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_HOME, curses.KEY_END,
       curses.KEY_PPAGE, curses.KEY_NPAGE)


def navigation_key(code, *, horizontal=True, signs=True):
    """Translate only while browsing. Text input and live editors own their keys."""
    if signs and code in (ord('+'), ord('-')):
        return curses.KEY_UP if code == ord('+') else curses.KEY_DOWN
    if horizontal:
        return {curses.KEY_LEFT: 27, curses.KEY_RIGHT: 10}.get(code, code)
    return code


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


def screen(win, title, rows, selected=0, message='', *, footer=None, text_entry=False, dim=(),
           short_menu=False, key_prompt=None):
    from pad_navigation import Window
    if isinstance(win, Window) and win.router.owner:
        if key_prompt:
            win.router.mirror(key_prompt)
        else:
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
    if key_prompt:
        # This is a physical key request. Arrows, Return and Escape on
        # the target keyboard are all valid assignments, not menu keys.
        p = key_prompt
        header = 'Press a key' if width >= 13 + len(p.progress) else 'Press'
        line(0, header.ljust(width-len(p.progress)) + p.progress, curses.A_BOLD | style.menu('header'))
        line(1, shorten(p.action, width).ljust(width), style.menu('focus', curses.A_REVERSE) | curses.A_BOLD)
        details = [(p.keyboard, style.menu('section'))]
        if p.warning:
            details.insert(0, (p.warning, style.menu('warn') | curses.A_BOLD))
        if p.next_action:
            details.append(('Next  ' + p.next_action, 0))
        if p.last_key:
            details.append(('Last  ' + p.last_key, 0))
        details.append((p.instruction, style.menu('muted', curses.A_DIM)))
        for i, (value, attr) in enumerate(details[:height-3]):
            line(2+i, shorten(value, width), attr)
        control = 'SSH Esc to pause' if p.total else 'SSH Esc to cancel'
        line(height-1, shorten(control, width).ljust(width), curses.A_BOLD | style.menu('footer'))
        win.refresh()
        return
    # Reserve one line for the hint and keep the five actions in place on
    # an 8-row terminal. Back still scrolls into view when selected.
    if short_menu and height <= 9:
        message = shorten(message, width)
        if height == 8 and len(rows) == 6 and rows[-1] == 'Back' and selected < 5:
            rows = rows[:-1]
    counter = f'{selected+1}/{len(rows)}' if len(rows) > 1 and not short_menu else ''
    heading_space = width-len(counter)-1
    if len(title) > heading_space and title.startswith(('SAMPI CONFIG > ', '* SAMPI CONFIG > ')):
        title = title.replace('SAMPI CONFIG > ', '', 1)
        if len(title) > heading_space and title.count(' > ') >= 2:
            # Keep the active hardware page readable on narrow SSH screens.
            mark = '* ' if title.startswith('* ') else ''
            parent, _, name = title.rpartition(' > ')
            available = heading_space - len(mark + ' > ' + name)
            title = mark + (shorten(parent.split(' > ')[-1], available) + ' > ' if available >= 5 else '') + name
    header = shorten(title, heading_space)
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
        footer = '← back  → OK  +/- move  Enter select  Esc back  PgUp/PgDn jump'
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
            selected, message = len(rows), 'Right or Enter returns one level.'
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


def menu_key(win, title, rows, selected=0, message='', *, read=None, browse=True, signs=True, **kwargs):
    """Read one menu command, keeping Back outside the caller's row model."""
    back = BackRow()
    while True:
        back.draw(win, title, rows, selected, message, **kwargs)
        code = read(win) if read else win.getch()
        while code == -1:
            code = read(win) if read else win.getch()
        code = navigation_key(code, horizontal=browse, signs=signs)
        result = back.handle(code, selected, len(rows))
        if result is not None:
            return result


def pick_text(win, label, initial, *, secret=False):
    """Use the LCD character picker when no typing keyboard is available."""
    from panel_forms import Form
    form = Form()
    # Apply and Back both return to the parent. Only Apply supplies a value.
    form.push(label, lambda: ())
    result = []
    form.text(label, initial, result.append, secret=secret, on_back=False)
    while len(form.stack) > 1:
        title, labels, index, _ = form.screen()
        screen(win, title, list(labels), index, footer='← back  → choose  +/- move')
        code = win.getch()
        while code == -1:
            code = win.getch()
        code = navigation_key(code)
        if code in NAV:
            form.page.focus(navigate(win, code, index, len(labels)))
        elif code in ENTER:
            form.key('B')
        elif code in CANCEL:
            form.key('A')
    return result[0] if result else None


def prompt(win, label, initial='', hint='', *, keep_on_back=False, secret=False, preserve_spaces=False):
    value = str(initial)
    pos = len(value)
    row = 0
    while True:
        width = max(1, win.getmaxyx()[1]-5)
        start = max(0, pos-width+1)
        display = '*' * len(value) if secret else value
        shown = display[:pos] + '|' + display[pos:]
        footer = ('Enter/Esc keep  Ctrl+G cancel  Ctrl+U clear' if keep_on_back else
                  'Enter apply   Esc cancel   Ctrl+U clear')
        rows = ['> ' + shown[start:start+width], 'Apply', 'Pick characters', 'Back']
        screen(win, label, rows, row,
               message=hint or 'Left/Right move cursor   Backspace delete',
               footer='↑↓ row  → choose  ' + footer, text_entry=True)
        from pad_navigation import PollingWindow
        if isinstance(win, PollingWindow):
            win.typing = row == 0
        try:
            code = win.getch()
        finally:
            if isinstance(win, PollingWindow):
                win.typing = False
        if row:
            code = navigation_key(code, horizontal=False)
        if code in (curses.KEY_UP, curses.KEY_DOWN):
            row = (row + (1 if code == curses.KEY_DOWN else -1)) % len(rows)
            continue
        if keep_on_back and code == 7:  # Ctrl+G
            return None
        if (code == 27 or (row and code == curses.KEY_LEFT)
                or (row == len(rows)-1 and (code in ENTER or code == curses.KEY_RIGHT))):
            return value.strip() if keep_on_back and value != str(initial) else None
        if row == 2 and (code in ENTER or code == curses.KEY_RIGHT):
            picked = pick_text(win, label, value, secret=secret)
            if picked is None:
                continue
            return picked if secret or preserve_spaces else picked.strip()
        if code in ENTER or (row == 1 and code == curses.KEY_RIGHT):
            return value if secret or preserve_spaces else value.strip()
        if row:
            continue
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


def pick_layer(win, bank):
    # SSH terminals have no reliable key-up. Offer the same selection with
    # a real cancel path instead of trying to infer a held modifier.
    from sampi_config import choose
    from sample_menu import LayerPicker
    try:
        picker = LayerPicker(bank)
    except ValueError as exc:
        return str(exc)
    choice = choose(win, picker.title, picker.labels)
    return 'Layer cancelled' if choice is None else picker.apply(choice)


def pick_sample(win, bank, slot=None):
    from sample_library import Library, LibraryClosed, next_page, play_pad, terminal_slot
    from pad_navigation import PollingWindow
    if slot is not None:
        bank.select_slot(slot)
    library = Library(bank)
    keymap = win.keymap if isinstance(win, PollingWindow) else None
    controls = win.performance if isinstance(win, PollingWindow) else None
    shortcuts = controls.shortcuts if controls else None
    if not library.paths:
        raise ValueError(f'No WAV files in {library.root}. Save a pad or change the folder in All settings > Storage.')
    index = library.cursor or 0
    preview = previous = None
    error = ''
    bank.browsing_wavs = True
    message = ''
    try:
        while True:
            if library.interrupted:
                if controls:
                    raise LibraryClosed()
                return
            library.follow_pad()
            files = library.files
            path = files[index] if files else None
            if path != previous:
                if preview is not None:
                    bank.stop_preview(preview.audio)
                preview = None
                error = ''
                if path:
                    try:
                        token = bank.preview_token()
                        preview = samples.WavPreview.browse(bank, path)
                        if bank.sample_preview:
                            bank.audition_library(preview.audio, token)
                    except ERRORS as exc:
                        error = explain(exc)
                previous = path
            hint = error or ('No favorites yet. Press Tab, then F on a sample.' if not path else
                             f'{path.name}  {(preview.full_frames or len(preview.audio))/preview.rate:.2f}s')
            if not error and preview is not None and preview.full_frames:
                hint += f'  {samples.PREVIEW_SECONDS}s preview'
            target = bank.edit_slot
            def read(screen):
                code = screen.getch()
                key = chr(code) if 0 <= code < 128 else code
                if controls and (library.interrupted or controls.library_key(key, keymap)):
                    raise LibraryClosed()
                if library.interrupted:
                    return 27
                # Redraw when the destination page changes.
                return curses.KEY_RESIZE if code == -1 and bank.edit_slot != target else code
            title = f'Pad {layers.label(target)}  |  {library.filters[library.index]}'
            code = menu_key(win, title, library.labels or ['No favorites'], index, message or hint,
                            read=read, footer='Play exits  V paste  Enter load  C copy  F star  Tab filter  P play  S stop  Esc back')
            message = ''
            if 0 <= code < 128 and (keymap or shortcuts or {'0':'Switch page'}).get(chr(code)) == 'Switch page':
                next_page(bank)
                continue
            pad = None if controls else terminal_slot(bank, code, keymap, shortcuts)
            if pad is not None:
                play_pad(bank, pad)
                return
            if (code in (ord('v'),ord('V'),22) or code in ENTER) and preview is not None:
                try:
                    if slot is None and code in ENTER:
                        return preview.complete(bank)
                    return library.load(target, preview) + '. U on grid undoes. K saves project.'
                except ERRORS as exc:
                    if library.version != bank.version or library.project != bank.project:
                        raise  # The old browser can no longer make a safe edit.
                    message = explain(exc)
                continue
            if code in (ord('c'), ord('C'), 25) and preview is not None:
                try:
                    return library.copy(preview)
                except ERRORS as exc:
                    message = explain(exc)
                    continue
            if code in CANCEL:
                return None
            if code == 9:
                library.select((library.index + 1) % len(library.filters))
                index = 0
            elif code in (ord('f'), ord('F')) and path:
                library.toggle(path)
                index = max(0, min(index, len(library.files)-1))
            elif code in (ord('p'), ord('P')):
                if preview is not None:
                    try:
                        bank.audition_library(preview.audio)
                        error = ''
                    except ERRORS as exc:
                        message = explain(exc)
                else:
                    previous = None
            elif code in (ord('s'), ord('S')) and preview is not None:
                bank.stop_preview(preview.audio)
            elif code in NAV and files:
                index = navigate(win, code, index, len(files))
    finally:
        bank.browsing_wavs = False
        if preview is not None:
            bank.stop_preview(preview.audio)


def confirm_sample(win, bank, i, preview, *, play=False):
    """Offer replay and a safe default before replacing an occupied pad."""
    occupied = bool(bank.lengths[i])
    label = ('Replace' if occupied else 'Load to') + f' pad {layers.label(i)}'
    rows = ['Keep current pad', label] if occupied else [label]
    index = 0
    if play:
        bank.start_preview(preview.audio)
    try:
        while True:
            code = menu_key(win, preview.path.name, rows, index,
                            f'{len(preview.audio)/preview.rate:.2f}s  P replay  S stop',
                            footer='Enter choose  Esc cancel')
            if code in CANCEL:
                return False
            if code in ENTER:
                return rows[index] == label
            if code in NAV:
                index = navigate(win, code, index, len(rows))
            if code in (ord('p'), ord('P')):
                bank.start_preview(preview.audio)
            if code in (ord('s'), ord('S')):
                bank.stop_preview(preview.audio)
    finally:
        bank.stop_preview(preview.audio)


def sample_action(win, bank, i, key):
    pad = bank.pads[i]
    if key == 'slot_presets':
        from preset_menu import SlotPresets, terminal
        return terminal(win, SlotPresets(bank, i))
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
        return f'Copied slot {layers.label(i, padded=False)}. Select a destination and use E then V.'
    if key == 'save_sample':
        name = prompt(win, 'Save WAV as', pad.name or f'Slot {layers.label(i)}',
                      'Use Drums/Kick to save in a category folder.')
        if name is not None:
            return 'Saved ' + str(samples.save_sample(bank, i, name))
        return
    if key == 'load_sample':
        return pick_sample(win, bank, i)
    if key == 'import':
        version = bank.version
        path = prompt(win, 'WAV path (e.g. ~/Sampi/kick.wav)')
        if not path:
            return
        preview = samples.WavPreview.read(bank, path)
        if not confirm_sample(win, bank, i, preview, play=True):
            return 'Cancelled'
        samples.edit(bank, i, 'import', preview, expected_version=version)
        return f'Updated pad {layers.label(i, padded=False)}. U on grid undoes. K saves project.'
    if key in ('paste', 'paste_audio'):
        if bank.clipboard is None:
            raise ValueError('Copy a slot first')
        version = bank.version
        if bank.confirm_paste and bank.lengths[i] and prompt(win, f'Replace slot {layers.label(i, padded=False)}? Type yes') != 'yes':
            return 'Cancelled'
        samples.edit(bank, i, key, None, expected_version=version)
        return f'Updated slot {layers.label(i, padded=False)}. U on grid undoes. K saves project.'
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
        slot = prompt(win, f'Empty destination slot (1–{bank.slot_count})')
        if slot is not None:
            if not 1 <= int(slot) <= bank.slot_count:
                raise ValueError('Choose a numbered pad')
            samples.edit(bank, i, key, layers.row_start(i)+int(slot)-1)
    elif key == 'export':
        path = prompt(win, 'WAV path (e.g. ~/Sampi/kick.wav)')
        if path:
            samples.export_wav(bank, i, path)
    elif key == 'loop_launch':
        bank.change_loop_launch(i, 1)
    else:
        value = getattr(pad, key)
        if key == 'mode':
            modes = ('one-shot', 'gate', 'loop')
            value = modes[(modes.index(value)+1) % len(modes)]
        elif key == 'key_voice':
            modes = samples.KEY_VOICES
            value = modes[(modes.index(value)+1) % len(modes)]
        elif key in ('velocity', 'free_loop', 'key_loop'):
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
              slot_presets='Slot presets', save_sample='Save sample to library', load_sample='Load sample from library', name='Name', mode='Mode', velocity='MIDI velocity',
              pitch='Slot pitch (-24 to 24)', fine='Slot cents (-100 to 100)',
              key_voice='Key voice', glide='Glide ms (0–2000)', key_loop='Loop while held',
              transpose='Key Mode semitones (-24 to 24)', cents='Key Mode cents (-100 to 100)',
              choke='Choke group (0 off, 1–16)', crossfade='Loop crossfade ms (0–100)',
              free_loop='Free loop (ignore Sync)', loop_launch='Loop launch (pad)', attack='Attack ms (0–5000)',
              release='Release ms (0–5000)', pan='Pan (-100 L to 100 R)', trim='Trim start / end',
              copy='Copy directly to empty slot', move='Move to empty slot', **{'import': 'Import WAV by path', 'export': 'Export WAV by path'})
TABS = {
    'Playback': ('name', 'mode', 'velocity', 'pan', 'choke', 'crossfade', 'free_loop', 'loop_launch'),
    'Envelope': ('attack', 'release'),
    'Pitch': ('pitch', 'fine', 'transpose', 'cents', 'random_pitch', 'random_velocity'),
    'Key Mode': ('key_voice', 'glide', 'key_loop'),
    'Tools': ('trim','stretch','slices','copy','move','import','export'),
    'Library': ('clipboard','paste','paste_audio','slot_presets','save_sample','load_sample'),
}
MASTER = dict(reverb='Reverb send %', delay='Delay send %', delay_ms='Delay ms (10–2000)',
              feedback='Feedback % (0–90)', highpass='High-pass Hz (0–20000)',
              lowpass='Low-pass Hz (0–20000)', compressor='Compression %',
              limiter='Limiter ceiling %', crusher='Bitcrusher %', saturation='Saturation %', reset='Bypass all effects')


def empty_sample(win, bank, slot, *, from_menu=False):
    """Keep the library and paste paths available on an unrecorded pad."""
    choices = [('Back', None), ('Record a sample', 'record'),
               ('Load from library', 'load_sample'), ('Slot presets', 'slot_presets'), ('Import WAV', 'import')]
    if bank.clipboard:
        choices.extend([('Paste sample', 'paste'), ('Paste audio only', 'paste_audio')])
    if from_menu:
        choices.append(choices.pop(0))
        if bank.pad_ab:
            other = 'B' if bank.edit_layer == 'A' else 'A'
            choices.append((f'Edit Layer {other}', 'layer'))
    index = 0
    title = f'Pad {layers.label(slot)} / Empty' if from_menu else 'ERROR 404'
    message = 'Record arms the input. Press a pad to start.' if from_menu else f'Pad {layers.label(slot)} is empty.'
    generation = bank.load_generation
    while bank.load_generation == generation and bank.valid_sound(slot) and not bank.lengths[slot]:
        screen(win, title, [item[0] for item in choices], index,
               message if from_menu else 'SAMPLE NOT FOUND  ' + message,
               footer='Enter select  Esc back  L library' + ('  V paste' if bank.clipboard else ''))
        code = navigation_key(win.getch())
        if bank.load_generation != generation or bank.sound_slot(layers.pad_number(slot)) != slot:
            return False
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
        if action == 'layer':
            bank.select_layer(other)
            return False
        try:
            sample_action(win, bank, slot, action)
            if bank.load_generation != generation or (action == 'load_sample' and bank.edit_slot != slot):
                return False  # Return to the grid after a library load or retarget.
        except ERRORS as exc:
            message = explain(exc)
    return bank.load_generation == generation and bank.valid_sound(slot)


def edit_menu(win, controls, master=False):
    bank, i = controls.bank, controls.bank.sound_slot(controls.selected)
    if controls.mode == 'trim' and controls.clip.locked is not None:
        i = bank.trim_slot
    index, message = 0, ''
    tab = 0
    generation = bank.load_generation
    while bank.load_generation == generation:
        if not master:
            i = bank.sound_slot(layers.pad_number(i))
        if not master and not bank.lengths[i] and not empty_sample(win, bank, i):
            return
        title_tab = list(TABS)[tab]
        fields = MASTER if master else {**{k:SAMPLE[k] for k in TABS[title_tab]}, 'page': 'Change page >'}
        settings = bank.bus.fx if master else bank.pads[i]
        pair = None if master else bank.linked_pair(i)
        rows = []
        for field, label in fields.items():
            value = bank.loop_launch[layers.pad_number(i)] if field == 'loop_launch' else getattr(settings, field, '')
            if pair and field in layers.SHARED_EDITS:
                value = layers.pair_text(field, bank.layer_values(field, pair))
            elif isinstance(value, bool):
                value = 'on' if value else 'off'
            rows.append(columns(win, label, str(value)))
        title = 'Project / Master FX | 0 = off' if master else f'Project / Pad {layers.label(i)} / {title_tab}  {tab+1}/{len(TABS)}  {bank.lengths[i]/bank.sample_rate:.3f}s'
        import grid_keys
        hint = grid_keys.hints(controls, 'K on the grid saves this project.')
        if bank.readonly:
            hint = 'Read-only project. Changes are temporary.'
        if title_tab == 'Library' and not master:
            hint = str(samples.library_path(bank))
        key = list(fields)[index]
        if pair and key in layers.SHARED_EDITS:
            title = f'Project / Pad {pair[0]+1:02} A+B / {title_tab}  {tab+1}/{len(TABS)}'
        detail = {
            'paste_audio': 'Use copied trim. Keep destination settings and reset ranges.',
            'paste': 'Includes audio and slot settings. U on grid undoes.',
            'save_sample': 'Saves trimmed audio only. K saves settings in the project.',
            'slot_presets': 'Save or load the full WAV, pad settings and Chord Mode.',
            'load_sample': 'Loads WAV audio into this slot. U on grid undoes.',
            'choke': 'A hit stops other pads in the same group. 0 disables it.',
            'crossfade': 'Blend loop edges without changing duration. Try 5 ms.',
            'free_loop': 'On repeats immediately at any pitch. Off follows project Sync.',
            'loop_launch': 'Now, Next beat or Next bar. Stopped transport plays immediately. Tap again to cancel.',
            'pitch': 'Changes replay the cut. +12 doubles playback speed.',
            'fine': 'Changes replay the cut. 100 cents = one semitone.',
            'key_voice': 'Poly plays chords. Mono restarts. Legato keeps the playhead on overlapping notes.',
            'glide': 'Slide between overlapping Mono or Legato notes. 0 turns it off.',
            'key_loop': 'Hold a key to repeat the pinned loop or the trimmed sample. Release to fade.',
            'transpose': 'Key Mode notes only. 12 semitones = one octave.',
            'cents': 'Fine tune Key Mode. 100 cents = one semitone.',
            'mode': 'Enter cycles One Shot (play through), Gate (hold) and Loop (toggle).',
            'trim': 'Cuts the recording. Use Z on the grid for reversible trim.',
            'attack': 'Fade in. Try 5 ms to soften clicks, or 0 for an immediate hit.',
            'release': 'Fade out at the end or on gate release. Set 0 for a hard stop.',
            'velocity': 'Use MIDI key strength to control playback volume.',
            'reset': 'Enter switches off all master effects.',
        }.get(key, '')
        if not master and key in ('pitch', 'fine', 'free_loop', 'crossfade', 'trim'):
            timing = bank.loop_label(i)
            if timing:
                detail = timing + '   ' + detail
        footer = '← back  → edit  +/- move  Enter edit  P preview  S stop'
        if not master:
            footer = '← back  → edit  +/- move  Tab next  L library  C copy  V paste  H help'
        envelope = (not master and key in ('attack', 'release') and controls.clip.locked is None
                    and bank.edit_slot == i)
        if envelope:
            controls.envelope_slot = layers.pad_number(i)
        try:
            if envelope and controls.envelope_preview:
                footer = ('+/- move both  Enter set both  Play keys to preview  Esc back' if pair else
                          '+/- adjust  Play keys to preview  Enter type ms  Esc back')
            def read_pad(window):
                result = window.getch()
                # MIDI/HID input can move to another pad during a timed key read.
                if (bank.load_generation != generation or bank.sound_slot(layers.pad_number(i)) != i
                        or pair != bank.linked_pair(i)):
                    return -2
                return -2 if envelope and result == -1 and bank.edit_slot != i else result
            code = menu_key(win, title, rows, index, message or detail or hint,
                            footer=footer, read=read_pad if not master else None,
                            signs=not (envelope and controls.envelope_preview))
            if code == -2:
                if envelope:
                    i = bank.edit_slot
                continue
            if envelope and controls.envelope_preview:
                i = bank.edit_slot
                if controls.preview_note(chr(code) if 0 <= code < 128 else code):
                    i = bank.edit_slot
                    continue
                if code in (ord('+'), ord('='), ord('-')):
                    grid_keys.adjust_strip(controls, -1 if code == ord('-') else 1, key=key)
                    message = ''
                    continue
        finally:
            if envelope:
                controls.envelope_slot = None
        if code in (ord('h'), ord('H'), ord('?')):
            screen(win, 'Sample editor help' if not master else 'Effects help',
                   ['Tab or Change page switches tabs', 'Right or Enter edits the selected item',
                    'C copy, V paste, L library', 'P preview, S stop',
                    grid_keys.hints(controls, 'Esc returns. K on the grid saves the project.')],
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
        if not master and key == 'page' and code in ENTER:
            from sampi_config import choose
            page = choose(win, 'Pad editor', list(TABS), tab)
            if page is not None:
                tab, index, message = page, 0, ''
            continue
        if not master and code in (9, curses.KEY_BTAB):
            tab = (tab + (1 if code == 9 else -1)) % len(TABS)
            index, message = 0, ''
            continue
        if not master and code in (ord('z'), ord('Z')):
            if controls.clip.locked is None:
                controls.selected = layers.pad_number(i)
            controls.mode = 'trim'
            return 'waveform'
        if code in CANCEL:
            return
        if code in (ord('p'), ord('P')):
            bank.preview(i)
        if code in (ord('s'), ord('S')):
            previous = controls.private_slot
            controls.private_slot = layers.pad_number(i)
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
                if key == 'load_sample':
                    i = bank.edit_slot
                continue
            message = ''
        except ERRORS as error:
            message = explain(error)


def confirm_bank_switch(win, bank, controls, rate):
    """Ask before discarding and guard against edits made during the prompt."""
    with bank.lock:
        project_settings.observe(bank)
        if bank.recording or any(bank.pending_take):
            raise ValueError('Finish recording before switching projects')
        version = bank.version
        dirty = version != bank.saved_version
        project = bank.project
    if not dirty:
        return True, None
    from sampi_config import choose
    choice = choose(win, 'Unsaved project: ' + Path(project).name,
                    ['Cancel', 'Save and open', 'Discard and open'],
                    message='Your current project has unsaved edits.')
    if choice == 1:
        controls.saved = storage.save_current(bank, rate, project)
        return True, None
    if choice == 2:
        return True, version
    return False, None


def template_menu(win, bank, rate, project):
    from sampi_config import choose
    choices = storage.templates(project)
    selected = choose(win, 'Project templates', ['+ Save current as template', *(p.stem for p in choices)],
                      message='Choose a template to create a new project. The active project stays open.')
    if selected is None:
        return None
    if selected == 0:
        title = prompt(win, 'Save template as', Path(project).stem)
        if title:
            return storage.copy_bank(bank, rate, project, template=True, title=title)
    else:
        source = choices[selected-1]
        title = prompt(win, 'New project from template', 'New ' + source.stem)
        if title:
            return storage.copy_bank(bank, rate, project, source=source, title=title)


def new_bank(win, controls, rate):
    """Name an empty bank from the picker or the running Settings menu."""
    bank = controls.bank
    project = bank.project
    if not project or bank.readonly:
        raise ValueError('Choose a writable project in Storage first')
    title = prompt(win, 'New project name', '', 'Enter creates an empty project. Esc cancels.')
    if not title:
        return False
    path = storage.new_bank_path(project, title)
    proceed, discard_version = confirm_bank_switch(win, bank, controls, rate)
    if not proceed:
        return False
    storage.switch(bank, rate, path, create=True, discard_version=discard_version, expected=project)
    controls.saved, controls.selected = bank.version, 0
    controls.say('Opened ' + path.name)
    return True


def banks(win, controls, rate):
    from sampi_config import choose
    bank = controls.bank
    if not bank.project:
        raise ValueError('Temporary project. Select a project file in All settings > Storage first.')
    folder = Path(bank.project).parent
    choices = sorted(folder.glob('*.zip'))
    index, message = 0, ''
    while True:
        rows = ['+ New empty project', 'Project actions >'] + [path.name for path in choices]
        hint = ('Create a project' if index == 0 else 'Save, copy, import or manage files'
                if index == 1 else 'Open project   D delete')
        if bank.version != bank.saved_version:
            hint = 'Unsaved edits. S saves before switching. ' + hint
        project = bank.project
        code = menu_key(win, 'Current project: ' + Path(project).name, rows, index,
                        message or ('S save   A save as   H history   U USB   ' + hint),
                        footer='← back  → OK  +/- move  C copy  T templates  Enter choose')
        if index == 1 and code in ENTER:
            actions = {'Save project': 's', 'Save as': 'a', 'Save a copy': 'c',
                       'Templates': 't', 'Previous saves': 'h', 'Import USB WAVs': 'u'}
            removable = [p for p in choices if p != Path(project)]
            if removable:
                actions['Delete saved project'] = 'd'
            selection = choose(win, 'Project actions', list(actions))
            if selection is None:
                continue
            code = ord(tuple(actions.values())[selection])
            if code == ord('d'):
                target = choose(win, 'Delete saved project', [p.name for p in removable])
                if target is None:
                    continue
                index = choices.index(removable[target]) + 2
        if code in (ord('c'), ord('C'), ord('t'), ord('T')):
            try:
                if code in (ord('t'), ord('T')):
                    dest = template_menu(win, bank, rate, project)
                else:
                    title = prompt(win, 'Copy current project', 'Copy of ' + Path(project).stem,
                                   'Includes unsaved edits. Your current project stays open.')
                    dest = storage.copy_bank(bank, rate, project, title=title) if title else None
                if dest is not None:
                    if dest.parent == folder:
                        choices = sorted(folder.glob('*.zip'))
                        index = choices.index(dest) + 2
                        message = 'Created ' + dest.name + '. Enter opens it.'
                    else:
                        message = 'Saved template ' + dest.name
            except ERRORS as error:
                message = explain(error)
            continue
        if code in CANCEL:
            return
        if code in NAV:
            index = navigate(win, code, index, len(rows))
            message = ''
        if code in (ord('s'), ord('S')):
            try:
                controls.saved = storage.save(bank, rate, bank.project)
                message = 'Project saved: ' + Path(bank.project).name
            except ERRORS as error:
                message = str(error) or 'Could not save project'
            continue
        if code in (ord('a'), ord('A')):
            try:
                name = prompt(win, 'Save project as', '', 'A new filename. Existing projects are never overwritten.')
                if not name:
                    continue
                if '/' in name or chr(92) in name or name.startswith('.'):
                    raise ValueError('Use a filename without folders')
                path = folder / (name if name.lower().endswith('.zip') else name + '.zip')
                controls.saved = storage.save_as(bank, rate, path)
                controls.say('Saved project as ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Could not save project'
            continue
        if code in (ord('h'), ord('H')):
            try:
                versions = storage.history(bank.project)
                if not versions:
                    message = 'No previous saves for this project'
                    continue
                pick = choose(win, 'Open previous save as a new project',
                              [p.stem[5:] for p in versions])
                if pick is not None:
                    storage.restore_copy(bank, rate, versions[pick])
                    controls.saved = bank.version
                    controls.say('Restored copy: ' + bank.project.name)
                    return
            except ERRORS as error:
                message = str(error)
            continue
        if index >= 2 and code in (ord('d'), ord('D')):
            path = choices[index-2]
            if path == Path(bank.project):
                message = 'Open another project before deleting this one'
                continue
            choice = 0
            while True:
                answer = menu_key(win, 'Delete saved project?', ['Cancel', 'Move to trash'],
                                  choice, path.name, footer='← cancel  → OK  +/- move  Y delete')
                if answer not in NAV:
                    break
                choice = navigate(win, answer, choice, 2)
            if answer not in (ord('y'), ord('Y')) and not (choice and answer in ENTER):
                message = 'Cancelled'
                continue
            try:
                storage.trash_bank(bank, path)
                choices.pop(index-2)
                index = min(index, len(choices)+1)
                message = 'Moved to trash: ' + path.name
            except ERRORS as error:
                message = str(error) or 'Cannot delete project'
            continue
        if code in (ord('u'), ord('U')):
            import usb_bank
            try:
                drives = usb_bank.volumes()
                if not drives:
                    raise ValueError('Mount a USB drive with 16, 19, 25, 32 or 37 numbered WAVs first')
                drive = 0
                if len(drives) > 1:
                    drive = choose(win, 'USB drive', list(map(str, drives)))
                    if drive is None:
                        continue
                name = prompt(win, 'Import WAV project as', 'USB', 'Enter saves and opens a new project')
                if not name:
                    continue
                if '/' in name or name.startswith('.'):
                    raise ValueError('Use a filename without folders')
                path = folder / (name if name.endswith('.zip') else name + '.zip')
                screen(win, 'Importing USB project', [path.name], 0, 'Keep the drive connected')
                usb_bank.import_bank(bank, rate, drives[drive], path)
                controls.saved, controls.selected = bank.version, 0
                controls.say('Imported ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Invalid USB project'
                choices = sorted(folder.glob('*.zip'))
                index = min(index, len(choices)+1)
            continue
        if code in ENTER:
            try:
                if not index:
                    if new_bank(win, controls, rate):
                        return
                    continue
                path = choices[index-2]
                proceed, discard_version = confirm_bank_switch(win, bank, controls, rate)
                if not proceed:
                    continue
                storage.switch(bank, rate, path, discard_version=discard_version, expected=project)
                controls.saved, controls.selected = bank.version, 0
                controls.say('Opened ' + path.name)
                return
            except ERRORS as error:
                message = str(error) or 'Invalid project'
