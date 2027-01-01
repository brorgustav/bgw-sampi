"""Nonblocking performance navigation and low-cost terminal indicators."""
import curses
import time
from sampler_menu import BackRow, navigate, NAV, ENTER, CANCEL
from live_menu import ROOT, labels
import quick_settings
import key_strip
import pad_layout
import loop_launch
import sound_layers as layers

GROUPS = {
    # Lightweight terminal fallback for sessions with no live panel.
    'Settings': (('Shortcuts', 'general'), ('Audio', 'a'), ('Controllers', 'm'),
                 ('Connections', 'devices'), ('All settings', 'settings')),
    'Pad': (
        ('Trim & waveform', 'z'), ('Pad editor', 'e'),
        ('Control strip', 'strip'), ('Slot mixer', 'mixer'),
        ('Layers', 'Layers'), ('Key Mode', 'Key Mode'),
        ('Files and presets', 'Files and presets'), ('Copy and history', 'Copy and history'),
    ),
    'Layers': (('Layer A', 'layer_a'), ('Layer B', 'layer_b'), (layers.LINK, 'layer_both')),
    'Key Mode': (('Key Mode', 'c'), ('Chords', 'chord_settings')),
    'Files and presets': (('Sample tools', 'sample_tools'), ('Slot presets', 'slot_presets'),
                          (quick_settings.LABELS['sample_lock'], 'lock')),
    'Copy and history': (('Copy pad', chr(25)), ('Paste pad', chr(16)), ('Paste sound only', chr(1)),
                         ('Copy both', 'copy_both'), ('Paste both', 'paste_both'),
                         ('Undo', 'u'), ('Redo', 'redo'), ('Edit history', 'history')),
    'Record': (
        ('Arm a pad', 'r'), ('Record to empty pad', chr(14)),
        ('Input and monitoring', 'o'), ('Recording settings', 'record_settings'),
        ('Resample mix to pad', chr(18)), ('Record mix to WAV', 'mix_wave'),
    ),
}


def palette(theme, accent='Mint'):
    import terminal_style
    terminal_style.stop()
    if theme == 'mono':
        return {}
    colors = [4, 2, 1, 3, 5, 6] if theme == 'classic' else [6, 2, 1, 3, 4, 5]
    try:
        if not curses.has_colors():
            return {}
        if theme == 'studio' and getattr(curses,'COLORS',0) >= 256 and getattr(curses,'COLOR_PAIRS',0) >= 48:
            return terminal_style.studio(accent)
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
        pos = bank.display_position(slot)
        if pos < bank.lengths[slot]:
            return min(1, max(0, (pos-start)/size))
        if bank.starts[slot] is not None:
            elapsed = bank.clock - bank.starts[slot]
            size = bank.duration(slot, size)
            return min(1, max(0, elapsed) % bank.period(size)/size)
        group = bank.key_group.groups.get(slot)
        if group and group.voices:
            a, z = bank.key_bounds(slot)
            return next(reversed(group.voices.values()))[1] / max(1, z-a)
        return 0


