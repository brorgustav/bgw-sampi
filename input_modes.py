"""Names and routing decisions shared by saved settings and live inputs."""
MIX_BT = 'Mix + BT'
MIXED = ('Mix', MIX_BT)
MODES = ('Mic', 'Apps', 'Bluetooth', *MIXED)


def route(virtual, bluetooth, mixed):
    if mixed and virtual:
        return MIX_BT if bluetooth else 'Mix'
    if bluetooth:
        return 'Bluetooth'
    return 'Apps' if virtual else 'Mic'


def knob(modes, raw):
    # Preserve the three established single-input ranges. Split only the
    # former Mixed quarter, so existing Bluetooth controls still select BT.
    if modes == MODES:
        return modes[raw // 32 if raw < 96 else 3 + (raw >= 112)]
    return modes[raw * len(modes) // 128]


def badge(mode):
    """Mono-friendly labels for the meter line, including both mixed routes."""
    return {'Mic': 'MIC', 'Apps': 'APPS', 'Bluetooth': 'BT+APPS',
            'Mix': 'MIC+APPS', MIX_BT: 'MIC+APPS+BT'}.get(mode, mode.upper())


def label(mode, compact=False):
    if mode == 'Mix':
        return 'Mic+Apps' if compact else 'Mic + Apps'
    if mode == MIX_BT:
        return 'Mic+Apps+BT' if compact else 'Mic + Apps + BT'
    return mode
