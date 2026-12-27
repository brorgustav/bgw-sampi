"""Nonblocking performance navigation and low-cost terminal indicators."""
import curses
import time
from sampler_menu import BackRow, navigate, NAV, ENTER, CANCEL

ITEMS = (
    ('Trim & waveform', 'z'), ('Sample settings', 'e'), ('Control strip', 'strip'), ('Slot mixer', 'mixer'),
    ('Edit history', 'history'), ('Undo', 'u'), ('Redo', 'redo'), ('Lock / unlock pad', 'lock'),
    ('Record performance', 'mix_wave'),
    ('Copy pad', chr(25)), ('Paste pad', chr(16)), ('Paste sound only', chr(1)),
    ('Next empty recording', chr(14)), ('Resample mix', chr(18)),
    ('Quick recording settings', ':'), ('Key Mode', 'c'), ('Effects', 'y'),
    ('Banks', 'g'), ('Controllers', 'devices'), ('Audio settings', 'a'),
    ('MIDI settings and Learn', 'm'), ('Input and monitoring', 'o'), ('All settings', 'settings'),
    ('Diagnostics', 'w'), ('Help', 'h'), ('Save bank', 'k'),
    ('Step sequencer', ';'), ('Stop all sounds', chr(27)), ('Quit', 'q'))
LABELS = dict((key, label) for label, key in ITEMS)

GROUPS = {
    'Pads': ('history', 'redo', 'u', 'lock', 'z', 'e', 'strip', 'mixer', chr(25), chr(16), chr(1), 'c'),
    'Record': ('mix_wave', chr(14), chr(18), ':', 'o'),
    'Banks': ('g', 'k'),
    'Sequencer': (';',),
    'Sound': ('y', 'a'),
    'Connections': ('devices', 'm'),
    'System': ('settings', 'w', 'h', chr(27), 'q'),
}



def palette(theme):
    import terminal_style
    terminal_style.stop()
    if theme == 'mono':
        return {}
    colors = [4, 2, 1, 3, 5, 6] if theme == 'classic' else [6, 2, 1, 3, 4, 5]
    try:
        if not curses.has_colors():
            return {}
        if theme == 'studio' and getattr(curses,'COLORS',0) >= 256 and getattr(curses,'COLOR_PAIRS',0) >= 48:
            return terminal_style.studio()
        try:
            curses.use_default_colors()
            background = -1
        except curses.error:
            background = 0
        result = {}
        for n, (state, color) in enumerate(zip(
                ('READY', 'PLAY', 'REC', 'ARM', 'LOOP', 'WAIT'), colors), 1):
            curses.init_pair(n, color, background)
            result[state] = curses.color_pair(n)
        # Reserve one pair per colour so changing a pad never recolours other rows.
        import rgb_matrix
        for pair,(name,rgb) in enumerate(rgb_matrix.COLORS.items(),7):
            if pair >= getattr(curses,'COLOR_PAIRS',0) or not rgb:
                continue
            if curses.COLORS >= 256:
                r,g,b = (round(((rgb >> shift)&255)/51) for shift in (16,8,0))
                code = 16+36*r+6*g+b
            else:
                code = dict(Blue=4,Green=2,Purple=5,Red=1,Yellow=3,Cyan=6,
                            White=7,Orange=3,Pink=5,Mint=6)[name]
            curses.init_pair(pair,code,background)
            result[rgb] = curses.color_pair(pair)
        return result
    except curses.error:
        return {}


def meter(peak, width=9):
    count = min(width, round(width*peak/32768))
    return '[' + '#'*count + '.'*(width-count) + ']'


def progress(bank, slot):
    with bank.lock:
        start, end = bank.bounds(slot)
        size = end-start
        if not size:
            return 0
        pos = bank.positions[slot]
        if pos < bank.lengths[slot]:
            return (pos-start)/size
        if bank.starts[slot] is not None:
            elapsed = bank.clock - bank.starts[slot]
            size = bank.duration(slot, size)
            return min(1, max(0, elapsed) % bank.period(size)/size)
        return next((v[1]/size for v in bank.voices.values() if v[0] == slot), 0)


