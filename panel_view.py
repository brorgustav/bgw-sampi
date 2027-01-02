"""Small immutable screen frames. Do all waveform work outside the bank lock."""
from dataclasses import dataclass
from functools import partial
import waveform
import grid_keys
import sound_layers as layers
import panel_controls
import panel_strip
import live_dashboard
import controller_hints
from keyboard_maps import KeyPrompt
import pad_readout
import record_feedback
import sequence_controls as sq
import rgb_matrix
from sequence_notes import PAGE


@dataclass(frozen=True)
class Capture:
    """LCD hints for an armed pad, a threshold wait or an active take."""
    state: str
    target: str
    source: str
    monitor: str
    action: str
    peak: int
    limit: float
    trigger: int
    wav: bool
    take: record_feedback.Take | None

    @classmethod
    def from_bank(cls, b, state, take, route, monitor, action, peak, capacity, wav):
        if not b.pad_ab:
            target = f'Pad {take.slot+1:02}' if take else ''
        elif take:
            side = 'B' if take.slot >= layers.B_OFFSET else 'A'
            target = f'Pad {layers.pad_number(take.slot)+1:02} {side}'
        else:
            target = 'Layer '+b.edit_layer
        if state == 'MIX':
            route, monitor, peak = 'Resampling', '', int(b.out_peak)
        elif not take and (b.input_offline or b.readonly):
            route, monitor = ('Playback only' if b.readonly else 'Input offline'), ''
            peak = -1
        return cls(state,target,route,monitor,action,peak,capacity/b.sample_rate,
                   b.trigger_db if b.trigger_level else 0,bool(wav),take)


@dataclass(frozen=True)
class Screen:
    page: str
    light: int
    title: str = ''
    matrix: object = None
    progress: tuple = ()
    levels: tuple = ()
    wave: tuple = ()
    markers: tuple = ()
    info: str = ''
    menu: tuple = ()
    steps: tuple = ()
    editing: bool = False
    clipped: bool = False
    strip: grid_keys.StripView | None = None
    status: str = ''
    guide: panel_strip.Scale | panel_strip.Fades | panel_strip.LayerFades | panel_strip.Choices | panel_strip.LayerPitch | None = None
    window: waveform.Window | None = None
    bounds: tuple = ()
    focus: int = -1
    step_offset: int = 0
    dashboard: live_dashboard.Dashboard | None = None
    shortcut: controller_hints.Hint | None = None
    power: tuple | None = None
    step_focus: sq.StepView | None = None
    home: pad_readout.Home | None = None
    menu_kind: str = ''
    menu_links: tuple = ()
    buttons: tuple = ()
    blend: tuple[panel_strip.LayerWave, panel_strip.LayerWave] | None = None
    layer_edit: panel_strip.LayerEdit | None = None
    capture: Capture | None = None
    key_prompt: KeyPrompt | None = None
    envelope: tuple = ()
    seq_recording: bool = False

    @property
    def header_inset(self):
        return 18 if self.seq_recording else 0


def peaks(panel, source, first, end, live, bounds=None):
    frame = waveform.preview(source, first, end, min(waveform.PANEL_COLUMNS, end-first), 100,
                             bounds=bounds, live=live, cache=getattr(panel, 'wave_cache', None))
    panel.wave_cache = frame
    return frame.bars if frame else ()


def playhead(b,i):
    if not b.lengths[i] or i == b.target:
        return -1
    if b.cut_preview is not None and b.cut_preview.slot == i:
        return b.cut_preview.position
    if i in b.balance_preview:
        group, pad = b.balance_preview[i]
        if group.voices:
            start = b.loop_bounds(i)[0] if pad.key_loop else b.bounds(i)[0]
            return start + next(iter(group.voices.values()))[1]
    position = b.seq.position(b, i)
    if position is not None:
        return position
    if b.positions[i] < b.lengths[i]:
        return b.positions[i]
    start,end = b.key_bounds(i)
    for slot,pos,_,_ in b.voices.values():
        if slot == i:
            return start+pos
    if b.starts[i] is not None and b.clock >= b.starts[i]:
        start, end = b.loop_bounds(i)
        length = b.duration(i,end-start)
        elapsed = (b.clock-b.starts[i]) % max(1,b.period(length))
        if elapsed < length:
            return start+(end-start)*elapsed/length
    return -1


