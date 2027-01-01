"""Renderer-independent menu structure backed by the existing preferences."""
from dataclasses import dataclass, replace
from midi_settings import SPLIT_TITLE, note_name
import calculator
import keyboard_maps
import preferences as prefs
import input_modes
import pad_layout
import quick_settings
import bgwxchords
import sound_layers

MODES = ('Microphone', 'Application', 'Bluetooth + apps', 'Disabled', 'Mixed')
INPUT_KEYS = ('virtual_input', 'bluetooth_audio', 'play_only', 'mixed_input')
MODE = prefs.Field('Input mode', MODES[0], MODES)
MONITOR = prefs.Field('Monitoring (session)', 'Off', ('Off', 'Live', 'Record only'))
FIELDS = dict(prefs.FIELDS, input_mode=MODE, monitoring=MONITOR,
              gain=prefs.number('Input gain %', 100, 0, 400))
# These are read by the panel's control loop. Wiring, drivers and rotation
# still require a restart. Keep one editor for each live and saved value.
DISPLAY_KEYS = frozenset((*prefs.SECTIONS['Screen pages'], 'screen_font', 'screen_light', 'screen_dim',
                          'screen_sleep', 'sleep_play', 'wake_midi'))
SPLIT_KEYS = tuple(prefs.SECTIONS[SPLIT_TITLE])
CHORD_KEYS = tuple(bgwxchords.OPTIONS)
PROJECT_KEYS = frozenset((*CHORD_KEYS, 'volume', 'sync', 'muted_choke', 'chromatic'))
KEYPAD_BINDINGS = {calculator.field(key): key for key in calculator.DEFAULTS}
SPLIT_HELP = {
    'channel_split': 'Pads pick the sound. Keys play its pitches.',
    'pad_channel': 'Plays pads and loops using your note map.',
    'keyboard_channel': 'Play the last pad on one channel or all other channels.',
}
LIVE = frozenset((*CHORD_KEYS, *SPLIT_KEYS, *DISPLAY_KEYS, *KEYPAD_BINDINGS, 'keyboard_maps',
                  'sample_dir','sample_autosave','volume','gain','normalize','gate_ms','trigger_db','trim_db','silence_ms','preroll_ms',
                  'mix_dir','rgb_mode','rgb_brightness','cc_mode','tui_fps','show_notes','view','theme','screen_theme',
                  'terminal_size','terminal_columns','terminal_rows','lcd_view',
                  'monitoring','sync','muted_choke','confirm_paste','sample_preview','tempo_steps','pad_layout','pad_slots','pad_origin','piano_start','piano_transposed', *prefs.SECTIONS['Settings strip'], *prefs.SECTIONS['Pad state colors'],
                  *prefs.SECTIONS['Loaded pad colors'], *prefs.SECTIONS['Grid shortcuts'], *prefs.SECTIONS['Letter shortcuts'],
                  *prefs.SECTIONS[quick_settings.TITLE], *prefs.SECTIONS['Sequencer keys'], *prefs.SECTIONS['MIDI assignments']))


@dataclass(frozen=True)
class Page:
    title: str
    keys: tuple = ()
    action: str = ''
    children: tuple = ()

    @property
    def all_keys(self):
        if not self.children:
            return self.keys
        return tuple(key for page in self.children for key in page.all_keys)

    def visible(self, values):
        return [k for k in self.keys if visible(k, values)]


def section(label, name):
    return Page(label, tuple(prefs.SECTIONS[name]))


def tool(name):
    return Page(name, action=name)


TOOL_GROUPS = {
    'Bluetooth devices': ('Live connections', 'Bluetooth status', 'Receiver status', 'Set up receiver'),
    'Pair device': ('Phone or tablet', 'MIDI controller', 'Numpad', 'Advertise MIDI', 'Gamepad / 8BitDo'),
    'Hardware tests': (
        'Test joystick (close sampler first)', 'Test 4x4 buttons (close sampler first)',
        'Test RGB matrix (close sampler first)', 'Test CrowPi2 LCD (close sampler first)'),
    'Calibration': (
        'Calibrate joystick (close sampler first)', 'Calibrate 4x4 buttons (close sampler first)',
        'Reset joystick calibration (close sampler first)'),
    'Audio tools': (
        'List audio and MIDI devices', 'Measure latency (plays a short pulse)',
        'Optimize buffer (saves best result)', 'Run benchmark', 'Reverb benchmark'),
}


