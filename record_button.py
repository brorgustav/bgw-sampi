"""One armed recorder shared by performance controllers, under the bank lock."""
import time
from typing import NamedTuple


class _TransportPress(NamedTuple):
    play: bool
    button: tuple | str | None
    deadline: float | None


class RecordButton:
    DOUBLE_TAP_SECONDS = 0.4
    CHORD_SECONDS = 0.18  # Terminals and latching MIDI switches.

    def __init__(self):
        self.strip = False
        self.index = 0
        self.disarms = 0
        self.reset()

    def reset(self):
        self.pad_key = self.source = self.down = self.last = None
        self.latched = self.used = False
        self.cancel_chord()

    def cancel_chord(self, source=None):
        if source is None:
            self.pending = self.consumed_record = None
            return

        def matches(key):
            return key == source or isinstance(key, tuple) and key[0] == source

        if self.pending and matches(self.pending.button):
            self.pending = None
        if matches(self.consumed_record):
            self.consumed_record = None

    def sequence_chord(self, bank, *, play, button, timed=False):
        """Match Record and Sequencer Play in either order under the bank lock."""
        if bank.recording or bank.readonly or self.used:
            return False
        now = time.monotonic()
        first = self.pending
        if first and first.play != play and (first.deadline is None or now <= first.deadline):
            self.reset()
            self.strip = False
            # A repeating pedal must not re-arm sampling before key-up.
            self.consumed_record = first.button if play else button
            bank.record_error = None
            bank.seq.record(True)
            return True
        # A previously released Record may still be armed for a pad.
        # It must not turn a later transport press into a chord.
        if self.source is None:
            deadline = now + self.CHORD_SECONDS if button is None or timed else None
            self.pending = _TransportPress(play, button, deadline)
        return False

    def disarm(self):
        self.reset()
        self.strip = False
        self.disarms += 1
        return 'Disarmed'

    def press(self, bank, source, release_events=True):
        with bank.lock:
            if bank.loop_pass:
                return 'Finish loop overdub first'
            if bank.readonly:
                return bank.no_record_input()
            if self.consumed_record == source:
                return ''
            # Note overdub works even if no microphone is connected. Menu
            # commands that arm audio explicitly are not physical gestures.
            gesture = release_events or source == ('terminal', None)
            if self.source is None and gesture:
                if self.sequence_chord(bank, play=False, button=source if release_events else None):
                    return 'SQ recording'
            if bank.input_offline:
                return bank.no_record_input()
            bank.record_error = None
            if self.source is not None and self.source != source:
                return 'Another record button is armed'
            if self.down is not None:
                return ''
            now = time.monotonic()
            if bank.recording:
                if bank.owner != self.owner:
                    return 'Another take is recording'
                cancelled = bank.armed
                bank.release(self.owner)
                return 'Take cancelled' if cancelled else 'Take finished'
            double = self.source == source and self.last is not None and now <= self.last + self.DOUBLE_TAP_SECONDS
            if self.source is not None and not double:
                return self.disarm()
            if double or not gesture:
                self.cancel_chord()  # A latch or menu arm is for sample capture.
            self.source = source
            self.strip = True
            bank.chord_strip = False
            self.used = False
            self.down = now if release_events else None
            self.last = None if double else now
            self.latched = double
            return self.prompt

    def instruction(self, record_key='R', waiting=False):
        # A terminal digit has no key-up, even if the record button wasn't latched.
        terminal = self.source == ('terminal', None)
        if not self.used:
            if self.latched:
                return 'Tap pad'
            return 'Choose a pad' if terminal else 'Hold pad'
        if self.pad_key is not None:
            return 'Release pad'
        if terminal:
            return record_key + (' to cancel' if waiting else ' to finish')
        return 'Record to cancel' if waiting else 'Record to stop'

    @property
    def prompt(self):
        if self.used:
            return self.instruction()
        return ('LATCH' if self.latched else 'ARMED') + ' | ' + self.instruction()

    @property
    def owner(self):
        return ('record-button', self.source)

    def release(self, bank, source):
        with bank.lock:
            if self.pending and self.pending.button == source:
                self.pending = None
            if self.consumed_record == source:
                self.consumed_record = None
            if self.source != source or self.down is None:
                return
            # Release permits a new press without extending the double-tap window.
            self.down = None

    def slot(self, bank, slot, key=None):
        if self.pending and self.pending.deadline is not None:
            self.pending = None  # A pad hit separates two terminal gestures.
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
        self.cancel_chord()
        self.used = True
        # A terminal sends key-down only. Its takes still finish with R.
        if not self.latched and key is not None and key[0] != 'terminal':
            self.pad_key = key
        bank.record(slot, self.owner)
        if bank.pads[bank.sound_slot(slot)].locked:
            # Leave record mode so the next hit cannot replace another sample.
            self.disarm()
        elif not bank.recording:
            self.reset()
        return True
