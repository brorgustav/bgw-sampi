"""Sequencer actions shared by the grid, editor, controllers and front panel."""

PLAY = 'Sequencer play/stop'
RECORD = 'Sequencer record'
UNDO = 'Sequencer undo'
CLICK = 'Sequencer click'
CLEAR = 'Sequencer clear'
ACTIONS = (PLAY, RECORD, UNDO, CLICK, CLEAR)
# Resolve once, from the assigned action on the physical key. Ordinary Undo
# must never fall through into the second shortcut and erase a pattern.
TEMPO_ACTIONS = {'Undo': UNDO, 'Undo latest': UNDO, UNDO: CLEAR, CLEAR: CLEAR}
EDITOR = {'seq_key_play': (PLAY, 'Space'), 'seq_key_record': (RECORD, 'R'),
          'seq_key_undo': (UNDO, 'U'), 'seq_key_click': (CLICK, 'G'),
          'seq_key_clear': (CLEAR, 'Off')}
# The remaining letters already operate the cursor, hit locks, clock or menu.
KEYS = ('Space', *'DEFGIJLORUWXZ', *'0123456789')


def perform(bank, action, enabled=None, *, button=None):
    """No simulated grid keystrokes. In particular, Record never arms audio."""
    with bank.lock:
        q = bank.seq
        if action == UNDO:
            return q.undo(bank)
        if action == CLEAR:
            return q.clear_pattern(bank)
        if action == PLAY:
            # Test the combination before a toggle can stop a running pattern.
            if enabled is None or button is not None:
                # A latching MIDI switch can stay high for an entire song.
                timed = enabled is not None and bank.cc_mode == 'value'
                if bank.record_button.sequence_chord(bank, play=True, button=button, timed=timed):
                    return 'SQ recording'
            if enabled is None or enabled != q.running:
                q.stop() if q.running else q.start()
            return 'SQ playing' if q.running else 'SQ stopped'
        if action == RECORD:
            if bank.readonly:
                return 'Read-only project'
            q.record(not q.overdub if enabled is None else enabled)
            return 'SQ recording' if q.overdub else 'SQ record off'
        if action == CLICK:
            on = not q.metronome if enabled is None else enabled
            if on != q.metronome:
                q.metronome = on
                q.click_pos = None
            return 'SQ click on' if on else 'SQ click off'
        raise ValueError('Unknown sequencer action')