def automatic_key_labels(values, fields):
    """Show the actual Piano shortcut in place of a stored Disabled value."""
    if values.get('pad_layout') != pad_layout.PIANO or not any(k in KEYPAD_BINDINGS for k in fields):
        return {}
    return {calculator.field(k): f'Auto slot {n}' for k,n in keyboard_maps.automatic_slots(values).items()}


def keyboard_pages():
    """Keep the original settings keys searchable, with one home per physical key."""
    def section_for(key):
        if key in calculator.NUMBER_PAD or key.startswith('KP '):
            return 'Number pad'
        if key.startswith('Row '):
            return 'Number row'
        if key.startswith('Key '):
            return 'Letters'
        if key.startswith('F') and key[1:].isdigit():
            return 'Function keys'
        if key in calculator.MODIFIERS or key.endswith(' Lock') or key == 'Menu':
            return 'Modifiers & locks'
        if key in ('Comma', 'Period', 'Slash', 'Dash', 'Equals', 'Semicolon', 'Quote',
                   'Left bracket', 'Right bracket', 'Backslash', 'Grave', 'ISO key'):
            return 'Punctuation'
        if key.startswith('Button '):
            return 'HID buttons'
        if key in ('Calculator', 'Clear', 'Undo', 'Redo', 'Copy', 'Cut', 'Paste', 'Find',
                   'Play/Pause', 'Next track', 'Prev track', 'Mute', 'Volume up', 'Volume down'):
            return 'Media & shortcuts'
        return 'Arrows & editing'

    groups = {}
    for field, key in KEYPAD_BINDINGS.items():
        groups.setdefault(section_for(key), []).append(field)
    return tuple(Page(title, tuple(fields)) for title, fields in groups.items())


CALCULATOR = (
    Page('Map keyboard', ('keyboard_maps',), action='Map keyboard'),
    tool('Saved keyboards'),
    Page('Shared keymap', children=(
        tool('Learn by action'), tool('Learn all sample slots'),
        Page('Performance keys', children=keyboard_pages()),
        tool('Remove duplicates'), tool('Save keymap'), tool('Saved keymaps'))),
    Page('Input options', children=(
        Page('Setup', ('calculator','all_keyboards','isolate_mapped_keys','keypad_device','exclusive_numpad')),
        Page('Menu access', ('nav_enabled','nav_hold','nav_double','nav_timeout')),
        tool('Devices and pairing'))),
    tool('Check a key'),
)
HID_HELP = {
    'Map keyboard': 'Set keys for one device',
    'Saved keyboards': 'Edit a device by name',
    'Check a key': 'See what a key does',
    'Shared keymap': 'For unmapped keyboards',
    'Input options': 'Connect or isolate keys',
    'Learn by action': 'Move a shared shortcut',
    'Learn all sample slots': 'Map shared slots in order',
    'Performance keys': 'Edit shared keys by name',
    'Number pad': 'KP digits, Enter and signs',
    'Number row': 'Digits above the letters',
    'Letters': 'A to Z',
    'Arrows & editing': 'Escape, Return and arrows',
    'Function keys': 'F1 to F24',
    'Punctuation': 'Symbols and the ISO key',
    'Modifiers & locks': 'Ctrl, Shift, Alt and locks',
    'Media & shortcuts': 'Copy, volume and playback',
    'HID buttons': 'Buttons and D-pad',
    'Remove duplicates': 'Choose shared keys to keep',
    'Save keymap': 'Copy shared keys only',
    'Saved keymaps': 'Manage shared key copies',
    'Setup': 'Auto-connect and isolation',
    'Menu access': 'Hold, tap and timeout',
    'Devices and pairing': 'Manual keypad setup',
}

