"""Navigation only. Keep the existing action IDs and live value handlers."""

GROUPS = {
    'Layers': ('slot', 'preview', 'Layer A', 'Layer B', 'Edit A+B'),
    'Waveform': ('wave_editor', 'trim_start', 'trim_end', 'slices'),
    'Playback': ('mode', 'loop', 'loop_launch', 'pitch', 'fine', 'velocity'),
    'Envelope': ('attack', 'release'),
    'Mixer': ('level', 'pan', 'mute', 'solo', 'mute_groups'),
    'Key Mode': ('keys', 'key_voice', 'glide', 'key_loop', 'transpose', 'cents', 'chord_settings'),
    'Files and presets': ('arm_record', 'record_pad', 'library', 'slot_presets',
                          'usb_files', 'sample_tools', 'sample_lock'),
    'Copy and history': ('copy', 'paste', 'copy_both', 'paste_both', 'edit_history'),
}

# Non-sample categories keep their frequently used controls directly accessible.
SUBMENUS = {
    'Pad': GROUPS,
    'Record': {'Take options': ('gate_ms', 'normalize', 'trigger_db', 'preroll_ms', 'trim_db', 'save_defaults')},
    'Effects': {'Space and delay': ('reverb', 'delay', 'delay_ms', 'feedback'),
                'Tone and dynamics': ('lowpass', 'highpass', 'compressor', 'limiter', 'crusher', 'saturation')},
}


def sections(keys, category='Pad'):
    """Return sections in display order, filtering out unavailable actions."""
    remaining = set(keys)
    result = []
    for name, candidates in SUBMENUS[category].items():
        items = tuple(k for k in candidates if k in remaining)
        remaining.difference_update(items)
        if items:
            result.append((name, items))
    if category == 'Pad' and remaining:
        result.append(('More', tuple(k for k in keys if k in remaining)))
    if 'arm_record' in keys and category == 'Pad':
        result.sort(key=lambda pair: pair[0] != 'Files and presets')
    return tuple(result)


def rows(keys, category):
    sections_by_name = dict(sections(keys, category))
    if category == 'Pad':
        return tuple(sections_by_name), sections_by_name
    parents = {key: name for name, items in sections_by_name.items() for key in items}
    return tuple(dict.fromkeys(parents.get(k, k) for k in keys)), sections_by_name


def heading(bank, section, action=None):
    if section == 'Files and presets':
        return f'Files {bank.control_slot+1:02} · To {bank.edit_layer}'
    if section == 'Copy and history':
        if action in ('copy_both', 'paste_both'):
            verb = 'Copy' if action == 'copy_both' else 'Paste'
            return f'{verb} {bank.control_slot+1:02} · A+B'
        if action in ('paste', 'paste_audio'):
            return f'Paste {bank.control_slot+1:02} · To {bank.edit_layer}'
        return f'Copy {bank.control_slot+1:02} · {bank.edit_layer}'
    if section:
        return f'{section} {bank.control_slot+1:02} · {bank.layer_label}'
    return f'Sample {bank.control_slot+1:02} · Edit {bank.layer_label}'


def description(bank, section):
    side = bank.edit_layer
    if not bank.lengths[bank.setting_slot()]:
        if section == 'Mixer':
            return 'Recall or store mute groups'
        if section == 'Copy and history':
            if bank.pair_clipboard:
                return 'Paste A+B or view history'
            return f'Paste to {side} or view history' if bank.clipboard else 'Review edits and undo'
    return {
        'Layers': f'Rec/file {side} · Edit A, B or both',
        'Waveform': f'Trim, slice or edit waveform {side}',
        'Playback': 'Mode, loop launch, pitch and velocity',
        'Envelope': 'Attack and release',
        'Mixer': 'Level, pan, mute and solo',
        'Key Mode': 'Chords, glide and tuning',
        'Files and presets': (f'Library and presets to {side}' if bank.lengths[bank.edit_slot]
                              else f'Empty {side}. Record or load here'),
        'Copy and history': f'Copy {side} or both layers. Undo edits.',
    }.get(section, 'More sample actions')