class Menu:
    def __init__(self, *, pad_ab=False):
        self.pad_ab = pad_ab
        self.open = False
        self.row = 0
        self.favorite = ''
        self.parent = False
        self.group = None
        self.section = None
        self.group_row = 0
        self.general_row = 0
        self.edit_general = False
        self.back = BackRow()
        self.pinned = set()

    def entries(self):
        items = GROUPS.get(self.section or self.group, ())
        if not self.pad_ab:
            items = tuple((name, key) for name, key in items if key not in (
                'Layers', 'layer_a', 'layer_b', 'layer_both', 'copy_both', 'paste_both'))
            if self.section == 'Key Mode':
                items += (('Layer two pads', chr(11)),)
        return sorted(items, key=lambda item: item[1] != self.favorite) if self.favorite else items

    def draw(self, win, controls, midi):
        if self.open == 'general':
            import grid_keys
            rows = []
            for key in grid_keys.GENERAL_SETTINGS:
                if key == 'sample_lock':
                    label = quick_settings.LABELS[key]
                    value = quick_settings.lock_value(controls.bank, controls.sound)
                else:
                    _, _, label, value = grid_keys.strip_parts(controls, key)
                rows.append(f'{label:<15} {value}')
            message = 'Changes apply immediately.'
            footer = 'Up/Down adjust  Left done' if self.edit_general else 'Up/Down move  Right edit  Left back'
            if grid_keys.GENERAL_SETTINGS[self.general_row] == 'sample_lock':
                message = controls.notice if controls.until > time.monotonic() else 'Protect this sample from recording over it.'
                footer = 'Enter toggle  Left back'
            self.back.draw(win, quick_settings.TITLE, rows, self.general_row, message, footer=footer)
            return
        if self.open == 'history':
            rows = controls.bank.history_rows()
            self.history_size = len(rows)
            self.history_row = min(self.history_row, self.history_size-1)
            hint = controls.notice if controls.until > time.monotonic() else 'Includes sequencer and pad edits.'
            self.back.draw(win, 'Pads / History', rows, self.history_row, hint,
                           footer='Enter undo/redo   Up/Down scroll  Esc back')
            return
        if self.open == 'strip':
            import grid_keys
            bank = controls.bank
            keys = grid_keys.strip_items(bank)
            name, position, _ = grid_keys.strip_heading(bank)
            self.back.draw(win, 'Main menu / ' + name + ' strip', [('* ' if k in self.pinned else '  ') + grid_keys.strip_group(k) + ' / ' + grid_keys.strip_label(k) for k in keys],
                   position-1, 'F pin  * next pin  Up/down browse',
                   footer='← back  → choose  Enter select' if self.group is None else '←→ jump group  Enter select  Esc back')
            return
        if self.open == 'devices':
            rows = ['MIDI  ' + str(midi or 'Off'), controls.pad_status or 'Terminal keyboard']
            rows.extend(getattr(controls, 'device_rows', []))
            self.back.draw(win, 'Sampi / Controllers', rows, min(self.device_row, len(rows)-1),
                   '+ connected   - paired offline   Manage in sampi-config > Bluetooth.', footer='Esc back  Up/Down scroll')
            return
        if self.group is None:
            rows = [name + ' >' for name in labels(controls.bank)]
            self.back.draw(win, 'Sampi / Main menu', rows, self.group_row,
                   'Choose a category. Audio stays live.', footer='Enter open  Tab close  Up/Down move')
            return
        rows = []
        for name, key in self.entries():
            import grid_keys
            tag = 'Esc' if key == chr(27) else grid_keys.letter_tag(controls,key.upper()) if len(key) == 1 else ''
            if len(key) == 1 and ord(key) < 27:
                tag = 'Ctrl+' + chr(64+ord(key))
            if controls.ssh and key in grid_keys.CLIPBOARD_KEYS:
                tag = ''
            if key in GROUPS:
                tag = '>'
            if key == 'r' and controls.bank.record_button.source:
                name = 'Finish take' if controls.bank.recording else 'Arm / cancel'
            if key == 'mix_wave' and getattr(controls.bank, 'mix_writer', None) and controls.bank.mix_writer.active:
                name = 'Stop mix WAV'
            if key == 'strip':
                import grid_keys
                name = grid_keys.strip_heading(controls.bank)[0] + ' strip'
            if key == 'chord_settings':
                tag = controls.bank.chords.preset if controls.bank.chords.enabled else 'Off'
            if key == 'lock':
                name += '  ' + quick_settings.lock_value(controls.bank, controls.sound)
            if key in ('layer_a', 'layer_b'):
                side = key[-1].upper()
                name += '  ' + controls.bank.layer_title(side)
                tag = 'Editing' if controls.bank.layer_label == side else ('(' if side == 'A' else ')')
            elif key == 'layer_both':
                tag = 'Editing' if controls.bank.layers_linked else 'Link settings'
            rows.append(('* ' if key == self.favorite else '  ') + name.ljust(21) + ' ' + tag)
        hint = grid_keys.hints(controls, 'Project edits  •  K on the grid saves this project.')
        if self.group == 'Pad' and controls.bank.clipboard:
            source, _, pad, _ = controls.bank.clipboard
            origin = 'WAV' if source is None else f'pad {layers.label(source)}'
            hint = f'Copied {origin} {pad.name or ""} | destination {layers.label(controls.sound)}'

        if self.group == 'Pad' and self.entries()[self.row][1] == 'chord_settings':
            hint = 'Sampler / Chords. Play chords in Key Mode or with a split keyboard.'
        if self.group == 'Record':
            action = self.entries()[self.row][1]
            hint = {
                'r': 'R arms. Press a pad to start.',
                chr(14): 'Start a take on the next empty pad.',
                'o': 'Choose the source and listen to the input.',
                'record_settings': 'Settings / Sampler / Recording. Changes save automatically.',
                chr(18): 'Capture sampler output on an empty pad.',
                'mix_wave': 'Save the full output as a separate WAV file.',
            }[action]
            if action == 'r':
                hint = grid_keys.hints(controls,hint)
        title = labels(controls.bank)[self.group_row]
        if self.group == 'Pad':
            from sample_menu import heading
            action = self.entries()[self.row][1]
            title = heading(controls.bank, self.section, 'paste' if action in (chr(16), chr(1)) else action)
            if action == 'copy_both':
                hint = 'Copy both sounds, tuning, envelopes, blend and pad chords.'
            elif action == 'paste_both':
                pair = controls.bank.pair_clipboard
                hint = (f'Paste {pair[0]+1:02} A+B to {controls.bank.control_slot+1:02} A+B. Undo restores both.'
                        if pair else 'Choose Copy both on a pad with A and B loaded first.')
        self.back.draw(win, 'Sampi / ' + title, rows, self.row, hint,
               footer='Enter open  Esc back  Tab close  F pin')

    def toggle_lock(self, c):
        try:
            c.say(c.bank.toggle_sample_lock(c.sound))
        except ValueError as exc:
            c.say(str(exc))

    def resume(self, c):
        """Return to the row that opened the editor, including on the LCD."""
        self.parent = self.back.selected = False
        panel = getattr(c.bank, 'panel', None)
        if self.group is None and panel:
            self.open = False
            panel.enter()
            panel.group = self.group_row
            panel.poll()
        else:
            self.open = True

    def choose(self, c, index):
        """Enter a terminal editor from the shared main menu."""
        self.section = None
        self.group_row, self.row = index, 0
        self.open = self.parent = self.back.selected = False
        choice = ROOT[index]
        self.group = None
        if choice == 'Pad' and not c.bank.pad_ready(c.selected) and not c.bank.clipboard:
            if c.command('e') == 'sample':
                return 'empty_pad'
        elif choice in GROUPS:
            self.group, self.open = choice, True
        elif choice == 'Sequencer':
            c.command(';')
            self.parent = True
        elif choice == 'Projects':
            return c.command('g')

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
        import grid_keys
        code = ord(key) if isinstance(key, str) and len(key) == 1 else key
        if not (self.open == 'general' and self.edit_general):
            code = self.back.handle(code, *self.position(c))
            if code is None:
                return
        if self.open == 'general' and code != 9:
            keys = grid_keys.GENERAL_SETTINGS
            if code in CANCEL or code == curses.KEY_LEFT:
                if self.edit_general:
                    self.edit_general = False
                else:
                    self.open = True
            elif code in ENTER or code == curses.KEY_RIGHT:
                if keys[self.general_row] == 'sample_lock':
                    self.toggle_lock(c)
                else:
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
            elif code == curses.KEY_RIGHT:
                code = 10
        if code == 9:
            self.open = self.parent = False
            self.group = self.section = None
            return
        if self.open == 'history':
            if code in CANCEL:
                self.open = True
            elif code in ENTER and self.history_row < 2:
                c.say(c.bank.latest_edit(bool(self.history_row)))
            elif code in NAV:
                self.history_row = navigate(c.win, code, self.history_row, self.history_size)
            return
        if self.open == 'strip':
            bank = c.bank
            keys = grid_keys.strip_items(bank)
            current = grid_keys.strip_key(bank)
            if key in ('f', 'F'):
                self.pinned.symmetric_difference_update([current])
            elif code != 27 and key in ('*', curses.KEY_LEFT, curses.KEY_RIGHT) and (
                    self.group is not None or key == '*'):
                direction = -1 if key == curses.KEY_LEFT else 1
                for step in range(1, len(keys)):
                    other = keys[(keys.index(current)+step*direction) % len(keys)]
                    if (other in self.pinned if key == '*' else grid_keys.strip_group(other) != grid_keys.strip_group(current)):
                        grid_keys.move_strip(c, step*direction, 0)
                        break
            elif code in CANCEL or code == curses.KEY_LEFT:
                self.open = self.group is not None
            elif code in ENTER or code == curses.KEY_RIGHT:
                if current == 'menu':
                    c.open_strip_menu()
                elif current in key_strip.PAGES:
                    grid_keys.adjust_strip(c, 1)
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
                self.open = self.group == 'Settings'
            elif code in NAV:
                self.device_row = navigate(c.win, code, self.device_row, 2+len(c.device_rows))
            return
        if self.group is None:
            if code in CANCEL:
                self.open = self.parent = False
            elif code in NAV:
                self.group_row = navigate(c.win, code, self.group_row, len(ROOT))
            elif code in ENTER:
                return self.choose(c, self.group_row)
            return
        if code in CANCEL:
            if self.section:
                previous, self.section = self.section, None
                self.row = next(i for i, (_, key) in enumerate(self.entries()) if key == previous)
                return
            self.group = None
            self.row = 0
            self.resume(c)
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
        if action in GROUPS:
            self.section, self.row = action, 0
            return
        self.open = False
        if action in ('layer_a','layer_b','layer_both'):
            c.say(c.bank.select_layer('A+B' if action == 'layer_both' else action[-1].upper()))
        elif action == 'general':
            self.edit_general = False
            self.general_row = 0
            self.open = 'general'
        elif action == 'devices':
            self.device_row = 0
            self.open = 'devices'
        elif action == 'settings':
            return 'settings'
        elif action == 'sample_tools':
            if c.open_tools():
                self.parent = True
        elif action == 'history':
            self.history_row, self.history_size = 0, 1
            self.open = 'history'
        elif action == 'redo':
            c.say('Redone' if c.bank.redo() else 'No available redo')
        elif action == 'lock':
            self.toggle_lock(c)
        elif action in (*grid_keys.CLIPBOARD_KEYS, 'copy_both', 'paste_both'):
            return c.shortcut(action)
        elif action == 'mix_wave':
            from performance_wave import toggle
            toggle(c.bank, c)
        elif action == 'strip':
            self.open = 'strip'
        elif action == 'mixer':
            c.slot_page, c.mode = True, 'live'
            c.live_row = 0
            self.parent = True
        elif action in ('record_settings', 'chord_settings', 'slot_presets'):
            return action
        else:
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
        if c.take is not None and b.target is None and b.valid_sound(c.take) and b.lengths[c.take] and c.capturing:
            c.say('Take finished')
        c.take = b.target
    c.capturing = b.recording and not b.armed
    event = b.library_notice
    if event and event is not getattr(c, 'library_notice', None) and not b.recording:
        c.library_notice = event
        c.say('  '.join(event[1:]))
    event = b.capture_notice
    if event is not getattr(c, 'capture_notice', None):
        c.capture_notice = event
        if event:
            import grid_keys
            title, status, partial = event
            action = grid_keys.letter_tag(c, 'o')
            hint = f'  {action} then V for partial take' if action != '–' else '  Inputs > V'
            c.say(f'{title}  {status}' + (hint if partial else ''))
    if b.last_adjustment != c.adjustment:
        c.adjustment = b.last_adjustment
        c.say(c.adjustment[1])
    event = b.record_error
    if event is not getattr(c, 'record_error', None):
        c.record_error = event
        if event and time.monotonic() - event[0] < 2:
            c.say('. '.join(event[1:]))
            c.error_until = c.until
        elif c.until == getattr(c, 'error_until', None):
            c.until = 0