@dataclass
class _Comparison:
    """Local only. Never pass the PCM reference through the display pipe."""
    edited_a: bool
    edited_name: str
    other_name: str
    source: object
    length: int
    bounds: tuple
    cursor: float

    @classmethod
    def capture(cls, bank, slot):
        first, second = bank.control_slot, bank.mix_partner
        if second is None or slot not in (first,second):
            return None
        other = second if slot == first else first
        return cls(slot == first, bank.pads[slot].name, bank.pads[other].name,
                   bank.audio.clips[other], bank.lengths[other], bank.bounds(other),
                   playhead(bank,other))

    def reduce(self, panel, bars, marks, cache):
        # Both waveforms span their original clips. Playheads and cuts must
        # use the corresponding clip's time base, not its partner's length.
        n = self.length
        frame = waveform.preview(self.source,0,n,min(waveform.PANEL_COLUMNS,n),100,
                                 bounds=self.bounds,cache=cache)
        panel.blend_cache = frame
        if not frame:
            return None
        window = waveform.Window(n,0,n,'1x')
        a,z = self.bounds
        main = panel_strip.LayerWave(self.edited_name,bars,marks[0],marks[1],marks[4])
        peer = panel_strip.LayerWave(self.other_name,frame.bars,window.marker(a),
                                     window.marker(z,end=True),window.marker(self.cursor))
        return (main,peer) if self.edited_a else (peer,main)


