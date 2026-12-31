"""Per-port MIDI preferences and controller input tests. No sampler audio needed."""
import re
import subprocess
from collections import Counter
import calculator
import sound_layers
import midi_settings
import pad_layout

ROLES = ('Normal', 'Controls only', 'Notes only', 'Disabled')


def port_id(name):
    # ALSA client numbers change. Preserve port number on multi-port devices.
    return re.sub(r' [0-9]+:([0-9]+)$', r' port \1', name)


def validate(profiles):
    for name, profile in profiles.items():
        if (not isinstance(name, str) or not name or not name.isprintable()
                or not isinstance(profile, dict) or set(profile) != {'alias','role','channel','mapping'}
                or profile['role'] not in ROLES + ('Pads',) or type(profile['channel']) is not int
                or not 0 <= profile['channel'] <= 16 or not isinstance(profile['alias'], str)
                or len(profile['alias']) > 32 or not profile['alias'].isprintable()):
            raise ValueError('Invalid MIDI device profile')
        if profile['mapping'] is not None:
            midi_settings.upgrade(profile['mapping'])


def monitor(win, port):
    import mido
    from sampler_menu import screen, CANCEL, ENTER, navigation_key
    win.timeout(80)
    try:
        with mido.open_input(port) as device:
            last = 'Press a key or move a control'
            while True:
                for event in device.iter_pending():
                    if event.type in ('note_on', 'note_off', 'control_change', 'pitchwheel'):
                        last = str(event)
                screen(win, 'Test MIDI / ' + port, [last], message='No sampler audio opened here.',
                       footer='← back  → done  Esc back')
                if navigation_key(win.getch()) in (*CANCEL, *ENTER):
                    return
    finally:
        win.timeout(-1)


def midi_menu(win, values, choose, on_change=None):
    import mido
    ports = [name for name in mido.get_input_names() if not name.startswith('Midi Through')]
    ids = [port_id(p) for p in ports]
    profiles = values['midi_devices'].copy()
    names = list(dict.fromkeys([*ids, *profiles]))
    if not names:
        return 'No MIDI devices. Connect a keyboard and try again.'
    pick, message = 0, ''
    while True:
        labels = [('Offline' if name not in ids else 'Connected') + '  ' +
                  (profiles.get(name, {}).get('alias') or name) for name in names]
        pick = choose(win, 'MIDI device profiles', labels, pick, message or (
            'Device mappings enabled.' if values.get('device_maps') else
            'Shared notes and CCs. Enable Use device mappings under MIDI input for custom maps.'))
        if pick is None:
            return ''
        message = edit_profile(win, values, choose, names[pick], ids, ports, profiles, on_change)
        names = list(dict.fromkeys([*ids, *profiles]))
        if not names:
            return message
        pick = min(pick,len(names)-1)


