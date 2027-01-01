"""Saved launch defaults. Keep the existing audio and MIDI files authoritative."""
from dataclasses import dataclass
import json
from pathlib import Path
import re

import audio_settings as settings
import midi_settings
import midi_feedback
from copy import deepcopy
import calculator
import keyboard_maps
import gamepad
import grid_keys
import sequence_controls as sq
import panel_controls as panel
from terminal_size import PRESETS as TERMINAL_SIZES
import controllers
import physical_controls
import power_monitor
import quick_settings
from screen_colors import ACCENTS, DEFAULT_FONT, FONT_SIZES
from rgb_matrix import MODES, COLORS, STATES, palette
from pad_layout import AUTO_NOTE, LAYOUTS, ORIGINS, MAX_SLOTS, PIANO_SIZE, PIANO_STARTS, SLOT_OPTIONS
import bgwxchords


@dataclass(frozen=True)
class Field:
    title: str
    default: object
    choices: tuple = ()
    limits: tuple = ()
    labels: tuple = ()

    def label(self, value):
        if self.labels and value in self.choices:
            return self.labels[self.choices.index(value)]
        return value

    def check(self, value):
        if type(value) is not type(self.default):
            raise ValueError(f'Invalid {self.title}')
        if self.choices and value not in self.choices:
            raise ValueError(f'Invalid {self.title}')
        if self.limits and not self.limits[0] <= value <= self.limits[1]:
            raise ValueError(f'{self.title} must be {self.limits[0]} to {self.limits[1]}')
        if isinstance(value, str) and value and not value.isprintable():
            raise ValueError('Use printable text')


def number(label, default, low, high):
    return Field(label, default, limits=(low, high))


def channel_field(side):
    counts = (0, *settings.CHANNELS[side])
    return Field(side.title() + ' channels', 0, counts,
                 labels=tuple(settings.CHANNEL_NAMES[n] for n in counts))


