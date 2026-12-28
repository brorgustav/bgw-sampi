"""Main performance menu shared by the terminal and standalone displays."""
import quick_settings


# Internal category IDs also drive controller navigation.
HINTS = {
    'Quick': 'Sample lock, volume, tempo and input',
    'Pad': 'Bank edits for the last pad played',
    'Record': 'Record a pad or capture the mix',
    'Banks': 'Open or save a bank',
    'Sequencer': 'Play and edit steps',
    'Effects': 'Master effects for this bank',
    'Settings': 'Preferences, devices and system tools',
}
ROOT = tuple(HINTS)


def hint(bank, category):
    if category == 'Pad' and not bank.lengths[bank.control_slot]:
        return 'Empty pad. Record or load a sample.'
    return HINTS[category]


def labels(bank):
    titles = {'Quick': quick_settings.TITLE, 'Pad': f'Pad {bank.control_slot+1:02}'}
    return tuple(titles.get(key, key) for key in ROOT)