def edit_profile(win, values, choose, name, ids, ports, profiles, on_change=None):
    from sampler_menu import prompt
    if ids.count(name) > 1:
        return 'Identical port names. Profiles apply to both. Disconnect one to edit.'
    item = profiles.get(name, dict(alias='', channel=0, role='Normal', mapping=None)).copy()
    if item['role'] == 'Pads':
        item['role'] = 'Normal'  # Legacy profiles now share Key Mode.
    index, message = 0, ''
    while True:
        labels = ['Name  ' + (item['alias'] or name), 'Role  ' + item['role'],
                  'Channel  ' + str(item['channel'] or 'All'),
                  'Assignments  ' + ('Custom' if item['mapping'] else 'Global'),
                  'Test input', 'Forget profile', 'MIDI Learn']
        hint = 'Auto-save. Esc returns.' if on_change else 'Esc returns. S saves on the main screen.'
        index = choose(win, name, labels, index, message or hint)
        message = ''
        if index is None:
            return ''
        if index == 0:
            text = prompt(win, 'Display name', item['alias'], keep_on_back=True)
            if text is None:
                continue
            item['alias'] = text[:32]
        elif index == 1:
            role = choose(win, 'Role', ROLES, ROLES.index(item['role']),
                          'All note inputs share Key Mode. Controls only receives CC messages.', keep_on_back=True)
            if role is None:
                continue
            item['role'] = ROLES[role]
        elif index == 2:
            channel = choose(win, 'MIDI channel', ['All'] + list(map(str, range(1,17))),
                             item['channel'], keep_on_back=True)
            if channel is None:
                continue
            item['channel'] = channel
        elif index == 3:
            mapping = item['mapping'] or {k: values['midi_'+k] for k in midi_settings.DEFAULTS}
            fields = midi_settings.mapping_fields(midi_settings.LABELS, values['pad_ab'])
            choice = 0
            while True:
                choice = choose(win, 'Device assignments', ['Use global assignments'] +
                                [f'{midi_settings.LABELS[k]}  {mapping[k]}' for k in fields], choice)
                if choice is None:
                    break
                if choice == 0:
                    item['mapping'] = None
                    break
                k = fields[choice-1]
                number = prompt(win, midi_settings.LABELS[k], mapping[k], keep_on_back=True)
                if number is None:
                    continue
                try:
                    proposal = midi_settings.menu_assign(win, choose, mapping, k, int(number))
                    if proposal is None:
                        continue
                    item['mapping'] = midi_settings.validate(proposal)
                except ValueError as exc:
                    message = str(exc)
                break
            if choice is None or message:
                continue
        elif index == 6:
            import midi_learn
            if name not in ids:
                message = 'Reconnect the device to learn.'
                continue
            mapping = item['mapping'] or {k: values['midi_'+k] for k in midi_settings.DEFAULTS}
            fields = midi_settings.mapping_fields(midi_settings.LABELS, values['pad_ab'])
            choice, result = 0, None
            while result is None:
                choice = choose(win, 'MIDI Learn / Choose action',
                                [f'{midi_settings.LABELS[k]}  {mapping[k]}' for k in fields], choice)
                if choice is None:
                    break
                try:
                    result = midi_learn.learn(win, choose, fields[choice], mapping,
                                              ports[ids.index(name)], item['channel'],
                                              slot_count=pad_layout.configured_count(values))
                except (ValueError, RuntimeError, OSError, EOFError) as exc:
                    message = str(exc)
                    break
            if result is None:
                continue
            item['mapping'] = result
            message = 'Device mapping staged. S saves on the main screen.'
        elif index == 4:
            if name in ids:
                monitor(win, ports[ids.index(name)])
            else:
                message = 'Reconnect the device to test.'
            continue
        else:
            if choose(win, 'Remove saved profile?', ['Keep', 'Remove']) == 1:
                profiles.pop(name, None)
                values['midi_devices'] = profiles
                return on_change() if on_change else 'Profile removed. Press S to save.'
            continue
        profiles[name] = item.copy()
        validate(profiles)
        values['midi_devices'] = profiles.copy()
        if on_change:
            message = on_change()


def bluetooth_info(path):
    if not calculator.bluetooth_id(path):
        return ''
    try:
        from ble_picker import ctl
        result = ctl('info', path[3:], seconds=3)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return ''
    rows = []
    for line in result.splitlines():
        if 'Battery Percentage:' in line or 'RSSI:' in line:
            rows.append(line.strip())
    return '  '.join(rows)


def learn_pad(win, values, choose):
    from keypad_config import capture
    paths = [values['keypad_device']] + [p['path'] for p in values['extra_pads']]
    choices = [(i, path) for i, path in enumerate(paths) if path]
    if values.get('all_keyboards'):
        choices.insert(0, (None, 'Any local controller / shared map'))
    if not choices:
        return f'Enable Auto-connect local HIDs or choose a primary keypad in {calculator.MENU_TITLE} > Input options > Setup.'
    row = choose(win, 'Test or map a key', [label for _, label in choices]) if len(choices) > 1 else 0
    if row is None:
        return ''
    selection = choices[row][0]
    path = paths[selection] if selection is not None else ''
    info = bluetooth_info(path)
    overrides = values['extra_pads'][selection-1]['keys'] if selection else {}
    layout = {k: overrides.get(k, 'Unassigned') if overrides else values[calculator.field(k)]
              for k in calculator.DEFAULTS}
    duplicates = Counter(layout.values())
    rows = ['  '.join(k + ('*' if layout[k] != 'Unassigned' and duplicates[layout[k]] > 1 else ' ') for k in row)
            for row in (('/', '*', '-'), ('7','8','9'), ('4','5','6'), ('1','2','3'),
                        ('0','.', '+'), ('Enter','Escape','Backspace'))]
    isolated = values['extra_pads'][selection-1]['isolated'] if selection else values['exclusive_numpad']
    device = dict(keypad_device=path, exclusive_numpad=bool(path and isolated),
                  all_keyboards=selection is None, bluetooth_enabled=values['bluetooth_enabled'])
    key = capture(win, device, 'Test or map a local key', device_only=True,
                  rows=rows, info=info or '* repeated assignment')
    if key is None:
        return ''
    current = layout[key]
    options = ['Keep current mapping', *sound_layers.available_actions(calculator.ACTIONS, values)]
    choice = choose(win, f'Key {key} / {current}', options, message=calculator.HOLD_HINT + " " + info)
    if choice:
        action = options[choice]
        if selection:
            pads = values['extra_pads'].copy()
            pads[selection-1] = dict(pads[selection-1], keys={**overrides, key:action})
            values['extra_pads'] = pads
        else:
            values[calculator.field(key)] = action
        return 'Mapping changed. Press S to save.'
    return 'Received key ' + key