SECTIONS = {
    'Sound and devices': {
        'audio': Field(settings.PRIORITY_LABEL, 'auto', settings.PROFILES, labels=tuple(settings.PROFILE_NAMES.values())),
        'input': Field('Microphone', ''),
        'bluetooth_audio': Field('Bluetooth audio input', False),
        'mixed_input': Field('Mix microphone and apps', False),
        'virtual_input': Field('Record app audio', False),
        'output': Field(settings.OUTPUT_LABEL, ''),
        'volume': number('Sampi master volume %', 100, 0, 100),
        'alsa_link': Field('Link master to device', False),
        'alsa_start': Field('Apply ALSA volume at startup', False),
        'alsa_volume': number('Hardware volume %', 80, 0, 100),
        'alsa_remember': Field('Remember last hardware volume', False),
        'alsa_mixer': Field('Mixer name (blank = auto)', ''),
        'auto_rate': Field('Auto sample rate', True),
        'rate': number('Sample rate Hz', 48000, *settings.RATE_LIMITS),
        'block': number('Buffer frames', 256, 16, 8192),
        'in_channels': channel_field('input'),
        'out_channels': channel_field('output'),
    },
    'Recording and playback': {
        'monitor_default': Field('Monitoring at startup', 'Off', ('Off', 'Live', 'Record only')),
        'monitor_level': number('Startup monitor %', 25, 1, 100),
        'gain': number('Mic gain %', 100, 0, 400),
        'seconds': number('Seconds per pad', 30, 1, 300),
        'normalize': Field('Normalize takes', False),
        'gate_ms': number('Gate from ms (0 off)', 1000, 0, 60000),
        'preroll_ms': number('Pre-roll ms', 50, 0, 250),
        'trigger_db': number('Trigger dBFS (0 off)', 0, -90, 0),
        'trim_db': number('Trim dBFS (0 off)', -42, -90, 0),
        'silence_ms': number('Stop after silence ms (0 off)', 0, 0, 10000),
        'raw': Field('Raw recording', False),
        'sync': Field('Sync loops', False),
        'muted_choke': Field('Muted hits can choke other pads', False),
        'pad_ab': Field('Per-pad A/B', False),
        'confirm_paste': Field('Confirm paste & duplicate', False),
        'tempo_steps': Field('Tempo +/-', sq.CURSOR, sq.STEP_MODES),
        'chromatic': number('Key Mode slot (0 off)', 0, 0, MAX_SLOTS),
        'sample_dir': Field('Sample library folder', ''),
        'sample_autosave': Field('Auto-save recordings', False),
        'sample_preview': Field('Auto-preview WAVs', True),
        'mix_dir': Field('Mix WAV folder', ''),
        'project': Field('Project ZIP path', ''),
        'autosave': Field('Autosave', False),
        'play_only': Field('Playback only', False),
    },
    midi_settings.SPLIT_TITLE: {
        'channel_split': Field('Enable split', False),
        'pad_channel': Field('Pad channel', midi_settings.PAD_CHANNEL, tuple(range(1, 17))),
        'keyboard_channel': Field('Keyboard channel', 0, tuple(range(17)),
                                  labels=('All others', *map(str, range(1, 17)))),
    },
    'MIDI pad lights': {
        'led_output': Field('LED output (blank off)', ''),
        'led_message': Field('Send as', 'Note', ('Note','CC')),
        'led_channel': Field('LED channel', 1, tuple(range(1,17))),
        'led_base': number('First LED (-1 auto)', -1, -1, 128 - PIANO_SIZE),
        **{'led_'+state: number(state.title()+' value', value, 0, 127)
           for state, value in midi_feedback.STATES.items()},
    },
    'Controllers and Bluetooth': {
        'route': Field('MIDI input', 'default', ('default', 'all', 'auto', 'usb', 'named', 'ble', 'off')),
        'clock_output': Field('MIDI clock output', ''),
        'bank_program': Field('Program Change projects', 'Off', ('Off','Alphabetical','Numbered')),
        'bend_range': number('Pitch bend ± semitones', 2, 0, 24),
        'pedal_action': Field('Pedal action', 'Record', ('Record','Sustain','Off')),
        'knob_pickup': Field('Knob pickup', False),
        'device_maps': Field('Use device mappings', False),
        'cc_mode': Field('CC buttons', 'toggle', ('toggle', 'value')),
        'port': Field('Exact MIDI name', ''),
        'usb_filter': Field('USB name filter', ''),
        'ble': Field('BLE name filter', ''),
        'bluetooth_enabled': Field('Enable Bluetooth', True),
        'bluetooth_adapter': Field('Bluetooth adapter', ''),
        'auto_controllers': Field('Reconnect trusted controllers', True),
        'reconnect': Field('BLE reconnect address', ''),
    },
    'MIDI assignments': {
        'midi_' + k: number(midi_settings.LABELS[k], v, 0, 112 if k in ('play','loop') else 127)
        for k, v in midi_settings.DEFAULTS.items()
    },
    'Calculator controls': {
        'calculator': Field('Numpad mode', False),
        'keypad_device': Field('Primary keypad', ''),
        **{calculator.field(k): Field(calculator.key_name(k),
                                       action, calculator.ACTIONS)
           for k, action in calculator.DEFAULTS.items()},
        'exclusive_numpad': Field('Isolate whole primary', False),
        'all_keyboards': Field('Auto-connect local HIDs', True),
        'isolate_mapped_keys': Field('Isolate mapped keys', False),
    },
    'Gamepad': {
        'gamepad': Field('Gamepad input', 'auto', gamepad.MODES, labels=('Auto', 'On', 'Off')),
        'gamepad_layout': Field('Button layout', 'auto', gamepad.LAYOUTS, labels=gamepad.LAYOUT_NAMES),
        'gamepad_stick': Field('Left stick navigates', True),
        'gamepad_threshold': number('Stick / trigger threshold %', 65, 30, 95),
        **{gamepad.KEYS['Button ' + code]:
           Field(title, default, (*gamepad.GROUP, gamepad.NEXT, gamepad.PREVIOUS, *calculator.ACTIONS))
           for code, (title, default) in gamepad.BUTTONS.items()},
    },
    'Pi hardware': {
        'rgb': Field('CrowPi2 RGB matrix', False),
        'rgb_mode': Field('RGB mode', 'pads', MODES),
        'rgb_brightness': number('RGB brightness', 20, 0, 20),
        'rgb_rotation': Field('RGB rotation', 0, (0, 90, 180, 270)),
        'rgb_zigzag': Field('RGB zigzag wiring', False),
        'pirate_buttons': Field('Pirate buttons', 'standard', ('standard', 'legacy', 'off')),
        'pirate_audio': Field('Pirate Audio Speaker LCD', False),
        'oled': Field('SSD1306 OLED 128x64', False),
        'oled_address': Field('OLED address', '0x3c', ('0x3c', '0x3d')),
        'lcd_view': Field('LCD view', 'matrix', ('matrix', 'text')),
        'lcd': Field('CrowPi2 LCD', False),
        'lcd_hold_ms': number('Button 16 hold (ms)', 1200, 300, 3000),
        'joystick_threshold': number('Stick threshold %', 82, 50, 95),
        'joystick': Field('CrowPi2 joystick', False),
        'button_matrix': Field('CrowPi2 4x4 buttons', False),
        'gpio': Field('BCM record,play pins', ''),
    },
    'Performance': {
        'performance': Field('Performance profile', 'custom', ('custom','auto','economy','balanced','performance')),
        'voices': number('Key Mode voices', 16, 1, 16),
        'tui_fps': number('Terminal FPS', 20, 4, 40),
        'rgb_fps': number('Matrix FPS', 20, 2, 30),
        'auto_buffer': Field('Auto buffer calibration', False),
        'dropout_report': Field('Capture dropouts', False),
        'audio_report': Field('Save audio report', False),
        'lcd_fps': number('LCD FPS', 5, 1, 10),
    },
}
SECTIONS['Chords'] = bgwxchords.fields(Field, number)
SECTIONS['External controls'] = physical_controls.fields(Field, number)
SECTIONS['Battery and power'] = {
    'power_mode': Field('Power monitor', 'Off', power_monitor.MODES),
    'battery_low': number('Low battery % (0 off)', 15, 0, 100),
}
SECTIONS['Screen pages'] = {
    'first_screen': Field('Default page', 'Pads', panel.PAGES),
    'auto_screen': Field('Follow activity', True),
    'page_delay': number('Return after (sec)', 3, 1, 30),
    'lock_screen': Field('Page lock', False),
    **{'page_'+name.lower(): number(name+' order (0 off)', i, 0, 20)
       for i,name in enumerate(panel.PAGES,1)},
}
SECTIONS['Display power'] = {
    'screen_font': Field('Font size', DEFAULT_FONT, FONT_SIZES),
    'screen_theme': Field('Screen accent', 'Mint', tuple(ACCENTS)),
    'screen_light': number('Brightness %', 100, 5, 100),
    'screen_rotate': Field('Pirate rotation', 90, (0,90,180,270)),
    'oled_rotate': Field('OLED rotation', 0, (0,180)),
    'oled_fps': number('OLED FPS', 5, 1, 15),
    'screen_dim': number('Dim seconds (0 off)', 0, 0, 3600),
    'screen_sleep': number('Sleep sec (0 off)', 0, 0, 3600),
    'sleep_play': Field('Sleep during playback', False),
    'wake_midi': Field('Wake on MIDI', True),
}
SECTIONS['Pirate mappings'] = {
    'hold_ms': number('Hold time (ms)', 450, 250, 1500),
    'hat_double_tap': Field('Enable double tap', True),
    'double_ms': number('Double tap (ms)', 230, 100, 500),
    **{'hat_'+name: Field(name.replace('_',' ').title() if '_' in name else '+'.join(name),
                          action, panel.ACTIONS + (('Shutdown',) if name in panel.CHORDS else ()) + (('Shift','Repeat') if name.startswith('hold_') else ()))
       for name,action in panel.GESTURES.items()},
}
SECTIONS[quick_settings.TITLE] = quick_settings.fields(number)
SECTIONS['Letter shortcuts'] = {
    'letter_'+key: Field('Key '+key.upper(), action, grid_keys.ACTIONS, labels=grid_keys.ACTION_LABELS)
    for key, action in grid_keys.LETTERS.items()
}
PANEL_FIELDS = tuple(k for group in ('Screen pages','Display power','Pirate mappings',quick_settings.TITLE)
                     for k in SECTIONS[group])
