"""Sequencer actions shared by the grid, editor, controllers and front panel."""
from typing import NamedTuple
from sequence_notes import PAGE

PLAY = 'Sequencer play/stop'
RECORD = 'Sequencer record'
UNDO = 'Sequencer undo'
CLICK = 'Sequencer click'
CLEAR = 'Sequencer clear'
ACTIONS = (PLAY, RECORD, UNDO, CLICK, CLEAR)
STEP_MODES = ('Cursor only', 'Preview hits', 'Jump playback')
CURSOR, PREVIEW, JUMP = STEP_MODES
STEP_HELP = {
    CURSOR: 'Move the edit cursor and leave playback alone.',
    PREVIEW: 'Hear the hits on each step without moving playback.',
    JUMP: 'Jump playback or cue the next start when stopped.',
}
# Resolve once, from the assigned action on the physical key. Ordinary Undo
# must never fall through into the second shortcut and erase a pattern.
TEMPO_ACTIONS = {'Undo': UNDO, 'Undo latest': UNDO, UNDO: CLEAR, CLEAR: CLEAR}
EDITOR = {'seq_key_play': (PLAY, 'Space'), 'seq_key_record': (RECORD, 'R'),
          'seq_key_undo': (UNDO, 'U'), 'seq_key_click': (CLICK, 'G'),
          'seq_key_clear': (CLEAR, 'Off')}
# The remaining letters already operate the cursor, hit locks, clock or menu.
KEYS = ('Space', *'DEFGIJLORUWXZ', *'0123456789')


class StepView(NamedTuple):
    """One edit page. Copy only scalar data, never the sequencer's mutable rows."""
    pattern: int
    step: int
    length: int
    slot: int
    transport: str
    cells: tuple
    detail: str
    mode: str = CURSOR

    @property
    def column(self):
        return self.step % PAGE

    @property
    def position(self):
        return f'P{self.pattern+1}  Step {self.step+1:02}/{self.length}'

    @property
    def first(self):
        return self.step - self.column

    def marks(self):
        return ''.join('X' if hit else '+' if used else '.' for used,hit,playing in self.cells)


def step_view(bank, now, *, slot=None):
    """A temporary view from the grid, or the lane pinned by the panel editor."""
    with bank.lock:
        q = bank.seq
        p = q.edit
        if slot is None:
            if (q.browsed_at is None or bank.recording or bank.record_button.source
                    or (not bank.tempo_holds and now - q.browsed_at >= 1.6)):
                return None
            slot = bank.control_slot
            if q.browsed_pattern is not None:
                p = q.browsed_pattern
        first = q.pages[p]*PAGE
        cursor = q.cursor_for(p)
        pattern = q.bars[p]
        cells = tuple((bool(row), slot in row, q.running and p == q.pattern and q.step == first+j)
                      for j,row in enumerate(pattern[first:first+PAGE]))
        row = pattern[cursor]
        hit = row.get(slot)
        if hit:
            notes = len(q.notes.get((p,cursor,slot), ()))
            detail = (f'{notes} notes' if notes > 1 else 'Hit') + f'  Vel {hit.velocity}'
            if hit.ratchets > 1:
                detail += f' x{hit.ratchets}'
        elif row:
            detail = 'Other pads'
        else:
            detail = 'Empty'
        transport = ('REC' if q.overdub else 'PLAY') if q.running else 'STOP'
        if q.cue == (p, cursor):
            transport = 'CUED'
        if q.running and q.step >= 0:
            transport += f' {q.pattern+1}:{q.step+1:02}'
        return StepView(p, cursor, q.lengths[p], slot, transport, cells, detail, bank.tempo_steps)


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
