"""One read-only BlueZ snapshot for the TUI, config and small displays."""
import threading
import time

import bluetooth_adapter as bt
import bluetooth_power
from ble_picker import MIDI_UUID


def role(device):
    ids = {str(uuid).lower() for uuid in device.get('UUIDs', ())}
    kinds = []
    if MIDI_UUID in ids:
        kinds.append('MIDI')
    if any(u.startswith(('00001812-', '00001124-')) for u in ids):
        import gamepad
        kinds.append('Gamepad' if gamepad.name_matches(device.get('Name') or device.get('Alias') or '') else 'Keys')
    if any(u.startswith(('0000110a-', '0000110b-')) for u in ids):
        kinds.append('Audio')
    return '+'.join(kinds) or 'BT'


def describe(objects, wanted):
    radios = bt.adapters(objects)
    if wanted or not radios:
        bt.radio(objects, wanted)  # Explain a missing adapter, even when others work.
    rows = []
    for address, (path, adapter) in sorted(radios.items()):
        if wanted and wanted != address:
            continue
        name = bt.text(adapter.get('Alias') or address)
        state = 'On' if adapter.get('Powered') else 'Off'
        hci = path.split('/')[-1]
        rows.append(f'{hci} {state}  {name}  {address}')
        paired = [(p, obj) for obj, p in bt.devices(objects, path).values()
                  if p.get('Paired') or p.get('Connected')]
        count = sum(bool(p.get('Connected')) for p, obj in paired)
        rows.append(f'{count} online  {len(paired)-count} offline')
        for p, obj in sorted(paired, key=lambda row: (not row[0].get('Connected'), bt.address(row[0]))):
            status = '+' if p.get('Connected') else '-'
            alias = bt.text(p.get('Alias') or p.get('Name') or bt.address(p))
            pct = objects[obj].get(bt.BATTERY, {}).get('Percentage')
            charge = f' {pct}%' if pct is not None and p.get('Connected') else ''
            rows.append(f'{status} {role(p)} {alias}{charge}')
    return tuple(rows)


def snapshot():
    if not bluetooth_power.enabled():
        return ('Bluetooth off',)
    return describe(bt.inventory(), bt.selected())


class Dashboard:
    """Poll on demand. No system calls, joins or waits on the display thread."""
    def __init__(self):
        self.rows = ('Checking Bluetooth...',)
        self.due = 0
        self.busy = False

    def refresh(self):
        try:
            self.rows = snapshot()
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            self.rows = ('Bluetooth unavailable', bt.text(exc))
        finally:
            self.due = time.monotonic() + 3
            self.busy = False

    def read(self, bank=None):
        if not self.busy and time.monotonic() >= self.due:
            self.busy = True
            threading.Thread(target=self.refresh, daemon=True, name='Sampi Bluetooth status').start()
        source = getattr(getattr(bank, 'inputs', None), 'virtual', None)
        route = getattr(source, 'bt_status', '')
        return self.rows + ((route,) if route else ())


dashboard = Dashboard()


def show(win, bank=None):
    from sampler_menu import BackRow, CANCEL, ENTER, NAV, navigate
    back = BackRow()
    row = 0
    delay = win.getdelay()
    win.timeout(100 if delay < 0 else min(100, max(10, delay)))
    try:
        last = None
        while True:
            rows = dashboard.read(bank)
            row = min(row, len(rows)-1)
            current = (row, rows, back.selected, win.getmaxyx())
            if current != last:
                back.draw(win, 'Bluetooth / Live connections', list(rows), row,
                          '+ connected   - paired offline', footer='Up/Down scroll   Enter return')
                last = current
            from sampler_menu import navigation_key
            key = back.handle(navigation_key(win.getch()), row, len(rows))
            if key in CANCEL or key in ENTER:
                return
            if key in NAV:
                row = navigate(win, key, row, len(rows))
    finally:
        win.timeout(delay)
