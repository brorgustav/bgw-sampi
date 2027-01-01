"""Extra grid bindings leave the original keyboard and numpad maps intact."""
import curses
import time
from typing import NamedTuple
import pad_layout
import quick_settings
import key_strip
import bgwxchords
import sequence_controls as sq
import sound_layers as layers

DEFAULTS = {str(i): f'Page slot {i}' for i in range(1, 10)}
DEFAULTS['0'] = 'Switch page'
COMMANDS = {
    'Record / finish': 'r', 'Play': 'p', 'Stop': 's', 'Loop': 'l', 'Key Mode': 'c',
    'Trim waveform': 'z', 'Undo': 'u', 'Save': 'k', 'Banks': 'g', 'Sample settings': 'e',
    'MIDI Learn': 'm', 'Sync': 't', 'Tap tempo': 'b', 'Normalize': 'f', 'Reverse': 'x',
    'Copy pad': chr(25), 'Paste pad': chr(16), 'Paste sound': chr(1),
    'Record next empty': chr(14), 'Resample mix': chr(18),
    'Step sequencer': ';', 'Live settings': 'v', 'Audio warnings': 'w', 'Calculator': 'j',
    'Audio settings': 'a', 'Delete sample': 'd', 'Help': 'h', 'Original take': 'i',
    'Normalize takes': 'n', 'Input settings': 'o', 'Quit': 'q', 'Effects': 'y',
    'Input monitoring': "'", 'Quick recording': ':', 'Main menu': chr(9),
}
CLIPBOARD_KEYS = tuple(COMMANDS[action] for action in ('Copy pad', 'Paste pad', 'Paste sound'))
LETTERS = dict(sorted((key, action) for action,key in COMMANDS.items() if key.isalpha()))
MUTE_ACTIONS = tuple(f'Recall mute group {i}' for i in range(1, 5))
ACTIONS = (*(f'Page slot {i}' for i in range(1, pad_layout.MAX_PAGE_SIZE + 1)),
           'Switch page', *(f'Play slot {i}' for i in range(1, pad_layout.MAX_SLOTS + 1)),
           'Mute', 'Solo', 'Playback mode', 'Undo latest', 'Redo latest',
           'Duplicate', 'Sample tools', 'Performance view', 'Slot mixer', 'Sample library', 'Record mix to WAV', *COMMANDS, *sq.ACTIONS, 'Quick Settings', 'Controller status', *MUTE_ACTIONS,
           'Chord settings', *bgwxchords.TAPS, *layers.ACTIONS, 'Off')


# Preserve existing shortcut values in saved controller profiles.
ACTION_NAMES = {'Banks': 'Projects', 'Live settings': 'Settings', 'Quick recording': 'Session adjustments',
                'Sample settings': 'Pad editor', 'Quick Settings': quick_settings.TITLE}
ACTION_LABELS = tuple(ACTION_NAMES.get(action, action) for action in ACTIONS)


def shortcut_label(c, letter):
    if c.bank.pad_layout == pad_layout.PIANO and letter in pad_layout.PIANO_KEYS:
        return 'Shift+' + letter.upper()
    return letter.upper()


def letter_tag(c, original):
    action = LETTERS.get(original.lower())
    if not action:
        return original
    return next((shortcut_label(c, k) for k,v in c.letters.items() if v == action), '–')


def hints(c, text):
    # Only for grid command labels. Never rewrite a bank name or text input.
    if c.letters == LETTERS and c.bank.pad_layout != pad_layout.PIANO:
        return text
    import re
    return re.sub(r'(?<![\w+])([A-Z])(?!\w)', lambda m:letter_tag(c,m[1]), text)


def validate_letters(values):
    actions = [values['letter_'+k] for k in LETTERS if values['letter_'+k] != 'Off']
    if len(set(actions)) != len(actions):
        raise ValueError('Assign each grid action to at most one letter')


def assign_letter(values, key, action):
    if action != 'Off':
        for letter in LETTERS:
            other = 'letter_'+letter
            if other != key and values[other] == action:
                values[other] = values[key]
                break
    values[key] = action


def visible_keys(c, slots):
    """Resolve labels from the same mappings as the controller on this page."""
    if pad_layout.key_target(c.bank) is not None:
        return {}, ''
    actions = c.keymap if c.calculator else c.shortcuts
    keys = {}
    turn = ''
    for key, action in actions.items():
        if action == 'Switch page':
            turn = turn or key
        elif action.startswith(('Page pad ', 'Page slot ')):
            offset = int(action.split()[-1]) - 1
            if 0 <= offset < len(slots):
                keys.setdefault(slots[offset], key)
        elif action.startswith('Play slot '):
            slot = int(action.split()[-1]) - 1
            if slot in slots:
                keys.setdefault(slot, key)
    if not c.calculator:
        # F10–F12 play absolute slots beyond the nine page digits.
        for slot in slots[9:12]:
            keys.setdefault(slot, f'F{slot+1}')
    if c.bank.pad_layout == pad_layout.PIANO:
        keys = dict(zip(slots, pad_layout.PIANO_KEYS.upper()))
    return keys, turn


def play_hint(keys, slots):
    digits = [keys[i] for i in slots if i in keys]
    if ''.join(digits) == pad_layout.PIANO_KEYS.upper():
        return 'Piano keys'
    if digits == [*'123456789', 'F10', 'F11', 'F12']:
        return '1–9 F10–F12 play'
    if digits == [str(i) for i in range(1, len(digits)+1)] and len(digits) > 1:
        return f'1–{len(digits)} play'
    return 'Custom keys' if digits else ''


