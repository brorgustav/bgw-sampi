"""Pad menu layout. Keep action IDs independent of presentation and pad state."""

# Each branch is declared once. Empty branches disappear when the pad, layer,
# lock or clipboard changes. The editor keeps its path while a value is live.
GROUPS = ('Load sound', 'Trim & loop', 'Playback', 'Key Mode', 'Pad tools')
PAGES = {
    'Load sound': ('library', 'slot_presets', 'usb_files', 'record_pad'),
    'Trim & loop': ('wave_editor', 'trim_start', 'trim_end', 'loop', 'loop_launch'),
    'Playback': ('mode', 'Pitch & velocity', 'Envelope', 'Level & pan', 'Mute & solo'),
    'Pitch & velocity': ('pitch', 'fine', 'velocity'),
    'Envelope': ('attack', 'release'),
    'Level & pan': ('level', 'pan'),
    'Mute & solo': ('mute', 'solo', 'mute_groups'),
    'Key Mode': ('keys', 'pair_pads', 'chord_settings', 'Voice & tuning', 'key_loop'),
    'Voice & tuning': ('key_voice', 'glide', 'transpose', 'cents', 'layer_balance'),
    'Pad tools': ('Pad sound', 'Copy / paste', 'sample_lock', 'edit_history', 'Tools & slices'),
    'Pad sound': ('slot', 'preview', 'Layer A', 'Layer B', 'Edit A+B'),
    'Copy / paste': ('copy', 'paste', 'paste_audio', 'copy_both', 'paste_both'),
    'Tools & slices': ('sample_tools', 'slices'),
}
HELP = {
    'Load sound': 'Library, presets and USB',
    'Trim & loop': 'Waveform and loop points',
    'Playback': 'Tune, envelope and mix',
    'Key Mode': 'Notes, layers and chords',
    'Pad tools': 'Copy, lock, slice, undo',
    'record_pad': 'Record on this pad',
    'paste': 'Use the copied sound',
    'paste_both': 'Paste both layers here',
    'sample_lock': 'Unlock to record here',
}


def layout(keys):
    """Prune unavailable actions once when the set of available rows changes."""
    available = set(keys)
    pages = {}

    def include(key):
        if key not in PAGES:
            return key in available
        rows = tuple(child for child in PAGES[key] if include(child))
        if rows:
            pages[key] = rows
        return bool(rows)

    if 'wave_editor' not in available and 'trim_start' not in available:
        # Keep tools for a locked pad, old edits, and choosing a loaded
        # partner in Load sound, leaving only useful actions on the first page.
        pages['Load sound'] = tuple(k for k in ('library', 'slot_presets', 'usb_files',
                                    'Pad sound', 'edit_history', 'mute_groups') if include(k))
        pages['Pad'] = tuple(k for k in ('record_pad', 'Load sound', 'paste',
                                          'paste_both', 'sample_lock') if k == 'Load sound' or k in available)
    else:
        pages['Pad'] = tuple(key for key in GROUPS if include(key))
    return pages


def path_to(pages, target, branch='Pad'):
    """Keep focus when a pad changes between empty and loaded layouts."""
    if target in pages[branch]:
        return ()
    for child in pages[branch]:
        if child in pages:
            path = path_to(pages, target, child)
            if path is not None:
                return (child, *path)
    return None


class LayerPicker:
    """Keep the displayed pad numbers stable while either interface is open."""

    def __init__(self, bank):
        self.bank = bank
        with bank.lock:
            self.first = bank.control_slot
            self.generation = bank.load_generation
            if bank.secondary_sound(self.first) is not None:
                raise ValueError('This pad already has B. Use Key Mode.')
            self.slots = [i for i in range(bank.slot_count) if i != self.first and bank.lengths[i]
                          and bank.secondary_sound(i) is None]
            if not bank.lengths[self.first] or not self.slots:
                raise ValueError('Select a pad in a project with two sounds')
            self.title = f'Layer with {self.first+1:02}'
            self.labels = [f'{i+1:02}  {bank.pads[i].name or "Sample"}' for i in self.slots]

    def apply(self, choice):
        with self.bank.lock:
            if self.bank.load_generation != self.generation:
                return 'Project changed. Select again.'
            return self.bank.set_key_layers(self.first, self.slots[choice])


def heading(bank, section, action=None):
    number = bank.control_slot + 1
    if not bank.pad_ab:
        return f'{section or "Pad"} {number:02}'
    if section == 'Copy / paste' and action in ('paste', 'paste_audio'):
        return f'Paste {number:02} · To {bank.edit_layer}'
    if section == 'Load sound' or action in ('record_pad', 'paste', 'paste_audio'):
        return f'{section or "Pad"} {number:02} · To {bank.edit_layer}'
    if action in ('copy_both', 'paste_both'):
        verb = 'Copy' if action == 'copy_both' else 'Paste'
        return f'{verb} {number:02} · A+B'
    if section:
        return f'{section} {number:02} · {bank.layer_label}'
    return f'Pad {number:02} · Edit {bank.layer_label}'


def description(bank, section):
    if section == 'Load sound' and bank.pad_ab:
        return f'Record or load to {bank.edit_layer}'
    if section == 'Key Mode' and not bank.pad_ab:
        return 'Hold Key Mode to pair two pads'
    return HELP.get(section, 'Open pad settings')