SECTIONS['Sequencer keys'] = {
    key: Field(action, default, ('Off', *sq.KEYS) if action == sq.CLEAR else sq.KEYS)
    for key, (action, default) in sq.EDITOR.items()
}
SECTIONS['Grid shortcuts'] = {
    'grid_'+key: Field('Key '+key, action, grid_keys.ACTIONS, labels=grid_keys.ACTION_LABELS)
    for key, action in grid_keys.DEFAULTS.items()
}
SECTIONS['Pad state colors'] = {
    'color_'+state: Field(state.title(), default,
                          ('Default', *COLORS) if state == 'selected' else tuple(COLORS))
    for state, default in STATES.items()
}
SECTIONS['Loaded pad colors'] = {
    f'color_pad_{slot}': Field(f'Pad {slot:02}', 'Default', ('Default', *COLORS))
    for slot in range(1, MAX_SLOTS+1)
}
SECTIONS['Settings strip'] = {
    'strip_'+key: number('Master volume' if key == 'master' else key.replace('_',' ').title(),
                         grid_keys.STRIP.index(key)+1 if key in grid_keys.STRIP else 0, 0, 99)
    for key in grid_keys.STRIP_SETTINGS
}
SECTIONS['Interface'] = {
    'pad_slots': Field('Sample slots', 0, SLOT_OPTIONS,
                       labels=tuple(str(n) if n else 'Auto' for n in SLOT_OPTIONS)),
    'pad_origin': Field('First pad corner', ORIGINS[0], ORIGINS),
    'piano_start': Field('Pad 1 note', AUTO_NOTE, PIANO_STARTS,
                         labels=tuple('Auto' if n == AUTO_NOTE else midi_settings.note_name(n)
                                      for n in PIANO_STARTS)),
    'piano_transposed': Field('Show transposed keys', False),
    'pad_layout': Field('Pad layout', '3x3', tuple(LAYOUTS),
                        labels=tuple(f'{name} ({grid.cols} across)' if grid.size == 12 else name
                                     for name, grid in LAYOUTS.items())),
    'theme': Field('Color theme', 'studio', ('studio', 'classic', 'bright', 'mono')),
    'terminal_size': Field('Terminal resolution', 'auto', TERMINAL_SIZES),
    'terminal_columns': number('Terminal columns', 100, 60, 300),
    'terminal_rows': number('Terminal rows', 32, 16, 120),
    'view': Field('Grid view', 'auto', ('auto', 'compact', 'performance', 'beginner', 'detailed')),
    'startup_view': Field('Opening screen', 'pads', ('pads', 'menu', 'mixer', 'trim', 'startup')),
    'show_notes': Field('Pad MIDI labels', False),
}
SECTIONS['Numpad navigation'] = {
    'nav_enabled': Field('Hold for menu', False),
    'nav_hold': Field('Shift key', '0', tuple(calculator.DEFAULTS)),
    'nav_double': Field('Double tap menu', False),
    'nav_timeout': number('Idle return seconds', 60, 0, 600),
}
FIELDS = {k: v for group in SECTIONS.values() for k, v in group.items()}
FIELDS['midi_devices'] = Field('MIDI device profiles', {})
FIELDS['extra_pads'] = Field('Additional numpads', [])
FIELDS['keyboard_maps'] = Field('Keyboard setup', {})
LEGACY = ('audio', 'input', 'output', 'volume', 'block')
OPTIONS = set(FIELDS) - set(LEGACY) - set(SECTIONS['MIDI assignments'])


