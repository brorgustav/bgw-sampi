"""Main performance menu shared by the terminal and standalone displays."""
import quick_settings
from sound_layers import label


# Internal category IDs also drive controller navigation.
HINTS = {
    'Quick': 'Sample lock, volume, tempo and input',
    'Pad': 'Project edits for the last pad played',
    'Record': 'Record a pad or capture the mix',
    'Projects': 'Open or save a project',
    'Sequencer': 'Play and edit steps',
    'Effects': 'Master effects for this project',
    'Settings': 'Preferences, devices and system tools',
}
ROOT = tuple(HINTS)


def hint(bank, category):
    if category == 'Pad' and not bank.lengths[bank.edit_slot]:
        return 'Empty pad. Record or load a sample.'
    return HINTS[category]


def labels(bank):
    pad = f'{bank.control_slot+1:02} A+B' if bank.layers_linked else label(bank.edit_slot)
    titles = {'Quick': quick_settings.TITLE, 'Pad': f'Pad {pad}'}
    return tuple(titles.get(key, key) for key in ROOT)