PIRATE = Page('Pirate mappings', ('pirate_buttons', *prefs.SECTIONS['Pirate mappings']))
SPEAKER = Page('Speaker / DAC', ('audio',))
EXTERNAL = Page('External hardware', children=(
    Page('LCD display', ('lcd','pirate_audio','oled','lcd_view','screen_rotate','oled_rotate',
                         'oled_address','lcd_fps','oled_fps')),
    Page('RGB matrix', ('rgb','rgb_mode','rgb_brightness','rgb_rotation','rgb_zigzag','rgb_fps')),
    Page('Display options', ('screen_font','view','startup_view','theme','screen_theme','show_notes','tui_fps')),
    section('Screen pages', 'Screen pages'),
    Page('Display power', ('screen_light','screen_dim','screen_sleep','sleep_play','wake_midi')),
    SPEAKER,
    tool('Speaker setup'),
    Page('External LEDs', tuple(k for k in prefs.SECTIONS['External controls'] if k.startswith('led'))),
    section('Battery and power','Battery and power'),
    tool('Install RGB matrix helper (sudo)'),
))
BUTTONS = Page('Buttons and GPIO', children=(
    PIRATE,
    Page('CrowPi2 controls', ('button_matrix','lcd_hold_ms','joystick','joystick_threshold')),
    Page('GPIO pins', ('gpio', 'layer_a_pin', 'layer_b_pin')),
    Page('Rotary encoders', tuple(k for k in prefs.SECTIONS['External controls'] if k.startswith('encoder'))),
    Page('Footswitch', ('footswitch','foot_action')),
))


SAMPLE_LIBRARY = Page('Sample library', ('sample_dir','sample_autosave','sample_preview'))

MENU = {
    'Audio': (
        Page('Input', ('input_mode','bluetooth_audio','input','gain','in_channels','monitor_default','monitor_level','monitoring')),
        Page('Output', ('output','volume','alsa_link','out_channels')),
        Page('Startup volume', ('alsa_start','alsa_volume','alsa_remember','alsa_mixer')),
        tool('Audio setup'), Page('Audio status', action='Audio status'),
        tool('Reset USB audio')),
    'Sampler': (
        Page('Recording', ('seconds','gate_ms','normalize','trigger_db','trim_db','silence_ms','preroll_ms','raw')),
        Page('Playback', ('sync','chromatic','muted_choke','confirm_paste','pad_ab')),
        section('Chords', 'Chords'),
        tool('Chord presets'),
        Page('Pad settings and FX', action='Open sampler for pad settings, FX and MIDI Learn')),
    'MIDI & Controllers': (
        Page('MIDI input', ('route','port','usb_filter','device_maps','cc_mode')),
        section('MIDI assignments', 'MIDI assignments'),
        Page('MIDI devices and profiles', action='Controllers'),
        Page(calculator.MENU_TITLE, tuple(k for page in CALCULATOR for k in page.all_keys)),
        Page('Playing and pedals', ('bend_range','pedal_action','knob_pickup')),
        Page('Clock and projects', ('clock_output','bank_program')),
        section('Gamepad', 'Gamepad'),
        section(SPLIT_TITLE, SPLIT_TITLE),
        section('MIDI pad lights', 'MIDI pad lights')),
    'Hardware': (
        EXTERNAL, BUTTONS, PIRATE, tool('Power readings'), tool('Check hardware support')),
    'Interface': (
        Page('Terminal size', ('terminal_size','terminal_columns','terminal_rows')),
        Page('Pad layout', ('pad_layout','pad_origin','piano_start','pad_slots','piano_transposed')),
        section('Pad state colors', 'Pad state colors'),
        section('Loaded pad colors', 'Loaded pad colors'),
        section('Control strip','Settings strip'),
        section('Grid shortcuts','Grid shortcuts'),
        section('Letter shortcuts','Letter shortcuts'),
        Page('Sequencer keys', ('tempo_steps', *prefs.SECTIONS['Sequencer keys'])),
        section(quick_settings.TITLE, quick_settings.TITLE)),
    'Storage': (Page('Project and autosave', ('project','autosave')), SAMPLE_LIBRARY,
                Page('Install starter sounds', action='Install starter sounds'), tool('Configuration profiles'),
                Page('New project', action='New project'), Page('Mix recordings', ('mix_dir',))),
    'Connectivity': (Page('Bluetooth devices', action='Bluetooth devices'),
                  tool('Pair device'),
                  Page('MIDI options', ('ble','reconnect','auto_controllers')),
                  Page('Adapter', ('bluetooth_adapter',)),
                  Page('Bluetooth power', ('bluetooth_enabled',)),
                  tool('Wi-Fi')),
    'Performance': (
        Page('Profile and limits', ('performance','voices','block')),
        tool('Audio diagnostics'),
        Page('Audio reliability', ('auto_buffer','dropout_report'))),
    'System': (Page('Overview', action='System overview'), tool('Startup mode'), tool('Restart Sampi'), tool('Update Sampi'),
               tool('Review changes'), tool('Reboot Pi'), SAMPLE_LIBRARY),
    'Advanced settings': (
        Page('Audio engine', ('auto_rate','rate','audio_report')),
        tool('Hardware tests'), tool('Calibration'), tool('Audio tools'),
        tool('System diagnostics'), tool('Reset settings to defaults')),
}



