"""Read-only hardware identification. Never infer a HAT from an enabled bus."""
from pathlib import Path
import re


def preset(root=Path('/')):
    def read(name):
        try:
            return (root/name).read_text(errors='replace').strip('\0\n').casefold()
        except OSError:
            return ''
    product = read('proc/device-tree/hat/product')
    model = read('proc/device-tree/model')
    if 'pirate audio' in product and 'speaker' in product:
        return 'pirate-audio'
    if re.search(r'crowpi[ -]?2\b', product+' '+model):
        return 'crowpi2'
    return None


def topology():
    try:
        # USB device numbers change even when ALSA reuses a card index.
        cards = Path('/proc/asound')
        return ((cards/'pcm').read_text(), tuple(sorted(
            (p.parent.name, p.read_text()) for p in cards.glob('card*/usbbus'))))
    except OSError:
        return None


def connections(bank, monitor):
    host = getattr(bank, 'midi_host', None)
    pads = getattr(bank, 'pad_hub', None)
    virtual = getattr(getattr(bank, 'inputs', None), 'virtual', None) or getattr(bank,'virtual_source',None)
    missing = getattr(monitor,'reconnecting','')
    return ('Retry '+missing if missing else 'Audio ready',
            'MIDI '+str(host or 'off'),
            getattr(virtual,'bt_status','') or 'BT audio off',
            pads.status() if pads else 'Keypad off')
