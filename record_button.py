"""One armed recorder shared by performance controllers, under the bank lock."""
import time


class RecordButton:
    DOUBLE_TAP_SECONDS = 0.4

    def __init__(self):
        self.strip = False
        self.index = 0
        self.disarms = 0
        self.reset()

    def reset(self):
        self.pad_key = self.source = self.down = self.last = None
        self.latched = self.used = False

    def disarm(self):
        self.reset()
        self.strip = False
        self.disarms += 1
        return 'Disarmed'

    def press(self, bank, source, release_events=True):
        with bank.lock:
            if bank.readonly or bank.input_offline:
                return 'Recording input unavailable'
            if self.source is not None and self.source != source:
                return 'Another record button is armed'
            if self.down is not None:
                return ''
            now = time.monotonic()
            if bank.recording:
                if bank.owner != self.owner:
                    return 'Another take is recording'
                bank.release(self.owner)
                return 'Take finished'
            double = self.source == source and self.last is not None and now <= self.last + self.DOUBLE_TAP_SECONDS
            if self.source is not None and not double:
                return self.disarm()
            self.source = source
            self.strip = True
            self.used = False
            self.down = now if release_events else None
            self.last = None if double else now
            self.latched = double
            return self.prompt

    @property
    def prompt(self):
        if not self.used:
            if self.latched:
                return 'ARMED | Latched: tap a pad'
            return 'ARMED | Hold a pad or type a number then R'
        return 'Release pad to finish' if self.pad_key is not None else 'Press Record to finish'

    @property
    def owner(self):
        return ('record-button', self.source)

    def release(self, bank, source):
        with bank.lock:
            if self.source != source or self.down is None:
                return
            # Release permits a new press without extending the double-tap window.
            self.down = None

    def slot(self, bank, slot, key=None):
        if self.source is None:
            return False
        if self.used:
            if bank.recording:
                return True
            self.reset()
            return False
        if bank.recording:
            self.reset()
            return True
        self.used = True
        # A terminal sends key-down only. Its takes still finish with R.
        if not self.latched and key is not None and key[0] != 'terminal':
            self.pad_key = key
        bank.record(slot, self.owner)
        if not bank.recording:
            self.reset()
        return True
