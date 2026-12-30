"""Main performance menu shared by the terminal and standalone displays."""
import quick_settings
from sound_layers import label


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
            return 'Empty pad. Record or load a sample.'
        if bank.layers_linked:
            return f'Linked edits. Record to {bank.edit_layer}.'
        if not bank.lengths[bank.edit_slot]:
            return f'Layer {bank.edit_layer} empty. Record or load.'
        return 'Layers and trim for the last pad'
    return HINTS[category]


def labels(bank):
    pad = (f'{bank.control_slot+1:02} {bank.layer_label}' if bank.has_b or bank.layers_linked
           else label(bank.edit_slot))
    titles = {'Quick': quick_settings.TITLE, 'Pad': f'Sample {pad}', 'Effects': 'Sound'}
    return tuple(titles.get(key, key) for key in ROOT)