def run(c, action, *, terminal_digit=False):
    import samples
    if not c.bank.pad_ab and action in layers.PAD_ACTIONS:
        return
    if action in layers.ACTIONS:
        return c.say(c.bank.select_layer(action[-1]))
    if action in sq.ACTIONS:
        return c.say(sq.perform(c.bank, action))
    if action in ('Undo latest', 'Redo latest'):
        return c.say(c.bank.latest_edit(action == 'Redo latest'))
    if action == 'Chord settings':
        return 'chord_settings'
    if action in bgwxchords.TAPS:
        return c.say(c.bank.chords.tap(c.bank, action))
    if action in COMMANDS:
        return c.press(COMMANDS[action], physical=False)
    if action == 'Sample tools':
        c.open_tools()
        return
    if action == 'Sample library':
        panel = getattr(c.bank, 'panel', None)
        if panel and not (c.mode or c.menu.open or c.monitor or c.bank.dialog_open):
            return panel.action(action)
        if not panel:
            c.say('Use E then L for the library')
        return
    if action == 'Record mix to WAV':
        from performance_wave import toggle
        return toggle(c.bank, c)
    if action == 'Controller status':
        c.menu.device_row = 0
        c.menu.back.selected = c.menu.parent = False
        c.menu.open = 'devices'
        return
    if action == 'Control strip list':
        c.menu.group = c.menu.section = None
        c.menu.back.selected = c.menu.parent = False
        c.menu.open = 'strip'
        return
    if action == 'Quick Settings':
        panel = getattr(c.bank, 'panel', None)
        if panel:
            panel.open_quick()
        else:
            c.menu.general_row = 0
            c.menu.edit_general = c.menu.back.selected = False
            c.menu.open = 'general'
        return
    if action == 'Switch page':
        return c.pad('0') if c.calculator and c.keymap.get('0') == action else c.turn_page()
    if action.startswith('Page slot '):
        index = int(action.split()[-1])-1
        if pad_layout.key_target(c.bank) is not None:
            return c.play_key(index + (pad_layout.grid(c.bank).size if c.bank.slice_count else 12)*c.bank.key_octave, ('digit', index))
        slots = pad_layout.grid(c.bank).slots(c.selected)
        if index >= len(slots):
            return c.say(f'Use 1-{len(slots)} on this page')
        return c.hit_slot(slots[index], terminal_digit=terminal_digit)
    if action.startswith('Play slot '):
        return c.hit_slot(int(action.split()[-1])-1, terminal_digit=terminal_digit)
    if action == 'Performance view':
        if c.view == 'performance':
            c.view = getattr(c, 'previous_view', 'auto')
        else:
            c.previous_view, c.view = c.view, 'performance'
        return
    if action in MUTE_ACTIONS:
        return c.say(c.bank.mute_group(MUTE_ACTIONS.index(action)))
    if action == 'Slot mixer':
        c.slot_page, c.live_row, c.mode = True, 0, 'live'
        return
    b, i = c.bank, c.selected
    with b.lock:
        if action in ('Playback mode', 'Duplicate'):
            i = b.setting_slot(i) if action == 'Playback mode' else b.sound_slot(i)
        if action in ('Mute', 'Solo'):
            slots = b.mute if action == 'Mute' else b.solo
            slots.symmetric_difference_update({i})
            c.say(f'Pad {i+1:02} {action} {"on" if i in slots else "off"}')
        elif action == 'Playback mode':
            modes = ('one-shot', 'gate', 'loop')
            mode = modes[(modes.index(b.pads[i].mode)+1) % len(modes)]
            try:
                samples.edit(b, i, 'settings', {'mode': mode})
                c.say(f'Pad {layers.label(i)} {mode}')
            except ValueError as exc:
                c.say(str(exc))
        elif action == 'Duplicate':
            if b.readonly or b.recording or not b.lengths[i]:
                return c.say('Choose a recorded pad in a writable project after recording')
            count = b.slot_count
            targets = (b.sound_slot((layers.pad_number(i)+j)%count) for j in range(1, count))
            dest = next((d for d in targets if not b.lengths[d]), None)
            if dest is None:
                return c.say('No empty pad available')
            c.copy_request = (i, dest, b.version)
            if not b.confirm_paste:
                return confirm_copy(c, 'Enter')
            c.mode = 'duplicate'


def confirm_copy(c, key):
    import samples
    i, dest, version = c.copy_request
    c.mode = ''
    if key not in ('Enter', '\r', '\n'):
        return c.say('Copy cancelled')
    with c.bank.lock:
        if c.bank.version != version:
            return c.say('Project changed. Select Duplicate again.')
        if i != c.bank.sound_slot(layers.pad_number(i)):
            return c.say('Layer changed. Select Duplicate again.')
        try:
            samples.edit(c.bank, i, 'copy', dest)
            c.select(layers.pad_number(dest))
            c.say(f'Copied pad {layers.label(i)} to {layers.label(dest)}. U undoes.')
        except ValueError as exc:
            c.say(str(exc))


def matches(c):
    query = c.query.casefold()
    return [a for a in (*ACTIONS, 'Control strip list') if a != 'Off' and
            (query in ACTION_NAMES.get(a, a).casefold() or
             (a != 'Sample settings' and query in a.casefold()))]


def search(c, key):
    if key in ('\x1b', '?', curses.KEY_LEFT):
        c.mode = getattr(c, 'search_return', '')
    elif key in ('Enter', '\r', '\n', curses.KEY_ENTER, curses.KEY_RIGHT):
        rows = matches(c)
        if c.result == len(rows):
            c.mode = getattr(c, 'search_return', '')
            return
        if rows:
            c.help_return = c.mode = ''
            c.menu.parent = False
            action = rows[c.result]
            if COMMANDS.get(action) in CLIPBOARD_KEYS:
                return c.shortcut(COMMANDS[action])
            return run(c, action)
    elif key in (curses.KEY_UP, curses.KEY_DOWN):
        c.result = (c.result + (1 if key == curses.KEY_DOWN else -1)) % (1+len(matches(c)))
    elif key in ('\x7f', '\b'):
        c.query, c.result = c.query[:-1], 0
    elif isinstance(key, str) and len(key) == 1 and key.isprintable():
        c.query, c.result = (c.query+key)[:40], 0


def draw_search(win, c):
    from sampler_menu import screen
    rows = []
    for action in matches(c):
        code = COMMANDS.get(action)
        keys = [shortcut_label(c,k) for k, v in c.letters.items() if v == action]
        if c.bank.pad_layout == pad_layout.PIANO:
            if code == ';':
                code = chr(5)
            elif code == "'":
                code = '"'
        if action == 'Performance view':
            keys.append('Ctrl+F')
        if code and code not in LETTERS:
            keys.append('Tab' if code == chr(9) else 'Ctrl+'+chr(64+ord(code)) if ord(code)<27 else code)
        if c.bank.pad_layout == pad_layout.PIANO and action.startswith('Page slot '):
            slot = int(action.split()[-1])
            if slot <= len(pad_layout.PIANO_KEYS):
                keys.append(pad_layout.PIANO_KEYS[slot-1].upper())
        if not c.calculator:
            keys.extend(k for k, v in c.shortcuts.items() if v == action)
        if code in CLIPBOARD_KEYS:
            keys = ['Tab > Edit pad > Pad tools > Copy / paste'] if c.ssh else ['Ctrl+' + chr(64+ord(code))]
        rows.append(f'{ACTION_NAMES.get(action, action):22} {" / ".join(keys)}')
    screen(win, 'Find action > '+c.query+'_', rows + ['Back'], c.result,
           footer='← back  → run  +/- move  Type to search  Enter run')


