from concurrent.futures import ThreadPoolExecutor
import time
import storage
import record_feedback
import panel_controls
import pygame as pg
import waveform

from bank import KEYS
from midi_settings import ARROWS
import pad_layout
from screen_colors import ACCENTS

PLAY, RED, WHITE, MUTED = '#71edbe', '#ff7866', '#f6f7ef', '#a7b3bd'

def pad_rects(bank):
    grid = pad_layout.grid(bank)
    for i in grid.slots(bank.selected):
        row, col = grid.position(i)
        if grid.piano:
            yield i, pg.Rect(30 + round(col*81), 272 + row*113, 74, 78)
        else:
            yield i, pg.Rect(28 + (4-grid.cols)*82 + col*164, 220 + (4-grid.rows)*44 + row*88, 154, 78)


PIANO_KEYS = {ord(key): i for i, key in enumerate(pad_layout.PIANO_KEYS)}


def draw_piano(screen, bank, grid, fonts, accent, target, lengths, positions, queued, loops):
    focus, playing = grid.sounding(bank) if grid.pitched else (bank.selected, ())

    def center(text, y, color, size=20):
        image = fonts[size].render(text, True, color)
        screen.blit(image, image.get_rect(center=(rect.centerx, y)))

    for i, rect in pad_rects(bank):
        offset = i % grid.size
        white = grid.cell(i)[0] == 1
        down = i in playing if grid.pitched else positions[i] < lengths[i]
        bg, ink = ('#dce6ee', '#11161c') if white else ('#263342', WHITE)
        tag = ''
        if not grid.pitched:
            tag = f'PAD {i+1:02}'
            if not lengths[i]:
                bg = '#8291a1' if white else '#1b2530'
            if queued[i]:
                bg, ink, tag = '#f6c26c', '#11161c', 'WAIT'
            elif loops[i]:
                tag = 'LOOP'
            elif i == bank.key_slot:
                tag = 'KEY'
            if i == target:
                bg, ink, tag = RED, '#11161c', 'REC'
        if down and (grid.pitched or i != target):
            bg, ink = PLAY, '#11161c'
        pg.draw.rect(screen, bg, rect, border_radius=8)
        if focus == i:
            pg.draw.rect(screen, accent, rect.inflate(6,6), 2, border_radius=10)
        center(pad_layout.PIANO_KEYS[offset].upper(), rect.y+26, ink, 34)
        center(grid.notes[offset], rect.y+55, ink, 25)
        if tag:
            center(tag, rect.bottom+16, accent if i==focus else MUTED)
        if not grid.pitched and down:
            pg.draw.rect(screen, ink, (rect.x+7,rect.bottom-6,int(60*positions[i]/lengths[i]),2))


MENU_BUTTON = pg.Rect(515, 199, 157, 21)
MENU_KEYS = {pg.K_UP:'Up', pg.K_DOWN:'Down', pg.K_LEFT:'Left', pg.K_RIGHT:'Right',
             pg.K_ESCAPE:'Back', pg.K_RETURN:'OK', pg.K_KP_ENTER:'OK'}
ARROW_MOVES = {key: ARROWS[action.lower()] for key, action in MENU_KEYS.items() if action.lower() in ARROWS}
MENU_BUTTONS = {action:pg.Rect(30+164*i,565,149,48) for i, action in
                enumerate(('Back','Up','Down','OK'))}


