"""Main performance menu shared by the terminal and standalone displays."""


# Internal category IDs also drive controller navigation.
HINTS = {
    'Quick': 'Custom shortcuts for frequent settings',
    'Pad': 'Project edits for the last pad played',
    'Record': 'Record a pad or capture the mix',
    'Projects': 'Open or save a project',
    'Sequencer': 'Play and edit steps',
    'Effects': 'Master volume, chords and effects',
    'Connections': 'MIDI, Bluetooth and Wi-Fi',
    'Settings': 'Preferences, devices and system tools',
}
ROOT = tuple(HINTS)


def hint(bank, category):
    if category == 'Pad':
        if not bank.pad_ready(bank.control_slot):
            if bank.control_slot in bank.parked_b and bank.parked_b[bank.control_slot].frames:
                return 'B saved. Enable Per-pad A/B to hear it.'
            return 'Empty pad. Record or load a sample.'
        if not bank.pad_ab:
            return 'Edit last pad. Hold Key Mode to pair two pads.'
        if bank.layers_linked:
            return f'Edit A+B. Record to {bank.edit_layer}.'
        if not bank.lengths[bank.edit_slot]:
            return f'Layer {bank.edit_layer} empty. Record or load.'
        return 'Layers and trim for the last pad'
    return HINTS[category]


def labels(bank):
    pad = f'{bank.control_slot+1:02} {bank.layer_label}'.rstrip()
    titles = {'Quick': 'Shortcuts', 'Pad': f'Edit {pad}', 'Effects': 'Sound'}
    return tuple(titles.get(key, key) for key in ROOT)