ROOT = ('General Settings', 'Sampi Config', 'Quick Settings', *GROUPS)


class Menu:
    def __init__(self):
        self.open = False
        self.row = 0
        self.favorite = ''
        self.parent = False
        self.group = None
        self.group_row = 0
        self.general_row = 0
        self.edit_general = False
        self.back = BackRow()
        self.quick_panel = False
        self.pinned = set()

    def entries(self):
        items = tuple(item for item in ITEMS if self.group is None or item[1] in GROUPS[self.group])
        return sorted(items, key=lambda item: item[1] != self.favorite) if self.favorite else items

    def draw(self, win, controls, midi):
        if self.open == 'general':
            import grid_keys
            rows = []
            for key in grid_keys.GENERAL_SETTINGS:
                _, _, label, value = grid_keys.strip_parts(controls, key)
                rows.append(f'{label:<15} {value}')
            self.back.draw(win, 'Sampi / General Settings', rows, self.general_row,
                   'Changes apply immediately.', footer=('Up/Down adjust  Left done' if self.edit_general else 'Up/Down move  Right edit  Left back'))
            return
        if self.open == 'history':
            bank = controls.bank
            with bank.lock:
                undo = list(bank.undo_stack) + ([bank.previous] if isinstance(bank.previous, list) else [])
                rows = []
                for action, groups in [('Undo', undo), ('Redo', bank.redo_stack)]:
                    for n, entries in enumerate(reversed(groups), 1):
                        for i, data, pad, level in entries:
                            what = 'settings' if data is None else f'{len(data)/bank.sample_rate:.2f}s'
                            rows.append(f'{action} {n}  Pad {i+1:02}  {what}  {pad.name}')
            self.history_size = max(1, len(rows))
            self.history_row = min(self.history_row, self.history_size-1)
            self.back.draw(win, 'Pads / History', rows or ['No edits yet'], self.history_row,
                   '1 is the next edit. Paired rows move together.', footer='Up/Down scroll  Esc back')
            return
        if self.open == 'strip':
            import grid_keys
            bank = controls.bank
            keys = grid_keys.strip_items(bank)
            name, position, _ = grid_keys.strip_heading(bank)
            self.back.draw(win, 'Main menu / ' + name + ' strip', [('* ' if k in self.pinned else '  ') + grid_keys.strip_group(k) + ' / ' + grid_keys.strip_label(k) for k in keys],
                   position-1, 'F pin  * next pin  Left/right jump group  Up/down browse', footer='Enter select  Esc back')
            return
        if self.open == 'devices':
            rows = ['MIDI  ' + str(midi or 'Off'), controls.pad_status or 'Terminal keyboard']
            rows.extend(getattr(controls, 'device_rows', []))
            self.back.draw(win, 'Sampi / Controllers', rows, min(self.device_row, len(rows)-1),
                   '+ connected   - paired offline   Manage in sampi-config > Bluetooth.', footer='Esc back  Up/Down scroll')
            return
        if self.group is None:
            rows = [name + ' >' for name in ROOT]
            self.back.draw(win, 'Sampi / Main menu', rows, self.group_row,
                   'Choose a category. Audio stays live.', footer='Enter open  Tab close  Up/Down move')
            return
        rows = []
        for name, key in self.entries():
            import grid_keys
            tag = 'Esc' if key == chr(27) else grid_keys.letter_tag(controls,key.upper()) if len(key) == 1 else ''
            if len(key) == 1 and ord(key) < 27:
                tag = 'Ctrl+' + chr(64+ord(key))
            if key == 'mix_wave' and getattr(controls.bank, 'mix_writer', None) and controls.bank.mix_writer.active:
                name = 'Stop performance WAV'
            if key == 'strip' and controls.bank.record_button.strip:
                name = 'Record strip'
            rows.append(('* ' if key == self.favorite else '  ') + name.ljust(22) + tag)
        hint = 'F pins a favorite for this session. Audio stays live.'
        if self.group == 'Pads' and controls.bank.clipboard:
            source, _, pad, _ = controls.bank.clipboard
            hint = f'Copied pad {source+1:02} {pad.name or ""} | destination {controls.selected+1:02}'

        if self.group == 'Record':
            hint = 'R arms a take. Press a pad to start. Record performance saves the full output.'
        elif self.group == 'Connections':
            hint = 'Pair and reconnect devices in sampi-config > Bluetooth.'
        elif self.group == 'Banks':
            hint = 'K saves your bank. G opens the bank browser.'
        if controls.navigator:
            hint = 'Keypad navigation active. Other pads keep playing.'
        if self.group in ('Banks', 'Record'):
            hint = grid_keys.hints(controls,hint)
        self.back.draw(win, 'Sampi / Main menu / ' + self.group, rows, self.row, hint,
               footer='Enter open  Esc back  Tab close  Up/Down move')

    def position(self, c):
        if self.open == 'general':
            import grid_keys
            return self.general_row, len(grid_keys.GENERAL_SETTINGS)
        if self.open == 'history':
            return self.history_row, self.history_size
        if self.open == 'strip':
            import grid_keys
            _, position, count = grid_keys.strip_heading(c.bank)
            return position-1, count
        if self.open == 'devices':
            return self.device_row, 2+len(c.device_rows)
        if self.group is None:
            return self.group_row, len(ROOT)
        return self.row, len(self.entries())

    def press(self, c, key):
        code = ord(key) if isinstance(key, str) and len(key) == 1 else key
        if not (self.open == 'general' and self.edit_general):
            code = self.back.handle(code, *self.position(c))
            if code is None:
                return
        if self.open == 'general' and code != 9:
            import grid_keys
            keys = grid_keys.GENERAL_SETTINGS
            if code in CANCEL or code == curses.KEY_LEFT:
                if self.edit_general:
                    self.edit_general = False
                else:
                    self.open = True
            elif code in ENTER or code == curses.KEY_RIGHT:
                self.edit_general = not self.edit_general
            elif self.edit_general:
                if code in (curses.KEY_UP, curses.KEY_DOWN):
                    grid_keys.adjust_strip(c, 1 if code == curses.KEY_UP else -1, key=keys[self.general_row])
            elif code in NAV:
                self.general_row = navigate(c.win, code, self.general_row, len(keys))
            return
        if self.open != 'strip':
            if code == curses.KEY_LEFT:
                code = 27
            elif code == curses.KEY_RIGHT and self.open is True and self.group is None:
                code = 10
        if code == 9:
            self.open = self.parent = False
            self.group = None
            return
        if self.open == 'history':
            if code in CANCEL:
                self.open = True
            elif code in NAV:
                self.history_row = navigate(c.win, code, self.history_row, self.history_size)
            return
        if self.open == 'strip':
            import grid_keys
            bank = c.bank
            keys = grid_keys.strip_items(bank)
            current = grid_keys.strip_key(bank)
            if key in ('f', 'F'):
                self.pinned.symmetric_difference_update([current])
            elif code != 27 and key in ('*', curses.KEY_LEFT, curses.KEY_RIGHT):
                direction = -1 if key == curses.KEY_LEFT else 1
                for step in range(1, len(keys)):
                    other = keys[(keys.index(current)+step*direction) % len(keys)]
                    if (other in self.pinned if key == '*' else grid_keys.strip_group(other) != grid_keys.strip_group(current)):
                        grid_keys.move_strip(c, step*direction, 0)
                        break
            elif code in CANCEL:
                self.open = True
            elif code in ENTER:
                if current == 'menu':
                    c.open_strip_menu()
                else:
                    self.open = self.parent = False
            elif code in NAV:
                _, position, count = grid_keys.strip_heading(bank)
                index = navigate(c.win, code, position-1, count)
                if index != position-1:
                    grid_keys.move_strip(c, index+1-position, 0)
            return
        if self.open == 'devices':
            if code in CANCEL:
                self.open = True
            elif code in NAV:
                self.device_row = navigate(c.win, code, self.device_row, 2+len(c.device_rows))
            return
        if self.group is None:
            if code in CANCEL:
                self.open = self.parent = False
            elif code in NAV:
                self.group_row = navigate(c.win, code, self.group_row, len(ROOT))
            elif code in ENTER:
                choice = ROOT[self.group_row]
                if choice == 'General Settings':
                    self.edit_general = False
                    self.open = 'general'
                    return
                if choice == 'Quick Settings':
                    panel = getattr(c.bank, 'panel', None)
                    if panel is None:
                        return c.say('Standalone panel unavailable')
                    self.open = False
                    self.quick_panel = True
                    panel.open_quick()
                    return
                if choice == 'Sampi Config':
                    return 'settings'
                self.group = choice
                self.row = 0
            return
        if code in CANCEL:
            self.group = None
            self.row = 0
            return
        if code in NAV:
            self.row = navigate(c.win, code, self.row, len(self.entries()))
            return
        _, action = self.entries()[self.row]
        if key in ('f', 'F'):
            self.favorite = '' if action == self.favorite else action
            self.row = 0
            return
        if code not in ENTER:
            return
        self.open = False
        if action == 'history':
            self.history_row, self.history_size = 0, 1
            self.open = 'history'
        elif action == 'redo':
            c.say('Redone' if c.bank.redo() else 'No available redo')
        elif action == 'lock':
            import samples
            i = c.selected
            try:
                samples.edit(c.bank, i, 'settings', {'locked': not c.bank.pads[i].locked})
                c.say('Pad locked' if c.bank.pads[i].locked else 'Pad unlocked')
            except ValueError as exc:
                c.say(str(exc))
        elif action == 'mix_wave':
            writer = c.bank.mix_writer
            if writer.worker:
                writer.close()
                c.say(writer.error or f'Saved {writer.path}')
            else:
                try:
                    writer.start()
                    c.say('Recording performance to WAV')
                except OSError as exc:
                    c.say(str(exc))
        elif action == 'strip':
            self.open = 'strip'
        elif action == 'devices':
            self.device_row = 0
            self.open = 'devices'
        elif action == 'settings':
            return 'settings'
        elif action == 'mixer':
            c.slot_page, c.mode = True, 'live'
            c.live_row = 0
            self.parent = True
        else:
            if action == ':':
                c.slot_page, c.live_row = False, 0
            result = c.press(action, physical=False)
            self.parent = c.mode in ('live', 'trim', 'help', 'seq', 'inputs') or c.monitor
            return result


