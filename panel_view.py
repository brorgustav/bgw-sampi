"""Small immutable screen frames. Do all waveform work outside the bank lock."""
from dataclasses import dataclass
import numpy as np
import rgb_matrix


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


def peaks(panel, source, first, end, live):
    if source is None or end <= first:
        return ()
    cache = getattr(panel,'wave_cache',None)
    if not live and cache and cache[0] is source and cache[1:3] == (first,end):
        return cache[3]
    samples = source[first:end]
    if not len(samples):
        return ()
    # Bound recording work even for a long take.
    if live:
        samples = samples[::max(1,len(samples)//10000)]
    bins = np.arange(min(110,len(samples)))*len(samples)//min(110,len(samples))
    values = np.maximum(np.maximum.reduceat(samples,bins).astype(np.int32),
                        -np.minimum.reduceat(samples,bins).astype(np.int32))
    result = tuple(int(x) for x in values*100//max(1,int(values.max())))
    if not live:
        panel.wave_cache = source,first,end,result
    return result


def playhead(b,i):
    if not b.lengths[i] or i == b.target:
        return -1
    if b.cut_preview is not None and b.cut_preview.slot == i:
        return b.cut_preview.position
    if i in b.seq.voices:
        return b.seq.voices[i][0]
    if b.positions[i] < b.lengths[i]:
        return b.positions[i]
    start,end = b.bounds(i)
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


def snapshot(panel, now):
    b = panel.b
    page,light,menu = panel.page,panel.light,panel.detail
    keypad = getattr(b, 'keypad_menu', None)
    if keypad and light and not panel.modal and not panel.monitor.reconnecting:
        return Screen('Keypad', light, menu=keypad)
    status = getattr(b, 'hardware_status', None)
    if status and light and not panel.modal and not menu and not b.record_button.source:
        lines = status.lines(now)
        if lines:
            return Screen('Startup', light, menu=('Sampi', (lines[0],), 0, lines[1]))
    if not light or menu:
        return Screen('Menu',light,menu=menu)
    if not panel.modal and now < getattr(panel, 'strip_until', 0):
        name = 'RECORD STRIP' if b.record_button.strip else 'CONTROL STRIP'
        return Screen('Strip', light, title=name)
    if b.lcd_view == 'text' and panel.editor is None:
        return Screen('Text',light)
    editor = panel.editor
    if page == 'Mixer' and getattr(panel,'meter_count',0):
        samples = panel.meter_block[:panel.meter_count]
        panel.levels = tuple(max(int(ch.max()),-int(ch.min())) for ch in
                             (samples[:,0],samples[:,-1]))
    with b.lock:
        i = editor if editor is not None else b.target if b.target is not None else b.control_slot
        n = b.lengths[i]
        a,z = b.bounds(i)
        rate = b.sample_rate
        peak = int(b.peak)
        seq = b.seq
        tempo = b.tempo
        title = f'{i+1:02}   {tempo or "--"} BPM   {panel.gain.level}%'
        midi = getattr(panel, 'midi_host', None)
        source = getattr(getattr(b, 'inputs', None), 'virtual', getattr(panel, 'virtual_source', None))
        flags = ('M' if getattr(midi, 'ports', None) else '') + (
            'BT' if getattr(source, 'bt_status', '') == 'Bluetooth routed' else '')
        if flags:
            title = title.replace('   ', ' ') + ' ' + flags
        if b.recording:
            title = ('ARM ' if b.armed else 'REC ') + title
        if panel.locked:
            title = '* '+title
        if page == 'Sequence':
            pattern = seq.pattern if seq.running else seq.edit
            steps = tuple((bool(row),i in row,seq.running and seq.step==j)
                          for j,row in enumerate(seq.bars[pattern]))
            return Screen(page,light,f'P{pattern+1}   {tempo or "--"} BPM   '+('RUN' if seq.running else 'STOP'),
                          steps=steps, info=f'Pad {i+1:02}')
        if page == 'Mixer':
            return Screen(page,light,title,levels=(*panel.levels,peak),info=f'Pad {i+1:02}   {b.levels[i]}%')
        if page == 'Pads':
            progress = []
            for slot in range(16):
                pos = playhead(b,slot)
                start,end = b.loop_bounds(slot) if b.looping[slot] else b.bounds(slot)
                progress.append(-1 if pos < 0 else min(100,max(0,int(100*(pos-start)/max(1,end-start)))))
        else:
            source = b.audio.clips[i] if n else None
            raw = b.target == i and not b.armed
            cursor = playhead(b,i)
            capacity = b.audio.shape[1]
            loop = b.loop_bounds(i) if b.pads[i].loop_end else (-1,-1)
            key = panel.editor_items[panel.wave_index] if editor is not None else ''
            focus = {'Start':a,'End':z,'Loop start':b.loop_bounds(i)[0],
                     'Loop end':b.loop_bounds(i)[1]}.get(key, max(0,cursor))
            span = min(n,max(110,n//panel.zoom)) if editor is not None else n
            first = max(0,min(n-span,int(focus)-span//2))
            if page == 'Recording':
                import record_feedback
                feedback = record_feedback.snapshot(b,now)
                clipping = record_feedback.clipped(b,now)
                router = getattr(b,'inputs',None)
                if feedback:
                    capacity = feedback.limit
                state = feedback.state if feedback else 'LATCH' if b.record_button.latched else 'ARM' if b.armed or b.record_button.source else 'READY'
                n = n if raw else 0
                title = f'{state} {i+1:02}  {n/rate:.1f}s  {(capacity-n)/rate:.1f}s left'
                if not feedback and b.record_button.source is not None:
                    title = state
                import input_modes
                source_info = (input_modes.label(router.mode, compact=True)+'  Mon '+router.monitor_label) if router else 'No input'
                action = record_feedback.instruction(b, getattr(panel, 'controls', None))
                if b.armed:
                    source_info = f'Wait {b.trigger_db} dBFS'
                elif feedback and feedback.silence_ms:
                    source_info = f'Auto {feedback.silence_ms}ms'
                info = (action + ' | ' if action else '') + source_info
            else:
                title = f'PAD {i+1:02}   {n/rate:.2f}s  '+(f'{panel.zoom}x' if editor is not None else '')
                info = f'{a/rate:.3f} - {z/rate:.3f}s'
    if page == 'Pads':
        return Screen(page,light,title,matrix=rgb_matrix.snapshot(b,now),progress=tuple(progress))
    if page == 'Recording':
        return Screen(page,light,title,levels=(peak,),info=info,progress=(100*n//capacity,),
                      wave=peaks(panel,source,0,n,True),clipped=clipping)
    marks = tuple(int((x-first)*100/span) if span and first <= x <= first+span else -1
                  for x in (a,z,*loop,cursor))
    return Screen(page,light,title,wave=peaks(panel,source,first,first+span,raw),
                  markers=marks,info=info,editing=editor is not None)


def compact(view,lines):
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
        return character_lines(lines,view.matrix)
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
        top = ''.join(chr(max(1,7*x//100)) if x else ' ' for x in view.wave[::max(1,len(view.wave)//16)][:16])
    return top[:16], ((' '.join(lines)) if view.editing else view.info)[:16]
