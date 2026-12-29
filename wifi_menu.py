"""Shared Wi-Fi wizard for System in the terminal and on hardware displays."""
from functools import partial

from panel_forms import Item
import wifi_setup as wifi


def open_wifi(form):
    Wizard(form)


class Wizard:
    def __init__(self, form):
        self.form = form
        self.base = len(form.stack)
        self.device = None
        self.refresh()

    def refresh(self, *, enable=False):
        self.form.worker('Checking Wi-Fi', partial(wifi.adapters, enable=enable), self.show)

    def show(self, devices):
        while len(self.form.stack) > self.base:
            self.form.pop()
        self.devices = devices
        self.select(next((d for d in devices if self.device and d.name == self.device.name), devices[0]))

    def select(self, adapter):
        self.device = adapter
        if len(self.form.stack) > self.base:
            self.form.pop()
        self.form.push('Wi-Fi / '+adapter.name, self.home)

    def home(self):
        d = self.device
        if not d.enabled:
            yield Item('Turn Wi-Fi on', partial(self.form.confirm, 'Enable Wi-Fi?', 'Turn on',
                       partial(self.refresh, enable=True), 'May reconnect saved networks'))
        else:
            yield Item('Saved networks', partial(self.list, False), 'Now: '+d.status)
            yield Item('Scan for Wi-Fi', partial(self.list, True), 'New and saved networks')
            yield Item('Hidden network', partial(self.form.push, 'Security', self.security))
        yield Item('Status  '+d.status, partial(self.form.message, d.name, d.status))
        if len(self.devices) > 1:
            yield Item('Change adapter', partial(self.form.push, 'Wi-Fi adapter', self.adapters))
        yield Item('Refresh status', self.refresh)

    def adapters(self):
        for d in self.devices:
            yield Item(d.name+'  '+d.status, partial(self.select, d))

    def list(self, scan):
        self.form.worker('Scanning Wi-Fi' if scan else 'Saved Wi-Fi',
                         partial(wifi.networks, self.device, scan=scan),
                         partial(self.results, scan))

    def results(self, scan, networks):
        if not networks:
            self.form.message('Wi-Fi', 'No networks found. Try another scan.' if scan else
                              'No saved networks. Choose Scan for Wi-Fi.')
            return

        def rows():
            for network in networks:
                connected = network.profile and network.profile == self.device.active_uuid
                yield Item(('* ' if connected else '') + network.description,
                           partial(self.join, network), 'Connected' if connected else 'Select to join')
            if scan:
                yield Item('Scan again', self.rescan)

        self.form.push('Nearby Wi-Fi' if scan else 'Saved networks', rows)

    def rescan(self):
        self.form.pop()
        self.list(True)

    def security(self):
        def name(kind):
            self.form.text('Network name', '', lambda raw: self.join(wifi.hidden(raw,kind)),
                           on_back=False)
        for kind in wifi.HIDDEN:
            yield Item(wifi.SECURITY[kind], partial(name, kind))

    def join(self, network):
        if network.profile and network.profile == self.device.active_uuid:
            self.form.message('Connected', network.title)
            return
        if not network.needs_password:
            network.validate()
        action = 'Join open ' if network.security == 'open' else 'Join '
        self.form.confirm('SSH may drop', action+network.title, partial(self.credentials, network),
                          wifi.SWITCH_WARNING)

    def credentials(self, network):
        def connect(password):
            network.validate(password)
            self.form.worker('Connecting', lambda: wifi.connect(self.device, network, password),
                             self.finish)
        if network.needs_password:
            self.form.text('Wi-Fi password', '', connect, on_back=False, secret=True)
        else:
            connect('')

    def finish(self, result):
        # Drop stale rows and the password editor before showing the new status.
        while len(self.form.stack) > self.base:
            self.form.pop()
        self.form.message('Wi-Fi', result)
