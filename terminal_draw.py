"""Terminal rendering for both compact and full pad grids."""
import curses
import time
import grid_keys
import interface
import live_controls as live
import pad_layout
import sound_layers as layers
from midi_settings import note_ranges
import waveform
import terminal_size
from version import VERSION

def draw_trim(line, controls, *size):
    controls.clip.draw(line, controls, *size)


LOGO = (
    r"      (        _____ ___    __  _______  ____       )",
    r"   )   )      / ___//   |  /  |/  / __ \/  _/      (   (",
    r"  (  (  )     \__ \/ /| | / /|_/ / /_/ // /       (  )  )",
    r" ( )  ) )(   ___/ / ___ |/ /  / / ____// /       )( (  ( )",
    r"  \(_/\_)/  /____/_/  |_/_/  /_/_/   /___/       \(_/\_)/",
    f"   '----'          ///  v{VERSION}  ///          '----'",
)


def draw(win, controls, rate, glitches, midi, saving):
    pads, selected, sync, clock, cycle, pedal, peak, version = controls.snapshot()
    import terminal_style as style
    height, width = win.getmaxyx()
    colors = controls.colors
    studio = 'focus' in colors
    style.background(win,colors)
    win.erase()

    top = 0

    def line(y, x, text, attr=0):
        y += top
        if 0 <= y < height and 0 <= x < width-1:
            try:
                if studio and attr & curses.A_REVERSE:
                    attr = colors['focus'] | curses.A_BOLD
                win.addnstr(y, x, text, width-x-1, attr)
            except curses.error:
                pass  # A resize can race with drawing.

    controls.win = win
    if controls.bank.seq.overdub and not isinstance(win, terminal_size.TransportWindow):
        win = terminal_size.TransportWindow(win, controls)
    controls.monitor_button = None
    controls.grid_buttons.clear()
    if power := getattr(controls.bank, 'power_notice', None):
        rows = (power.title, str(power.seconds), 'Release to cancel') if power.seconds else power[:2]
        for j, text in enumerate(rows):
            line(max(0,(height-len(rows))//2) + j, max(0,(width-len(text))//2), text,
                 curses.A_BOLD | (curses.A_REVERSE if j == 1 else 0))
        win.refresh()
        return
    blocked = terminal_size.blocked_editor(controls)
    if blocked:
        name, cols, rows = blocked
        line(0, 0, name + ' paused', curses.A_BOLD)
        line(1, 0, 'Esc back  •  Need 60x16')
        if rows > 4:
            line(3, 0, f'Window {cols}x{rows}')
            line(4, 0, 'Enlarge to resume')
        win.refresh()
        return
    panel = getattr(controls.bank,'panel',None)
    if panel and panel.modal and not (controls.menu.open or controls.mode or controls.monitor):
        if panel.detail:
            from panel_controls import keyboard_footer, keyboard_menu
            from sampler_menu import screen
            title, items, index, hint = keyboard_menu(panel.detail)
            if getattr(panel.tool, 'kind', '') == 'number':
                title = 'EDIT · ' + title
            elif panel.inside and not (panel.tool or panel.confirm or panel.pairing or panel.missing_sample):
                if panel.edit:
                    title = 'EDIT · ' + title
                if envelope := panel.menu_envelope():
                    hint = '  ·  '.join(f'{side} {ms} ms'.lstrip() for side, ms in envelope)
                if panel.section == 'Shortcuts' and not panel.back_selected:
                    if panel.key in ('volume', 'tempo'):
                        hint = 'Live  •  Project'
                    elif panel.key in ('input', 'monitor') and not panel.edit:
                        hint = 'Live  •  Session only'
            if title != 'Sampi' and (links := panel.menu_links):
                items = tuple(item + ' >' if i in links else item for i, item in enumerate(items))
            short = (len(items) <= 6 and items[-1:] == ('Back',) and
                     not (panel.tool or panel.confirm or panel.pairing or panel.missing_sample))
            screen(win, title, items, index, hint, footer=keyboard_footer(panel), short_menu=short,
                   key_prompt=getattr(panel.tool, 'key_prompt', None))
            return
        if panel.editor is not None:
            from panel_view import snapshot
            view = snapshot(panel,time.monotonic())
            line(0,0,view.title,curses.A_BOLD)
            bars = waveform.fit_columns(view.wave, max(1, width-1))
            line(2,0,''.join(waveform.GLYPHS[v*9//100] for v in bars))
            line(4,0,view.info)
            line(5,0,' '.join(panel.display),curses.A_REVERSE)
            line(height-1,0,'← back  → next  +/- edit  Enter next  Esc back')
            win.refresh()
            return
    if controls.menu.open:
        controls.menu.draw(win, controls, midi)
        return
    if controls.mode == 'inputs':
        import input_view
        input_view.draw(controls, line, height, width)
        win.refresh()
        return
    if controls.mode == 'trim' and not controls.bank.lengths[controls.sound]:
        from sampler_menu import screen
        screen(win, 'ERROR 404', ['Back'], message='SAMPLE NOT FOUND',
               footer='Enter Back   E load sample')
        return
    if controls.mode == 'sample_tools':
        controls.sample_tools.draw(line, height, width)
        win.refresh()
        return
    if controls.mode == 'seq':
        controls.sequence.draw(controls, line, height, width)
        win.refresh()
        return
    if controls.mode == 'search':
        grid_keys.draw_search(win, controls)
        return
    if controls.mode == 'paste':
        from sampler_menu import screen
        dest, kind, _ = controls.paste_request
        target = layers.label(dest) + (' A+B' if kind == 'paste_both' else '')
        screen(win, f'Replace pad {target}?', ['Audio only' if kind == 'paste_audio' else 'Audio and settings'],
               0, footer='← cancel  → paste  Enter paste  Esc cancel')
        return
    if controls.mode == 'duplicate':
        from sampler_menu import screen
        src, dest, _ = controls.copy_request
        screen(win, 'Duplicate sample', [f'Pad {layers.label(src)} to empty pad {layers.label(dest)}'],
               footer='← cancel  → copy  Enter copy  Esc cancel')
        return
    if controls.mode == 'help':
        grid_keys.draw_help(controls, line, height, width)
        win.refresh()
        return
    if controls.context_help:
        if controls.monitor:
            hints = ['Audio warnings', 'Z reset counts   V save report', 'W return to grid']
        else:
            hints = ['Slot mixer' if controls.slot_page else 'Session adjustments',
                     'Up/down field   Left/right adjust', 'Tab switches pages   V returns',
                     'Enter trim   Z clear mute/solo' if controls.slot_page else 'Enter opens Settings   R record   P play   S stop']
        if not controls.monitor and controls.slot_page:
            hints.extend(['G then 1-4 stores mutes and solos in a group',
                          '1-4 recalls a group. M muted, S solo, Live matches.'])
        for y, hint in enumerate(hints + ['Enter Back']):
            line(y, 0, hint)
        win.refresh()
        return
    if width < 25 or height < 8:
        line(0, 0, 'Need 25x8. Q quits.')
        win.refresh()
        return
    now = time.monotonic()
    if hasattr(glitches, 'sample_load'):
        glitches.sample_load(now)
    if controls.mode == 'trim':
        draw_trim(line, controls, width, height)
        win.refresh()
        return
    if controls.mode == 'live':
        b = controls.bank
        fields = live.MIXER if controls.slot_page else live.SESSION
        title = 'Slot mixer | Tab session' if controls.slot_page else 'Session adjustments | Tab slot mixer'
        line(0, 0, title + ' | V or Esc returns', curses.A_BOLD)
        with b.lock:
            selected = b.edit_slot
            pair = b.linked_pair(selected)
            rows = [(spec.label, b.mapping[k], layers.pair_text(k, b.layer_values(k, pair))
                     if pair and k in layers.SHARED_EDITS else spec.format(live.read(b, k)))
                    for k, spec in fields.items()]
            state = 'ARM' if b.armed else 'REC' if b.recording else 'Ready'
            slot = b.target if b.recording else selected
            warning = b.live_notice
        if controls.live_row == len(rows):
            line(0, 0, 'Back  |  Enter to return'.ljust(width-1), curses.A_REVERSE)
        for i, (label, cc, value) in enumerate(rows):
            line(i+2, 0, f'{label:15} {value:14} CC {cc}',
                 curses.A_REVERSE if i == controls.live_row else 0)
        line(2+len(rows), 0, 'Back', curses.A_REVERSE if controls.live_row == len(rows) else 0)
        line(11, 0, f'{state} slot {layers.label(slot)} | Input {peak*100/32768:.0f}% | R record P play S stop')

        if controls.slot_page:
            caption = (f'Slot {b.control_slot+1:02} A+B | Values A / B' if pair else
                       f'Slot {layers.label(selected)} | {b.pads[selected].name or "Unnamed"}')
            line(1, 0, caption)
            groups = '   '.join(f'{i} {label}' for i, label in enumerate(b.mute_labels(), 1))
            line(10, 0, groups, controls.colors.get('accent', curses.A_BOLD))
            line(12, 0, 'Enter trim   Z clear mute/solo   1-4 recall group')
            if controls.envelope_preview and not controls.store_mutes:
                line(12, 0, 'Play keys to preview   P root   Left/Right adjust'.ljust(width-1))
                line(13, 0, 'Gate or Key loop: tap the same terminal key to release')
            elif controls.store_mutes:
                line(13, 0, 'Store or replace group 1-4   G cancel', curses.A_REVERSE)
            else:
                line(13, 0, 'Temporary changes' if b.readonly else
                     'G then 1-4 store group   K on grid saves project')
        else:
            line(12, 0, 'Raw mode skips trim and pre-roll' if not b.rate else
                 'Trim and pre-roll apply when the next take starts.')
            line(13, 0, 'Trigger Off starts an armed recording immediately.')
            field = live.session_field(controls.live_row)
            if field:
                import config_schema
                category, page = config_schema.path_for(field)
                path = category.replace(' > ', ' / ')
                line(1, 0, f'Enter opens Settings / {path} / {page.title}')
            elif controls.live_row < len(live.SESSION):
                line(1, 0, grid_keys.hints(controls, 'Tempo belongs to the project. K on the grid saves it.'))
            if field in ('rgb_mode', 'rgb_brightness'):
                line(12, 0, ('RGB: ' + b.rgb_status).ljust(width-1))
                line(13, 0, 'Enable Hardware / External hardware / RGB matrix.'.ljust(width-1)
                     if b.rgb_status == 'off' else ' '*(width-1))
        line(14, 0, controls.notice if controls.until > now else warning, curses.A_BOLD)
        win.refresh()
        return
    if controls.monitor:
        line(0, 0, 'Audio warnings   Enter Back   Z reset   V report', curses.A_BOLD)
        details = glitches.lines(now)
        visible = max(1, height-2)
        controls.monitor_offset = min(controls.monitor_offset, max(0, len(details)-visible))
        start = controls.monitor_offset
        for row, text in enumerate(details[start:start+visible], 1):
            line(row, 0, text)
        footer = controls.monitor_notice or f'Up/Down scroll {start+1}-{min(len(details), start+visible)}/{len(details)}'
        target = controls.bank.target
        if target is not None:
            import record_feedback
            state = 'WAIT' if controls.bank.armed else 'REC'
            footer = f'{state} {layers.label(target)}  ' + record_feedback.instruction(controls.bank, controls)
        elif not controls.monitor_notice and controls.until > now:
            footer = controls.notice
        line(height-1, 0, footer, curses.A_BOLD)
        win.refresh()
        return
    title = 'APP O route' if controls.virtual else 'LIVE'
    if controls.bank.readonly:
        title = 'DEMO' if controls.bank.names else 'PLAY ONLY'
    dirty = 'SAVING PROJECT' if saving else 'PROJECT UNSAVED' if version != controls.saved else ''
    if controls.bank.save_error:
        dirty = 'SAVE ERROR'
    if (width < 60 or height < 16 or controls.view == 'compact') and controls.mode != 'help':
        interface.compact(line, controls, pads, selected, dirty, width, height, glitches)
        win.refresh()
        return
    b = controls.bank
    project = getattr(b.project, 'stem', '') or 'Untitled'
    if not b.readonly:
        title = 'MIC' if not controls.virtual else 'APPS [O]'
        if getattr(controls.virtual, 'bluetooth', False):
            status = controls.virtual.bt_status
            title = ('BT + APPS' if status == 'Bluetooth routed' else
                     'BT RETRY' if 'retrying' in status else 'BT WAIT') + ' [O]'
        if getattr(b, 'inputs', None):
            offline = b.inputs.error or b.input_offline
            import input_modes
            title = ('INPUT RETRY [O]' if b.inputs.error and b.inputs.auto_retry else
                     'INPUT OFF [O]' if offline else input_modes.label(b.inputs.mode, compact=True).upper() + ' [O]')
        if not dirty:
            dirty = 'SAVED' if b.project and b.saved_version == version and version else 'READY'
    detailed = controls.view == 'detailed'
    performing = controls.view == 'performance'
    if not performing and height >= 36 and width >= max(map(len, LOGO)):
        left = (width - max(map(len, LOGO))) // 2
        for row, text in enumerate(LOGO):
            line(row, left, text, curses.A_BOLD | colors.get('accent',0))
        top = len(LOGO)
    power = getattr(b, 'power', None)
    badge = power.reading.badge if power else ''
    tempo = f'{b.tempo:g} BPM' if b.tempo else 'Free'
    flags = ['LIVE' if performing else '', badge, project[:20],
             dirty if dirty != 'READY' and not (performing and dirty == 'SAVED') else '',
             'Sync' if sync else '']
    status = '  '.join(item for item in flags if item)
    if detailed and not top:
        status = f'SAMPI {VERSION}  ' + status
    right = f'Vol {controls.gain.level}%   {tempo} '
    if detailed and len(status)+len(right)+17 < width:
        right = f'{rate/1000:g} kHz   ' + right
    if len(status)+len(right)+3 >= width:
        status = '  '.join(t for t in (badge, project[:10], dirty) if t)
    status = (' '+status).ljust(width-1-len(right)) + right
    line(0, 0, status, curses.A_BOLD | colors.get('header',0))
    loaded = sum(bool(size) for _, size in pads)
    x = interface.monitor_button(line, controls, top)
    from plug_detect import connections
    audio, midi_status, bt, pad = connections(b, glitches)
    if getattr(b,'midi_host',None) is None:
        midi_status = 'MIDI '+str(midi or 'off')
    title = grid_keys.hints(controls,title)
    layout = pad_layout.grid(b)
    visible = layout.slots(selected)
    keys, switch = grid_keys.visible_keys(controls, visible)
    page = f'Page {selected//layout.size+1}/{layout.pages}' if layout.pages > 1 else 'All pads'
    if layout.piano:
        notes = layout.notes if layout.pitched else pad_layout.octave(b.piano_root, layout.size).notes
        page = f'Piano  {notes[0]}–{notes[-1]}'
    if b.pad_ab:
        page = f'Layer {b.layer_label}  {page}'
    route = title
    if detailed or controls.view in ('beginner','performance'):
        route += f'  |  {loaded}/{b.slot_count} pads'
    if pedal:
        route += '  [REC]'
    # Keep errors and meters visible on stage, without scrolling device names.
    for label in (() if performing else (midi_status, bt, pad)):
        if not detailed and label in ('MIDI off', 'MIDI Off', 'BT audio off', 'Keypad off'):
            continue
        room = width-x-len(route)-len(page)-7
        if room < 6:
            break
        if len(label)>room:
            if room >= 10:
                route += ' | ' + label[:room-1] + '…'
            break
        route += ' | ' + label
    line(1, x, route[:width-x-len(page)-3], colors.get('warn' if 'OFF' in title else 'section',0))
    line(1, width-len(page)-2, page, colors.get('section',0) | curses.A_BOLD)
    warnings_in, warnings_out = glitches
    meter = 'In ' + interface.meter(peak) + '  Out ' + interface.meter(b.out_peak)
    reduction = b.gain_label()
    if reduction:
        meter += '  ' + reduction
    import record_feedback
    take = record_feedback.snapshot(b)
    warning = record_feedback.warning(b)
    if warning:
        meter = warning + '  ' + meter
    target = take.slot if take else None
    if take:
        meter += '  ' + (f'Take {take.elapsed:.1f}s' if take.state != 'WAIT' else 'Waiting for input')
    elif warnings_in or warnings_out:
        meter += f'  W warnings {warnings_in}/{warnings_out}'
    elif cycle:
        meter += f' Cycle {clock % cycle / rate:.2f}/{cycle/rate:.2f}s'
    if issue := getattr(glitches, 'speaker_issue', None):
        meter = f'{issue.title} | {issue.hint} | W details'
    elif getattr(glitches, 'reconnecting', ''):
        meter = 'Reconnecting ' + glitches.reconnecting + ' | Check cable | W details'
    elif audio == 'Output unavailable':
        meter = 'OUTPUT OFF | Check audio device | W details'
    if warnings_in or warnings_out or audio=='Output unavailable' or getattr(glitches,'reconnecting',''):
        meter = grid_keys.hints(controls,meter)
    meter_style = 'warn' if issue or warnings_in or warnings_out or 'OFF' in meter or 'Reconnecting' in meter else 'meter'
    line(2, 0, meter, (curses.A_BOLD | colors.get('record',colors.get('REC',0))) if warning else colors.get(meter_style,0))
    mapping = b.last_device_map or b.mapping
    channel = b.last_note_channel
    first, loop = note_ranges(mapping, b.slot_count)
    key_note = b.key_note
    key_status = b.key_status(note=key_note)
    if take and take.state != 'WAIT':
        n = take.frames
        progress = take.short() + f'  {take.remaining:.1f}s left  '
        if take.silence_ms:
            progress += f'Auto {take.silence_ms}ms  '
        cols = max(1, min(72, width-len(progress)-1))
        recent = b.audio[target, max(0, n-cols*64):n]
        bars = waveform.text(recent, cols)
        line(3, 0, progress+bars, curses.A_BOLD | colors.get('REC',0))
    elif take:
        line(3, 0, f'WAIT {layers.label(target)}  Threshold {b.trigger_db} dBFS  |  Listening', curses.A_BOLD)
    elif b.seq.bar_take:
        step = max(0, b.seq.step)
        beats = 4 - (step % 16)//4 + (4 if b.seq.bar_take[2] and b.seq.step >= 0 else 0)
        line(3, 0, f'Count-in  {beats} beats to recording')
    elif b.record_button.source is not None:
        line(3, 0, interface.take_hint(controls, width), curses.A_BOLD | colors.get('armed',0))
    elif key_status and (b.chromatic is not None or not (b.seq.running or performing)):
        line(3, 0, key_status, colors.get('section',0))
    elif b.seq.running or performing:
        status = (f'SQ {"REC" if b.seq.overdub else "PLAY"} {b.seq.pattern+1}:{b.seq.step+1:02}'
                  if b.seq.running else 'Mute groups')
        if performing:
            status += '   ' + '  '.join(f'{i} {label}' for i, label in enumerate(b.mute_labels(), 1))
        line(3, 0, status, colors.get('section', 0))
    elif cue := b.seq.cue:
        line(3, 0, f'SQ CUE  P{cue[0]+1}  Step {cue[1]+1:02}   Esc clears cue and stops audio',
             colors.get('section',0))
    elif layout.piano and not (b.last_midi_note or controls.show_notes):
        line(3, 0, 'Shift + letter for shortcuts   ' + grid_keys.hints(controls, 'C Key Mode'), colors.get('section',0))
    elif b.last_midi_note or controls.show_notes or detailed:
        line(3, 0, f'MIDI ch{channel+1} {first+selected} play / {loop+selected} loop',
             colors.get('section',0))
    elif controls.view == 'beginner':
        line(3, 0, grid_keys.hints(controls, 'Play a pad to edit it. R arms a take. H lists shortcuts.'), colors.get('muted',0))
    cell = (width-1)//layout.cols
    # Reserve the same rows regardless of pad content, waveform or recording state.
    height_left = height - top
    strip_y = height_left - (4 if height_left >= 20 and not performing else 3)
    footer_y = strip_y - 1
    reserve = 2 if not performing and height_left >= 18 else 0
    grid_top = 4
    available = footer_y - grid_top - reserve
    stride = max(2, available//layout.rows)
    if layout.piano:
        # Keep the number, state and progress visible without stretching
        # the two keyboard rows on tall terminals or in performance view.
        stride = min(5, stride)
        grid_top += max(0, available - layout.rows*stride)//2
    elif not performing:
        stride = min(5 if layout.rows == 2 else 4, stride)
    grid_end = grid_top + layout.rows*stride
    overview = bool(footer_y-grid_end >= 2 and not performing)
    if layout.piano:
        interface.piano_grid(line, controls, layout, pads, selected, width, grid_top, stride)
    for i in (() if layout.piano else visible):
        state, size = pads[i]
        sound = b.display_sound(i)
        row, col = layout.cell(i)
        y, x = grid_top+stride*row, cell*col
        attr = interface.pad_attr(controls,i,state,i==selected)
        if not studio and i != selected and state == 'EMPTY':
            attr |= curses.A_DIM
        if state in ('ARM', 'REC', 'PLAY','LOOP'):
            attr |= curses.A_BOLD
        mark = f'[{i+1:02}]' if i == selected else f' {i+1:02} '
        if b.paired(i):
            mark += 'AB'
        elif sound >= layers.B_OFFSET:
            mark += 'B'
        tail = f'{first+i:2}' if controls.show_notes else ''
        recording = layers.pad_number(target) == i and take and take.state != 'WAIT'
        if recording:
            tail = interface.bar(take.frames/max(1,take.limit),max(1,cell-12))
        elif state in ('PLAY', 'LOOP') and not tail:
            tail = interface.bar(interface.progress(b,sound),max(1,cell-12))
        status = state
        if i == b.layer_slot:
            status = 'KEY'
        elif i == b.key_slot:
            status = 'KEY ' + key_note if key_note else 'KEY>' if state == 'PLAY' else 'KEY'
        key = keys.get(i)
        if key and key != str(i+1):
            mark = f'{mark} {key}→' if cell < 18 else f'{mark} Key {key}'
        if status == 'READY' and b.pads[sound].locked:
            status = 'LOCK'
        elif status == 'READY' and not detailed:
            status = ''
        if performing:
            name = b.pads[sound].name or (b.names[sound] if b.names else f'{size/rate:.2f}s')
            if not recording and state not in ('ARM', 'EMPTY') and size:
                if i in b.mute:
                    status = 'MUTE'
                elif i in b.solo:
                    status = 'SOLO'
                elif b.solo:
                    status = 'OUT'
                if not b.audible(i) and i != selected:
                    attr = colors.get('empty', curses.A_DIM)
            heading = f'{mark} {status}'.strip()
            if controls.show_notes and len(heading)+6 < cell:
                heading += f'  {first+i}'
            label = take.short() if recording else name if size else ''
            active = recording or state in ('PLAY', 'LOOP')
            fraction = take.frames / max(1, take.limit) if recording else (
                interface.progress(b, sound) if active else 0)
            rows = stride - int(stride >= 4)
            middle = max(1, (rows-1)//2)
            for offset in range(rows):
                style = attr
                text = ''
                if offset == 0:
                    text = heading
                elif offset == middle:
                    text = label
                    if size or recording:
                        style |= curses.A_BOLD
                elif offset == rows-1 and active:
                    text = interface.bar(fraction, cell-3)
                line(y+offset, x, text[:cell-1].center(cell-1), style)
            continue
        if not detailed and stride >= 3 and not controls.show_notes:
            tail = ''
        heading = ' '.join(x for x in (mark, status, tail) if x)
        line(y, x, heading[:cell-1].ljust(cell-1), attr)
        flag = 'M' if i in b.mute else 'S' if i in b.solo else '-' if b.solo else ' '
        desc = b.pads[sound].name or (b.names[sound] if b.names else f'{size/rate:.2f}s')
        if state == 'EMPTY':
            desc = grid_keys.hints(controls,'R record') if i == selected and not b.readonly else ''
        elif layers.pad_number(target) == i and take:
            desc = f'{take.elapsed:.1f}s' if not b.armed else 'Listening...'
        elif detailed and b.pads[sound].name and cell >= 20:
            duration = f'{size/rate:.2f}s'
            desc = desc[:cell-5-len(duration)].ljust(cell-4-len(duration)) + duration
        detail = (f' {flag} ' + desc[:cell-4]).ljust(cell-1)
        detail_style = curses.A_BOLD if flag.strip() else curses.A_DIM if not size else 0
        if studio:
            detail_style = colors['selected' if i==selected else 'card' if size else 'empty']
            if size or flag.strip():
                detail_style |= curses.A_BOLD
        line(y+1, x, detail, attr if i == selected and not studio else detail_style)
        if stride >= 3 and (size or studio or recording):
            pad = b.pads[sound]
            extra = ''
            extra_style = (colors['selected_detail' if i==selected else 'card_detail' if size else 'empty']
                           if studio else attr if i==selected else curses.A_DIM)
            if recording or (not detailed and state in ('PLAY','LOOP')):
                fraction = take.frames/max(1,take.limit) if recording else interface.progress(b,i)
                extra = interface.bar(fraction,cell-4)
                extra_style = attr
            elif detailed and size:
                extra = f'{pad.mode.upper()}  {b.levels[sound]}%  {pad.pitch:+}st'
                if len(extra)+3 >= cell:
                    extra = f'{pad.mode[:4].upper()} {b.levels[sound]}% {pad.pitch:+}st'
            line(y+2, x, ('  ' + extra)[:cell-1].ljust(cell-1),extra_style)
    info = ''
    selected = grid_keys.strip_sound(b, grid_keys.strip_key(b))
    pad = b.pads[selected]
    paired_view = False
    if take:
        if overview:
            if take.state == 'WAIT':
                line(grid_end, 0, f'Waiting for sound at {b.trigger_db} dBFS', colors.get('armed',0))
            else:
                line(grid_end, 0, interface.bar(take.frames/max(1,take.limit),width-1), colors.get('REC',0))
        info = record_feedback.instruction(b, controls)
    elif b.record_button.source is not None:
        info = 'Double tap to latch. Press again after 0.4s to cancel.'
        if b.record_button.latched:
            info = 'Tap a pad, then press the same Record button to finish.'
    elif b.lengths[selected]:
        name = pad.name or (b.names[selected] if b.names else 'Sample')
        metadata = f'{pad.mode.upper()}  {b.levels[selected]}%  {pad.pitch:+}st  {b.lengths[selected]/rate:.2f}s'
        if overview:
            import input_view
            paired_view = (footer_y-grid_end >= 3 and width >= 64 and
                           input_view.layer_overview(controls, line, grid_end, width, rate))
        if overview and not paired_view:
            summary = f'{name[:20]}    {metadata}'
            trim = grid_keys.hints(controls, 'Z trim')
            if len(summary)+len(trim)+4 < width:
                summary = summary.ljust(width-len(trim)-3) + trim
            line(grid_end, 0, summary, colors.get('section',0) | curses.A_BOLD)
            input_view.waveform(controls, line, grid_end, width, rate, caption=False)
        elif not overview:
            info = f'{name[:18]}   {metadata}'
        if dirty == 'PROJECT UNSAVED' and not info:
            info = grid_keys.hints(controls, 'K Save project')
        timing = '' if b.seq.launches else b.loop_label(selected)
        if timing:
            info = (timing + '   ' + info).rstrip()
    elif not b.readonly:
        info = grid_keys.hints(controls, f'Empty layer {b.edit_layer}   R Record   E Load sample' if b.has_b else 'Empty pad   R Record   E Load sample')
    if b.seq.launches and not (take or b.record_button.source):
        from loop_launch import countdown
        info = countdown(b, compact=width < 36)
    if not paired_view:
        controls.second_overview = None
    choosing = (b.layer_focus_notice is not None and b.layer_focus_notice is b.layer_notice
                and controls.notice == b.layer_focus_notice[1])
    if not (take or b.record_button.source or choosing) and controls.until > now:
        info = interface.take_hint(controls, width) or controls.notice
    if controls.mode == 'delete':
        info = grid_keys.hints(controls, f'← cancel  → delete pad {layers.label(controls.sound, padded=False)}  D again deletes.')
    elif controls.mode == 'quit':
        info = grid_keys.hints(controls, '← cancel  → discard   K save   Q again discards.')
    writer = getattr(b, 'mix_writer', None)
    if writer and writer.worker:
        info = (writer.error or ('WAV REC' if writer.active else 'Saving WAV')) + ' | ' + info
    if b.pads[selected].locked:
        info = 'LOCK | ' + info
    line(footer_y, 0, info, curses.A_BOLD)
    if not take:
        interface.layer_buttons(line, controls, footer_y, top, width, info)
    if controls.calculator:
        page = f'{b.pad_layout} ({visible.start+1}-{visible.stop})'
        switch = next((k for k, action in controls.keymap.items() if action == 'Switch page'), None)
    browsing_steps = interface.draw_step(line, controls, strip_y, width)
    if not browsing_steps:
        interface.draw_strip(line, controls, strip_y, width)
    normal_guide = '[←] [→] Browse   [↑] [↓] or +/- Adjust'
    short_guide = '←→ Browse  ↑↓ or +/- Adjust'
    guide = normal_guide
    if controls.calculator:
        import calculator
        assigned = calculator.navigation_keys(controls.keymap)
        if all(action in assigned for action in calculator.NAVIGATE):
            left, right, up, down = (assigned[a] for a in calculator.NAVIGATE)
            if ((left, right, up, down) == ('Left', 'Right', 'Up', 'Down')
                    and all(controls.keymap.get(k) == calculator.DEFAULTS[k] for k in '+-')):
                guide = short_guide
            else:
                guide = f'{left}/{right} browse  {up}/{down} adjust'
        turn = f'  {switch} page' if switch and layout.pages > 1 else ''
        label = f'   NUMPAD {page}{turn}'
        if len(guide) + len(label) >= width:
            label = f'  {page}{turn}'
        guide += f'{label}  {controls.pad_status}'
    shortcuts = [grid_keys.play_hint(keys, visible)]
    if switch and layout.pages > 1:
        shortcuts.append(f'{switch} page')
    shortcuts.extend(grid_keys.hints(controls, 'R rec  Tab menu  H help  G projects  Esc stop  Q quit').split('  '))
    footer = '  '.join(item for item in shortcuts if item)
    if len(footer) >= width:
        footer = ' '.join(item for item in shortcuts if item)
    if len(footer) >= width:
        play = '  '.join(shortcuts[:-6])
        if play and not controls.calculator:
            if len(guide)+len(play)+2 >= width:
                guide = short_guide
            if len(guide)+len(play)+2 < width:
                guide += '  ' + play
        footer = '  '.join(shortcuts[-6:])
    if performing:
        footer = grid_keys.hints(controls, 'Ctrl+F return  R rec  Tab menu  H help  G projects  Esc stop  Q quit'
                                 if width >= 68 else 'Ctrl+F return  R rec  Tab menu  H help  Esc stop')
    if len(footer) >= width:
        # The shifted Piano shortcuts use six more columns per letter.
        footer = ' '.join(footer.split())
    if len(footer) >= width:
        # Keep Projects and Quit legible on a 60-column Piano display.
        help_key = grid_keys.hints(controls, 'H help')
        footer = footer.replace(help_key+' ', '')
        if len(guide)+len(help_key)+2 >= width:
            guide = guide.replace(normal_guide, short_guide)
        if len(guide)+len(help_key)+2 < width:
            guide += '  ' + help_key
    hub = getattr(b, 'pad_hub', None)
    if hub and (group := hub.gamepad_label()):
        prefix = f'Gamepad {group}  |  '
        if len(prefix + guide) >= width and not controls.calculator:
            guide = short_guide
        guide = prefix + guide
    if performing:
        import live_dashboard
        guide = live_dashboard.snapshot(b, glitches, now).summary(width-1)
    if not controls.mode:
        import controller_hints
        shortcut = controller_hints.current(b, controls)
        if shortcut:
            guide = shortcut.line(width-1)
    if not browsing_steps:
        line(strip_y+1, 0, guide, colors.get('section',curses.A_BOLD))
        if normal_guide in guide and not controls.mode:
            for label, action in (('[←]',curses.KEY_LEFT), ('[→]',curses.KEY_RIGHT),
                                  ('[↓]',curses.KEY_DOWN), ('[↑]',curses.KEY_UP)):
                x = guide.index(label)
                if x+len(label) < width:
                    controls.grid_buttons.append((top+strip_y+1,x,x+len(label),action))
    line(strip_y+2, 0, footer.ljust(width-1), curses.A_BOLD | colors.get('footer',0))
    win.refresh()
