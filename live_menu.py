"""Main performance menu shared by the terminal and standalone displays."""
HINTS = {
    'Quick': 'Live controls and Bluetooth devices',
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
    return tuple(f'Pad {bank.control_slot+1:02}' if key == 'Pad' else key for key in ROOT)
