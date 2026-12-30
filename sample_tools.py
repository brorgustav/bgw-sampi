"""Preview-first sample tools shared by the terminal, LCD and OLED."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from control_page import Page
from sound_layers import label as sound_label
from midi_settings import note_name
from pad_audio import LoopPass, Source
import sample_analysis as analyze
from ui_errors import ERRORS, explain


class SampleTools(Page):
    kind = 'sample_tools'
    titles = ('Auto chop', 'Find loop', 'Detect pitch', 'Overdub loop')
    sensitivity = ('Strong', 'Normal', 'Soft')

    def __init__(self, bank, slot):
        super().__init__(bank)
        self.src = Source(bank, slot)
        self.mode = 'main'
        self.job = self.pool = self.preview = self.take = None
        self.gain, self.align = 50, 0
        self.sense = 1

    def silence(self):
        if self.preview is not None:
            self.b.stop_preview(self.preview)
            self.preview = None

    def close(self):
        self.silence()
        if self.take:
            self.take.close(self.b)
            self.take = None
        if self.job:
            self.job.cancel()
            self.job = None
        if self.pool:
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.pool = None

    def back(self):
        if self.mode == 'main':
            return ''
        self.close()
        self.index = self.home
        self.mode = 'main'
        self.editing = False

    def run(self, mode, func, *args):
        self.silence()
        worker = self.b.processing
        if not worker:
            if not self.pool:
                self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sample tools')
            worker = self.pool
        self.job = worker.submit(func, *args)
        self.mode, self.index, self.editing = mode, 0, False

    def poll(self):
        if self.mode == 'capture':
            if self.take.error:
                raise ValueError(self.take.error)
            if self.take.done:
                self.run('mix', self.take.mix, self.gain, self.align)
        if self.mode == 'mix' and not self.job:
            with self.b.lock:
                self.take.check_review(self.b)
        if not self.job or not self.job.done():
            return
        job, self.job = self.job, None
        result = job.result()
        self.src.check(self.b)
        if self.mode == 'chop':
            self.points, self.part = result, 0
            self.targets = self.src.empty(self.b)
            self.count = min(len(result), len(self.targets))
        elif self.mode == 'loop':
            self.matches, self.part = result, 0
        elif self.mode == 'pitch':
            self.pitch = result
            if result:
                self.note = result.note
        elif self.mode == 'mix':
            self.mix, self.clipped = result
            self.take.compare(self.b, self.mix)
            self.hearing = True
            self.applied = self.gain, self.align

    def screen(self):
        try:
            self.poll()
        except ERRORS + (MemoryError,) as exc:
            self.close()
            self.mode, self.index = 'error', 0
            self.problem = explain(exc) or 'Out of memory'
        return super().screen()

    def character(self, detail, now):
        title, rows, index, hint = detail
        return title[:16], (self.message if self.until > now else rows[index])[:16]

    def rows(self):
        title = f'Pad {sound_label(self.src.slot)}'
        if self.mode == 'main':
            return title+' tools', self.titles
        if self.mode == 'error':
            import textwrap
            return 'Cannot continue', textwrap.wrap(self.problem,16)
        if self.job:
            return 'Analyzing...' if self.mode != 'mix' else 'Mixing...', ['Cancel']
        if self.mode == 'chop':
            rows = ['Hits  '+self.sensitivity[self.sense]]
            if self.count < 2:
                return 'Auto chop', rows + ['Need 2 free pads' if len(self.targets)<2 else 'No clear hits']
            rows += [f'Slices   {self.count}/{len(self.points)}', f'Listen  {self.part+1:02} / {self.count:02}',
                     f'Write {self.count} pads']
            for start in range(0,self.count,4):
                rows.append('To '+' '.join(f'{sound_label(i)}' for i in self.targets[start:min(start+4,self.count)]))
            return title+' chop', rows
        if self.mode == 'loop':
            if not self.matches:
                return 'Find loop', ['No stable seam','Try longer trim']
            a, z, strength = self.matches[self.part]
            return 'Find loop', [f'Match {self.part+1}/{len(self.matches)} {strength:.0%}', 'Hear join', 'Pin loop',
                                 f'{(z-a)/self.src.rate:.3f}s', f'From {a+self.src.start}', f'To {z+self.src.start}']
        if self.mode == 'pitch':
            old = self.src.pad.root_note
            rows = ['No steady note', 'Try solo audio']
            if self.pitch:
                root = note_name(self.note)
                rows = [f'{self.pitch.hz:.1f} Hz {self.pitch.cents:+}c', f'Root  {root}', 'Listen original',
                        f'Hear fine {-self.pitch.cents:+}c', 'Tune cents only',
                        'Hear as C4', f'Set root {root}']
            if old >= 0:
                rows.append('Clear root '+note_name(old))
            return 'Detect pitch', rows
        if self.mode == 'capture':
            progress = self.take.written/self.take.length
            return 'Next loop...' if self.take.wait else f'Overdub {progress:.0%}', ['Cancel pass']
        controls = [f'Layer    {self.gain}%', f'Advance {self.align:+}ms']
        if self.mode == 'mix':
            title = 'Clip! Lower gain' if self.clipped else 'Mix' if self.hearing else 'Original'
            action = ('Preview changes' if (self.gain,self.align) != self.applied else
                      'Hear original' if self.hearing else 'Hear mix')
            return title, [action, *controls, 'Keep overdub', 'Discard']
        return title+' dub', ['Record one loop', *controls]

    def _listen(self, audio):
        with self.b.lock:
            self.src.check(self.b)
            self.preview = audio
            self.b.start_preview(audio)

    def slices(self):
        return analyze.cuts(self.points, len(self.src.audio), self.count)

    def listen_slice(self):
        a, z = self.slices()[self.part]
        self._listen(self.src.audio[a:z].copy())

    def hear_pitch(self, semitones):
        from recording import Interpolator
        n = min(len(self.src.audio), self.src.rate*2)
        speed = 2**((semitones-self.pitch.cents/100)/12)
        self._listen(Interpolator(n).render(self.src.audio, np.arange(n), 0, speed, False))

    def select(self):
        j, src = self.index, self.src
        mode = self.mode
        if self.job or mode in ('error','capture'):
            return self.back()
        if mode == 'main':
            with self.b.lock:
                src.check(self.b)
            self.home = j
            if j == 0:
                self.run('chop', analyze.transients, src.audio, src.rate, self.sense)
            elif j == 1:
                self.run('loop', analyze.loops, src.audio, src.rate)
            elif j == 2:
                self.run('pitch', analyze.pitch, src.audio, src.rate)
            else:
                self.mode, self.index = 'dub', 0
        elif mode == 'chop':
            if not j or (self.count >= 2 and j in (1,2)):
                self.editing = True
                self.old_sense = self.sense
                if j == 2:
                    self.listen_slice()
            elif j == 3:
                src.chop(self.b, self.slices(), self.targets[:self.count])
                return f'Created {self.count} slices'
        elif mode == 'loop' and self.matches:
            if j == 0:
                self.editing = True
            elif j == 1:
                self._listen(src.seam(self.matches[self.part]))
            elif j == 2:
                src.pin(self.b, self.matches[self.part])
                return 'Loop pinned'
        elif mode == 'pitch':
            if self.rows()[1][j].startswith('Clear root'):
                src.tune(self.b, -1, 0)
                return 'Root cleared'
            if self.pitch:
                if j == 1:
                    self.editing = True
                elif j == 2:
                    self._listen(src.audio[:src.rate*2].copy())
                elif j == 3:
                    self.hear_pitch(0)
                elif j == 4:
                    src.fine_tune(self.b, self.pitch)
                    return f'Fine {-self.pitch.cents:+}c'
                elif j == 5:
                    self.hear_pitch(60-self.note)
                elif j == 6:
                    src.tune(self.b, self.note, self.pitch.cents)
                    return 'Root '+note_name(self.note)
        elif mode in ('mix','dub'):
            if j in (1,2):
                self.editing = True
            elif mode == 'dub':
                self.take = LoopPass(self.b, src)
                self.mode = 'capture'
            elif j == 4:
                self.back()
            elif self.applied != (self.gain,self.align):
                self.run('mix', self.take.mix, self.gain, self.align)
            elif j == 0:
                self.take.compare(self.b, None if self.hearing else self.mix)
                self.hearing = not self.hearing
            elif j == 3:
                if self.clipped:
                    return self.say('Lower layer gain')
                self.take.keep(self.b, self.mix)
                return 'Overdub kept'

    def key(self, key):
        previous = self.editing
        result = super().key(key)
        if previous and not self.editing and self.mode == 'chop' and self.sense != self.old_sense:
            self.run('chop', analyze.transients, self.src.audio, self.src.rate, self.sense)
        return result

    def adjust(self, delta, raw=None):
        j = self.index
        if self.mode == 'chop':
            if j == 0:
                self.sense = self.value(self.sense, 0, 2, delta, raw)
            elif j == 1:
                self.count = self.value(self.count, 2, min(len(self.targets),len(self.points)), delta, raw)
                self.part = 0
            else:
                self.part = self.value(self.part, 0, self.count-1, delta, raw)
                self.listen_slice()
        elif self.mode == 'loop':
            self.part = self.value(self.part, 0, len(self.matches)-1, delta, raw)
            self._listen(self.src.seam(self.matches[self.part]))
        elif self.mode == 'pitch':
            self.note = self.value(self.note, 0, 127, delta, raw)
        elif j == 1:
            self.gain = self.value(self.gain, 0, 100, delta*5, raw)
        else:
            self.align = self.value(self.align, -500, 500, delta*5, raw)