def update(c, midi):
    b = c.bank
    job = getattr(b, 'stretch_job', None)
    if job is not None and job.done():
        b.stretch_job = None
        error = job.exception()
        c.say(str(error) if error else 'Stretch complete. U undoes.')
    if c.menu.quick_panel:
        panel = b.panel
        if not panel.open or (not panel.inside and not panel.edit):
            c.menu.quick_panel = False
            if panel.open:
                panel.midi_menu(False)
                c.menu.open = True
    status = getattr(b, 'hardware_status', None)
    if status and status.until > time.monotonic() and status.until != getattr(c, 'status_seen', None):
        c.status_seen = status.until
        if not b.recording and c.until <= time.monotonic():
            c.say(' '.join(status.message.split()))
    state = (c.pad_status, tuple(getattr(midi, 'ports', {}).copy()))
    if state != c.connections:
        if c.connections is not None and not status:
            c.say('Controllers updated  ' + c.pad_status + '  ' + str(midi or ''))
        c.connections = state
    if b.target != c.take:
        if c.take is not None and b.lengths[c.take] and not b.armed:
            c.say(f'Pad {c.take+1:02}  {b.lengths[c.take]/b.sample_rate:.2f}s  {b.live_notice}')
        c.take = b.target
    if b.last_adjustment != c.adjustment:
        c.adjustment = b.last_adjustment
        c.say(c.adjustment[1])