# Only an open sampler has a bank, controller activity and a display to
# operate. Keep those actions next to their settings, out of offline config.
SESSION_ACTIONS = {
    'midi_status': ('MIDI activity', 'Last note received and the first pad note'),
    'power': ('Power readings', 'Battery and power status'),
    'sleep': ('Sleep display', 'Wake with a button'),
    'new_bank': ('New project', 'Create and open an empty project'),
    'save_bank': ('Save project', 'Save the current project, including pad edits'),
    'previous_bank': ('Previous project', 'Open the previous saved project'),
    'next_bank': ('Next project', 'Open the next saved project'),
    'devices': ('Devices', 'Reconnect, disconnect or forget a paired device'),
    'pair_phone': ('Pair phone', 'Pair a phone or tablet for audio'),
    'bt_input': ('Use Bluetooth input', 'Switch input for this session only'),
    'bt_live': ('Bluetooth status', 'Connected devices and audio routing'),
    'recovery': ('Startup & recovery', 'Check devices, retry audio or restart Sampi'),
    'stop_all': ('Stop all', 'Stop all sounds and loops'),
    'shutdown': ('Shut down Pi', 'Requires confirmation and a saved project'),
}


READ_ONLY = frozenset(('audio_status', 'connections', 'midi_status', 'power', 'bt_live'))


def menu_for(panel):
    """Add the live tools to their usual categories without changing offline config."""
    if panel is None:
        return MENU

    def action(key):
        return Page(SESSION_ACTIONS[key][0], action=key)

    replacements = {'Bluetooth devices': 'devices', 'Pair device': 'pair_phone',
                    'Power readings': 'power', 'New project': 'new_bank'}
    additions = {
        'Hardware': ('sleep',),
        'Connectivity': ('bt_input', 'bt_live'),
        'System': ('recovery', 'stop_all', 'shutdown'),
    }
    menu = {}
    for title, pages in MENU.items():
        items = []
        for page in pages:
            if page.title == 'Gamepad':
                items.append(action('midi_status'))  # Preserve the live MIDI activity shortcut.
            if page.action in replacements:
                page = action(replacements[page.action])
            elif page.action == 'System overview':
                page = Page('Connections', action=page.action)
            items.append(page)
            if page.action == 'new_bank':
                # Keep the existing bank number shortcuts together.
                items.extend(action(k) for k in ('save_bank', 'previous_bank', 'next_bank'))
        items.extend(action(key) for key in additions.get(title, ()))
        menu[title] = tuple(items)
    return menu


CATEGORY_HELP = {
    'Audio': 'Choose input, speakers, volume and monitoring.',
    'Sampler': 'Set recording and playback defaults.',
    'MIDI & Controllers': 'Connect MIDI devices, numpads and gamepads.',
    'Hardware': 'Set up displays, speakers, LEDs, buttons, GPIO and power.',
    'Interface': 'Change terminal size, pad layout, colors and shortcuts.',
    'Storage': 'Manage projects and the sample library.',
    'Connectivity': 'Bluetooth and Wi-Fi devices and connections.',
    'Performance': 'Choose performance profile and inspect audio.',
    'System': 'Check connections, startup and system tools.',
    'Advanced settings': 'Audio engine, hardware tests, calibration and diagnostics.',
}


