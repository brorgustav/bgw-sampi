"""Audio-domain comparisons for recorded performances, playback and old banks."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import zipfile

import numpy as np

from bank import Bank
from samples import Pad, put
from sequencer import Hit, Sequencer
from sequence_notes import Note, UNITS, MAX_LENGTH
import storage


def sample(rate=48000, block=113, *, pad_ab=False, **settings):
    b = Bank(rate, block, rate, pad_ab=pad_ab)
    wave = (4500*np.sin(np.arange(rate)*2*np.pi*220/rate)).astype('i2')
    put(b, 0, wave, replace(Pad(mode='gate'), **settings), 100)
    return b


def render(b, count, channels=1):
    out = np.empty((count, channels), 'i2')
    b.render(out, channels)
    return out.astype(np.int32)


def note(bank, key, velocity, source='USB'):
    bank.midi(SimpleNamespace(type='note_on', channel=0, note=key, velocity=velocity), source)


class PerformanceNotes(unittest.TestCase):
    def test_layer_pitch_survives_tuning_edits_preview_and_project_switch(self):
        from sound_layers import B_OFFSET
        import samples
        for chord in (False, True):
            with self.subTest(chord=chord), tempfile.TemporaryDirectory() as tmp:
                bank = sample(pan=-100, transpose=2, cents=-18, pad_ab=True)
                bank.ensure_b()
                put(bank, B_OFFSET, bank.audio[0, :48000].copy(),
                    Pad(mode='gate', pan=100, transpose=-4, root_note=62, cents=13), 100)
                bank.key_mode(True)
                bank.chords.configure(bank, dict(chord_enabled=chord))
                bank.bends['USB', 0] = 1.05
                bank.seq.record(True)
                note(bank, 61, 110)
                live = render(bank, 960, 2)
                note(bank, 61, 0)
                bank.stop()
                original = bank.seq.notes[0,0,0]
                self.assertEqual(len(original), 4 if chord else 1)
                for n in original:
                    self.assertIsNotNone(n.factor_b)
                    self.assertAlmostEqual(n.factor_b,
                        bank.pads[B_OFFSET].key_speed(n.pitch, 60+n.pitch) * 1.05)
                    self.assertGreater(n.length, 0)
                for side, delta in ((0, 12), (B_OFFSET, -12)):
                    samples.edit(bank, side, 'settings', dict(transpose=delta, cents=10))
                bank.stop()
                path = Path(tmp)/'pair.zip'
                storage.save(bank, 48000, path)
                other = Bank(48000, 113, 48000, pad_ab=True)
                storage.load(other, 48000, path)
                self.assertEqual(other.seq.notes[0,0,0], original)
                other.seq.start()
                replay = render(other, 960, 2)
                np.testing.assert_allclose(live, replay, atol=1)
                other.stop()
                other.seq._play_hit(other, 0, other.seq.bars[0][0][0], original, preview=True)
                preview = render(other, 960, 2)
                np.testing.assert_allclose(replay, preview, atol=1)
                with zipfile.ZipFile(path, 'a') as archive:
                    archive.getinfo(storage.b_name(0)).extra = b''
                    archive.comment = archive.comment
                with self.assertRaisesRegex(ValueError, 'layer pitch'):
                    storage.load(other, 48000, path)
                self.assertEqual(other.seq.notes[0,0,0], original)

    def test_dense_lane_layer_factors_and_strums_across_pages(self):
        b = Bank(64, 16, 48000, pad_ab=True)
        b.ensure_b()
        chord = tuple(Note(j-12, 100+j, 127, 1.1, MAX_LENGTH, j, 1.2+j/10) for j in range(16))
        for pattern in range(4):
            for step in range(64):
                b.seq.bars[pattern][step][0] = Hit(115,100,3)
                b.seq.notes[pattern, step, 0] = chord
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'dense.zip'
            storage.save(b, 48000, path)
            other = Bank(64, 16, 48000)
            storage.load(other, 48000, path)
            self.assertEqual(other.seq.notes, b.seq.notes)

    def test_pitch_velocity_release_and_chord_match_the_live_audio(self):
        for style in ('poly', 'mono', 'legato'):
            for velocity in (False, True):
                with self.subTest(style=style, velocity=velocity):
                    b = sample(key_voice=style, glide=27, attack=5, release=5, pitch=-4,
                               transpose=12, fine=6, cents=23, velocity=velocity, pan=32)
                    b.key_mode(True)
                    b.seq.record(True)
                    for n, v in zip((60, 64, 67), (64, 100, 51)):
                        note(b, n, v)
                    chunks = []
                    for n, count in ((64,3449), (67,1244), (60,888)):
                        chunks.append(render(b, count, 2))
                        note(b, n, 0)
                    chunks.append(render(b, 512, 2))
                    live = np.concatenate(chunks)
                    b.stop()
                    b.key_mode(False)
                    notes = b.seq.notes[0,0,0]
                    self.assertEqual([n.pitch for n in notes], [0,4,7])
                    self.assertEqual([round(n.length*6000/UNITS) for n in notes], [5581,3449,4693])
                    self.assertEqual([n.amount for n in notes], [64,100,51] if velocity else [127]*3)
                    b.seq.start()
                    replay = render(b, len(live), 2)
                    np.testing.assert_allclose(live, replay, atol=1)
                    self.assertFalse(replay[-100:].any())
                    self.assertFalse(b.seq.keys or b.seq.ends or b.voices)

    def test_gates_keep_musical_length_after_tempo_changes(self):
        for keys in (False, True):
            b = sample(rate=8000, block=73)
            put(b, 0, np.full(8000, 10000, 'i2'), Pad(mode='gate'), 100)
            if keys:
                b.key_mode(True)
            q = b.seq
            q.swing = 35
            q.record(True)
            note(b, 60 if keys else 48, 37)
            render(b, 1539)
            note(b, 60 if keys else 48, 0)
            b.stop()
            b.key_mode(False)
            for tempo, length in ((120,1539), (60,3078), (180,1026)):
                b.tempo = tempo
                q.start()
                out = render(b, length+233)[:,0]
                self.assertTrue((out[:length] == 10000).all())
                self.assertFalse(out[length:].any())
                self.assertFalse(q.voice_count or q.ends)
                q.stop()

    def test_sustain_disconnect_stop_and_undo(self):
        for finish in ('pedal', 'disconnect', 'record off', 'stop', 'leave keys'):
            with self.subTest(finish=finish):
                b = sample(key_loop=True)
                b.key_mode(True)
                q = b.seq
                b.pedal_action = 'Sustain'
                q.record(True)
                def pedal(value):
                    b.midi(SimpleNamespace(type='control_change', channel=0, control=b.mapping['pedal'], value=value), 'USB')
                note(b, 60, 61)
                pedal(127)
                render(b, 100)
                note(b, 60, 0)
                render(b, 200)
                self.assertTrue(q.pending)
                if finish == 'pedal':
                    pedal(0)
                elif finish == 'disconnect':
                    b.disconnect('USB')
                elif finish == 'record off':
                    q.record(False)
                elif finish == 'stop':
                    q.stop()
                else:
                    b.key_mode(False)
                self.assertFalse(q.pending)
                self.assertEqual(q.notes[0,0,0][0].length, UNITS//20)
                q.undo(b)
                self.assertFalse(q.bars[0][0] or q.notes)

    def test_external_release_follows_clock_pulses(self):
        b = sample(key_loop=True)
        b.key_mode(True)
        q = b.seq
        q.external = True
        q.midi(b, 'USB', 'start')
        q.record(True)
        q.midi(b, 'USB', 'clock')
        note(b, 60, 88)
        render(b, 300)
        q.midi(b, 'USB', 'clock')
        note(b, 60, 0)
        b.stop()
        b.key_mode(False)
        q.midi(b, 'USB', 'start')
        q.midi(b, 'USB', 'clock')
        self.assertTrue(render(b, 123).any())
        q.midi(b, 'USB', 'clock')
        self.assertFalse(render(b, 222).any())
        self.assertFalse(q.voice_count)

    def test_legacy_and_programmed_velocity_and_pitch_locks(self):
        original = dict(events=[[0,0,0,64,100,12,-100]], chain=[], bpm=120, swing=0, edit=0)
        q, _ = Sequencer.load(original)
        self.assertFalse(q.notes)
        b = sample()
        b.seq = q
        put(b, 0, np.arange(6000,dtype='i2')*10, Pad(), 100)
        q.start()
        out = render(b, 60, 2)
        np.testing.assert_allclose(out[:,0], np.arange(60)*20*64/127, atol=1)
        self.assertFalse(out[:,1].any())
        b.stop()
        b.key_mode(True)
        q.record(True)
        note(b, 60, 45)
        note(b, 64, 56)
        q.record(False)
        chords = q.notes.copy()
        q.set_hit(b, 0, 0, 0, q.bars[0][0][0]._replace(pitch=16, balance=100))
        self.assertEqual(q.notes, chords)
        q.toggle_hit(b, 0, 0)
        self.assertFalse(q.bars[0][0] or q.notes)
        q.undo(b)
        self.assertEqual(q.notes, chords)
        q.undo(b)
        self.assertEqual(q.bars[0][0][0].pitch, 4)
        q.undo(b)
        self.assertFalse(q.notes)
        self.assertEqual(q.bars[0][0][0], Hit(64,100,12,-100))

    def test_retrigger_and_overdub_retain_other_notes(self):
        b = sample(key_loop=True)
        b.key_mode(True)
        q = b.seq
        q.record(True)
        note(b, 60, 115)
        note(b, 64, 91)
        render(b, 500)
        note(b, 60, 73)
        render(b, 600)
        note(b, 60, 0)
        note(b, 64, 0)
        b.stop()
        self.assertEqual([(n.pitch,n.velocity) for n in q.notes[0,0,0]], [(4,91),(0,73)])
        earlier = q.notes.copy()
        q.record(True)
        note(b, 67, 55)
        render(b, 64)
        self.assertEqual(q.voice_count, 2)  # Skip just the monitored note.
        self.assertEqual(len(b.voices), 1)
        self.assertEqual(len(q.notes[0,0,0]), 3)
        q.undo(b)
        note(b, 67, 0)
        self.assertEqual(q.notes, earlier)
        self.assertFalse(q.pending)

    def test_held_loops_release_after_many_steps_and_shared_limit(self):
        b = sample(rate=8000, key_loop=True, loop_start=50, loop_end=74, crossfade=1)
        b.key_mode(True)
        q = b.seq
        q.record(True)
        for n in (60,64,67,72):
            note(b, n, 120)
        out = render(b, 7800)
        self.assertTrue(out[-256:].any())
        for n in (60,64,67,72):
            note(b, n, 0)
        b.stop()
        b.max_voices = 2
        q.start()
        self.assertTrue(render(b, 512).any())
        self.assertEqual(q.voice_count, 2)
        note(b, 65, 80)
        self.assertEqual(q.voice_count, 1)
        note(b, 69, 80)
        self.assertFalse(q.voice_count)
        self.assertEqual(len(b.voices), 2)
        b.stop()
        b.max_voices = 16
        q.start()
        replay = render(b, 9000)
        self.assertTrue(replay[7600:7800].any())
        self.assertFalse(replay[7800:].any())
        self.assertFalse(q.keys or q.ends)

    def test_save_reload_and_legacy_events(self):
        b = sample(rate=44100, block=257, velocity=True, transpose=-12, release=2)
        b.key_mode(True)
        b.seq.record(True)
        note(b, 60, 54)
        note(b, 67, 112, 'BLE')
        render(b, 1547)
        note(b, 60, 0)
        render(b, 497)
        note(b, 67, 0, 'BLE')
        b.stop()
        with tempfile.TemporaryDirectory() as tmp:
            filename = Path(tmp)/'tune.zip'
            storage.save(b, 44100, filename)
            with zipfile.ZipFile(filename) as archive:
                self.assertEqual(len(archive.namelist()), 16)
                legacy = json.loads(archive.getinfo(storage.name(1)).comment.split(b':',1)[1])
                self.assertEqual(legacy['events'], [[0,0,0,112,100,7,None]])
            other = Bank(44100, 127, 44100)
            storage.load(other, 44100, filename)
            self.assertEqual(other.seq.notes, b.seq.notes)
            other.seq.start()
            b.seq.start()
            np.testing.assert_allclose(render(b, 3000), render(other, 3000), atol=1)

    def test_full_bank_and_corrupt_metadata(self):
        b = Bank(64, 16, 48000)
        q = b.seq
        chord = tuple(Note(j-12, 100+j, 127, 1.2345678901234567, MAX_LENGTH) for j in range(16))
        for pattern in range(4):
            for step in range(16):
                for slot in range(16):
                    q.bars[pattern][step][slot] = Hit(115,100,3)
                    q.notes[pattern, step, slot] = chord
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'dense.zip'
            storage.save(b, 48000, path)
            other = Bank(64, 16, 48000)
            storage.load(other, 48000, path)
            self.assertEqual(other.seq.notes, q.notes)
            for part in (3, 2):
                with zipfile.ZipFile(path, 'a') as archive:
                    archive.getinfo(storage.name(part)).comment = b'missing'
                    archive.comment = archive.comment
                with self.assertRaises(ValueError):
                    storage.load(other, 48000, path)
                self.assertEqual(other.seq.notes, q.notes)

    def test_edit_chord_in_step_grid_and_panel(self):
        from panel_tools import Tools
        from sequence_ui import Editor
        from terminal_ui import Controls
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.key_mode(True)
        b.seq.record(True)
        for key in (60, 64, 67):
            note(b, key, 100)
        b.stop()
        b.key_mode(False)
        editor = Editor()
        controls = Controls(b, None)
        tools = Tools(b, 'steps')
        self.addCleanup(tools.close)
        for width, height in ((29, 8), (90, 28)):
            rows = []
            editor.draw(controls, lambda y,x,s,*_: rows.append(s[:width-x]), height, width)
            self.assertTrue(any('3 notes' in row for row in rows))
        self.assertIn('3 notes', tools.rows()[1][0])
        editor.key(controls, 'P')
        editor.key(controls, 'v')
        self.assertEqual(b.seq.bars[0][0][0], Hit(95, 100, 8))
        b.seq.start()
        render(b, 5)
        voices = b.seq.keys[0][0].voices
        for pitch in (0, 4, 7):
            self.assertAlmostEqual(voices[pitch][2], 2**((pitch+1)/12))
            self.assertEqual(voices[pitch][-1].velocity, 95)
        editor.key(controls, 'Enter')
        self.assertIn('---', tools.rows()[1][0])
        b.seq.undo(b)
        self.assertIn('3 notes', tools.rows()[1][0])

    def test_extreme_midi_tuning_survives_reload(self):
        for sign in (-1, 1):
            b = sample(transpose=sign*24, cents=sign*100)
            b.key_mode(True)
            b.seq.record(True)
            b.bends['USB', 0] = 2**(sign*2)
            b.trigger(sign*127, 100, key=('USB', 0, 64))
            b.stop()
            seq, _ = Sequencer.load(json.loads(json.dumps(b.seq.snapshot(120))))
            self.assertEqual(seq.notes, b.seq.notes)
            self.assertAlmostEqual(seq.notes[0,0,0][0].factor, 2**(sign*176/12))

    def test_reject_invalid_extra_notes_and_duplicate_offsets(self):
        valid = [0,120,127,1.,2000]
        for notes in ([valid, valid], [], [valid]*17, [[True,120,127,1.,2000]],
                      [[0,120,127,float('nan'),0]], [[0,120,127,1.,-1]], [[None,1,1,1.,0], valid]):
            data = dict(events=[[0,0,0,127,100,0,None]], chain=[], edit=0, swing=0, bpm=120,
                        notes=[[0,0,0,notes]])
            with self.assertRaises(ValueError):
                Sequencer.load(data)
