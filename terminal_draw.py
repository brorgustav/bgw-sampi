"""Terminal rendering for both compact and full pad grids."""
import curses
import time
import grid_keys
import interface
import live_controls as live
import pad_layout
from version import VERSION

def draw_trim(line, controls):
    controls.clip.draw(line, controls)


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
    controls.monitor_button = None
    panel = getattr(controls.bank,'panel',None)
    if panel and panel.modal and not (controls.menu.open or controls.mode or controls.monitor):
        if panel.detail:
            title,items,index,hint = panel.detail
            line(0,0,title,curses.A_BOLD)
            count = max(1,height-4)
            first = max(0,index-count+1)
            for j,text in enumerate(items[first:first+count]):
                line(1+j,0,text,curses.A_REVERSE if first+j==index else 0)
            line(height-2,0,hint)
            line(height-1,0,'Up/down move or adjust   Enter select   Esc back')
            win.refresh()
            return
        if panel.editor is not None:
            from panel_view import snapshot
            view = snapshot(panel,time.monotonic())
            line(0,0,view.title,curses.A_BOLD)
            line(2,0,''.join(' .:-=+*#%@'[v*9//100] for v in view.wave))
            line(4,0,view.info)
            line(5,0,' '.join(panel.display),curses.A_REVERSE)
            line(height-1,0,'Enter next   Up/down adjust   Esc back')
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
    if controls.mode == 'trim' and not controls.bank.lengths[controls.selected]:
        from sampler_menu import screen
        screen(win, 'ERROR 404', ['Back'], message='SAMPLE NOT FOUND',
               footer='Enter Back   E load sample')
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
        screen(win, f'Replace pad {dest+1:02}?', ['Audio only' if kind == 'paste_audio' else 'Audio and settings'],
               0, footer='Enter paste  Esc cancel')
        return
    if controls.mode == 'duplicate':
        from sampler_menu import screen
        src, dest, _ = controls.copy_request
        screen(win, 'Duplicate sample', [f'Pad {src+1:02} to empty pad {dest+1:02}'],
               footer='Enter copy  Esc cancel')
        return
    if controls.mode == 'help':
        grid_keys.draw_help(controls, line, height, width)
        win.refresh()
        return
    if controls.context_help:
        if controls.monitor:
            hints = ['Audio warnings', 'Z reset counts   V save report', 'W return to grid']
        else:
            hints = ['Slot mixer' if controls.slot_page else 'Recording settings',
                     'Up/down field   Left/right adjust', 'Tab switches pages   V returns',
                     'Enter trim   Z clear mute/solo' if controls.slot_page else 'R record   P play   S stop']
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
    if (width < 60 or height < 16) and (controls.mode in ('trim','live','help') or controls.monitor):
        line(0, 0, 'Editor needs 60x16')
        line(1, 0, 'Esc back')
        win.refresh()
        return
    if controls.mode == 'trim':
        draw_trim(line, controls)
        win.refresh()
        return
    if controls.mode == 'live':
        b = controls.bank
        fields = live.MIXER if controls.slot_page else live.SESSION
        title = 'Slot mixer | Tab recording' if controls.slot_page else 'Live settings | Tab slot mixer'
        line(0, 0, title + ' | V or Esc returns', curses.A_BOLD)
        with b.lock:
            if controls.slot_page:
                selected = b.control_slot
            rows = [(spec.label, b.mapping[k], spec.format(live.read(b, k)))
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
        line(11, 0, f'{state} slot {slot+1:02} | Input {peak*100/32768:.0f}% | R record P play S stop')

        if controls.slot_page:
            line(1, 0, f'Slot {selected+1:02} | {b.pads[selected].name or "Unnamed"}')
            line(12, 0, 'Enter trims clip | Z clears all mutes and solos')
            line(13, 0, 'Temporary changes' if b.readonly else 'K on main saves slot settings except mute and solo')
        else:
            line(12, 0, 'Raw mode skips trim and pre-roll' if not b.rate else
                 'Trim and pre-roll apply when the next take starts.')
            line(13, 0, 'Trigger Off starts an armed recording immediately.')
            line(1, 0, 'RGB: ' + b.rgb_status + (' | Enable in sampi-config' if b.rgb_status == 'off' else ''))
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
            footer = f'REC slot {target+1} | Finish with original control'
            if controls.bank.armed:
                footer = f'ARM slot {target+1} | Waiting for {controls.bank.trigger_db} dBFS'
        elif not controls.monitor_notice and controls.until > now:
            footer = controls.notice
        line(height-1, 0, footer, curses.A_BOLD)
        win.refresh()
        return
    title = 'APP O route' if controls.virtual else 'LIVE'
    if controls.bank.readonly:
        title = 'DEMO' if controls.bank.names else 'PLAY ONLY'
    dirty = 'SAVING BANK' if saving else 'BANK UNSAVED' if version != controls.saved else ''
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
            title = 'INPUT OFF [O]' if offline else b.inputs.mode.upper() + ' [O]'
        if not dirty:
            dirty = 'SAVED' if b.project and b.saved_version == version and version else 'READY'
    status = f'{project[:16]}  {dirty}  Vol {controls.gain.level}%  Sync {"ON" if sync else "OFF"}'
    overview = bool(pads[selected][1] and selected != b.target and
                    controls.view != 'performance' and height >= 18)
    if controls.view != 'performance' and height >= 36 and width >= max(map(len, LOGO)):
        left = (width - max(map(len, LOGO))) // 2
        for row, text in enumerate(LOGO):
            line(row, left, text, curses.A_BOLD | colors.get('accent',0))
        top = len(LOGO)
    else:
        brand = f'// SAMPI {VERSION}' if len(status) + 15 < width else 'SAMPI'
        status = f'{brand}  {status}'
    power = getattr(b, 'power', None)
    if power and power.reading.badge:
        status = power.reading.badge + '  ' + status
    if studio:
        tag = f' {rate/1000:g} kHz  {b.pad_layout} '
        if len(status)+2 > width:
            status = f'SAMPI {project[:12]}  {dirty}  Vol {controls.gain.level}%'
        if len(status)+len(tag)+2 > width:
            tag = ''
        status = (' '+status).ljust(width-1-len(tag))+tag
    line(0, 0, status, curses.A_BOLD | colors.get('header',0))
    loaded = sum(bool(size) for _, size in pads)
    x = interface.monitor_button(line, controls, top)
    from plug_detect import connections
    audio, midi_status, bt, pad = connections(b, glitches)
    if getattr(b,'midi_host',None) is None:
        midi_status = 'MIDI '+str(midi or 'off')
    title = grid_keys.hints(controls,title)
    route = f'{title}  |  {loaded}/16 pads'
    for label in (('[REC] ' if pedal else '')+midi_status,bt,pad):
        room = width-x-len(route)-4
        if room < 6:
            break
        if len(label)>room:
            if room >= 10:
                route += ' | ' + label[:room-1] + '…'
            break
        route += ' | ' + label
    line(1, x, route, colors.get('warn' if 'OFF' in title else 'section',0))
    warnings_in, warnings_out = glitches
    meter = 'In ' + interface.meter(peak) + '  Out ' + interface.meter(b.out_peak)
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
    if getattr(glitches, 'reconnecting', ''):
        meter = 'Reconnecting ' + glitches.reconnecting + ' | Check cable | W details'
    elif audio == 'Output unavailable':
        meter = 'OUTPUT OFF | Check audio device | W details'
    if warnings_in or warnings_out or audio=='Output unavailable' or getattr(glitches,'reconnecting',''):
        meter = grid_keys.hints(controls,meter)
    meter_style = 'warn' if warnings_in or warnings_out or 'OFF' in meter or 'Reconnecting' in meter else 'meter'
    line(2, 0, meter, (curses.A_BOLD | colors.get('record',colors.get('REC',0))) if warning else colors.get(meter_style,0))
    mapping = b.last_device_map or b.mapping
    channel = b.last_note_channel
    first = b.first_play_note(channel, mapping)
    key_status = b.key_status()
    pitch = 'C Keys' if key_status else 'C Key Mode'
    tempo = f'{b.tempo:g} BPM' if b.tempo else 'Free'
    if take and take.state != 'WAIT':
        import numpy as np
        n = take.frames
        progress = take.short() + f'  {take.remaining:.1f}s left  '
        cols = max(1, min(72, width-len(progress)-1))
        recent = b.audio[target, max(0, n-cols*64):n]
        bars = ''
        if len(recent) >= cols:
            bins = recent[-(len(recent)//cols)*cols:].reshape(cols, -1)
            peaks = np.abs(bins.astype(np.int32)).max(axis=1)
            bars = ''.join(' .:-=+*#%@'[min(9, int(v)//3277)] for v in peaks)
        line(3, 0, progress+bars, curses.A_BOLD | colors.get('REC',0))
    elif take:
        line(3, 0, f'WAIT {target+1:02}  Threshold {b.trigger_db} dBFS  |  Listening', curses.A_BOLD)
    elif b.seq.bar_take:
        line(3, 0, f'Count-in  {4 - b.seq.step//4} beats to recording')
    elif b.record_button.source is not None:
        line(3, 0, 'RECORD READY  |  ' + grid_keys.hints(controls, b.record_button.prompt),
             curses.A_BOLD | colors.get('armed',0))
    else:
        heading = grid_keys.hints(controls, f'Pad {selected+1:02}  {b.levels[selected]}%  |  {pitch}  |  {tempo}  |  Z trim')
        if studio:
            page = selected//pad_layout.grid(b).size + 1
            right = f'  Page {page}/2 ' if b.pad_layout != '4x4' else '  All pads '
            heading = heading.ljust(width-len(right)-1) + right if len(heading)+len(right)<width else heading
        line(3, 0, heading, colors.get('muted',0))
    layout = pad_layout.grid(b)
    visible = layout.slots(selected)
    cell = (width-1)//layout.cols
    performing = controls.view == 'performance'
    stride = 2
    footer_y = 12
    if performing:
        rows = layout.rows
        stride = (height-8)//rows
        footer_y = height-4
    elif (top == 0 or studio) and height-top >= 22:
        # Reserve two rows for the waveform and four for selected controls.
        stride = min(4, max(2, (height-top-10)//layout.rows))
        footer_y = 4 + stride*layout.rows
    for i in visible:
        state, size = pads[i]
        row, col = layout.cell(i)
        y, x = 4+stride*row, cell*col
        attr = interface.pad_attr(controls,i,state,i==selected)
        if not studio and i != selected and state == 'EMPTY':
            attr |= curses.A_DIM
        if state in ('ARM', 'REC', 'PLAY','LOOP'):
            attr |= curses.A_BOLD
        mark = f'[{i+1:02}]' if i == selected else f' {i+1:02} '
        tail = f'{first+i:2}' if controls.show_notes else ''
        if state in ('PLAY', 'LOOP') and not tail:
            bars = max(1, cell-12)
            filled = round(bars*interface.progress(b, i))
            tail = '#'*filled + '.'*(bars-filled)
        status = 'KEY>' if i == b.key_slot and state == 'PLAY' else 'KEY' if i == b.key_slot else state
        if performing:
            name = b.pads[i].name or (b.names[i] if b.names else f'{size/rate:.2f}s')
            details = [f'{mark} {status}', name if size else '',
                       f'{b.pads[i].mode} {b.levels[i]}%' if size else '']
            if i in b.mute or i in b.solo:
                details[1] = ('MUTE ' if i in b.mute else 'SOLO ') + details[1]
            if stride >= 4 and state in ('PLAY', 'LOOP'):
                count = max(0, min(cell-1, round(interface.progress(b, i)*(cell-1))))
                details.append('#'*count + '.'*(cell-1-count))
            for offset in range(stride):
                text = details[offset] if offset < len(details) else ''
                line(y+offset, x, text[:cell-1].center(cell-1), attr)
            continue
        heading = f'{mark} {status:5} {tail}'
        line(y, x, heading[:cell-1].ljust(cell-1), attr)
        desc = controls.bank.names[i] if controls.bank.names else f'{size/rate:.2f}s'
        desc = b.pads[i].name or desc
        flag = 'M' if i in b.mute else 'S' if i in b.solo else '-' if b.solo else ' '
        if state == 'EMPTY':
            desc = grid_keys.hints(controls,'R record') if i == selected and not b.readonly else ''
        elif target == i and take:
            desc = take.short() if not b.armed else 'Listening...'
        elif b.pads[i].name and cell >= 20:
            duration = f'{size/rate:.2f}s'
            desc = desc[:cell-5-len(duration)].ljust(cell-4-len(duration)) + duration
        detail = (f' {flag} ' + desc[:cell-4]).ljust(cell-1)
        detail_style = curses.A_BOLD if flag.strip() else curses.A_DIM if not size else 0
        if studio:
            detail_style = colors['selected' if i==selected else 'card' if size else 'empty']
            if size or flag.strip():
                detail_style |= curses.A_BOLD
        line(y+1, x, detail, attr if i == selected and not studio else detail_style)
        if stride >= 3 and (size or studio):
            pad = b.pads[i]
            extra = f'{pad.mode.upper()}  {b.levels[i]}%  {pad.pitch:+}st' if size else ''
            if studio and len(extra)+3 >= cell and size:
                extra = f'{pad.mode[:4].upper()} {b.levels[i]}% {pad.pitch:+}st'
            extra_style = (colors['selected_detail' if i==selected else 'card_detail' if size else 'empty']
                           if studio else attr if i==selected else curses.A_DIM)
            line(y+2, x, ('  ' + extra)[:cell-1].ljust(cell-1),extra_style)
    info = f'Slot {selected+1:02}  |  MIDI ch{channel+1} {first+selected} play / {mapping["loop"]+selected} loop'
    info = f'{b.pads[selected].mode.upper()}  ' + info
    if controls.view == 'performance':
        info = f'Pad {selected+1:02}  {b.pads[selected].mode.upper()}  {b.pads[selected].name}'
    if not b.readonly and not b.lengths[selected] and not b.recording:
        info = 'Empty pad | R record | O input | H help'
    elif not b.readonly and b.lengths[selected] and not b.recording:
        pad = b.pads[selected]
        name = pad.name or (b.names[selected] if b.names else 'Sample')
        loop = ' LOOP' if b.looping[selected] else ''
        info = f'{selected+1:02} {name} {b.lengths[selected]/rate:.2f}s {pad.mode.upper()}{loop} {pad.pitch:+}st'
    if key_status:
        info = key_status
    if b.seq.running:
        info = f'SQ {"REC" if b.seq.overdub else "PLAY"} {b.seq.pattern+1}:{b.seq.step+1:02}  |  ' + info
    if b.armed:
        info = f'Waiting for sound at {b.trigger_db} dBFS | Release recording control to cancel'
    if target is not None and not b.armed:
        info = (f'Resampling mix to pad {target+1:02} | R finishes' if b.owner == 'resample'
                else f'Recording pad {target+1:02} | Finish with the original record control')
    if controls.until > time.monotonic():
        info = controls.notice
    if b.record_button.source is not None:
        prefix = '' if target is None else f'{"WAIT" if b.armed else "REC"} Sample #{target+1} | '
        info = prefix + b.record_button.prompt
    if controls.mode == 'delete':
        info = f'D again to delete slot {selected+1}. Esc cancels.'
    if controls.mode == 'quit':
        info = 'Bank has unsaved changes. Q again discards, K saves bank.'
    if (controls.mode in ('quit','delete') or b.record_button.source is not None
            or (not b.lengths[selected] and not b.readonly and controls.until <= time.monotonic())):
        info = grid_keys.hints(controls,info)
    if overview:
        import input_view
        input_view.waveform(controls, line, footer_y, width, rate)
        footer_y += 2
    writer = getattr(b, 'mix_writer', None)
    if writer and writer.worker:
        info = (writer.error or 'WAV REC') + ' | ' + info
    if b.pads[selected].locked:
        info = 'LOCK | ' + info
    line(footer_y, 0, info, curses.A_BOLD)
    if controls.calculator:
        page = f'{b.pad_layout} ({visible.start+1}-{visible.stop})'
        switch = next((k for k, action in controls.keymap.items() if action == 'Switch page'), None)
    strip_y = footer_y + 1
    if height - (top + footer_y) >= 5:
        section = ' RECORD SETTINGS ' if b.record_button.strip else ' PAD SETTINGS '
        line(strip_y, 0, section.center(width-1, '-'), colors.get('section',curses.A_DIM))
        strip_y += 1
    interface.draw_strip(line, controls, strip_y, width)
    guide = '← →  Browse setting     ↑ ↓  Adjust'
    if controls.calculator:
        import calculator
        assigned = {action: key for key, action in controls.keymap.items()
                    if action in calculator.QUICK_STRIP}
        if all(action in assigned for action in calculator.QUICK_STRIP):
            left, right, up, down = (assigned[a] for a in calculator.QUICK_STRIP)
            guide = f'{left}/{right} browse  {up}/{down} adjust'
        turn = f'  {switch} page' if switch and layout.size < 16 else ''
        guide += f'   NUMPAD {page}{turn}  {controls.pad_status}'
    if getattr(b, 'strip_hint', ''):
        guide = 'STRIP  ' + b.strip_hint + '   x = return to pads'
    line(strip_y+1, 0, guide, colors.get('section',curses.A_BOLD))
    footer = 'R rec  Tab menu  H help  G banks  +/- vol  Esc stop  Q quit'
    if width >= 76:
        footer = footer.replace('G banks', 'G banks  ; steps  E edit')
    line(strip_y+2, 0, grid_keys.hints(controls, footer).ljust(width-1), curses.A_BOLD | colors.get('footer',0))
    win.refresh()
