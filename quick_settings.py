"""Stable ordering for the quick menu on every display."""
DEFAULT = ('volume', 'tempo', 'input', 'monitor', 'devices')
LEGACY_DEFAULT = ('volume', 'input', 'monitor', 'devices', 'pair_phone', 'browse',
           'connections', 'startup_checks', 'shutdown')
LABELS = {
    'volume':'Master volume', 'input':'Input source', 'monitor':'Monitor mode',
    'devices':'Bluetooth devices', 'pair_phone':'Pair phone', 'browse':'Bank files',
    'connections':'Connections', 'startup_checks':'Startup checks', 'shutdown':'Shut down Pi',
    'bt_live':'Live Bluetooth', 'audio_status':'Audio status', 'power':'Battery and power',
    'save_bank':'Save bank', 'library':'Sample files', 'usb_files':'USB samples',
    'wave_editor':'Wave editor', 'copy':'Copy pad', 'paste':'Paste pad', 'tempo':'Tempo',
    'sequence':'Sequencer', 'click':'Metronome', 'stop_all':'Stop all', 'screen_light':'Brightness',
    'sleep':'Sleep display', 'page':'Screen page', 'page_lock':'Page lock', 'style':'Pad appearance',
}


def fields(number):
    return {'quick_'+key: number(label, DEFAULT.index(key)+1 if key in DEFAULT else 0, 0, 99)
            for key, label in LABELS.items()}


def order(values):
    ranks = {k: values.get('quick_'+k, DEFAULT.index(k)+1 if k in DEFAULT else 0) for k in LABELS}
    items = tuple(sorted((k for k in ranks if ranks[k]), key=ranks.get))
    if not items:
        raise ValueError('Keep at least one Quick Settings item above 0')
    return items