def project_keys(bank, keys):
    if (getattr(bank, 'project', None) and hasattr(bank, 'project_defaults')
            and not bank.readonly):
        return PROJECT_KEYS.intersection(keys)
    return frozenset()


def scope(key, original, values, running, bank=None):
    """When this setting takes effect, independent of other pending edits."""
    if key == 'bluetooth_enabled':
        return 'System'
    if key == 'monitoring':
        return 'Session'
    if not running:
        return 'Next launch'
    if project_keys(bank, (key,)):
        return 'Project'
    if key == 'input_mode' or key in INPUT_KEYS:
        return 'Restart' if original.get('play_only') or values['play_only'] else 'Live'
    return 'Live' if key in LIVE else 'Restart'


def input_mode(values):
    if values['play_only']:
        return 'Disabled'
    if values.get('mixed_input') and values['virtual_input']:
        return 'Mixed'
    if values['bluetooth_audio']:
        return 'Bluetooth + apps'
    return 'Application' if values['virtual_input'] else 'Microphone'


def input_label(values):
    mode = input_mode(values)
    if mode == 'Mixed':
        return input_modes.label(input_modes.MIX_BT if values['bluetooth_audio'] else 'Mix')
    return mode


def read(values, key):
    return input_mode(values) if key == 'input_mode' else values[key]


def set_value(values, key, value):
    FIELDS[key].check(value)
    if key.startswith('letter_'):
        return prefs.grid_keys.assign_letter(values, key, value)
    if key in bgwxchords.OPTIONS:
        values.update(bgwxchords.edit(values, key, value))
        return
    if key in prefs.SECTIONS['Sequencer keys']:
        for other in prefs.SECTIONS['Sequencer keys']:
            if other != key and values[other] == value:
                if key == 'seq_key_clear':
                    raise ValueError('Choose an unused key for Sequencer clear')
                # Resetting a transport key must never move Clear to another key.
                values[other] = 'Off' if other == 'seq_key_clear' else values[key]
                break
    if key == 'input_mode':
        values.update(mixed_input=value == 'Mixed', virtual_input=value in ('Application','Bluetooth + apps','Mixed'),
                      bluetooth_audio=value == 'Bluetooth + apps' or (value == 'Mixed' and input_mode(values) == 'Mixed' and values['bluetooth_audio']), play_only=value == 'Disabled')
    else:
        if key == 'keypad_device' and values[key] != value:
            values['exclusive_numpad'] = False
        if key == 'pad_layout' and pad_layout.should_reset_origin(values[key], value):
            values['pad_origin'] = 'Bottom left'
        values[key] = value


def piano_warning(values, bank=None):
    start = pad_layout.first_note(values['piano_start'], values['midi_root'])
    limit = pad_layout.highest_start(pad_layout.learn_count(values, bank))
    if start > limit:
        return f'Use {note_name(limit)} or lower for +1 oct'
    return ''


def editor_field(key, values, bank=None):
    """Offer usable choices while keeping existing assignments editable."""
    field = FIELDS[key]
    if key == 'seq_key_clear':
        reserved = {values[k] for k in prefs.SECTIONS['Sequencer keys'] if k != key}
    elif key in prefs.SECTIONS['Sequencer keys']:
        reserved = {values['seq_key_clear']}
    elif key in ('pad_channel', 'keyboard_channel'):
        reserved = {values['pad_channel' if key == 'keyboard_channel' else 'keyboard_channel']}
    elif key == 'piano_start':
        limit = pad_layout.highest_start(pad_layout.learn_count(values, bank))
        reserved = {n for n in field.choices if n > limit and n != values[key]}
    elif field.choices and not values.get('pad_ab') and sound_layers.PAD_ACTIONS.intersection(field.choices):
        reserved = sound_layers.PAD_ACTIONS - {values[key]}
    else:
        return field
    choices = tuple(c for c in field.choices if c not in reserved)
    labels = tuple(field.label(c) for c in choices) if field.labels else ()
    return replace(field, choices=choices, labels=labels)