def monitor_button(line, c, top=0, compact=False):
    router = getattr(c.bank, 'inputs', None)
    if not router or c.bank.readonly:
        return 0
    label = router.monitor_label
    if compact:
        label = label.replace('LIVE ', '').replace('REC ', 'R')
    text = "[' " + ('MON' if compact else 'Monitor') + ' ' + label + ']'
    line(1, 0, text, c.colors.get('focus' if getattr(router,'level',0) else 'card_detail',
                                curses.A_REVERSE) | curses.A_BOLD)
    c.monitor_button = (top+1, 0, len(text))
    return len(text)+1


def draw_strip(line, controls, row, width):
    if 'focus' in controls.colors:
        import terminal_style
        return terminal_style.strip(line,controls,row,width)
    import grid_keys
    text = grid_keys.strip_text(controls, width)
    line(row, 0, text.center(width-1), curses.A_REVERSE | curses.A_BOLD)


def pad_attr(c, i, state, selected):
    colors = getattr(c.bank,'pad_colors',{})
    key = {'READY':'loaded','EMPTY':'empty','LOOP':'loop','WAIT':'queued',
           'PLAY':'playing','REC':'recording','ARM':'armed'}.get(state)
    rgb = colors.get(key)
    if state=='READY':
        rgb = colors.get(f'pad_{i+1}',rgb)
    if selected and 'selected' in c.colors:
        return c.colors.get(('selected',rgb),c.colors.get(('selected',state),c.colors['selected'])) | curses.A_BOLD
    attr = c.colors.get(rgb,c.colors.get(state,0))
    return attr | curses.A_UNDERLINE | curses.A_BOLD if selected else attr