def defaults():
    return {key: deepcopy(field.default) for key, field in FIELDS.items()}


def upgrade_pad_actions(values):
    # Old shortcuts retain their slot number and now trigger the pad.
    def upgrade(action):
        if action == 'Save bank':
            return 'Save project'
        for old, direction in (('Previous','Left'), ('Next','Right'), ('Increase','Up'), ('Decrease','Down')):
            if action in ('Strip ' + old.lower(), 'Quick Control Strip ' + old):
                return 'Navigate ' + direction
        if action == 'Control strip':
            # The former mode key now opens the menu directly.
            return 'Open menu'
        if isinstance(action, str) and re.fullmatch(r'Select (pad|slot) ([1-9]|1[0-6])', action):
            return 'Play slot ' + action.split()[-1]
        return action

    keys = set(SECTIONS['Grid shortcuts']) | {calculator.field(k) for k in calculator.DEFAULTS}
    keys.update(gamepad.KEYS.values())
    for key in keys.intersection(values):
        values[key] = upgrade(values[key])
    for key in ('foot_action', *('hat_' + k for k in panel.GESTURES)):
        if values.get(key) == 'Sequencer':
            values[key] = sq.PLAY
    pads = values.get('extra_pads')
    if isinstance(pads, list):
        for pad in pads:
            if isinstance(pad, dict) and isinstance(pad.get('keys'), dict):
                pad['keys'] = {k: upgrade(v) for k, v in pad['keys'].items()}


SCHEMA_VERSION = 1