PAD_AB_HELP = (
    '( / )    Edit or record Layer A / B  (CC{layer_a}/{layer_b})',
    'A+B      Press both layer buttons to link edits. Tap one to split.',
    'Pad hits play both loaded layers together',
    'Hold Layer B + pad to hear only B (HID or CC{layer_b})',
    'Key Mode  Hold Layer A or B + note to tune that side',
)

HELP = {
    'Settings': (
        'V       All settings (sampi-config)',
        ':       Session adjustments. Enter opens defaults',
        ': Tab   Slot mixer and MIDI CCs',
        'Mixer   G then 1-4 stores mutes and solos. 1-4 recalls.',
        'Ctrl+F  Live voices, notes and CPU / return',
        'Tab     Edit pad > Load sound / Pad tools',
        '? strip Control strip list and pins',
        'V       MIDI & Controllers > MIDI pad lights',
        'O       Input source and monitoring',
        'A       Audio settings',
        'M       MIDI mappings and Learn',
        'E       Pad editor and pitch',
        'Tab     Project > Mixer & FX > Chords',
        'Y       Master effects',
        'G       Projects   { / } previous / next',
        'Ctrl+Y  Copy pad   Ctrl+P paste pad',
        'Ctrl+A  Paste sound only   U undo',
        'Ctrl+N  Next empty pad / finish recording',
        'Ctrl+R  Resample mix to empty pad / end',
        '< / >   Fine adjust strip (Shift+arrows too)',
        'Home    Reset strip value (keypad Up + Down)',
        'W       Warnings and diagnostics',
        '?       Find Controller status for live connections',
        'W Z/V   Reset warnings / save report',
        'J       Toggle calculator mode',
        'Tab     Main menu',
        '↑/↓ or +/-  Move in menus or adjust a value',
        '← Back   → or Enter choose   +/- Move',
        'Settings > Shortcuts or hold the mapped Menu key',
        'Ctrl+G  Main menu (same as Tab)',
        'Ctrl+L  Fit fixed terminal temporarily',
        '?       Search grid actions',
        'Inside V settings',
        'Accepted changes save automatically.',
        '↑/↓ or +/-  Select row',
        '→       Open, edit or confirm',
        '←       Keep edit and go back',
        'Enter   Open or type a value',
        '/       Search settings',
        'H       Help for selected setting',
        'D       Restore selected default',
        'Ctrl+U  Clear text field',
        'Tab     Review pending changes',
        'R       Revert pending changes',
        'S       Retry unsaved edits or finish',
        'Esc     Back',
        'Q       Exit settings',
    ),
    'Play and record': (
        '1-9      Play pads on current page',
        '0        Switch page on paged grids',
        'F1-F37   Play a slot up to the project size',
        'Left/right  Browse slot settings',
        'Up/down or +/-  Adjust selected setting',
        'R        Arm, then hold a pad. Terminal: R, number, R',
        'Record twice within 400 ms to latch',
        'Tap a pad, then press the same Record to finish',
        'Before a pad, press Record after 400 ms to cancel',
        'Hold Record + Sequencer play/stop to record pad hits',
        'P Space  Play selected pad',
        'S        Stop selected pad',
        'L        Toggle loop',
        'C        Toggle Key Mode',
        'Ctrl+K   Layer the selected pad with a second pad',
        'Hold Key Mode, press two pads, then release',
        'Key strip  Layer balance, Transpose A, B or both',
        'Key loop   Up repeats held keys on the edited sound',
        'Chord mode   Turn on to see the preset and options',
        'Hold Key Mode (CC{key_mode} or HID) and tap an arrow',
        'Up/Down  1 octave    Left/Right  1 semitone',
        'B        Tap tempo',
        'Hold Tap tempo + Up/Down   {tempo_steps}',
        'Hold Tap tempo + Left/Right for 0.1 BPM',
        'T        Toggle loop sync',
        ';        Step sequencer',
        'Esc      Stop all from grid',
        'Q        Quit from grid',
    ),
    'Sound and input': (
        *PAD_AB_HELP,
        'Tab > Settings > Shortcuts > Master volume',
        '[ / ]    Slot volume',
        ', / .    Input gain',
        "'        Toggle live monitoring",
        'O →      Edit source, +/- choose, → apply',
        'O ↑/↓    Move to gain, monitor mode or level',
        'O B      Pair phone',
        'O T      Monitor during recording',
        'O M      Turn monitoring off',
        'O A      Route app audio',
        'N        Normalize new recordings',
        'F        Normalize selected sample',
        'W H      Warning monitor help',
    ),
    'Sample editing': (
        'Edit pad > Pad tools > Tools & slices   Chop, loop, pitch, overdub',
        'E Tab   Next settings tab',
        'E C     Copy slot',
        'E V     Paste slot',
        'E L     WAV library / paste audio',
        'Hold Sample library + Up/Down to load and hear next/prev WAV',
        'E P/S   Preview / stop',
        'Z       Trim waveform',
        'Z H     Waveform help',
        'X       Reverse sample',
        'D D     Delete sample',
        'U       Undo last take or edit',
        'Tab > Edit pad > Pad tools > Edit history   Undo/redo',
        'I       Restore untrimmed take',
        'K       Save project',
    ),
    'Sequencer (;)': (
        'Arrows   Move cursor across all steps',
        ', / .    Shorten / extend pattern by 16 (16–64)',
        '< / >    Previous / next page (also PgUp/PgDn)',
        'Enter    Toggle hit or remove a chord',
        'Key Mode records chords and individual gates',
        '{seq_key_play:8} Play / stop  (CC{seq_play})',
        '{seq_key_record:8} Record notes / end overdub  (CC{seq_record})',
        'Record + Sequencer play/stop   Start overdub{pair}',
        '{seq_key_undo:8} Undo step or overdub  (CC{seq_undo})',
        '{seq_key_clear:8} Clear selected pattern (undoable)',
        'Hold Tap tempo + Undo to undo a sequencer edit',
        'Tap tempo + Up/Down   {tempo_steps}',
        'Change under Interface > Sequencer keys > Tempo +/-',
        'Hold Tap tempo + Sequencer undo to clear the pattern',
        '{seq_key_click:8} Metronome  (CC{metronome})',
        'F1–F19   Play pads while editing',
        'N        Take length in bars',
        'Y        Count in / cancel / finish take',
        'M        MIDI / internal clock',
        '+/- T    Tempo / tap tempo',
        's/S      Swing',
        'Tab      Step settings, including chance and ratchets',
        'v/V c/C  Velocity / chance',
        '*        Ratchets x1–4 within one step',
        '/        Song arranger. Repeat patterns and recall mixes',
        'Ctrl+Y   Redo sequencer edit',
        'p/P b/B  Pitch / pan',
        '[ / ]    Previous / next pattern',
        'A        Append pattern to chain',
        'Bksp     Remove last pattern',
        'K        Save project',
        'Esc      Return to the previous screen',
    ),
    'Chords': (),
    'Grid letters': (),
    'Grid digits': (),
    'Gamepad': (),
    'Calculator': (),
}


