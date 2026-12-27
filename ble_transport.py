"""Optional Linux BLE MIDI transports feeding the same virtual ALSA input."""
from ble_picker import MIDI_UUID

CHAR_UUID = '7772e5db-3868-4112-a1a9-f2669d106bf3'


def decode(packet):
    """Decode complete channel events within one BLE MIDI notification."""
    if len(packet) < 3 or packet[0] & 0xc0 != 0x80 or packet[1] < 128:
        return
    i, status = 1, None
    while i < len(packet):
        if packet[i] >= 128:
            i += 1  # timestamp low
        if i >= len(packet):
            return
        if packet[i] >= 248:
            i += 1
            continue
        if packet[i] >= 240:
            return  # system common and SysEx are not pad events
        if packet[i] >= 128:
            status = packet[i]
            i += 1
        if status is None:
            return
        length = 1 if (status & 0xf0) in (0xc0, 0xd0) else 2
        data = []
        while i < len(packet) and len(data) < length:
            value = packet[i]
            i += 1
            if value >= 248:
                continue
            if value >= 128:
                return
            data.append(value)
        if len(data) != length:
            return
        yield [status, *data]


def publish_receiver(server, schedule, options):
    """Retry the advertisement only. The GATT application stays registered."""
    manager = server.ad_manager
    attempts = 0
    failure = None

    def register(advert, unused):
        nonlocal attempts
        attempts += 1

        def failed(error):
            nonlocal failure
            name = getattr(error, 'get_dbus_name', lambda: '')()
            reason = str(error).strip() or name or 'BlueZ rejected the advertisement'
            print(f'BLE advertisement attempt {attempts}/3 failed: {reason}', flush=True)
            if attempts < 3:
                schedule(attempts * 2, retry)
            else:
                failure = reason
                server.mainloop.quit()

        def retry():
            register(advert, unused)
            return False

        manager.advert_mngr_methods.RegisterAdvertisement(
            advert.path, options,
            reply_handler=lambda: print('Sampi BLE MIDI advertisement registered.', flush=True),
            error_handler=failed)

    manager.register_advertisement = register
    server.publish()
    if failure:
        raise SystemExit(f'BLE MIDI advertising stopped: {failure}. Check journalctl -k -b for hci0 timeouts.')


def advertise(receive):
    import dbus
    from gi.repository import GLib
    from bluezero import adapter, peripheral
    import bluetooth_adapter
    wanted = bluetooth_adapter.selected()
    local = next((r for r in adapter.Adapter.available() if not wanted or r.address.upper() == wanted), None)
    if local is None:
        raise SystemExit('No Bluetooth adapter ' + wanted)
    server = peripheral.Peripheral(local.address, local_name='Sampi')
    server.add_service(1, MIDI_UUID, True)
    server.add_characteristic(1, 1, CHAR_UUID, [], False,
                              ['read','write-without-response','notify','encrypt-write'],
                              read_callback=lambda: [], write_callback=lambda data,opts: receive(data))
    print('Starting Sampi BLE MIDI receiver. Ctrl+C to stop.', flush=True)
    publish_receiver(server, GLib.timeout_add_seconds, dbus.Dictionary({}, signature='sv'))


def advertise_midi():
    import mido
    try:
        with mido.open_output('Sampi BLE', virtual=True) as port:
            def receive(packet):
                for message in decode(packet):
                    port.send(mido.Message.from_bytes(message))

            advertise(receive)
    except ImportError as exc:
        raise SystemExit('Install with bash setup-pi.sh --ble peripheral') from exc
    except KeyboardInterrupt:
        return
