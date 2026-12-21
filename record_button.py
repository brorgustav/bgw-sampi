"""One armed recorder shared by performance controllers, under the bank lock."""
import time


class RecordButton:
    def __init__(self):
        self.latch_default = False
        self.strip = False
        self.index = 0
        self.reset()

    def reset(self):
        self.previous_source = self.source = self.down = self.last = None
        self.latched = self.used = False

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
                self.reset()
                return 'Take finished'
            double = source in (self.source, self.previous_source) and self.last is not None and now - self.last <= .4
            self.source = source
            self.strip = True
            self.used = False
            self.down = now if release_events else None
            self.last = now
            self.latched = (self.latch_default != double) if release_events else True
            return 'Choose a pad | ' + ('Latch' if self.latched else 'Hold Record')

    @property
    def owner(self):
        return ('record-button', self.source)

    def release(self, bank, source):
        with bank.lock:
            if self.source != source or self.down is None:
                return
            now = time.monotonic()
            duration = now - self.down
            self.down = None
            if not self.used and duration >= 3:
                self.latch_default = not self.latch_default
                self.reset()
                bank.live_notice = 'Single press: ' + ('Latch' if self.latch_default else 'Hold')
            elif not self.latched:
                bank.release(self.owner)
                self.source = None
                # Only a short unused press can start a double tap.
                self.last = now if not self.used and duration <= .4 else None
                self.previous_source = source

    def slot(self, bank, slot):
        if self.source is None:
            return False
        if self.used:
            if bank.recording:
                return True
            self.reset()
            return False
        self.used = True
        bank.record(slot, self.owner)
        if not bank.recording:
            self.reset()
        return True