def help_key(c, key):
    if key in (curses.KEY_RIGHT, curses.KEY_BTAB, '\t'):
        delta = -1 if key == curses.KEY_BTAB else 1
        c.help_page = (c.help_page + delta) % len(HELP)
        c.help_top = 0
    elif key in (curses.KEY_DOWN, curses.KEY_UP, curses.KEY_NPAGE, curses.KEY_PPAGE):
        step = 1 if key in (curses.KEY_DOWN, curses.KEY_UP) else max(1, c.win.getmaxyx()[0]-2)
        c.help_top = max(0, c.help_top + (step if key in (curses.KEY_DOWN, curses.KEY_NPAGE) else -step))
    else:
        return False
    return True


def draw_help(c, line, height, width):
    import textwrap
    title = tuple(HELP)[c.help_page]
    rows = HELP[title]
    if title == 'Sequencer (;)':
        if c.bank.pad_layout == pad_layout.PIANO:
            title = 'Sequencer (Ctrl+E)'
        pair = ('  (CC{pedal} + CC{seq_play})'.format(**c.bank.mapping)
                if c.bank.pedal_action == 'Record' else '')
        rows = [row.format(**c.sequence.keys, **c.bank.mapping, pair=pair,
                           tempo_steps=c.bank.tempo_steps) for row in rows]
    elif title == 'Chords':
        rows = [c.bank.chords.status(), 'Tab > Project > Mixer & FX > Chords or V > Sampler > Chords',
                hints(c, 'C Key Mode, or play the keyboard side of a split.'),
                '? Chord generator toggles this session. Use Stop chords for Hold.']
        rows.extend(name + ': ' + bgwxchords.PRESET_HELP[name] for name in bgwxchords.PRESETS)
        rows.extend(f"CC{c.bank.mapping[key]:<3}  {spec[1]}" for key,spec in bgwxchords.CC.items())
    elif title == 'Grid letters':
        rows = [f'{shortcut_label(c,k):7}  {ACTION_NAMES.get(v, v)}' for k,v in c.letters.items()]
        if c.bank.pad_layout == pad_layout.PIANO:
            rows[:0] = [pad_layout.PIANO_HINT,
                        'Use Shift for the letter shortcuts below.']
    elif title == 'Gamepad':
        import gamepad
        settings = getattr(c.bank, 'gamepad_settings', {})
        rows = ['MIDI & Controllers > Gamepad  |  T test  L learn',
                'SN30 Pro    B + Start, then hold Pair 3 sec',
                'Menu    Bottom (B) OK  Right face (A) Back',
                'Group pads follow four slots. Play slot is fixed.']
        rows.extend(f'{gamepad.label(k):17}  {v}' for k, v in gamepad.bindings(settings).items()
                    if c.bank.pad_ab or v not in layers.PAD_ACTIONS)
    elif title in ('Grid digits', 'Calculator'):
        calc = title == 'Calculator'
        mapping = c.keymap if calc else c.shortcuts
        automatic = bool(getattr(c.bank, 'hid_discovery', None))
        rows = [hints(c,'J toggles terminal numpad mode')]
        if calc:
            rows.append('Menus   Up/Down move  Right OK  Left back')
            rows.append('Typed +/- navigate. Keypad bindings below.')
            rows.append('Hold Copy or Paste + press a pad on that keypad')
            import calculator
            rows.append(f'Controllers > {calculator.MENU_TITLE} > Shared keymap > Remove duplicates')
            if automatic:
                rows.append(c.pad_status or 'Searching for local HIDs')
        rows.extend(f'{k:6}  {ACTION_NAMES.get(v, v)}' for k, v in mapping.items()
                    if (not calc or v != 'Disabled') and (c.bank.pad_ab or v not in layers.PAD_ACTIONS))
        title += ' (active)' if calc == c.calculator or (calc and automatic) else ' (inactive)'
    elif title in ('Settings', 'Play and record', 'Sound and input', 'Sample editing'):
        translated = []
        piano = c.bank.pad_layout == pad_layout.PIANO
        if piano and title == 'Play and record':
            translated += [pad_layout.PIANO_HINT,
                           f'{c.bank.slot_count} pads. 0 changes octave in Key Mode.',
                           'Interface > Pad layout > Pad 1 note sets the first key.',
                           'Korg uses the upper row for chords and the lower row for melody.']
            if c.bank.slot_count > pad_layout.PIANO_SIZE:
                translated.insert(1, f'Pads 20-{c.bank.slot_count} use USB HID > Map keyboard or MIDI.')
        grid = True
        for row in rows:
            if row in PAD_AB_HELP:
                if not c.bank.pad_ab:
                    continue
                row = row.format(**c.bank.mapping)
            if c.ssh and row.startswith('Ctrl+Y '):
                row = 'Tab > Edit pad > Pad tools > Copy / paste    Copy / Paste' + (' one or both' if c.bank.pad_ab else '')
            if c.ssh and row.startswith('Ctrl+A '):
                row = 'Tab > Edit pad > Pad tools > Copy / paste    Paste sound only   U undo'
            if piano and row.startswith('; '):
                row = 'Ctrl+E   Step sequencer'
            if piano and row.startswith("' "):
                row = 'Shift+quote  Toggle live monitoring'
            if piano and row.startswith(', / .'):
                row = 'O       Inputs, then choose Gain'
            if '{key_mode}' in row or '{tempo_steps}' in row:
                row = row.format(key_mode=c.bank.mapping['key_mode'], tempo_steps=c.bank.tempo_steps)
            if row == 'Inside V settings':
                grid = False
                row = hints(c,row)
            if grid and row[:1] in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' and row[1:2] == ' ':
                row = letter_tag(c, row[0])+row[1:]
                if 'Terminal:' in row or 'Delete sample' in row:
                    row = row[:1]+hints(c,row[1:])
            if grid and 'U undo' in row:
                row = hints(c,row)
            translated.append(row)
        rows = translated
    lines = [part for row in rows for part in textwrap.wrap(row, max(1, width-1))]
    count = max(1, height-2)
    c.help_top = min(c.help_top, max(0, len(lines)-count))
    line(0, 0, f'Help {c.help_page+1}/{len(HELP)}  {title}', curses.A_BOLD)
    for y, row in enumerate(lines[c.help_top:c.help_top+count], 1):
        line(y, 0, row)
    footer = '← Back  → next  ↑↓ scroll  Shift+Tab previous  ? search  Enter Back'
    line(height-1, 0, footer if width >= 30 else '← Back  → next  ↑↓ scroll', curses.A_BOLD)