def snapshot(panel, now):
    b = panel.b
    # Include transport even on static menus so a record/stop invalidates the frame.
    screen = partial(Screen, seq_recording=b.seq.overdub)
    # Keep a second peak cache only while comparing layers. A menu, project
    # change or return to the grid must release the other clip immediately.
    previous = getattr(panel, 'blend_cache', None)
    if previous is not None:
        panel.blend_cache = None
    comparison = None
    page,light,menu = panel.page,panel.light,panel.detail
    if power := getattr(b, 'power_notice', None):
        return screen('Power', light, power=power)
    keypad = getattr(b, 'keypad_menu', None)
    if keypad and light and not panel.modal:
        if isinstance(keypad, KeyPrompt):
            return screen('Keypad', light, menu=('Press a key', (keypad.action,), 0, keypad.keyboard),
                          menu_kind='learn_key', key_prompt=keypad)
        return screen('Keypad', light, menu=keypad)
    show_strip = not panel.modal and now < getattr(panel, 'strip_until', 0)
    if light and not show_strip:
        tool = panel.tool
        focus = None
        if (menu and getattr(tool, 'kind', '') == 'steps' and tool.index < PAGE
                and not (panel.confirm or panel.pairing or now < panel.until)):
            focus = sq.step_view(b, now, slot=tool.slot)
        elif not (panel.modal or menu) and b.seq.browsed_at is not None:
            focus = sq.step_view(b, now)
        if focus:
            hint = panel_controls.button_hint('X/Y Move  B Toggle', panel_controls.menu_keys(panel)) if tool else ''
            return screen('Sequence', light, focus.position, steps=focus.cells,
                          step_offset=focus.first, step_focus=focus, editing=bool(tool), info=hint)
    status = getattr(b, 'hardware_status', None)
    if status and light and not panel.modal and not menu and not show_strip and not b.record_button.source:
        lines = status.lines(now)
        if lines:
            return screen('Startup', light, menu=('Sampi', (lines[0],), 0, lines[1]))
    if not light or menu:
        kind = ''
        buttons = ()
        target = ''
        if menu and menu[0] == 'Sampi' and not menu[3]:
            kind = 'notice'
        elif menu and ((panel.open and panel.confirm) or (panel.pairing and menu[0] == 'Trust device?')):
            kind = 'confirm'
        elif menu and menu[0] == 'Confirm' and (confirm := panel.confirm):
            kind = 'decision'
            operation,slot,_ = confirm
            if operation == 'paste_both':
                target = 'Both layers'
            elif operation in ('paste','paste_audio','record') and b.has_b:
                # Even with linked edits, these actions only write one sound.
                target = 'Layer B' if slot >= layers.B_OFFSET else 'Layer A'
        elif panel.open and not (panel.confirm or panel.pairing or panel.missing_sample):
            if panel.tool:
                kind = panel.tool.kind
            elif panel.inside:
                kind = 'edit' if panel.edit else 'fields'
                if not panel.section and not panel.edit:
                    kind = 'sections'
            else:
                kind = 'root'
        if menu and kind != 'notice':
            keys = panel_controls.menu_keys(panel)
            buttons = panel_controls.menu_buttons(kind, menu[3], keys)
            menu = panel_controls.menu_detail(menu, keys)
        links = panel.menu_links if menu and kind not in ('', 'notice') else ()
        envelope = panel.menu_envelope() if kind in ('fields', 'edit') else ()
        prompt = getattr(panel.tool, 'key_prompt', None) if kind == 'learn_key' else None
        return screen('Menu',light,title=target,menu=menu,menu_kind=kind,buttons=buttons,
                      envelope=envelope, menu_links=links, key_prompt=prompt)
    shortcut = getattr(panel, 'shortcut', None)
    if shortcut and not panel.modal and not b.recording and not show_strip:
        return screen('Shortcuts', light, shortcut=shortcut)
    if not show_strip and b.lcd_view == 'text' and panel.editor is None:
        # Keep the text home screen. A pad hit with Follow activity enabled
        # can still reveal the grid on a graphic display until its timeout.
        devices = getattr(b, 'launch_settings', {})
        following = (page == panel.temporary == 'Pads' and now < panel.expires
                     and panel.options['auto_screen'] and not panel.locked)
        if not (following and (devices.get('pirate_audio') or devices.get('oled'))):
            return screen('Text',light)
    editor = panel.editor
    if not show_strip and page == 'Dashboard' and editor is None:
        return screen(page,light,dashboard=live_dashboard.snapshot(b,panel.monitor,now))
    if not show_strip and page == 'Mixer' and getattr(panel,'meter_count',0):
        samples = panel.meter_block[:panel.meter_count]
        panel.levels = tuple(max(int(ch.max()),-int(ch.min())) for ch in
                             (samples[:,0],samples[:,-1]))
    with b.lock:
        if editor is not None and not b.valid_sound(editor):
            return screen('Text', light)  # Pending panel refresh after a project switch.
        strip = grid_keys.strip_view(panel) if show_strip else None
        if strip:
            # Temporarily combine the control with the real wave/recording
            # page. Leave the user's base page and page lock untouched.
            # The Record strip stays selected after finishing a take. The
            # terminal shows the new sample there as soon as recording ends.
            page = 'Recording' if b.record_button.source is not None or b.recording else 'Waveform'
            section = grid_keys.strip_heading(b)[0]
            strip_title = 'CHORD SETTINGS' if section == 'Chord' else section.upper() + ' STRIP'
        i = editor if editor is not None else grid_keys.strip_sound(b, strip.key if strip else None)
        n = b.lengths[i]
        a,z = b.bounds(i)
        if strip and strip.key == 'master':
            guide = panel_strip.Scale(panel.gain.level/100, '0', '100%')
        else:
            guide = panel_strip.guide(b, i, strip.key, z-a) if strip and n else None
        rate = b.sample_rate
        peak = int(b.peak)
        seq = b.seq
        tempo = b.tempo
        tag = b.key_pad_label() if b._legacy_layer is not None and i == b.key_slot else layers.label(i)
        if (b.has_b or b.layers_linked) and b._legacy_layer is None:
            tag = f'{layers.pad_number(i)+1:02} [{b.layer_label}]'
            if not b.layers_linked and b.paired(layers.pad_number(i)):
                tag += ' A+B'
        title = f'{tag}   {tempo or "--"} BPM   {panel.gain.level}%'
        midi = getattr(panel, 'midi_host', None)
        source = getattr(getattr(b, 'inputs', None), 'virtual', getattr(panel, 'virtual_source', None))
        flags = ('M' if getattr(midi, 'ports', None) else '') + (
            'BT' if getattr(source, 'bt_status', '') == 'Bluetooth routed' else '')
        if flags:
            title = title.replace('   ', ' ') + ' ' + flags
        reduction = b.gain_label(short=True, now=now)
        if reduction:
            title = reduction + ' ' + title.replace('   ', ' ')
        if b.recording:
            title = ('ARM ' if b.armed else 'REC ') + title
        if panel.locked:
            title = '* '+title
        wav = 'WAV REC ' if getattr(getattr(b, 'mix_writer', None), 'active', False) else ''
        if wav:
            title = wav + title.replace('   ', ' ')
        if page == 'Sequence':
            pattern, first, bar = seq.display_window()
            steps = tuple((bool(row),layers.pad_number(i) in row,seq.running and seq.step==first+j)
                          for j,row in enumerate(bar))
            transport = 'SQ REC' if seq.overdub else 'RUN' if seq.running else 'STOP'
            if cue := seq.cue:
                transport = f'CUE {cue[0]+1}:{cue[1]+1:02}'
            pages = seq.lengths[pattern]//PAGE
            location = f' Pg{first//PAGE+1}/{pages}' if pages > 1 else ''
            title = wav + f'P{pattern+1}{location}  {tempo or "--"} BPM  {transport}'
            info = ('SQ REC  ' if seq.overdub else '') + f'Pad {layers.pad_number(i)+1:02}'
            if seq.playlist:
                info += f' Song {seq.link+1}/{len(seq.playlist)} x{seq.repeat+1}'
            return screen(page, light, title, steps=steps, info=info, step_offset=first)
        if page == 'Mixer':
            return screen(page,light,title,levels=(*panel.levels,peak),info=f'Pad {layers.label(i)}   {b.levels[i]}%')
        if page == 'Pads':
            home = (pad_readout.home(panel, now, flags, reduction, wav)
                    if not (b.recording or b.record_button.source) else None)
            progress = []
            for number in range(b.slot_count):
                slot = b.display_sound(number)
                pos = playhead(b,slot)
                if pos < 0 and b.paired(number):
                    slot = number if slot != number else number + layers.B_OFFSET
                    pos = playhead(b,slot)
                start,end = b.loop_bounds(slot) if b.looping[slot] else b.bounds(slot)
                if slot in (b.key_slot, b.layer_slot) or number == b.key_slot:
                    start,end = b.key_bounds(slot)
                progress.append(-1 if pos < 0 else min(100,max(0,int(100*(pos-start)/max(1,end-start)))))
        else:
            source = b.audio.clips[i] if n else None
            raw = b.target == i and not b.armed
            cursor = playhead(b,i)
            capacity = b.audio.shape[1]
            loop = b.loop_bounds(i) if b.pads[i].loop_end else (-1,-1)
            focus = -1
            if editor is not None:
                # The Zoom, Fine and Snap controls keep the last adjusted cut in view.
                field = panel.wave_index
                focus = field if field < 4 else panel.wave_focus
                if focus >= 2:
                    loop = b.loop_bounds(i)
                marker = (a, z, *loop)[focus] - focus % 2
                window = waveform.marker_window(n, waveform.PANEL_COLUMNS, marker, panel.zoom,
                                                fine=panel.fine and field < 4)
            elif strip:
                if strip.key in ('trim_start', 'trim_end'):
                    focus = int(strip.key == 'trim_end')
                window = waveform.strip_window(b, i, strip.key, waveform.PANEL_COLUMNS, now)
            else:
                window = waveform.Window(n, 0, n, '1x')
            if page == 'Recording':
                feedback = record_feedback.snapshot(b,now)
                clipping = record_feedback.clipped(b,now)
                router = getattr(b,'inputs',None)
                if feedback:
                    capacity = feedback.limit
                state = feedback.state if feedback else 'LATCH' if b.record_button.latched else 'ARM' if b.armed or b.record_button.source else 'READY'
                n = n if raw else 0
                title = f'{state} {layers.label(i)}  {n/rate:.1f}s  {(capacity-n)/rate:.1f}s left'
                if not feedback and b.record_button.source is not None:
                    title = state
                elif wav:
                    title = state + '  WAV REC' + f'  {n/rate:.1f}s'
                import input_modes
                route = input_modes.label(router.mode, compact=True) if router else 'No input'
                monitor = 'Mon '+router.monitor_label if router else ''
                source_info = (route+'  '+monitor).strip()
                action = record_feedback.instruction(b, getattr(panel, 'controls', None))
                capture = Capture.from_bank(b,state,feedback,route,monitor,action,peak,capacity,wav)
                if b.armed:
                    source_info = f'Wait {b.trigger_db} dBFS'
                elif feedback and feedback.silence_ms:
                    source_info = f'Auto {feedback.silence_ms}ms'
                info = (action + ' | ' if action else '') + source_info
                status_text = 'CLIP' if clipping else f'{state} {n/rate:.1f}s' if feedback else state
                if strip and not feedback and not clipping and b.record_button.source is not None:
                    status_text = source_info
            else:
                status_text = ''
                edit = panel_strip.layer_edit(b,i,strip.key) if strip else None
                if strip and n:
                    mode = 'LOOP' if b.looping[i] else b.pads[i].mode.upper()
                    if b.key_slot == layers.pad_number(i):
                        mode = ('KEY ' + b.key_note).rstrip()
                    # Header shows the playable duration. Markers stay in source time.
                    seconds = (z-a)/(rate*b.pads[i].speed)
                    status_text = f'{mode} {seconds:.2f}s'
                    if b.mix_partner is not None and strip.key in (
                            'layer_balance','transpose_a','transpose_b','transpose_both','key_loop'):
                        status_text = (f'A {b.control_slot+1:02} / B {b.layer_slot+1:02}'
                                       if b._legacy_layer is not None else
                                       f'Layer {"B" if i >= layers.B_OFFSET else "A"}  {seconds:.2f}s')
                        if strip.key == 'transpose_both':
                            gap = b.pads[b.layer_slot].transpose-b.pads[b.control_slot].transpose
                            status_text = f'B-A {gap:+d} st'
                        elif strip.key == 'layer_balance':
                            status_text = 'Blend A / B'
                            if getattr(b, 'launch_settings', {}).get('pirate_audio', True):
                                comparison = _Comparison.capture(b,i)
                        elif strip.key == 'key_loop' and b.pads[i].key_loop and not b.key_note:
                            status_text = 'Hold a note'
                    elif strip.key == 'key_loop' and b.pads[i].key_loop and not b.key_note:
                        status_text = 'Hold a note'
                if strip and strip.key in layers.LINK_CONTROLS and b.linked_pair(i):
                    status_text = 'Linked  A / B'
                if strip and not n and b.has_b:
                    status_text = f'Layer {b.edit_layer} empty'
                if (strip and getattr(panel, 'strip_reset', None) is not None
                        and panel.strip_reset == grid_keys.navigation_target(b)):
                    status_text = 'RESET'
                title = wav + f'PAD {layers.label(i)}   {n/rate:.2f}s  '+(window.label if editor is not None else '')
                info = f'{a/rate:.3f} - {z/rate:.3f}s'
                if window.zoomed:
                    if editor is not None:
                        name = panel.editor_items[focus]
                        info = f'{name}   {window.first}-{window.stop-1} fr'
                    else:
                        info = f'{window.label}  {a/rate:.3f}-{z/rate:.3f}s'
    if strip and wav:
        status_text = ('WAV ' + status_text).strip()
    if page == 'Pads':
        return screen(page,light,title,matrix=rgb_matrix.snapshot(b,now),
                      progress=tuple(progress),home=home)
    if page == 'Recording':
        return screen('Strip' if strip else page, light, strip_title if strip else title,
                      levels=(peak,), info=info, progress=(100*n//capacity,),
                      wave=peaks(panel,source,0,n,True), clipped=clipping, strip=strip, capture=capture,
                      status=status_text if strip else '')
    marks = tuple(window.marker(x, end=index in (1, 3))
                  for index, x in enumerate((a,z,*loop,cursor)))
    if previous is not None and previous.source is source:
        # Switching from A to B just swaps the two caches.
        panel.wave_cache, previous = previous, panel.wave_cache
    bars = peaks(panel, source, window.first, window.stop, raw, (a, z))
    blend = comparison.reduce(panel,bars,marks,previous) if comparison else None
    return screen('Strip' if strip else page, light, strip_title if strip else title,
                  wave=bars, blend=blend, layer_edit=edit,
                  markers=marks, info=info, window=window, bounds=(a, z), focus=focus,
                  editing=editor is not None, strip=strip, status=status_text, guide=guide)


def strip_wave(view, width, *, markers=True):
    levels = waveform.fit_columns(view.wave, width)
    if levels and len(levels) < width:
        levels = [levels[j*len(levels)//width] for j in range(width)]
    bars = [chr((level*7+99)//100) if level else ' ' for level in levels]
    if markers and view.markers and bars:
        start, end, lo, hi, cursor = view.markers
        if view.focus >= 2:
            start, end = lo, hi
        for mark, glyph in ((cursor, '|'), (start, '['), (end, ']')):
            if mark >= 0:
                bars[round(mark*(width-1)/100)] = glyph
        left, right = (round(x*(width-1)/100) for x in (start, end))
        if left == right and start >= 0 and end >= 0:
            bars[left] = '|'
    return ''.join(bars)


def strip_lines(view):
    """Keep the sample number and editable value alongside the 16x2 preview."""
    item = view.strip
    sample = item.target.removeprefix('Sample ')
    if view.levels:
        sample += ' CLIP' if view.clipped else f' {view.progress[0]}%'
    if view.window and view.window.zoomed:
        sample += ' '+view.window.label
    width = 15 - len(sample)
    name, value = item.label, item.value
    if item.key == 'loop' and len(name)+len(value) > 15:
        value = value.replace('On Rest ', 'On +')
    if len(name)+len(value) > 15:
        name = {'Playback':'Mode', 'Crossfade':'Fade', 'Free loop':'Free', 'Attack':'Atk', 'Release':'Rel',
                'Monitor level':'Monitor', 'Input gain':'Gain', 'Layer balance':'Blend',
                'Chord preset':'Preset', 'Chord mode':'Chords', 'Transpose both':'Both',
                'Transpose A':'Pitch A', 'Transpose B':'Pitch B'}.get(name, name)
    name = name[:max(0, 15-len(value))]
    graph = panel_strip.character_guide(view.guide, width) or strip_wave(view, width)
    return sample+' '+graph, (name+' '+value)[-16:]


def compact(view,lines):
    # Preserve the arm/finish prompt if the character display changed
    # state between reading its lines and taking the waveform snapshot.
    if view.power:
        return view.power.title, view.power.detail
    if view.step_focus:
        step = view.step_focus
        state = 'Hit' if step.cells[step.column][1] else 'Rest'
        return step.position, f'Pad {step.slot+1:02} {state}' + ('  +/-' if view.editing else '')
    if view.shortcut:
        return view.shortcut.short
    if view.dashboard:
        return view.dashboard.character()
    if view.strip and view.wave and not lines[0].startswith(('ARM ', 'LATCH ')):
        return strip_lines(view)
    if view.page == 'Strip' or (view.page == 'Text' and lines[0].startswith('Sample #')):
        top, bottom = lines
        if len(bottom) > 16:
            bottom = bottom[:6] + '~' + bottom[-9:]
        lines = (top[:16], bottom)
        return lines
    if view.page == 'Startup':
        return view.menu[1][0], view.menu[3]
    if view.page == 'Keypad':
        _, items, index, hint = view.menu
        compact_hint = hint.replace(' Up','^').replace(' Down','v')
        return items[index][:16], compact_hint.replace(' OK','OK').replace(' Back','Back')[:16]
    if view.menu or view.page == 'Text' or (view.editing and lines[0].endswith('Hear join')):
        return lines
    if view.matrix:
        from hardware import character_lines
        if view.home and view.home.selecting:
            return lines
        top, bottom = character_lines(lines,view.matrix)
        if view.title.startswith('WAV REC'):
            bottom = 'WAV REC ' + bottom[:8]
        return top, bottom
    if view.page == 'Sequence':
        top = ''.join('>' if cur else 'X' if hit else '+' if used else '.' for used,hit,cur in view.steps)
    elif view.page == 'Mixer':
        top = ' '.join(f'{name}{min(100,100*v//32767)}' for name,v in zip('LRI',view.levels))
    elif view.page == 'Recording':
        state = view.title.split('  ')[0]
        if state.startswith(('ARM ', 'LATCH ')):
            state = state.split()[0]
        top = state + (' CLIP' if view.clipped else f' {view.progress[0]}%' if state.startswith(('REC ', 'MIX ')) else '')
        return top[:16], view.info.split(' | ')[0][:16]
    else:
        top = strip_wave(view, 16, markers=view.editing)
        if view.editing:
            label, value = lines
            label = label.replace('Loop start', 'L start').replace('Loop end', 'L end')
            if len(label)+len(value) > 15:
                label = label[3:]
            return top[:16], (label[:max(0, 15-len(value))]+' '+value)[-16:]
    return top[:16], view.info[:16]
