"""Read-only live performance snapshots. Called only by the UI and displays."""
from typing import NamedTuple
from midi_settings import note_name
from key_voices import source_key
from sound_layers import label as sound_label


def fit(items, width):
    """Truncate between note names. Never turn C# into C on a small display."""
    if not items:
        return '--'
    text = ' '.join(items)
    if len(text) <= width:
        return text
    for n in range(len(items)-1, -1, -1):
        text = (' '.join(items[:n]) + f' +{len(items)-n}').strip()
        if len(text) <= width:
            return text
    return ''


class Dashboard(NamedTuple):
    voices: int
    notes: tuple
    held: int
    cpu: str
    audio: str
    levels: tuple
    clips: tuple
    status: str

    def summary(self, width):
        if width >= 53:
            held = f'Held {self.held}  ' if width >= 70 else ''
            text = f'Voices {self.voices}  {held}CPU {self.cpu}  Audio {self.audio}  Notes '
        elif width >= 34:
            text = f'Voices {self.voices}  CPU {self.cpu}  '
        else:
            text = f'V{self.voices} CPU {self.cpu} '
        return text + fit(self.notes, width-len(text))

    def character(self):
        amount = 'Off' if self.levels[0] < 0 else str(round(self.levels[0]*100/32768))
        return f'V{self.voices} C{self.cpu} I{amount}'[:16], fit(self.notes,16) if self.notes else self.status[:16]


def snapshot(bank, monitor, now):
    # Temperature, /proc, and PortAudio properties are sampled outside the
    # renderer and the bank lock. Reuse the same cached data as Warnings.
    cpu = audio = '--'
    if hasattr(monitor, 'sample_vitals'):
        monitor.sample_load(now)
        monitor.sample_vitals(now)
        cpu = next((s[4:] for s in monitor.vitals.split(' | ')
                    if s.startswith('CPU ') and s.endswith('%')), '--')
        if monitor.streams[1] is not None:
            audio = f'{monitor.loads[1]:.0%}'
    with bank.lock:
        q = bank.seq
        notes = [env.key_name for _,group in bank.key_group.active
                 for _,_,_,env in group.voices.values() if env.key_name]
        notes.extend(note_name(bank.mapping['root'] + pitch + pad.transpose)
                     for group,pad in q.keys.values() for pitch in group.voices)
        notes = tuple(dict.fromkeys(notes))
        held = (len(bank.chords.held) if bank.chords.enabled else
                len({source_key(key) for key in bank.key_group.down}))
        voices = bank.active_voices
        levels = (-1 if bank.input_offline or bank.readonly else int(bank.peak), int(bank.out_peak))
        clips = (now < bank.input_clip_until, now < bank.output_clip_until)
        if bank.target is not None:
            status = f'{"ARM" if bank.armed else "REC"} {sound_label(bank.target)}'
        elif bank.loop_pass:
            status = f'DUB {sound_label(bank.loop_pass.source.slot)}'
        elif q.running:
            status = f'{"REC" if q.overdub else "PLAY"} P{q.pattern+1} Step {max(q.step+1,1):02}'
        elif bank.chromatic is not None and not bank.slice_count:
            status = 'Keys ' + bank.key_pad_label()
            if any(bank.pads[j].key_loop for j in bank.sounds(bank.chromatic)):
                status += ' Loop'
        else:
            status = f'Pad {sound_label(bank.edit_slot)}   Loops {sum(bank.looping)}'
        if getattr(getattr(bank,'mix_writer',None),'active',False):
            status = 'WAV ' + status
    return Dashboard(voices, notes, held, cpu, audio, levels, clips, status)