def check_version(saved):
    version = saved.get('schema_version', 0)
    if type(version) is not int or not 0 <= version <= SCHEMA_VERSION:
        raise ValueError('Unsupported settings version. Update Sampi before editing.')


def upgrade_gamepad(saved):
    """Import old HID actions from full profiles, never from a saved numpad map."""
    if 'gamepad' not in saved:
        for key, field in gamepad.KEYS.items():
            action = saved.get(calculator.field(key), 'Disabled')
            if action != 'Disabled':
                saved.setdefault(field, 'Key Mode' if action == 'Chromatic' else action)


def load():
    values = defaults()
    saved = json.loads(settings.read('defaults.json', '{}'))
    if not isinstance(saved, dict):
        raise ValueError('Invalid defaults file')
    check_version(saved)
    bgwxchords.upgrade_timing(saved)
    upgrade_pad_actions(saved)
    upgrade_gamepad(saved)
    # Older users could hide every pad setting and keep just global controls.
    if all(saved.get('strip_'+k, 0 if k in ('free_loop', 'master', *grid_keys.KEY_CONTROLS) else None) == 0
           for k in grid_keys.STRIP_SETTINGS):
        for k in grid_keys.STRIP_SETTINGS:
            saved.pop('strip_'+k, None)
    # Older files only saved deviations from the longer factory lists.
    # A customized list inherits those old ranks for any omitted items.
    if any('strip_'+k in saved for k in grid_keys.STRIP_SETTINGS if k != 'master'):
        for index, key in enumerate(grid_keys.PAD_CONTROLS, 1):
            if key != 'free_loop':
                values['strip_'+key] = index + (5 if key in ('choke', 'crossfade') else 0)
    if any('quick_'+k in saved for k in quick_settings.LABELS):
        for key in quick_settings.LABELS:
            ranks = quick_settings.LEGACY_DEFAULT
            values['quick_'+key] = ranks.index(key)+1 if key in ranks else 0
    if 'rate' in saved and 'auto_rate' not in saved:
        values['auto_rate'] = False  # Respect legacy manual rates.
    for key in OPTIONS.intersection(saved):
        values[key] = saved[key]
        if key.startswith('keypad_') and saved[key] == 'Chromatic':
            values[key] = 'Key Mode'
    return values


def read_all():
    values = load()
    for k in LEGACY:
        values[k] = type(values[k])(settings.read(k, str(values[k])))
    values.update({'midi_' + k: v for k, v in midi_settings.load().items()})
    return values


def validate(values):
    for k, field in FIELDS.items():
        field.check(values[k])
    if values['first_screen'] not in panel.pages(values):
        raise ValueError('Enable the startup page by giving it a nonzero order')
    grid_keys.strip_order(values)
    quick_settings.order(values)
    grid_keys.validate_letters(values)
    if len({values[k] for k in sq.EDITOR}) != len(sq.EDITOR):
        raise ValueError('Choose a different key for each sequencer action')
    controllers.validate(values['keypad_device'], values['extra_pads'])
    keyboard_maps.validate(values['keyboard_maps'])
    import controller_setup
    controller_setup.validate(values['midi_devices'])
    midi_settings.validate({k: values['midi_' + k] for k in midi_settings.DEFAULTS})
    midi_settings.validate_channels(values['pad_channel'], values['keyboard_channel'])
    if (values['led_output'] and values['led_message'] == 'CC' and
            values['led_base'] > 120 - PIANO_SIZE):
        raise ValueError(f'Choose First LED at most {120 - PIANO_SIZE} to avoid CC120-127')
    if values['play_only'] and values['autosave']:
        raise ValueError('Turn off autosave for playback only')
    for key in ('sample_dir', 'mix_dir'):
        if values[key]:
            folder = Path(values[key]).expanduser()
            if not folder.is_absolute() or (folder.exists() and not folder.is_dir()):
                raise ValueError('Choose a folder starting with / or ~/')
    if values['project'] and Path(values['project']).suffix.lower() != '.zip':
        raise ValueError('Choose a .zip project path')
    if values['route'] == 'named' and not values['port']:
        raise ValueError('Choose an exact MIDI name')
    if values['route'] == 'ble' and not values['ble']:
        raise ValueError('Enter the BLE name filter')
    if values['bluetooth_adapter'] and not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', values['bluetooth_adapter']):
        raise ValueError('Choose an adapter or Auto')
    if values['reconnect']:
        if not values['ble'] or values['route'] == 'off':
            raise ValueError('Enable MIDI and enter a BLE name for reconnect')
        if not re.fullmatch(r'(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}', values['reconnect']):
            raise ValueError('Use a Bluetooth address like AA:BB:CC:DD:EE:FF')
    if values['keypad_device'] and not calculator.valid_device(values['keypad_device']):
        raise ValueError('Choose a Linux keypad device')
    if values['exclusive_numpad'] and not calculator.stable_device(values['keypad_device']):
        raise ValueError('Select a stable keypad ID before enabling isolation')
    if values['gpio']:
        if not re.fullmatch(r'\d{1,2},\s*\d{1,2}', values['gpio']):
            raise ValueError('Enter two free BCM pins separated by a comma')
        pins = list(map(int, values['gpio'].split(',')))
        if (values['button_matrix'] or values['joystick']) and set(pins).intersection(range(7, 12)):
            raise ValueError('CrowPi2 buttons use SPI0. Keep GPIO 7-11 free.')
        if values['rgb'] and 12 in pins:
            raise ValueError('GPIO 12 is reserved for the RGB matrix')
        if max(pins) > 27 or pins[0] == pins[1]:
            raise ValueError('Choose two different BCM pins from 0 to 27')

    physical_controls.validate(values, gpio=pins if values['gpio'] else (), pirate=values['pirate_audio'],
                               profile=values['audio'], spi=values['joystick'] or values['button_matrix'],
                               i2c=values['oled'] or values['lcd'], rgb=values['rgb'])
    import graphic_display
    graphic_display.validate(values['pirate_audio'], values['oled'], values['button_matrix'],
                             values['joystick'], pins if values['gpio'] else ())