def bar(fraction, width):
    filled = max(0, min(width, round(width*fraction)))
    return '#'*filled + '.'*(width-filled)


def compact_detail(line, c, start, space, width, selected, pad, take):
    """Use spare rows only. Never cover navigation, warnings or a pad."""
    if space <= 0:
        return
    b = c.bank
    state, n = pad
    cols = width-1
    strong = curses.A_BOLD | c.colors.get('section',0)
    detail = c.colors.get('muted',0)
    if take:
        armed = take.state == 'WAIT'
        attr = c.colors.get('armed' if armed else 'record', curses.A_REVERSE)
        if space >= 2 or armed:
            label = (f'Listening at {b.trigger_db} dBFS' if armed else
                     f'{take.elapsed:.1f}s / {take.limit/take.rate:.1f}s')
            if take.clipped:
                label = 'CLIP  ' + label
            line(start,0,label, strong)
            start += 1
        if not armed:
            line(start,0,bar(take.frames/max(1,take.limit),cols),attr|curses.A_BOLD)
        return
    name = b.pads[selected].name or (b.names[selected] if b.names else '')
    if not n:
        name = 'Empty'
    speed = max(b.sample_rate,1)
    right = f' {n/speed:.2f}s' if n else ''
    title = f'{selected+1:02}  ' + (name or 'Sample')
    line(start,0,title[:cols-len(right)].ljust(cols-len(right)) + right, strong)
    if space >= 2 and n:
        settings = b.pads[selected]
        mode = 'KEY' if selected == b.key_slot else settings.mode.upper()
        line(start+1,0,f'{mode}  {b.levels[selected]}%  {settings.pitch:+}st',detail)
    if space >= 3 and state in ('PLAY','LOOP'):
        line(start+2,0,bar(progress(b,selected),cols),c.colors.get('meter',0))