def visible(key, v):
    if key in prefs.SECTIONS['Pirate mappings']:
        if v['pirate_buttons'] == 'off':
            return False
        if key == 'double_ms' or key.startswith('hat_double_') and key != 'hat_double_tap':
            return v['hat_double_tap']
    if key.startswith('gamepad_'):
        return v['gamepad'] != 'off' and (key != 'gamepad_threshold' or v['gamepad_stick'])
    if key.startswith(('encoder_', 'encoder2_')) and not key.endswith(('_a', '_b')):
        pins = key.split('_')[0]
        return bool(v[pins+'_a'] and v[pins+'_b'])
    if key in ('midi_layer_a','midi_layer_b','layer_a_pin','layer_b_pin'):
        return v['pad_ab']
    if key in prefs.SECTIONS['MIDI pad lights'] and key != 'led_output':
        return bool(v['led_output'])
    if key in bgwxchords.OPTIONS:
        return bgwxchords.visible(key, v)
    if key == 'pad_origin':
        return v['pad_layout'] != pad_layout.PIANO
    if key in ('piano_start', 'piano_transposed'):
        return v['pad_layout'] == pad_layout.PIANO
    if key in ('pad_channel', 'keyboard_channel'):
        return v['channel_split']
    if key == 'bluetooth_audio':
        return input_mode(v) == 'Mixed'
    if key == 'foot_action':
        return bool(v['footswitch'])
    if key.startswith('led') and key.endswith('_role'):
        return bool(v[key.split('_')[0]])
    if key == 'battery_low':
        return v['power_mode'] in ('Auto','Battery')
    if key == 'rate':
        return not v['auto_rate']
    if key in ('terminal_columns', 'terminal_rows'):
        return v['terminal_size'] == 'custom'
    if key in ('input','in_channels'):
        return input_mode(v) in ('Microphone','Mixed')
    if key == 'monitor_level':
        return not v['play_only'] and v['monitor_default'] != 'Off'
    if key in ('gain','monitor_default','monitoring','trigger_db','sample_autosave') and v['play_only']:
        return False
    if key == 'silence_ms':
        return not (v['raw'] or v['play_only']) and bool(v['trim_db'])
    if key in ('trim_db','preroll_ms') and v['raw']:
        return False
    if key in ('block','voices','tui_fps','rgb_fps','lcd_fps') and v['performance'] != 'custom':
        return False
    if key == 'lcd_view':
        return v['lcd'] or v['pirate_audio'] or v['oled']
    if key == 'rgb_mode' and (v['lcd'] or v['pirate_audio'] or v['oled']):
        return True
    if key.startswith('rgb_'):
        return v['rgb']
    if key == 'joystick_threshold':
        return v['joystick']
    if key in ('oled_address', 'oled_rotate', 'oled_fps'):
        return v['oled']
    if key == 'screen_rotate':
        return v['pirate_audio']
    if key == 'lcd_hold_ms':
        return (v['lcd'] or v['oled']) and v['button_matrix']
    if key == 'lcd_fps':
        return v['lcd'] or v['oled'] or v['pirate_audio']
    if key == 'port':
        return v['route'] == 'named'
    if key == 'usb_filter':
        return v['route'] == 'usb'
    return True


def branches(tree):
    """Walk children before their parents so search prefers full paths."""
    def walk(path, pages):
        for page in pages:
            if page.children:
                yield from walk(path + ' > ' + page.title, page.children)
        yield path, pages
    for name, pages in tree.items():
        yield from walk(name, pages)


def leaf_groups(tree):
    """List each editor once, including the shared Pirate shortcut."""
    seen = set()
    for path, pages in branches(tree):
        leaves = tuple(p for p in pages if not p.children and p not in seen)
        seen.update(leaves)
        yield path, leaves


def path_for(key):
    return next((path, page) for path, pages in leaf_groups(MENU) for page in pages if key in page.keys)


def pending(original, values):
    changes = [k for k in (*prefs.FIELDS, 'monitoring') if k in values and values[k] != original.get(k)]
    if original and input_label(values) == input_label(original):
        changes = [k for k in changes if k not in INPUT_KEYS]
    return changes


def dirty(keys, changes):
    return bool(set(keys).intersection(changes) or
                ('input_mode' in keys and set(INPUT_KEYS).intersection(changes)))