KEY_CONTROLS = ('key_voice', 'glide', 'key_loop', 'transpose', 'cents')
PAD_CONTROLS = ('level', 'pitch', 'fine', 'pan', 'mode', 'attack', 'release', 'velocity',
         'mute', 'solo', 'loop', 'trim_start', 'trim_end', 'choke', 'crossfade', 'free_loop')
STRIP_SETTINGS = PAD_CONTROLS + KEY_CONTROLS + ('master',)
GENERAL_SETTINGS = ('master', 'tempo', 'input_gain', 'monitor', 'normalize', 'sample_lock')
STRIP = ('level', 'pitch', 'trim_start', 'trim_end', 'mode', 'pan', 'attack', 'release', 'mute', 'menu')
LOOP_STRIP = (*STRIP[:-1], 'loop', 'free_loop', 'crossfade', 'menu')
KEY_STRIP = ('level', key_strip.BALANCE, 'transpose', 'cents', 'key_voice', 'glide',
             'key_loop', 'crossfade', key_strip.CHORD_MENU, 'mode', 'velocity', 'attack',
             'release', 'pan', 'trim_start', 'trim_end', 'mute', 'menu')
LABELS = {**key_strip.LABELS, 'key_voice':'Key voice', 'glide':'Glide', 'key_loop':'Key loop',
          'transpose':'Transpose', 'cents':'Key tune', 'level':'Level', 'trim_start':'Start', 'trim_end':'End', 'trigger_db':'Threshold', 'menu':'Menu', 'input_source':'Input', 'master':'Master', 'monitor':'Monitor level', 'choke':'Choke group', 'crossfade':'Crossfade', 'pitch': 'Pitch', 'fine': 'Fine tune', 'mode': 'Playback', 'loop': 'Loop', 'free_loop': 'Free loop'}


def strip_order(values):
    keys = [k for k in STRIP_SETTINGS if values.get('strip_'+k)]
    if not keys:
        raise ValueError('Keep at least one setting on the strip')
    return tuple(sorted(keys, key=lambda k: values['strip_'+k])) + ('menu',)


RECORD_STRIP = ('input_source', 'input_gain', 'monitor', 'trigger_db', 'menu')
STRIP_DELAY = .36
MAX_REPEAT_SECONDS = 15  # Bound runaway holds if a controller misses a release.
SINGLE_PRESS = key_strip.DISCRETE | {
    'menu', 'mode', 'velocity', 'mute', 'solo', 'loop', 'free_loop', 'key_loop',
    'key_voice', 'input_source', 'normalize',
}

# Caps in ordinary adjustment steps. Fades use at most 10 ms per step, and
# trim uses 1% of the clip. Pitch and other short ranges retain single steps.
HOLD_LIMITS = {
    'attack': 25, 'release': 25, 'glide': 4,
    key_strip.BALANCE: 5,
    'pan': 8, 'fine': 8, 'cents': 8, 'master': 2, 'input_gain': 3,
    'trim_start': 3, 'trim_end': 3, 'trigger_db': 3,
    'chord_roll': 5, 'chord_humanize_timing': 5, 'chord_humanize': 5,
    'chord_release_percent': 5,
}
# A held HID key starts out making one-unit corrections on these controls.
FINE_HOLD_LIMITS = {'level': 5, 'input_gain': 15, 'monitor': 3, 'crossfade': 5, 'glide': 100}


def hold_steps(key, seconds, *, fine=False):
    """One bounded edit per repeat, regardless of controller polling speed."""
    limit = (FINE_HOLD_LIMITS if fine else HOLD_LIMITS).get(key, 1)
    if limit == 1:
        return 1
    # Double the step size after each interval. Long time ranges ramp earlier.
    delay, interval = (.55, .32) if key in ('attack', 'release', 'glide') else (1.2, .40)
    if seconds <= delay:
        return 1
    return min(limit, round(2 ** min(7, (seconds - delay) / interval)))


def repeat_interval(seconds, *, browsing=False):
    """Speed up a held arrow without skipping strip items or queuing missed ticks."""
    first, doubling = (.21, 1.4) if browsing else (.13, .85)
    return first * 2 ** -min(1, max(0, seconds - STRIP_DELAY) / doubling)


def strip_key(bank):
    if bank.record_button.strip:
        return RECORD_STRIP[bank.record_button.index]
    return control_items(bank)[bank.strip_index]


def _show_strip(bank):
    bank.seq.browsed_at = None
    panel = getattr(bank, 'panel', None)
    if panel:
        panel.show_strip()


def navigation_target(bank, slot=None):
    """Identify a strip position, including Menu when resolving queued arrows."""
    if bank.arrow_modifier or getattr(getattr(bank, 'panel', None), 'modal', False):
        return None
    key = strip_key(bank)
    # Master belongs to the project. Changing the playing pad must not break
    # its held arrows, but must still stop repeats from editing another pad.
    target = bank.control_slot if slot is None else slot
    return (None if key == 'master' else bank.sound_slot(target), bank.record_button.strip, key,
            bank.layers_linked if key in layers.LINK_CONTROLS else False)


def reset_strip(c, *, slot=None):
    """Reset just the displayed control through its normal edit path."""
    import live_controls as live
    import samples
    b = c.bank
    target = navigation_target(b, c.selected if slot is None else slot)
    if not target:
        return
    i, _, key, _ = target
    if key in layers.LINK_CONTROLS:
        i = b.setting_slot(i)
    # A two-arrow pad reset must never jump the entire output to 100%.
    if key in ('menu', 'master', *key_strip.PAGES) or key not in (*STRIP_SETTINGS, *RECORD_STRIP, *key_strip.LABELS):
        return
    _show_strip(b)
    router = getattr(b, 'inputs', None)
    try:
        # Input switching and monitoring take their own lock before the bank lock.
        if key in ('input_source', 'monitor'):
            if not router:
                return c.say('Input disabled')
            if key == 'monitor':
                router.set_monitor(0)
            elif router.mode != router.startup_mode:
                router.switch(router.startup_mode)
        else:
            with b.lock:
                if key in key_strip.LABELS:
                    key_strip.adjust(b, key, reset=True)
                elif key == 'level':
                    if not b.set_linked(i, key, 100) and b.levels[i] != 100:
                        b.change_level(i, 100 - b.levels[i])
                elif key in live.TRIM:
                    b.trim_flash = None
                    error = live.set_trim(b, i, key, raw=0 if key == 'trim_start' else 127)
                    if error:
                        return c.say(error)
                elif key in ('mute', 'solo'):
                    getattr(b, key).discard(layers.pad_number(i))
                elif key == 'key_loop' and b._legacy_layer is not None:
                    b.edit_layers('key_loop', (False, False))
                elif key == 'loop':
                    b.control_loop(i, False)
                elif key in ('input_gain', 'trigger_db'):
                    error = live.apply(b, key, 100 if key == 'input_gain' else 0)
                    if error:
                        return c.say(error)
                else:
                    default = getattr(b.default_pad, key)
                    if getattr(b.pads[i], key) != default or b.linked_pair(i):
                        samples.edit(b, i, 'settings', {key: default})
    except (ValueError, RuntimeError, OSError) as exc:
        return c.say(str(exc))
    panel = getattr(b, 'panel', None)
    if panel:
        panel.strip_reset = target
    if c is not panel:
        c.say(strip_label(key) + ' reset')