def compact(line, c, pads, selected, dirty, width, height, glitches=None):
    b = c.bank
    writer = getattr(b, 'mix_writer', None)
    title = 'WAV REC' if writer and writer.active else (getattr(b.project, 'stem', '') or 'Sampi')
    if b.pads[selected].locked:
        title += ' LOCK'
    if width < 36 and dirty == 'BANK UNSAVED':
        dirty = 'UNSAVED'
    power = getattr(b, 'power', None)
    if power and power.reading.badge:
        title = power.reading.badge+'  '+title
    suffix = f' {selected+1:02} {dirty}  {c.gain.level}%'
    title = title[:max(1, width-len(suffix)-1)]
    line(0, 0, (title + suffix).ljust(width-1), curses.A_BOLD | c.colors.get('header',0))
    x = monitor_button(line, c, compact=True)
    import record_feedback
    warning = record_feedback.warning(b)
    take = record_feedback.snapshot(b)
    if take:
        detail = f' {take.remaining:.1f}s left' if take.state != 'WAIT' else f' {b.trigger_db}dB'
        status = take.short()
        if len(status) + len(detail) < width-x:
            status += detail
        if take.clipped and width-x <= len(status):
            status = f'CLIP {take.percent}%'
        line(1, x, status, curses.A_BOLD | c.colors.get('REC',0))
    elif warning:
        line(1, x, warning + '  '+meter(b.peak, 4), curses.A_BOLD | c.colors.get('REC',0))
    elif width-x < 24:
        size = min(5, (width-x-8)//2)
        line(1, x, 'I'+meter(b.peak, size)+' O'+meter(b.out_peak, size))
    else:
        line(1, x, 'In '+meter(b.peak, 5)+' Out '+meter(b.out_peak, 5))
    import pad_layout
    grid = pad_layout.grid(b)
    for i in grid.slots(selected):
        row, col = grid.cell(i)
        state = pads[i][0]
        cell = (width-1)//grid.cols
        role = 'KEY' if i == b.key_slot else {'READY':'RDY','EMPTY':'-'}.get(state,state)
        if cell < 7:
            role = {'PLAY':'PLY','LOOP':'LP','WAIT':'Q'}.get(role,role)
        label = f'{i+1:02}{role}'
        if 'focus' in c.colors:
            tag = '>' if i==selected else ' '
            if cell >= 9:
                label = f'{i+1:02} {role}'
            label = (tag+label)[:cell].ljust(max(0,cell-1))
        line(2+row, col*cell, label, pad_attr(c,i,state,i==selected))
    compact_detail(line,c,grid.rows+2,height-grid.rows-5,width,selected,pads[selected],take)
    from plug_detect import connections
    audio = connections(b, glitches)[0]
    router = getattr(b, 'inputs', None)
    input_offline = bool(router and not b.readonly and
                         (router.error or b.input_offline))
    output_offline = audio == 'Output unavailable'
    connection_notice = (
        'Reconnecting | W details' if getattr(glitches, 'reconnecting', '') else
        'INPUT/OUTPUT OFF | O W' if input_offline and output_offline else
        'INPUT OFF | O input' if input_offline else
        'OUTPUT OFF | W details' if output_offline else '')
    info = c.notice if c.until > time.monotonic() else (
        b.record_button.prompt if b.record_button.source is not None else
        'RECORDING | finish with record' if b.recording else
        connection_notice or
        ('Empty | R record' if not b.lengths[selected] and not b.readonly else
         'P play E edit K save bank'))
    if c.mode == 'quit':
        info = 'Q again discards | K save'
    elif c.mode == 'delete':
        info = f'D again deletes pad {selected+1}'
    if height >= grid.rows + 5:
        import grid_keys
        if not (c.until > time.monotonic()) or c.mode in ('quit','delete'):
            info = grid_keys.hints(c,info)
        line(height-3, 0, info)
    draw_strip(line, c, height-2, width)
    import grid_keys
    guide = '←→ Browse  ↑↓ Adjust  H Help' if width >= 29 else '←→ Pick  ↑↓ Set  H Help'
    line(height-1, 0, grid_keys.hints(c,guide), curses.A_BOLD | c.colors.get('section',0))