def backup():
    """Private, byte-for-byte recovery copy of the files this editor owns."""
    import tempfile
    paths = [settings.ROOT/name for name in (*LEGACY, 'defaults.json', 'midi.json')]
    files = [path for path in paths if path.is_file()]
    if not files:
        return None
    target = Path(tempfile.mkdtemp(prefix='backup-', dir=settings.ROOT))
    for path in files:
        (target/path.name).write_bytes(path.read_bytes())
    return target


def save(values, original):
    validate(values)
    options_changed = any(values[k] != original.get(k) for k in OPTIONS)
    existing = {}
    if options_changed:
        try:
            existing = json.loads(settings.read('defaults.json', '{}'))
        except ValueError:
            if original:
                raise
        if not isinstance(existing, dict):
            if original:
                raise ValueError('Invalid defaults file')
            existing = {}
    check_version(existing)
    if (not original or (existing and 'schema_version' not in existing) or 'chord_humanize_base' in existing
            or any(k.startswith('keypad_') and v == 'Chromatic' for k,v in existing.items())):
        backup()
    for k in LEGACY:
        if values[k] != original.get(k):
            settings.save(k, values[k])
    mapping = {k: values['midi_' + k] for k in midi_settings.DEFAULTS}
    if any(v != original.get('midi_' + k) for k, v in mapping.items()):
        settings.save('midi.json', json.dumps(mapping))
    if options_changed:
        saved = {k:v for k,v in existing.items() if k not in OPTIONS}
        saved.pop('chord_humanize_base', None)
        saved.update({k: values[k] for k in OPTIONS if values[k] != FIELDS[k].default})
        if 'chord_timing' in saved:
            # An omitted timing would be indistinguishable from an old percentage preset.
            saved['chord_humanize_timing'] = values['chord_humanize_timing']
        # Store a complete custom order, so future default changes cannot
        # silently add, remove or move entries. Factory lists stay implicit.
        for section in ('Settings strip', quick_settings.TITLE):
            keys = SECTIONS[section]
            if any(key in saved for key in keys):
                saved.update((key, values[key]) for key in keys)
        if 'rate' in saved:
            saved['auto_rate'] = values['auto_rate']
        # Mark migrated button maps, even if a gamepad binding was reset to default.
        if any(calculator.field(k) in saved for k in gamepad.KEYS):
            saved['gamepad'] = values['gamepad']
        saved['schema_version'] = SCHEMA_VERSION
        if 'project' in saved:
            saved['project'] = str(Path(saved['project']).expanduser().absolute())
        settings.save('defaults.json', json.dumps(saved, sort_keys=True))