def move_strip(c, dx, dy, *, fine=False, held=0):
    if not dx:
        if held:
            key = strip_key(c.bank)
            if key in SINGLE_PRESS:
                return
            dy *= hold_steps(key, held, fine=fine)
        return adjust_strip(c, -dy, fine=fine)
    _show_strip(c.bank)
    if c.bank.record_button.strip:
        button = c.bank.record_button
        button.index = (button.index + dx) % len(RECORD_STRIP)
    else:
        with c.bank.lock:
            keys = control_items(c.bank)
            c.bank.strip_index = (c.bank.strip_index + dx) % len(keys)


def strip_parts(c, key=None):
    import live_controls as live
    b, i = c.bank, c.selected
    key = key or strip_key(b)
    with b.lock:
        logical = layers.pad_number(i)
        i = b.setting_slot(logical) if key in layers.LINK_CONTROLS else b.sound_slot(logical)
        pad = b.pads[i]
        if key in layers.LINK_CONTROLS and (pair := b.linked_pair(i)):
            value = layers.pair_text(key, b.layer_values(key, pair))
        elif key in key_strip.LABELS:
            value = key_strip.display(b, key)
        elif key == 'menu':
            value = 'Up to open'
        elif key == 'input_source':
            import input_modes
            value = input_modes.label(b.inputs.mode, compact=True) if getattr(b, 'inputs', None) else 'Default'
        elif key == 'master':
            value = f'{c.gain.level}%'
        elif key == 'monitor':
            value = f'{b.inputs.level}%' if getattr(b, 'inputs', None) else 'Disabled'
        elif key in ('choke','crossfade'):
            value = str(getattr(pad, key) or 'Off')
            if key == 'crossfade' and pad.crossfade:
                value += ' ms'
        elif key == 'key_loop' and b._legacy_layer is not None and pad.key_loop != b.pads[b.layer_slot].key_loop:
            value = 'A only' if pad.key_loop else 'B only'
        elif key in ('key_loop', 'free_loop'):
            value = 'On' if getattr(pad, key) else 'Off'
        elif key == 'key_voice':
            value = pad.key_voice.title()
        elif key == 'glide':
            value = f'{pad.glide} ms' if pad.glide else 'Off'
        elif key in ('transpose', 'cents'):
            value = f'{getattr(pad, key):+d}' + (' st' if key == 'transpose' else ' ct')
        elif key == 'loop':
            timing = b.loop_label(i, compact=True)
            value = (timing if logical in b.seq.launches else
                     'On ' + timing if timing else 'Ready' if i in b.loop_ready else 'Off')
        elif key in ('mute', 'solo'):
            value = 'On' if logical in getattr(b, key) else 'Off'
        elif key in ('trim_start', 'trim_end'):
            from waveform import fine_active
            edge = int(key == 'trim_end')
            frame = b.bounds(i)[edge]
            frames = b.lengths[i] < b.sample_rate // 10 or fine_active(b, i, edge, time.monotonic())
            value = f'{frame}fr' if frames else f'{frame/b.sample_rate:.3f}s'
        elif key in ('fine', 'pitch', 'mode'):
            value = str(getattr(pad, key)) + {'fine':' ct', 'pitch':' st', 'mode':''}[key]
        else:
            owner = b if key in live.SESSION else pad
            raw = b.levels[i] if key == 'level' else getattr(owner, key)
            value = live.CONTROLS[key].format(raw)
    label = strip_label(key)
    page = b.key_octave if b.chromatic is not None else logical//pad_layout.grid(b).size
    tag = ('Oct' if b.chromatic is not None else 'Pg') + str(page+1)
    slot = b.target if b.target is not None else logical
    if key == 'transpose_b' and b.layer_slot is not None and b.target is None:
        slot = b.layer_slot
    return ('REC' if b.record_button.strip else tag), layers.pad_number(slot)+1, label, value


STRIP_GROUPS = {
    'Navigation': ('menu',),
    'Key Mode': (*KEY_CONTROLS, key_strip.BALANCE, *key_strip.TRANSPOSE),
    'Chords': (*key_strip.PAGES, *key_strip.CHORDS),
    'Mix': ('level', 'pan', 'velocity', 'mute', 'solo', 'master'),
    'Pitch': ('pitch', 'fine'),
    'Playback': ('mode', 'loop', 'choke', 'crossfade', 'free_loop', 'tempo'),
    'Shape': ('attack', 'release', 'trim_start', 'trim_end'),
    'Input': ('input_source', 'input_gain', 'monitor', 'normalize', 'trigger_db', 'preroll_ms', 'trim_db'),
}


def strip_group(key):
    return next(group for group, keys in STRIP_GROUPS.items() if key in keys)


def _standard_layout(layout):
    # Opting into Master alone should keep the dynamic Loop and Key strips.
    return layout == STRIP or ('master' in layout and tuple(k for k in layout if k != 'master') == STRIP)


def _with_master(items, layout):
    if 'master' not in layout:
        return items
    before = min(layout.index('master'), len(items)-1)
    return (*items[:before], 'master', *items[before:])


def strip_context(bank):
    if bank.chromatic is not None and bank.key_slot is not None:
        return 'Chord' if bank.chord_strip else 'Key'
    if _standard_layout(getattr(bank, 'strip', STRIP)):
        i = bank.setting_slot()
        if any(bank.looping[j] or j in bank.loop_ready or bank.pads[j].mode == 'loop'
               for j in bank.linked_pair(i) or (i,)):
            return 'Loop'
    return 'Control'


def strip_position(keys, current, fallback=0):
    if key_strip.CHORD_MENU in keys and (current in key_strip.CHORDS or current in key_strip.PAGES):
        return keys.index(key_strip.CHORD_MENU)
    # A custom Loop position follows the meaning of Loop across mode changes.
    if current in ('transpose','transpose_a','transpose_b') and 'transpose_both' in keys and 'transpose_a' not in keys:
        current = 'transpose_both'
    elif current == 'transpose' and 'transpose_a' in keys:
        current = 'transpose_a'
    elif current in key_strip.TRANSPOSE and 'transpose' in keys:
        current = 'transpose'
    if current == 'loop' and 'loop' not in keys:
        current = 'key_loop'
    elif current == 'key_loop' and 'key_loop' not in keys:
        current = 'loop'
    return keys.index(current) if current in keys else fallback