def draw_menu(screen, panel, fonts, accent):
    """Render the active panel, keeping one cursor across desktop and hardware."""
    def text(x, y, value, size=25, color=WHITE, width=615):
        font = fonts[size]
        if font.size(value)[0] > width:
            # Bound measuring work for long paths and Bluetooth messages.
            value = value[:110]
            while value and font.size(value+'...')[0] > width:
                value = value[:-1]
            value += '...'
        screen.blit(font.render(value, True, color), (x,y))

    if panel.detail:
        title, items, index, hint = panel_controls.keyboard_menu(panel.detail)
    else:
        title, items, index, hint = 'Wave editor', (panel.display[0],), 0, panel.display[1]
    pg.draw.rect(screen, '#19222b', (28,70,646,478), border_radius=10)
    text(46,90,title,34,accent,510)
    text(570,94,f'{index+1}/{len(items)}',25,MUTED)
    start = min(max(0, index-4), max(0,len(items)-9))
    for j,item in enumerate(items[start:start+9]):
        y = 131 + 40*j
        focus = j+start == index
        if focus:
            pg.draw.rect(screen, accent, (40,y,620,36), border_radius=5)
        text(51,y+10,item,25,'#10151b' if focus else WHITE,596)
    text(47,508,hint,20,accent)
    for action,rect in MENU_BUTTONS.items():
        pg.draw.rect(screen,'#293744',rect,border_radius=8)
        text(rect.left+20,rect.top+15,action,25,accent if action=='OK' else WHITE)


# SDL reports the same physical key as evdev on an ungrabbed keyboard.
HID_KEYS = {pg.K_RETURN: 'Return', pg.K_KP_ENTER: 'Enter', pg.K_TAB: 'Tab',
            pg.K_ESCAPE: 'Escape', pg.K_SPACE: 'Space', pg.K_LSHIFT: 'Left shift',
            pg.K_RSHIFT: 'Right shift', pg.K_UP: 'Up', pg.K_DOWN: 'Down',
            pg.K_LEFT: 'Left', pg.K_RIGHT: 'Right', pg.K_COMMA:'Comma'}
HID_KEYS.update({ord(str(n)): f'Row {n}' for n in range(10)})
HID_KEYS.update({ord(ch): 'Key ' + ch.upper() for ch in 'abcdefghijklmnopqrstuvwxyz'})
HID_KEYS.update({pg.K_F1 + n: f'F{n+1}' for n in range(12)})