def apply(args):
    """Fill omitted CLI arguments. Explicit controller flags replace the whole saved route."""
    skip = args.no_defaults or args.list or args.devices or args.midi_config or args.line
    v = defaults() if skip else load()
    if args.line and not (args.no_defaults or args.list or args.devices or args.midi_config):
        saved = load()
        for key in (*PANEL_FIELDS, 'alsa_link', 'alsa_start', 'alsa_volume', 'alsa_remember', 'alsa_mixer', 'joystick', 'joystick_threshold', 'pirate_audio', 'pirate_buttons', 'oled', 'oled_address', 'lcd_view', 'rgb_mode', 'lcd', 'button_matrix', 'lcd_hold_ms'):
            v[key] = saved[key]
    resume = set(getattr(args, 'resume_settings', '').split(',')) & OPTIONS if args.no_defaults else set()
    if resume:
        saved = load()
        v.update({k: saved[k] for k in resume})
    if getattr(args, 'diagnostic', False):
        # Bad pin assignments or an obsolete display page must not prevent
        # an audio-only comparison. Keep the saved audio and HID/MIDI maps.
        for group in ('Pi hardware', 'External controls', 'Battery and power',
                      'Screen pages', 'Display power', 'Pirate mappings', quick_settings.TITLE):
            v.update({k: field.default for k, field in SECTIONS[group].items()})
    validate(v)
    args.alsa_settings = {key: value for key, value in v.items() if key.startswith("alsa_")}
    import performance, hardware
    v['block'] = int(settings.read('block', '256'))
    args.auto_buffer = v['auto_buffer'] and args.block is None and not (
        skip or args.demo or args.optimize or args.latency)
    args.dropout_report = v['dropout_report']
    args.effective_profile = args.performance or v['performance']
    performance.tune(args, v, hardware.model() if 'auto' in (args.performance, v['performance']) else '')
    if args.demo or args.latency or args.optimize:
        for k in ('play_only', 'autosave', 'gpio', 'silence_ms'):
            v[k] = FIELDS[k].default
    args.auto_rate = v['auto_rate'] if args.rate is None else args.rate == 'auto'
    if args.rate == 'auto':
        args.rate = None
    for k in ('rate', 'seconds', 'in_channels', 'out_channels', 'gain', 'sync',
              'button_matrix', 'joystick', 'cc_mode', 'normalize', 'gate_ms', 'preroll_ms', 'trigger_db', 'trim_db', 'silence_ms', 'raw', 'lcd', 'autosave', 'play_only', 'chromatic'):
        if getattr(args, k) is None:
            setattr(args, k, v[k] if k != 'chromatic' else v[k] or None)
    for key in ('pirate_audio', 'pirate_buttons', 'oled', 'oled_address'):
        if getattr(args, key, None) is None:
            setattr(args, key, v[key])
    if args.rgb is None:
        args.rgb = v['rgb']
    for k in ('rgb_mode', 'rgb_brightness', 'rgb_rotation', 'rgb_zigzag'):
        if getattr(args, k) is None:
            setattr(args, k, v[k])
    args.joystick_threshold = v['joystick_threshold']
    args.lcd_view = getattr(args, 'lcd_view', None) or v['lcd_view']
    args.lcd_hold_ms = v['lcd_hold_ms']
    if getattr(args, 'audio_report', None) is None:
        args.audio_report = v['audio_report']
    args.muted_choke = v['muted_choke']
    args.pad_ab = v['pad_ab']
    args.confirm_paste = v['confirm_paste']
    args.tempo_steps = v['tempo_steps']
    args.chords = {k: v[k] for k in SECTIONS['Chords']}
    if not skip and not settings.safe_mode:
        import chord_presets
        args.chords = chord_presets.startup(args.chords)
    if getattr(args, 'chord_enabled', None) is not None:
        args.chords['chord_enabled'] = args.chord_enabled
    args.monitor_default = v['monitor_default']
    args.monitor_level = v['monitor_level']
    args.sample_dir = v['sample_dir']
    args.sample_preview = v['sample_preview']
    args.mix_dir = v['mix_dir']
    if getattr(args, 'sample_autosave', None) is None:
        args.sample_autosave = v['sample_autosave']
    if args.demo or args.play_only or args.latency or args.optimize:
        args.sample_autosave = False
    args.mixed_input = (v.get('mixed_input', False) and v['virtual_input']
                        and args.virtual_input is None and getattr(args, 'bluetooth_audio', None) is None
                        and args.input is None and not (args.demo or args.play_only or args.optimize or args.latency))
    if getattr(args, 'bluetooth_audio', None) is None:
        args.bluetooth_audio = v['bluetooth_audio'] and args.virtual_input is not False and not (
            args.input is not None or args.demo or args.play_only or args.optimize or args.latency)
    if args.bluetooth_audio and args.virtual_input is None:
        args.virtual_input = True
    if args.virtual_input is None:
        args.virtual_input = (v['virtual_input'] and args.input is None and not
                              (args.demo or args.play_only or args.optimize or args.latency))
    if getattr(args,'all_keyboards',None) is None:
        args.all_keyboards = v['all_keyboards'] and args.numpad is None
    if args.calculator is False or args.line or settings.safe_mode:
        args.all_keyboards = False
    args.gamepad = getattr(args, 'gamepad', None) or v['gamepad']
    args.use_gamepad = (not (args.line or settings.safe_mode)
                        and gamepad.enabled(args.gamepad, args.all_keyboards))
    args.gamepad_settings = {k: v[k] for k in SECTIONS['Gamepad']}
    args.gamepad_settings['gamepad'] = args.gamepad
    args.isolate_mapped_keys = v['isolate_mapped_keys']
    args.hid_bluetooth = v['bluetooth_enabled']
    if args.calculator is None:
        args.calculator = v['calculator'] or bool(args.numpad)
    args.extra_pads = v['extra_pads'] if args.numpad is None else []
    args.keyboard_maps = v['keyboard_maps']
    if args.numpad is None:
        args.numpad = v['keypad_device']
    if args.numpad and not calculator.valid_device(args.numpad):
        raise ValueError('Choose a USB input path or bt:AA:BB:CC:DD:EE:FF')
    if args.exclusive_numpad is None:
        args.exclusive_numpad = v['exclusive_numpad'] and args.numpad == v['keypad_device']
    if args.exclusive_numpad and not calculator.stable_device(args.numpad):
        raise ValueError('Isolation requires a stable USB or Bluetooth keypad ID')
    args.auto_controllers = not skip and v['auto_controllers']
    args.midi_devices = v['midi_devices']
    args.pad_lights = {key:v[key] for key in SECTIONS['MIDI pad lights']}
    for key in ('clock_output','bank_program','bend_range','pedal_action','knob_pickup'):
        setattr(args, key, v[key])
    args.device_maps = v['device_maps']
    for key in SECTIONS[midi_settings.SPLIT_TITLE]:
        if getattr(args, key, None) is None:
            setattr(args, key, v[key])
    midi_settings.validate_channels(args.pad_channel, args.keyboard_channel)
    args.panel_options = {k:v[k] for k in PANEL_FIELDS}
    physical = physical_controls.active_pins(v)
    args.physical = {k:physical[k] for k in SECTIONS['External controls']}
    args.power_mode, args.battery_low = v['power_mode'], v['battery_low']
    args.pad_colors = palette(v)
    args.strip = grid_keys.strip_order(v)
    args.interface = {k: v[k] for k in SECTIONS['Interface']}
    args.interface['screen_theme'] = v['screen_theme']
    args.interface.update({k:v[k] for k in SECTIONS['Numpad navigation']})
    args.interface['letters'] = {key:v['letter_'+key] for key in grid_keys.LETTERS}
    args.interface['sequence_keys'] = {key: v[key] for key in sq.EDITOR}
    args.interface['shortcuts'] = {key:v['grid_'+key] for key in grid_keys.DEFAULTS}
    args.keymap = {key: v[calculator.field(key)] for key in calculator.DEFAULTS}
    if args.gpio is None and v['gpio']:
        args.gpio = list(map(int, v['gpio'].split(',')))
    if args.latency or args.optimize or (skip and not resume):
        return
    if not args.demo and not args.project and v['project']:
        args.project = v['project']
    if skip and not resume.intersection({'route', 'port', 'usb_filter', 'ble', 'reconnect'}):
        return
    if args.midi is None and args.usb_midi is None and not (args.ble or args.no_midi):
        route = v['route']
        if route == 'off':
            args.no_midi = True
        else:
            args.ble = v['ble'] or None
            if route in ('auto', 'all'):
                args.midi = route
            elif route == 'usb':
                args.usb_midi = v['usb_filter']
            elif route == 'named':
                args.midi = v['port']
            if not args.reconnect:
                args.reconnect = v['reconnect'] or None