def control_items(bank):
    """Resolve the visible controls without rewriting the saved order."""
    layout = getattr(bank, 'strip', STRIP)
    context = strip_context(bank)
    previous = getattr(bank, '_strip_items', ())
    index = bank.strip_index
    current = previous[index] if index < len(previous) else None
    same_layout = layout == getattr(bank, '_strip_layout', None)
    if context == 'Chord':
        keys = key_strip.chord_items(bank)
    elif context == 'Key':
        # Keep custom directions and relative order, including a custom Loop
        # position. Supply Key Mode controls even on a minimal pad strip.
        if _standard_layout(layout):
            order = _with_master(KEY_STRIP, layout)
        else:
            missing = tuple(k for k in KEY_CONTROLS if k not in layout and not (
                k == 'key_loop' and 'loop' in layout))
            order = (*layout, key_strip.BALANCE, *missing, key_strip.CHORD_MENU)
        keys = tuple(key_strip.items(bank, order))
    elif context == 'Loop':
        keys = _with_master(LOOP_STRIP, layout)
    else:
        keys = layout
        if not keys or keys[-1] != 'menu':
            keys = (*keys, 'menu')
        if (_standard_layout(layout) and bank.chromatic is None and current in ('loop', 'key_loop')
              and getattr(bank, '_strip_slot', None) == bank.edit_slot):
            # Turning the last live loop off must not send the next Up to
            # Level. Retain the switch until browsing away or changing pads.
            keys = (*layout[:-1], 'loop', 'menu')
    if context in ('Control', 'Loop') and bank.mix_partner is not None and key_strip.BALANCE not in keys:
        # Mix both sounds without needing to turn on chromatic playing.
        insert = keys.index('level')+1 if 'level' in keys else 0
        keys = (*keys[:insert], key_strip.BALANCE, *keys[insert:])
    if previous != keys:
        if current and (_standard_layout(layout) or same_layout or context == 'Chord'):
            bank.strip_index = strip_position(keys, current)
        elif index >= len(keys):
            bank.strip_index = 0
        bank._strip_items = keys
    last_side = getattr(bank, '_strip_side', bank.layer_label)
    if (last_side != bank.layer_label and current in key_strip.TRANSPOSE and not bank.layers_linked
            and bank._legacy_layer is None and bank.layer_slot is not None):
        bank.strip_index = strip_position(keys, 'transpose_' + bank.edit_layer.lower())
    bank._strip_side = bank.layer_label
    bank._strip_layout = layout
    bank._strip_slot = bank.edit_slot
    return keys


def strip_items(bank):
    return RECORD_STRIP if bank.record_button.strip else control_items(bank)


def strip_label(key):
    import live_controls as live
    return LABELS[key] if key in LABELS else live.CONTROLS[key].label


def strip_heading(bank):
    if bank.record_button.strip:
        return 'Record', bank.record_button.index + 1, len(RECORD_STRIP)
    keys = control_items(bank)
    return strip_context(bank), bank.strip_index + 1, len(keys)


def strip_sound(bank, key):
    """The editor and waveform must describe the same sound, even when tuning a pair."""
    if bank.target is not None:
        return bank.target
    if key in key_strip.TRANSPOSE and bank.layer_slot is not None:
        return bank.layer_slot if key == 'transpose_b' else bank.chromatic
    if key in layers.LINK_CONTROLS:
        return bank.setting_slot()
    return bank.edit_slot


def strip_target(bank, slot, key=None):
    button = bank.record_button
    if button.source is not None and not button.used:
        return 'LATCH' if button.latched else 'ARMED'
    if bank.target is None:
        linked = key in layers.LINK_CONTROLS and bank.linked_pair(slot-1)
        if (linked or key in ('layer_balance','transpose_both','key_loop')) and bank._legacy_layer is not None:
            return f'Sample #{slot}+#{bank.layer_slot+1}'
        if linked or (key in ('layer_balance', 'transpose_both') and bank.paired(slot-1)):
            return f'Sample #{slot} A+B'
    if bank.has_b and key not in ('mute', 'solo', 'master', 'menu'):
        sound = bank.setting_slot(slot-1) if key in layers.LINK_CONTROLS else bank.sound_slot(slot-1)
        side = (key[-1].upper() if key in ('transpose_a','transpose_b') else
                'B' if sound >= layers.B_OFFSET else 'A')
        return f'Sample #{slot} {side}'
    return f'Sample #{slot}'


def compact_strip(target, label, value, width):
    """Preserve the editable value even without the Studio color renderer."""
    prefix = target.removeprefix('Sample ')
    space = max(1, width - len(prefix) - len(value) - 3)
    if len(label) > space:
        label = {'Monitor level':'Monitor', 'Input gain':'Gain', 'Threshold':'Trigger',
                 'Transpose both':'Both', 'Transpose A':'Tune A', 'Transpose B':'Tune B',
                 'Layer balance':'Blend'}.get(label, label)
    return f'{prefix} {label[:space]} {value}'


class StripView(NamedTuple):
    key: str
    target: str
    previous: str
    label: str
    value: str
    following: str


def strip_view(c, *, terminal_width=0):
    """One snapshot of the active control and its neighbors for every display."""
    b = c.bank
    with b.lock:
        current = strip_key(b)
        _, slot, label, value = strip_parts(c, current)
        if current == key_strip.BALANCE and terminal_width >= 54:
            balance = b.layer_balance
            value = f'A {100-balance:g}%  B {balance:g}%'
            if terminal_width < 72:
                label = 'Blend'
        keys = strip_items(b)
        index = keys.index(current)
        return StripView(current, strip_target(b, slot, current), strip_label(keys[index-1]),
                         label, value, strip_label(keys[(index+1) % len(keys)]))


def strip_text(c, width=None):
    _, sample, previous, label, value, following = strip_view(c, terminal_width=width or 0)
    short = f'{sample}  {label}  {value}'
    full = f'{sample}  |  {previous}  < {label}  {value} >  {following}'
    if width and len(full) >= width:
        if len(short) >= width:
            return compact_strip(sample, label, value, width)
        return short
    return full