def monitor_button(line, c, top=0, compact=False):
    router = getattr(c.bank, 'inputs', None)
    if not router or c.bank.readonly:
        return 0
    label = router.monitor_label
    if compact:
        label = label.replace('LIVE ', '').replace('REC ', 'R')
    shortcut = '"' if c.bank.pad_layout == pad_layout.PIANO else "'"
    text = '[' + shortcut + ' ' + ('MON' if compact else 'Monitor') + ' ' + label + ']'
    line(1, 0, text, c.colors.get('focus' if getattr(router,'level',0) else 'card_detail',
                                curses.A_REVERSE) | curses.A_BOLD)
    c.monitor_button = (top+1, 0, len(text))
    return len(text)+1


def layer_buttons(line, c, row, top, width, info):
    """Keep warnings and edit prompts. Fit the layer selectors in the remaining space."""
    import grid_keys
    import pad_readout
    b = c.bank
    if c.mode or b.recording or b.record_button.source or b.loop_pass or b.seq.bar_take:
        return
    with b.lock:
        pair = pad_readout.layers(b, include_empty=True)
        blending = grid_keys.strip_key(b) == 'layer_balance'
    if not pair or not (pair.a or pair.b or b.has_b or b.layers_linked):
        return
    x = len(info) + 2 if info else 0
    room = width-1-x
    if room < 21:
        return
    middle = 'A+B'
    if room >= 48 and pair.ratio:
        middle += '  ' + ('Edit both' if blending and width >= 54 else pair.ratio)
    middle = ' '+middle+' '
    side = min(28,(room-len(middle)-8)//2)
    def caption(letter, name):
        if side < 9:
            return f' {letter} '
        name = name or 'Empty'
        if len(name) > side-4:
            name = name[:side-5]+'…'
        return f' {letter} {name} '
    entries = (('A', caption('A', pair.a)),('A+B',middle),('B',caption('B',pair.b)))
    size = 8+sum(len(label) for _,label in entries)
    x += max(0,(room-size)//2)
    for action, label in entries:
        active = pair.focus == action
        attr = c.colors.get('focus',curses.A_REVERSE) if active else c.colors.get('card_detail',0)
        text = '['+label+']'
        line(row,x,text,attr | (curses.A_BOLD if active else 0))
        c.grid_buttons.append((top+row,x,x+len(text),action))
        x += len(text)+1


def draw_step(line, controls, row, width):
    """Borrow the strip for a 16-step lane while browsing from the grid."""
    b = controls.bank
    if b.seq.browsed_at is None or controls.mode:
        return False
    from sequence_controls import step_view
    step = step_view(b, time.monotonic())
    if not step:
        return False
    head = f'{step.position}  Pad {step.slot+1:02}'
    for extra in (step.detail, step.transport):
        if len(head)+len(extra)+2 < width:
            head += '  ' + extra
    line(row, 0, head, curses.A_BOLD | controls.colors.get('section',0))
    wide = width >= 58
    x = 0
    for j,mark in enumerate(step.marks()):
        selected = step.column == j
        playing = step.cells[j][2]
        if j and j%4 == 0:
            x += 2 if wide else 1
        cell = f' {mark} ' if wide else mark
        if selected:
            cell = f'[{mark}]'
        attr = curses.A_REVERSE if selected else curses.A_BOLD if mark=='X' else 0
        if playing:
            attr |= curses.A_UNDERLINE | curses.A_BOLD
        line(row+1,x,cell,attr)
        x += len(cell)
    if x+len(step.mode)+1 < width:
        hint = 'Tempo +/-  ' + step.mode
        line(row+1,x+1,hint if x+len(hint)+1 < width else step.mode,controls.colors.get('section',0))
    return True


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
    pulse = curses.A_DIM if state == 'WAIT' and int(time.monotonic()*4) % 2 else 0
    if selected and 'selected' in c.colors:
        return c.colors.get(('selected',rgb),c.colors.get(('selected',state),c.colors['selected'])) | curses.A_BOLD | pulse
    attr = c.colors.get(rgb,c.colors.get(state,0)) | pulse
    return attr | curses.A_UNDERLINE | curses.A_BOLD if selected else attr


def piano_grid(line, c, grid, pads, selected, width, top, stride, *, max_rows=None):
    """Draw staggered pad numbers or notes and return the rows they occupy."""
    b = c.bank
    focus, playing = grid.sounding(b) if grid.pitched else (selected, ())
    step = (width-1) / grid.span
    folded = grid.split and step < 4
    if folded:
        # Use the same two registers as the LCD when all the keys won't fit
        # side by side. Keep a separator even beside a two-digit pad number.
        upper = grid.position(grid.split)[1]
        span = max(grid.position(grid.split-1)[1]+1, grid.span-upper)
        step = (width-1) / span
        limit = max_rows if max_rows is not None else stride * 2
        if step < 3 or limit < 4:
            # Tiny SSH panes have fewer than four rows. Follow the played
            # key in a compact list instead of overwriting adjacent numbers.
            per = max(1, (width-1)//3)
            rows = min(limit, (grid.size+per-1)//per)
            start = max(0, min((focus//per-rows//2)*per, grid.size-rows*per))
            for i in range(start, min(start+rows*per, grid.size)):
                y, x = divmod(i-start, per)
                state = ('PLAY' if i in playing else 'READY') if grid.pitched else pads[i][0]
                text = grid.notes[i].rstrip('-0123456789') if grid.pitched else f'{i+1:02}'
                attr = pad_attr(c, b.control_slot if grid.pitched else i, state, i == focus)
                line(top+y, 3*x, ('>' if i == focus else ' ') + text, attr)
            return rows
        stride = max(1, min(stride//2, limit//4))
    space = max(2, int(step) - int(step >= 4))
    if space < 4 and width < 60:
        stride = 1
    # Leave a separator when the key has room for all three lines.
    rows = stride - int(stride >= 4)
    middle = max(1, (rows-1)//2)
    body = range(1, rows-1 if stride >= 4 else rows)
    studio = 'card' in c.colors
    # Reserve one separator per label, working back from the right edge.
    # A B-start keyboard has an extra natural to fit on the lower row.
    wrap = not folded and width < (30 if grid.cols == 12 else 28) and not grid.pitched
    limits = {}
    next_x = [0, 0, 0]
    if space == 2:
        ends = [width-1] * 3
        for i in reversed(grid.slots(selected)):
            row = 2 if wrap and i >= 16 else grid.cell(i)[0]
            text = grid.notes[i].rstrip('-0123456789') if grid.pitched else str(i+1)
            limits[i] = (row, text, ends[row]-len(text))
            ends[row] -= len(text)+1
    for i in grid.slots(selected):
        row, col = grid.position(i)
        if folded:
            if i < grid.split:
                row += 2
            else:
                col -= upper
        # Round half-cells consistently to keep consecutive sharps apart.
        x, y = int(col*step + .5), top+row*stride
        number = f'{i+1:02}'
        state, size = pads[i]
        if grid.pitched:
            state = 'PLAY' if i in playing else 'READY'
        chosen = i == focus
        attr = pad_attr(c, b.control_slot if grid.pitched else i, state, chosen)
        if state in ('PLAY', 'REC', 'ARM', 'LOOP', 'WAIT'):
            attr |= curses.A_BOLD
        elif not studio and not chosen and state == 'EMPTY':
            attr |= curses.A_DIM
        if stride == 1:
            legend = grid.notes[i] if grid.pitched else number
            if grid.pitched and len(legend) >= (space if folded else int(step)):
                legend = legend.rstrip('-0123456789')
            if space == 2:
                row, legend, limit = limits[i]
                x, y = min(limit, max(x, next_x[row])), top+row
                next_x[row] = x + len(legend)+1
            elif len(legend) < space:
                marker = '>' if chosen else '*' if state in ('PLAY', 'LOOP', 'REC') else ' '
                legend = marker + legend
            line(y, x, legend.center(space), attr)
            continue
        heading = number
        if chosen:
            heading = f'[{number}]' if space >= 4 else '>'+number
        sound = b.display_sound(i)
        desc = b.pads[sound].name or (b.names[sound] if b.names else '') or f'{size/b.sample_rate:.2f}s'
        marks = b.has_b and not grid.pitched and stride >= 5
        if grid.pitched:
            detail = grid.notes[i]
        elif i in (b.key_slot, b.layer_slot):
            detail = 'KEY'
        elif i in b.mute or i in b.solo:
            detail = 'MUTE' if i in b.mute else 'SOLO'
        elif state == 'READY':
            detail = 'LOCK' if b.pads[sound].locked else ('AB ' if not marks and b.paired(i) else '') + desc
        elif state == 'EMPTY':
            detail = '·'
        else:
            detail = state
        style = 'selected' if chosen else 'empty' if state == 'EMPTY' else 'card'
        fill = c.colors.get(style, attr)
        line(y, x, heading.center(space), attr)
        for offset in body:
            text = detail if offset == middle else ''
            if marks and size and offset == middle+1:
                text = ('A' if b.lengths[i] else '·') + ' ' + ('B' if b.secondary_sound(i) else '·')
            line(y+offset, x, text[:space].center(space), fill)
        if stride >= 4:
            extra = ''
            fallback = 'selected_detail' if chosen else 'empty' if state == 'EMPTY' else 'card_detail'
            ink = c.colors.get(fallback, attr)
            if grid.pitched:
                extra = 'PLAY' if i in playing else ''
            elif state in ('PLAY', 'LOOP'):
                extra, ink = bar(progress(b, sound), space), attr
            elif size and detail != desc:
                extra = desc
            elif c.show_notes:
                extra = str(b.first_play_note(b.last_note_channel)+i)
            line(y+rows-1, x, extra[:space].center(space), ink)
    return (4 if folded else grid.rows) * stride + int(wrap)


def bar(fraction, width):
    filled = max(0, min(width, round(width*fraction)))
    return '#'*filled + '.'*(width-filled)


def take_hint(c, width):
    """A complete action fits even on the smallest grid. Read the actual pad owner."""
    import grid_keys
    import record_feedback
    b = c.bank
    button = b.record_button
    if b.recording:
        return record_feedback.instruction(b, c)
    if button.source is not None:
        prompt = button.prompt
        if button.source == ('terminal', None):
            suffix = grid_keys.hints(c, '  ·  then R to finish')
            if len(prompt + suffix) < width:
                return prompt + suffix
            if len(prompt) < width and width >= 32:
                return prompt
            return grid_keys.hints(c, ('LATCH' if button.latched else 'ARMED') + '  Pad then R')
        return prompt
    if c.notice == 'Take finished' and c.until > time.monotonic():
        hint = 'P Listen  K Save  U Undo' if width < 38 else 'Take ready   P Listen   K Save project   U Undo'
        if len(hint) >= width:
            hint = 'P Listen   K Save project   U Undo'
        return grid_keys.hints(c, hint)
    return ''


def arm_guide(c, width):
    """Explain gestures before a pad is chosen. Once started, show its real owner."""
    import grid_keys
    button = c.bank.record_button
    if button.source == ('terminal', None):
        key = grid_keys.letter_tag(c, 'r')
        if key == '–':
            key = 'Record'
        if button.latched:
            return f'Tap pad, {key} to finish'
        guide = f'{key} twice to latch'
        cancel = f'  {key} later cancels'
        return guide + cancel if len(guide + cancel) < width else guide
    if button.latched:
        return 'Tap a pad, then Record to stop' if width >= 31 else 'Tap pad, Record stops'
    return 'Double tap Record to latch' if width >= 27 else 'Double tap to latch'


def compact_meters(c, space):
    import input_modes
    b = c.bank
    router = getattr(b, 'inputs', None)
    if b.readonly:
        source = 'PLAY ONLY'
    elif router:
        source = 'OFFLINE' if router.error or b.input_offline else input_modes.badge(router.mode)
    else:
        source = 'MIC' if not c.virtual else 'BT+APPS' if getattr(c.virtual, 'bluetooth', False) else 'APPS'
    if len(source) > space:
        source = source.replace('APPS', 'APP')
    reduction = b.gain_label(short=True)
    if reduction and len(source) + len(reduction) + 1 <= space:
        source += ' ' + reduction
    room = space - len(source) - 1
    if room >= 22:
        meters = 'In ' + meter(b.peak, 5) + ' Out ' + meter(b.out_peak, 5)
    elif room >= 9:
        size = min(5, (room-7)//2)
        meters = 'I' + meter(b.peak, size) + ' O' + meter(b.out_peak, size)
    elif room >= 5:
        meters = 'I' + bar(b.peak/32768, 1) + ' O' + bar(b.out_peak/32768, 1)
    else:
        return source
    return source + ' ' + meters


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
    if b.record_button.source is not None:
        line(start+space-1, 0, arm_guide(c, width), strong)
        space -= 1
        if not space:
            return
    elif space >= 4 and not b.readonly:
        import grid_keys
        guide = 'R arm  O inputs  G projects  Tab menu' if width >= 35 else 'R arm  O inputs  G projects'
        line(start+space-1, 0, grid_keys.hints(c, guide), detail)
    selected = b.sound_slot(selected)
    n = b.lengths[selected]
    name = b.pads[selected].name or (b.names[selected] if b.names else '')
    if not n:
        name = 'Empty'
    speed = max(b.sample_rate,1)
    right = f' {n/speed:.2f}s' if n else ''
    title = f'{layers.label(selected)}  ' + (name or 'Sample')
    line(start,0,title[:cols-len(right)].ljust(cols-len(right)) + right, strong)
    if space >= 2 and n:
        settings = b.pads[selected]
        mode = 'KEY' if layers.pad_number(selected) == b.key_slot else settings.mode.upper()
        line(start+1,0,f'{mode}  {b.levels[selected]}%  {settings.pitch:+}st',detail)
    if space >= 3 and state in ('PLAY','LOOP'):
        line(start+2,0,bar(progress(b,selected),cols),c.colors.get('meter',0))


def compact(line, c, pads, selected, dirty, width, height, glitches=None):
    b = c.bank
    writer = getattr(b, 'mix_writer', None)
    title = 'WAV REC' if writer and writer.active else (getattr(b.project, 'stem', '') or 'Sampi')
    if b.pads[b.sound_slot(selected)].locked:
        title += ' LOCK'
    if width < 36 and dirty == 'PROJECT UNSAVED':
        dirty = 'UNSAVED'
    power = getattr(b, 'power', None)
    if power and power.reading.badge:
        title = power.reading.badge+'  '+title
    note = b.key_note
    if note and not b.recording:
        if b.chords.capacity:
            note += ' ' + b.chords.capacity
        title = note + '  ' + title
    suffix = f' {selected+1:02}{b.layer_label} {dirty}  {c.gain.level}%'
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
            status = f'{take.state} {layers.label(take.slot)} CLIP'
            if len(status) >= width-x:
                status = f'{take.state} CLIP'
        line(1, x, status, curses.A_BOLD | c.colors.get('REC',0))
    elif warning:
        line(1, x, warning + '  '+meter(b.peak, 4), curses.A_BOLD | c.colors.get('REC',0))
    else:
        line(1, x, compact_meters(c, width-x-1))
    grid = pad_layout.grid(b)
    import grid_keys
    slots = grid.slots(selected)
    keys, switch = grid_keys.visible_keys(c, slots)
    grid_rows = grid.rows
    if grid.piano:
        grid_rows = piano_grid(line, c, grid, pads, selected, width, 2, 2, max_rows=height-5)
    for i in (() if grid.piano else slots):
        row, col = grid.cell(i)
        state = pads[i][0]
        cell = (width-1)//grid.cols
        role = 'KEY' if i in (b.key_slot, b.layer_slot) else state
        key = keys.get(i, '')
        tag = '>' if i == selected else ' '
        # Ready pads use their sound name. Keep a distinct empty marker in mono.
        if role == 'READY':
            sound = b.display_sound(i)
            role = 'A+B' if b.paired(i) else b.pads[sound].name or (b.names[sound] if b.names else '+')
        elif role == 'EMPTY':
            role = '-'
        if i in b.mute or i in b.solo:
            role = 'MUTE' if i in b.mute else 'SOLO'
        if cell < 7:
            role = {'PLAY':'▶','LOOP':'LP','REC':'R','ARM':'A','KEY':'K','WAIT':'Q','MUTE':'M','SOLO':'S'}.get(role,role)
        index = f'{i+1:02}'
        if key == f'F{i+1}':
            index = key
        elif key and key != str(i+1) and len(key) + 4 < cell:
            index = f'{key}/{index}'
        if cell <= 8 and len(index) > 2 and role in ('PLAY', 'LOOP', 'KEY', 'REC', 'ARM'):
            role = {'PLAY':'▶','LOOP':'L','KEY':'K','REC':'R','ARM':'A'}[role]
        gap = ' ' if cell >= 9 else ''
        label = (tag+index+gap+role)[:cell-1].ljust(cell-1)
        line(2+row, col*cell, label, pad_attr(c,i,state,i==selected))
    compact_detail(line,c,grid_rows+2,height-grid_rows-5,width,selected,pads[selected],take)
    from plug_detect import connections
    audio = connections(b, glitches)[0]
    router = getattr(b, 'inputs', None)
    input_offline = bool(router and not b.readonly and
                         (router.error or b.input_offline))
    output_offline = audio == 'Output unavailable'
    issue = getattr(glitches, 'speaker_issue', None)
    connection_notice = (
        f'{issue.title} | {issue.hint}' if issue else
        'Reconnecting | W details' if getattr(glitches, 'reconnecting', '') else
        'INPUT/OUTPUT OFF | O W' if input_offline and output_offline else
        'INPUT OFF | O input' if input_offline else
        'OUTPUT OFF | W details' if output_offline else '')
    connection_notice = grid_keys.hints(c, connection_notice)
    # V is local to Inputs, only the grid shortcut for opening Inputs is remapped.
    if input_offline and b.interrupted and not output_offline:
        action = grid_keys.letter_tag(c, 'o')
        route = f'{action} V' if action != '–' else 'Inputs V'
        connection_notice = f'INPUT OFF  {route} take {layers.label(b.interrupted.slot)}'
    take_text = take_hint(c, width)
    if take and take.silence_ms:
        auto = f'  Auto {take.silence_ms}ms'
        if len(take_text) + len(auto) < width:
            take_text += auto
    page_hint = ''
    if grid.piano and not grid.pitched:
        page_hint = 'Pad 1 ' + pad_layout.octave(b.piano_root).notes[0]
    elif grid.pages > 1 and switch:
        page_hint = f'{switch} Page  {selected//grid.size+1}/{grid.pages}'
    info = (take_text or connection_notice or
            (c.notice if c.until > time.monotonic() else '') or
            loop_launch.countdown(b, compact=width < 36) or
            b.loop_label(c.sound, compact=width < 36) or
            grid_keys.hints(c, 'Empty | R record' if not b.lengths[c.sound] and not b.readonly else
                            'K Save project' if dirty == 'PROJECT UNSAVED' or dirty == 'UNSAVED' else 'P play  E edit'))
    if c.mode == 'quit':
        info = grid_keys.hints(c, '← cancel  → discard  K save')
    elif c.mode == 'delete':
        info = grid_keys.hints(c, f'← cancel  → delete pad {layers.label(c.sound, padded=False)}')
    room = height >= grid_rows + 5
    if (room and c.view == 'performance' and not (c.mode or take or take_text
            or connection_notice or b.seq.launches or c.until > time.monotonic())):
        import live_dashboard
        info = live_dashboard.snapshot(b,glitches,time.monotonic()).summary(width-1)
    if room:
        if page_hint and len(info) + len(page_hint) + 2 < width:
            info = info.ljust(width-1-len(page_hint)) + page_hint
        line(height-3, 0, info, curses.A_BOLD)
    if draw_step(line, c, height-2, width):
        return
    draw_strip(line, c, height-2, width)
    guide = '←→ Browse  +/- Adjust  H Help' if width >= 30 else '←→ Pick  +/- Set  H Help'
    if c.view == 'performance':
        guide = 'LIVE  Ctrl+F exit  H Help' if width >= 26 else 'LIVE  Ctrl+F exit'
    guide = grid_keys.hints(c, guide)
    if grid.piano and len(guide) >= width:
        guide = grid_keys.hints(c, '←→ ↑↓ +/-  H Help')
    if room and height == grid_rows+5 and not take and b.record_button.source is not None:
        guide = arm_guide(c, width)
    if not room and (c.mode in ('delete','quit') or connection_notice or take_text):
        guide = info
        if len(guide) + 8 < width:
            guide += grid_keys.hints(c, '  H Help')
    if not (c.mode or take or warning or connection_notice or (not room and take_text)):
        import controller_hints
        shortcut = controller_hints.current(b, c)
        if shortcut:
            guide = shortcut.line(width-1)
    line(height-1, 0, guide, curses.A_BOLD | c.colors.get('section',0))