def run(bank, rate, active, glitches, project=None, *, pad_router=None):
    pg.display.init()
    pg.font.init()
    screen = pg.display.set_mode((702, 644))
    pg.display.set_caption('Sampi   /   Live sampler')
    fonts = {n:pg.font.Font(None, n) for n in (20, 25, 34)}
    clock = pg.time.Clock()
    preview = None
    held = set()
    transpose_notice = None
    worker = ThreadPoolExecutor(max_workers=1)
    pending = None
    panel = getattr(bank, 'panel', None)
    if bank.project is None:
        bank.project = project
    saved = bank.version
    notice = ''
    library_notice = None
    until = 0

    def label(value, x, y, color=WHITE, size=20):
        screen.blit(fonts[size].render(str(value), True, color), (x,y))

    def press(i, key):
        with bank.lock:
            if bank.pad_layout == pad_layout.PIANO and pad_layout.key_target(bank) is not None:
                i += (len(pad_layout.PIANO_KEYS) if bank.slice_count else 12)*bank.key_octave
            bank.trigger(i, key=('desktop', key))

    try:
        while active():
            if panel and panel.restart_request and not pending:
                request = panel.take_restart()
                if request:
                    return request
            if getattr(bank, 'joystick', None):
                title = 'Sampi   /   ' + '   |   '.join(bank.lcd_menu.display)
                if pg.display.get_caption()[0] != title:
                    pg.display.set_caption(title)
            if bank.saved_version == bank.version:
                saved = bank.version
            if bank.transpose_notice is not transpose_notice:
                transpose_notice = bank.transpose_notice
                if transpose_notice:
                    _, slot, text = transpose_notice
                    notice = f'{slot+1:02} {text}'
                    until = pg.time.get_ticks() + 1800
            event = bank.library_notice
            if event and event is not library_notice and not bank.recording:
                library_notice = event
                notice = event[1]
                until = pg.time.get_ticks() + 2000
            if pending and pending.done():
                try:
                    saved = pending.result()
                    notice = 'Saved'
                except Exception as exc:
                    print('Save failed:', exc, flush=True)
                    notice = 'Save failed. See terminal'
                pending = None
                until = pg.time.get_ticks() + 3000
            if pad_router:
                # Drain a short chord without letting a noisy controller starve SDL.
                for _ in range(16):
                    event = pad_router.hub.poll()
                    action = pad_router.handle(event, time.monotonic())
                    if action == 'save' and bank.project and not (pending or bank.recording or bank.readonly):
                        pending = worker.submit(storage.save_current, bank, rate, bank.project)
                    if event is None:
                        break
            for e in pg.event.get():
                if e.type == pg.QUIT:
                    return
                if e.type == pg.WINDOWFOCUSLOST:
                    held.clear()
                    bank.stop()
                if e.type == pg.KEYDOWN and e.key not in held:
                    command = getattr(e, 'mod', 0) & (pg.KMOD_GUI | pg.KMOD_CTRL)
                    if pad_router and not command and pad_router.hub.terminal_echo((HID_KEYS.get(e.key),)):
                        continue
                    held.add(e.key)
                    if panel and e.key == pg.K_TAB:
                        panel.action('Menu')
                        continue
                    if panel and panel.modal:
                        if e.key in MENU_KEYS:
                            panel.navigate(panel_controls.BUTTON[MENU_KEYS[e.key]])
                        continue
                    if e.key in (pg.K_LSHIFT, pg.K_RSHIFT):
                        bank.record_button.press(bank, ('desktop', e.key))
                    elif command and e.key in (pg.K_z, pg.K_u):
                        raw = e.key == pg.K_u
                        notice = 'Nothing to restore'
                        if bank.restore(raw):
                            notice = 'Raw take restored' if raw else 'Recording undone'
                        until = pg.time.get_ticks() + 2000
                    elif e.key == pg.K_s and command:
                        if bank.project and not pending and not bank.readonly:
                            if bank.recording:
                                notice = 'Finish recording first'
                                until = pg.time.get_ticks() + 2500
                            else:
                                pending = worker.submit(storage.save_current, bank, rate, bank.project)
                    elif e.key == pg.K_k and not command:
                        bank.key_mode_button(('desktop', e.key), True)
                    elif e.key in ARROW_MOVES and not command:
                        bank.transpose_arrow(*ARROW_MOVES[e.key])
                    elif e.key == pg.K_t and not command:
                        if not bank.set_sync(not bank.sync):
                            notice = 'Stop loops to change sync'
                            until = pg.time.get_ticks() + 1800
                    elif e.key == pg.K_l and not command:
                        if not bank.toggle_loop():
                            notice = 'Select a recorded pad'
                            until = pg.time.get_ticks() + 1800
                    elif pg.K_F1 <= e.key <= pg.K_F12:
                        press(e.key-pg.K_F1, e.key)
                    elif e.key == pg.K_0:
                        with bank.lock:
                            if bank.chromatic is None:
                                bank.select_slot(pad_layout.grid(bank).turn(bank.selected))
                            elif bank.pad_layout == pad_layout.PIANO:
                                bank.key_octave ^= 1
                    elif bank.pad_layout == pad_layout.PIANO and e.key in PIANO_KEYS:
                        if not command:
                            slots = pad_layout.grid(bank).slots(bank.selected)
                            offset = PIANO_KEYS[e.key]
                            if offset < len(slots):
                                press(slots[offset], e.key)
                    elif e.key == pg.K_ESCAPE:
                        bank.stop()
                    elif e.key == pg.K_SPACE:
                        bank.play_selected(('desktop', e.key))
                    elif e.key in map(ord, KEYS):
                        press(KEYS.index(chr(e.key)), e.key)
                if e.type == pg.KEYUP and e.key in held:
                    held.discard(e.key)
                    bank.release_gate(('desktop', e.key))
                    if e.key == pg.K_k:
                        result = bank.key_mode_button(('desktop', e.key), False)
                        if result:
                            notice = result
                            until = pg.time.get_ticks() + 1800
                    elif e.key in (pg.K_LSHIFT, pg.K_RSHIFT):
                        bank.record_button.release(bank, ('desktop', e.key))
                    else:
                        bank.release(e.key)
                if e.type == pg.MOUSEBUTTONDOWN and e.button in (1, 3):
                    if panel and panel.modal:
                        for action,rect in MENU_BUTTONS.items():
                            if e.button == 1 and rect.collidepoint(e.pos):
                                panel.navigate(panel_controls.BUTTON[action])
                        continue
                    if panel and e.button == 1 and MENU_BUTTON.collidepoint(e.pos):
                        panel.action('Menu')
                        continue
                    for i, rect in pad_rects(bank):
                        if rect.collidepoint(e.pos):
                            if e.button == 3:
                                bank.toggle_loop(i)
                            else:
                                press(i, 'mouse')
                if e.type == pg.MOUSEBUTTONUP and e.button == 1:
                    bank.release_gate(('desktop', 'mouse'))
                    bank.release('mouse')

            options = panel.options if panel else {}
            accent = ACCENTS[options.get('screen_theme', 'Mint')].rgb
            screen.fill('#11161c')
            label('Sampi', 28, 24, WHITE, 34)
            key_note = bank.key_note
            if key_note:
                label(key_note, 112, 24, accent, 34)
            state = 'Save failed' if bank.save_error else 'Unsaved' if saved != bank.version else 'Ready'
            if pg.time.get_ticks() < until:
                state = notice
            blocked = bank.blocked_record
            if blocked and time.monotonic() - blocked[0] < 2:
                label(f'Sample #{blocked[1]+1} locked', 188, 31, RED)
            else:
                label('Saving...' if pending else state, 188, 31, MUTED)
            label('MIC OFF' if bank.readonly else 'INPUT', 426, 31, MUTED)
            if not bank.readonly:
                pg.draw.rect(screen, '#303943', (484,33,190,8))
            pg.draw.rect(screen, RED if bank.peak > 32000 else accent,
                         (484,33,int(190*bank.peak/32768),8))
            if panel and panel.modal:
                panel.poll()
                if panel.modal:
                    draw_menu(screen, panel, fonts, accent)
                    pg.display.flip()
                    clock.tick(30)
                    continue
            if panel:
                label('Tab    /    Menu', MENU_BUTTON.x+28, MENU_BUTTON.y+3, accent)
            with bank.lock:
                target = bank.target
                take = record_feedback.snapshot(bank)
                warning = record_feedback.warning(bank)
                selected = bank.selected if target is None else target
                lengths, positions = bank.lengths[:], list(map(int, bank.positions))
                source = bank.audio.clips[selected]
                bounds = bank.bounds(selected)
                recording = target is not None and not bank.armed
                loops = bank.looping[:]
                sync, cycle, frame = bank.sync, bank.cycle, bank.clock
                queued = [False]*16
                for i, start in enumerate(bank.starts):
                    if start is not None:
                        queued[i] = frame < start
                        if not queued[i]:
                            positions[i] = min(lengths[i], int(((frame-start) % bank.period(bank.duration(i, lengths[i]))) * bank.pads[i].speed))
                if bank.cut_preview is not None:
                    positions[bank.cut_preview.slot] = int(bank.cut_preview.position)
            n = lengths[selected]
            color = RED if target is not None else accent
            pg.draw.rect(screen, '#1c242c', (28,70,646,130), border_radius=10)
            status = take.state if take else 'PLAY' if positions[selected]<n else 'READY' if n else 'EMPTY'
            if loops[selected] and not take:
                status = 'QUEUED' if queued[selected] else 'LOOP'
            if bank.pads[selected].locked and not take:
                status += ' LOCK'
            label('T   SYNC ON' if sync else 'T   SYNC OFF', 220,84,accent if sync else MUTED)
            if cycle:
                pg.draw.rect(screen, '#43505a', (330,89,230,6))
                pg.draw.rect(screen, accent, (330,89,230*(frame%cycle)//cycle,6))
            label(f'PAD {selected+1:02}    /    {status}', 44,84,color)
            label(f'{n/rate:.2f} s', 590,84)
            pg.draw.line(screen, '#43505a', (44,149),(658,149))
            if n:
                preview = waveform.preview(source, 0, n, min(307, n), 38,
                                            bounds=bounds, live=recording, cache=preview)
                width = len(preview.bars)
                left, right = bounds[0]*width//n, (bounds[1]-1)*width//n
                for j, h in enumerate(preview.bars):
                    x = 44 + j*614//width
                    tone = color if left <= j <= right else '#45596f'
                    pg.draw.line(screen, tone, (x,149-h), (x,149+h))
                if positions[selected]<n:
                    x = 44+614*positions[selected]//n
                    pg.draw.line(screen,'#1c242c',(x,110),(x,188),4)
                    pg.draw.line(screen,WHITE,(x,110),(x,188),2)
            if take:
                text = 'Listening for sound' if take.state == 'WAIT' else f'{take.percent}%   {take.remaining:.1f} s left'
                label(text, 28, 202, RED)
                if take.state != 'WAIT':
                    pg.draw.rect(screen, RED, (44,192,614*take.percent//100,3))
            elif bank.pad_layout == pad_layout.PIANO:
                page = bank.selected // len(pad_layout.PIANO_KEYS) + 1
                label('PIANO    /    0  Octave' if bank.chromatic is not None else
                      f'PIANO    /    Page {page}/2    /    0  Switch page', 28, 202, MUTED)
            elif bank.pad_layout != '4x4':
                label('0   Switch page', 28, 202, MUTED)
            if warning:
                label(warning, 298, 202, RED)
            elif reduction := bank.gain_label():
                label(reduction, 570, 202, accent)
            grid = pad_layout.grid(bank)
            if grid.piano:
                draw_piano(screen, bank, grid, fonts, accent, target, lengths, positions, queued, loops)
            for i, rect in (() if grid.piano else pad_rects(bank)):
                playing = positions[i]<lengths[i]
                bg = RED if i == target else PLAY if playing else '#253e3b' if lengths[i] else '#232b34'
                if queued[i]:
                    bg = '#f6c26c'
                ink = '#11161c' if playing or queued[i] or i == target else WHITE
                pg.draw.rect(screen,bg,rect,border_radius=9)
                if selected == i:
                    pg.draw.rect(screen,color,rect,2,border_radius=9)
                x,y = rect.topleft
                label(KEYS[i].upper(),x+13,y+11,ink,34)
                if i == bank.key_slot:
                    label('KEY',x+60,y+13,ink)
                if loops[i]:
                    label('WAIT' if queued[i] else 'LOOP',x+60,y+13,ink)
                    pg.draw.rect(screen,ink,(x+12,y+68,0 if queued[i] else int(130*positions[i]/lengths[i]),3))
                label(f'{i+1:02}',x+120,y+13,ink)
                label(bank.pads[i].name[:13] or (bank.names[i] if bank.names else f'{lengths[i]/rate:.2f} s' if lengths[i] else 'Empty'),x+13,y+49,ink)
            if bank.chromatic is not None:
                label(bank.key_status(note=''), 28, 583)
                label('Pads play semitones   /   Space plays root   /   K returns to pads', 28, 611, MUTED)
            elif bank.readonly:
                label('K   Keys    /    PAD   Play    /    L or right-click   Loop    /    SPACE   Replay    /    ESC   Stop all', 28, 583)
                first = bank.first_play_note(bank.last_note_channel)
                label(f"Play only    /    MIDI {first}–{first+15}    /    Recording and saving disabled",28,611,MUTED)
            else:
                label('K   Keys   /   SHIFT + PAD   Record   /   PAD   Play   /   L   Loop   /   SPACE   Replay   /   ESC   Stop',28,583)
                label(f'Ctrl/Cmd + S   Save   /   Ctrl/Cmd + Z   Undo   /   Ctrl/Cmd + U   Raw take   /   Warnings  {sum(glitches)}',28,611,MUTED)
            pg.display.flip()
            clock.tick(90)
        raise RuntimeError('Audio stream stopped')
    finally:
        worker.shutdown(wait=True)
        pg.display.quit()