def set_strip_value(c, raw, key=None):
    """Absolute MIDI knob for the displayed item. Called on the control thread."""
    import live_controls as live
    import performance_cc
    from midi_settings import CC_PRESS_MIN
    b = c.bank
    if key is None:
        _show_strip(b)
        key = strip_key(b)
    if key == 'menu':
        return  # Absolute knobs must never open a menu.
    if key in key_strip.LABELS:
        try:
            with b.lock:
                return key_strip.adjust(b, key, raw=raw)
        except ValueError as exc:
            return c.say(str(exc))
    if key == 'input_source':
        router = getattr(b, 'inputs', None)
        if not router or not router.modes:
            return c.say('Input selection unavailable')
        import input_modes
        mode = input_modes.knob(router.modes, raw)
        if mode != router.mode:
            try:
                router.switch(mode)
            except (ValueError, RuntimeError, OSError) as exc:
                c.say(str(exc))
        return
    if key in ('loop', 'free_loop', 'key_loop'):
        return adjust_strip(c, 1 if raw >= CC_PRESS_MIN else -1, key=key)
    if key in ('key_voice', 'glide'):
        import samples
        value = (samples.KEY_VOICES[raw*3//128] if key == 'key_voice' else
                 round(samples.MAX_GLIDE * (raw/127)**2))
        with b.lock:
            i = b.setting_slot()
            if value != getattr(b.pads[i], key) or b.linked_pair(i):
                try:
                    samples.edit(b, i, 'settings', {key:value})
                except ValueError as exc:
                    c.say(str(exc))
        return
    with b.lock:
        if key in performance_cc.PAD or key in performance_cc.OUTPUT:
            b.live_notice = performance_cc.apply(b, key, None, raw)
            return
        if key in live.TRIM:
            # Follow the strip pad even when the separate trim editor is locked.
            b.trim_flash = None
            error = live.set_trim(b, b.setting_slot(), key, raw=raw)
        else:
            spec = live.CONTROLS[key]
            value = raw >= CC_PRESS_MIN if spec.high == 1 else spec.decode(raw)
            error = live.apply(b, key, value)
        if error:
            c.say(error)


def adjust_strip(c, direction, fine=False, key=None):
    import live_controls as live
    import samples
    b, i = c.bank, c.bank.sound_slot(c.selected)
    if key is None:
        _show_strip(b)
        key = strip_key(b)
    if key == 'menu':
        if direction > 0 and not fine:
            c.open_strip_menu()
        return
    if key == key_strip.PRESETS:
        if direction > 0 and not fine:
            from preset_menu import ChordPresets
            panel = getattr(b, 'panel', None)
            if not panel:
                return c.say('Open All settings > Sampler > Chord presets')
            try:
                browser = ChordPresets(b, direct=True)
            except (OSError, ValueError) as exc:
                return c.say(str(exc))
            if not panel.modal:
                panel.midi_menu(True)
                panel.open_tool(browser)
                panel.poll()
        return
    if key == 'input_source':
        router = getattr(b, 'inputs', None)
        if not router:
            return c.say('Input selection unavailable')
        try:
            router.switch(router.modes[(router.modes.index(router.mode)+direction) % len(router.modes)])
        except (ValueError, RuntimeError, OSError) as exc:
            c.say(str(exc))
        return
    if key == 'master':
        from audio_settings import adjust_master
        try:
            c.gain.level = adjust_master(c.gain, '+' if direction > 0 else '-', step=abs(direction))
        except (ValueError, OSError) as exc:
            c.say(str(exc))
        return
    if key == 'monitor':
        r = getattr(b, 'inputs', None)
        if not r:
            return c.say('Input disabled')
        r.set_monitor(r.level + direction*(1 if fine else 5))
        return
    with b.lock:
        if key in layers.LINK_CONTROLS:
            i = b.setting_slot(i)
        pad = b.pads[i]
        if key in key_strip.LABELS:
            try:
                return key_strip.adjust(b, key, direction, fine=fine)
            except ValueError as exc:
                return c.say(str(exc))
        if key == 'key_loop' and b._legacy_layer is not None:
            try:
                return b.edit_layers('key_loop', (direction > 0,)*2)
            except ValueError as exc:
                return c.say(str(exc))
        if key in ('mute', 'solo'):
            slots = getattr(b, key)
            n = layers.pad_number(i)
            slots.add(n) if direction > 0 else slots.discard(n)
        elif key == 'loop':
            if b.chromatic is not None:
                return c.say('Exit Slices' if b.slice_count else 'Exit Key Mode to loop')
            if not b.lengths[i] or i == b.target:
                return c.say('Finish recording' if i == b.target else 'Empty sample')
            b.control_loop(i, direction > 0)
        elif key == 'level':
            try:
                b.change_level(i, (1 if fine else 5)*direction)
            except ValueError as exc:
                c.say(str(exc))
        elif key in live.SESSION:
            spec = live.SESSION[key]
            amount = 5 if key == 'input_gain' and not fine else 1
            error = live.apply(b, key, spec.step(live.read(b,key), direction*amount))
            if error:
                c.say(error)
        elif key in ('trim_start','trim_end'):
            error = live.move_trim(b, i, key, direction, fine=fine)
            if error:
                c.say(error)
        else:
            if key in ('choke','crossfade'):
                cap = 16 if key == 'choke' else 100
                step = 1 if fine or key == 'choke' else 5
                value = max(0, min(cap, getattr(pad,key)+direction*step))
            elif key in ('free_loop', 'key_loop'):
                value = direction > 0
            elif key == 'key_voice':
                modes = samples.KEY_VOICES
                value = modes[(modes.index(pad.key_voice)+direction) % len(modes)]
            elif key == 'glide':
                short = pad.glide < 100 or (pad.glide == 100 and direction < 0)
                step = 1 if fine else 5 if short else 25
                value = min(samples.MAX_GLIDE, max(0, pad.glide + direction*step))
            elif key == 'mode':
                modes = ('one-shot','gate','loop')
                value = modes[(modes.index(pad.mode)+direction)%3]
            elif key in ('pitch','fine','transpose','cents'):
                limit = 24 if key in ('pitch','transpose') else 100
                value = max(-limit,min(limit,getattr(pad,key)+direction))
            else:
                value = live.step_value(b, key, direction, fine=fine, slot=i)
                if key == 'velocity':
                    value = bool(value)
            if value != getattr(pad,key) or b.linked_pair(i):
                try:
                    pair = b.linked_pair(i)
                    if pair and type(value) is int:
                        if key in live.SLOTS:
                            lo, hi = live.SLOTS[key].low, live.SLOTS[key].high
                        elif key == 'glide':
                            lo, hi = 0, samples.MAX_GLIDE
                        else:
                            from performance_cc import PAD
                            lo, hi = PAD[key][2:]
                        b.shift_layers(key, pair, value-getattr(pad,key), lo, hi)
                    else:
                        samples.edit(b, i, 'settings', {key:value})
                except ValueError as exc:
                    c.say(str(exc))
