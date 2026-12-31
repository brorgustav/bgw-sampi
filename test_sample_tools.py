from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import numpy as np

from bank import Bank
import grid_keys
from input_router import Inputs
from pad_audio import LoopPass, Source
import sample_analysis as analysis
from sample_tools import SampleTools
from samples import Pad, put
import storage
from terminal_ui import Controls
from test_sequence_notes import render
from test_standalone import fixture


def tone(hz=440, rate=48000, amplitude=14000):
    return (np.sin(np.arange(rate)*hz*2*np.pi/rate)*amplitude).astype('i2')


def attacks():
    audio = np.zeros(48000,'i2')
    audio[500::12000] = [-32768, 16000, 27000, 10000]
    return audio


def complete(page):
    page.screen()
    if page.job:
        page.job.result(5)
    page.screen()
    if page.mode == 'error':
        raise AssertionError(page.problem)


class AnalysisTests(unittest.TestCase):
    def test_pitch_and_confidence(self):
        for rate in (16000,44100,48000,96000,192000):
            for hz, note, cents in [(55,33,0),(261.6256,60,0),(446.,69,23),(1610,91,46)]:
                with self.subTest(rate=rate,hz=hz):
                    p = analysis.pitch(tone(hz,rate),rate)
                    self.assertEqual(p.note,note)
                    self.assertLessEqual(abs(p.cents-cents),3)
                    self.assertGreater(p.confidence,.90)
        self.assertEqual(analysis.pitch(tone(220)+tone(440),48000).note,57)

    def test_silence_noise_short_and_changing_pitch(self):
        noise = np.random.default_rng(42).integers(-10000,10000,48000,dtype=np.int16)
        for data in (np.zeros(48000,'i2'),noise,tone()[:20],np.ones(48000,'i2')*512):
            self.assertIsNone(analysis.pitch(data,48000))
            self.assertFalse(analysis.loops(data,48000))
        self.assertIsNone(analysis.pitch(np.r_[tone(440),tone(220)],48000))
        self.assertFalse(analysis.transients(np.zeros(48000,'i2'),48000))

    def test_attacks_and_sustained_pitch(self):
        points = analysis.transients(attacks(),48000)
        self.assertEqual(len(points),4)
        cuts = analysis.cuts(points,48000,4)
        self.assertEqual(cuts[-1][1],48000)
        for i, (start,end) in enumerate(cuts):
            hit = i*12000+500
            self.assertLessEqual(start,hit)
            self.assertLessEqual(hit-start,60)
            self.assertLess(hit,end)
        self.assertLessEqual(len(analysis.transients(tone(110),48000)),1)

    def test_short_impulses_restricted_to_empty_pads_and_undo(self):
        b = Bank(48000,128,48000)
        b.pad_layout = 'Piano'
        put(b,0,attacks(),Pad(trim_start=100,trim_end=47000),87)
        b.pads[1] = Pad(locked=True)
        for i in range(2,15):
            put(b,i,[100],Pad(),100)
        src = Source(b,0)
        points = analysis.transients(src.audio,48000)
        self.assertEqual(src.empty(b),(15,16,17,18))
        spans = analysis.cuts(points,len(src.audio),4)
        with self.assertRaises(ValueError):
            src.chop(b,spans,(1,16,17,18))
        src.chop(b,spans,src.empty(b))
        for i, (a,z) in enumerate(spans,15):
            self.assertEqual(b.lengths[i],z-a)
            self.assertEqual(b.levels[i],87)
            np.testing.assert_array_equal(b.audio[i,:z-a],src.audio[a:z])
        self.assertTrue(b.restore())
        self.assertEqual(src.empty(b),(15,16,17,18))
        self.assertTrue(b.redo())
        self.assertFalse(src.empty(b))
        np.testing.assert_array_equal(b.audio[0],attacks())

    def test_find_loop_pins_only_after_accepting(self):
        b = Bank(48000,128,48000)
        put(b,0,tone(330),Pad(trim_start=800,trim_end=45760),100)
        src = Source(b,0)
        match = analysis.loops(src.audio,48000)[0]
        self.assertGreater(match.match,.99)
        self.assertTrue(0 <= match.start < match.end <= len(src.audio))
        self.assertEqual(len(src.seam(match)),32000)
        self.assertEqual(b.loop_bounds(0),b.bounds(0))
        src.pin(b,match)
        self.assertEqual(b.loop_bounds(0),(match.start+800,match.end+800))
        self.assertFalse(b.looping[0])
        b.restore()
        self.assertEqual(b.loop_bounds(0),b.bounds(0))
        b.edit(0,'reverse')
        with self.assertRaises(ValueError):
            src.pin(b,match)

    def test_root_is_local_to_key_mode_and_survives_reload(self):
        b = Bank(48000,128,48000)
        put(b,0,tone(446),Pad(),100)
        src = Source(b,0)
        pitch = analysis.pitch(src.audio,48000)
        src.tune(b, pitch.note, pitch.cents)
        self.assertEqual(b.mapping['root'],60)
        self.assertEqual(b.pads[0].speed,1)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'roots.zip'
            storage.save(b,48000,path)
            storage.load(b,48000,path)
        b.key_mode(True)
        b.trigger(9, key=('K',9))
        speed = next(iter(b.key_group.groups[0].voices.values()))[2]
        self.assertAlmostEqual(speed*446,440,delta=.2)
        b.stop()
        b.key_mode(False)
        b.record(0)
        b.capture(np.full(240,1500,'i2'),1)
        b.release()
        self.assertEqual(b.pads[0].root_note,-1)
        b.restore()
        self.assertEqual(b.pads[0].root_note,69)
        for fields in (dict(root_note=128),dict(root_note=True),dict(root_cents=20),
                       dict(root_note=50,root_cents=90)):
            with self.assertRaises(ValueError):
                Pad(**fields)


class OverdubTests(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(500, 19,1000,preroll_ms=0)
        put(b,0,np.full(200,1000,'i2'),Pad(loop_start=50,loop_end=150),100)
        self.src = Source(b,0)

    def test_one_cycle_punch_in_compare_and_keep(self):
        b = self.b
        b.toggle_loop(0)
        render(b,61)
        take = LoopPass(b,self.src)
        self.assertEqual((take.wait,take.length),(39,100))
        b.capture(np.full(39,9000,'i2'),1)
        b.capture(np.full(110,2000,'i2'),1)
        self.assertTrue(take.done)
        result, clipped = take.mix(50,0)
        self.assertFalse(clipped)
        self.assertEqual(result[100],2000)
        self.assertEqual((result[49],result[150]),(1000,1000))
        take.compare(b,result)
        self.assertEqual(render(b,8)[0,0],2000)
        take.compare(b)
        self.assertEqual(render(b,8)[0,0],1000)
        pos = b.positions[0]
        take.keep(b,result)
        take.close(b)
        self.assertEqual(b.positions[0],pos)
        self.assertTrue(b.looping[0])
        self.assertEqual(b.audio[0,100],2000)
        b.restore()
        self.assertEqual(b.audio[0,100],1000)
        b.redo()
        self.assertEqual(b.audio[0,100],2000)
        self.assertEqual(b.loop_bounds(0),(50,150))

    def test_pitched_synced_loop_and_alignment(self):
        b = self.b
        b.pads[0] = replace(b.pads[0],pitch=-12)
        b.tempo, b.sync = 120,True
        b.toggle_loop(0)
        render(b,300)
        take = LoopPass(b,Source(b,0))
        self.assertEqual((take.wait, take.length),(200,200))
        b.capture(np.zeros(200,'i2'),1)
        b.capture(np.arange(200,dtype='i2')*10,1)
        result, _ = take.mix(100,10)
        self.assertEqual(result[90],1900)
        take.compare(b,result)
        self.assertEqual(render(b,281)[-1,0],1900)
        take.close(b)
        self.assertIsNone(b.loop_review)
        self.assertTrue(b.looping[0])

    def test_input_loss_and_cancel_preserve_original(self):
        b = self.b
        for reason in ('cancel','disconnect','stop'):
            b.input_changed(True)
            take = LoopPass(b,Source(b,0))
            b.capture(np.full(10,2000,'i2'),1)
            b.record(1)
            self.assertFalse(b.recording)
            if reason=='disconnect':
                b.input_changed(False)
            elif reason=='stop':
                b.stop()
            take.close(b)
            self.assertFalse(b.looping[0])
            self.assertFalse(b.loop_pass or b.loop_review or b.previous)
            self.assertFalse(take.done)
            self.assertEqual(b.audio[0,70],1000)

    def test_bluetooth_record_only_monitor_and_clipping(self):
        b = self.b
        router = b.inputs = Inputs(b,19,'Bluetooth',None,None)
        router.set_monitor(20,True)
        take = LoopPass(b,self.src)
        self.assertTrue(router.monitoring)
        router.feed(1,np.full(100,32767,'i2'),1)
        self.assertTrue(take.done)
        self.assertFalse(router.monitoring)
        self.assertTrue(take.mix(100,0)[1])
        self.assertFalse(take.mix(20,0)[1])
        take.close(b)

    def test_retrigger_cancels_pass_but_leaves_the_new_loop(self):
        b = self.b
        take = LoopPass(b,self.src)
        b.play(0)
        b.capture(np.zeros(100,'i2'),1)
        self.assertEqual(take.error,'Loop changed')
        take.close(b)
        self.assertTrue(b.looping[0])
        self.assertFalse(b.previous)

    def test_stopped_or_retriggered_preview_cannot_overwrite_the_sample(self):
        b = self.b
        for action in ('stop', 'restart', 'retrigger'):
            with self.subTest(action=action):
                b.stop()
                take = LoopPass(b, self.src)
                b.capture(np.full(100, 2000, 'i2'), 1)
                result, _ = take.mix(50, 0)
                take.compare(b, result)
                b.play(1)
                self.assertIsNotNone(b.loop_review)
                if action == 'retrigger':
                    b.play(0)
                else:
                    b.stop()
                    if action == 'restart':
                        b.toggle_loop(0)
                self.assertIsNone(b.loop_review)
                for method in (take.compare, take.keep):
                    with self.assertRaisesRegex(ValueError, 'stopped or restarted'):
                        method(b, result)
                take.close(b)
                self.assertFalse(b.previous)
                self.assertEqual(b.audio[0, 100], 1000)
                self.assertEqual(b.looping[0], action != 'stop')
                self.assertEqual(render(b, 120).max(), 0 if action == 'stop' else 1000)

    def test_review_page_leaves_a_restarted_loop_playing_the_original(self):
        b = self.b
        page = SampleTools(b, 0)
        self.addCleanup(page.close)
        page.index = 3
        page.key('B')
        page.key('B')
        b.capture(np.full(100, 2000, 'i2'), 1)
        complete(page)
        self.assertEqual(page.mode, 'mix')
        b.play(0)
        page.screen()
        self.assertEqual(page.mode, 'error')
        self.assertIn('restarted', page.problem)
        self.assertTrue(b.looping[0])
        self.assertEqual(render(b, 120).max(), 1000)

    def test_signed_full_scale_is_valid_on_an_unmodified_pass(self):
        b = self.b
        b.audio[0,70] = -32768
        take = LoopPass(b,self.src)
        b.capture(np.full(100,-1,'i2'),1)
        self.assertFalse(take.mix(0,0)[1])
        self.assertTrue(take.mix(100,0)[1])
        take.close(b)

    def test_protection_and_no_stale_result(self):
        b = self.b
        b.toggle_sample_lock(0)
        with self.assertRaises(ValueError):
            LoopPass(b,Source(b,0))
        b.toggle_sample_lock(0)
        take = LoopPass(b,Source(b,0))
        b.capture(np.full(100,2000,'i2'),1)
        result, _ = take.mix(50,0)
        b.edit(0,'reverse')
        with self.assertRaises(ValueError):
            take.keep(b,result)
        take.close(b)
        self.assertEqual(b.audio[0,100],1000)


class SamplePages(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(48000,128,48000)
        put(b,0,tone(),Pad(),100)
        self.page = SampleTools(b,0)
        self.addCleanup(self.page.close)

    def test_terminal_pitch_and_cancel(self):
        b = self.b
        c = Controls(b, None)
        grid_keys.run(c, 'Sample tools')
        page = c.sample_tools
        for key in 'YYB':
            page.key(key)
        complete(page)
        self.assertIn('A4',page.rows()[1][1])
        page.index = 3
        page.key('B')
        self.assertIsNotNone(b.library_preview)
        c.press(chr(27))
        self.assertIsNone(b.library_preview)
        c.press(chr(27))
        self.assertIsNone(c.sample_tools)
        self.assertEqual(b.pads[0].root_note,-1)

    def test_fine_only_preview_and_key_mode_keep_the_recorded_octave(self):
        for hz, target in ((223, 220), (875, 880)):
            with self.subTest(hz=hz), tempfile.TemporaryDirectory() as d:
                b = Bank(48000, 128, 48000)
                raw = tone(hz)
                original = Pad(name='Clip', root_note=48, root_cents=7, fine=12,
                               trim_start=240, attack=5, release=5)
                put(b, 0, raw, original, 71)
                page = SampleTools(b, 0)
                self.addCleanup(page.close)
                page.index = 2
                page.key('B')
                complete(page)
                fine = -page.pitch.cents
                self.assertLessEqual(abs(fine), 50)
                page.note = 24  # The editable root must not influence fine tuning.
                page.index = page.rows()[1].index(f'Hear fine {fine:+}c')
                page.key('B')
                self.assertAlmostEqual(analysis.pitch(page.preview, 48000).hz, target, delta=.5)
                self.assertEqual(b.pads[0], original)
                page.index = page.rows()[1].index('Tune cents only')
                self.assertEqual(page.key('B'), f'Fine {fine:+}c')
                page.close()
                tuned = replace(original, fine=fine, root_note=-1, root_cents=0)
                self.assertEqual(b.pads[0], tuned)
                self.assertEqual(b.levels[0], 71)
                self.assertAlmostEqual(hz*tuned.speed, target, delta=.5)
                self.assertTrue(b.restore())
                self.assertEqual(b.pads[0], original)
                self.assertTrue(b.redo())
                Source(b, 0).fine_tune(b, page.pitch)
                self.assertEqual(b.pads[0], tuned)
                path = Path(d)/'fine.zip'
                storage.save(b, 48000, path)
                storage.load(b, 48000, path)
                self.assertEqual(b.pads[0], tuned)
                np.testing.assert_array_equal(b.audio[0, :len(raw)], raw)
                b.key_mode(True)
                b.trigger(0, key=('K', 0), midi_note=b.mapping['root'])
                speed = next(iter(b.key_group.groups[0].voices.values()))[2]
                self.assertAlmostEqual(speed*hz, target, delta=.5)

    def test_fine_only_protects_manual_offsets_and_stale_or_locked_pads(self):
        b = self.b
        original = Pad(pitch=3, transpose=-2, cents=4)
        put(b, 0, tone(446), original, 100)
        src = Source(b, 0)
        pitch = analysis.pitch(src.audio, src.rate)
        src.fine_tune(b, pitch)
        self.assertEqual(b.pads[0], replace(original, fine=-pitch.cents))
        with self.assertRaisesRegex(ValueError, 'changed'):
            src.fine_tune(b, pitch)
        b.toggle_sample_lock(0)
        with self.assertRaisesRegex(ValueError, 'unlocked'):
            Source(b, 0).fine_tune(b, pitch)

    def test_explicit_c4_preview_and_set_root_remain_available(self):
        page = self.page
        page.index = 2
        page.key('B')
        complete(page)
        page.index = page.rows()[1].index('Hear as C4')
        page.key('B')
        self.assertAlmostEqual(analysis.pitch(page.preview, 48000).hz, 261.63, delta=.5)
        page.index = page.rows()[1].index('Set root A4')
        self.assertEqual(page.key('B'), 'Root A4')
        self.assertEqual(self.b.pads[0].root_note, 69)

    def test_unpitched_sample_offers_no_correction_but_can_clear_old_root(self):
        b = self.b
        put(b, 0, attacks(), Pad(root_note=42, root_cents=20), 100)
        page = SampleTools(b, 0)
        self.addCleanup(page.close)
        page.index = 2
        page.key('B')
        complete(page)
        rows = page.rows()[1]
        self.assertIn('No steady note', rows)
        self.assertNotIn('Tune cents only', rows)
        self.assertEqual(b.pads[0].root_note, 42)
        page.index = next(i for i, row in enumerate(rows) if row.startswith('Clear root'))
        self.assertEqual(page.key('B'), 'Root cleared')
        self.assertEqual((b.pads[0].root_note, b.pads[0].root_cents), (-1, 0))

    def test_standalone_opens_and_closes(self):
        p = fixture()
        self.addCleanup(p.close)
        p.enter()
        p.group = tuple(p.groups).index('Pad')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Pad tools')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Tools & slices')
        p.navigate('B')
        p.row = p.groups['Pad'].index('sample_tools')
        p.navigate('B')
        self.assertIsInstance(p.tool,SampleTools)
        self.assertIn('Auto chop',p.tool.screen()[1])
        p.navigate('A')
        self.assertIsNone(p.tool)

    def test_chop_and_discard_dub(self):
        page, b = self.page,self.b
        b.audio[0,:48000] = attacks()
        page.key('B')
        complete(page)
        self.assertEqual(page.count,4)
        page.index = 3
        self.assertIn('4 slices',page.key('B'))
        b.restore()
        page.back()
        for key in 'YYYBB':
            page.key(key)
        b.capture(np.full(48000,500,'i2'),1)
        complete(page)
        self.assertEqual(page.mode,'mix')
        page.key('A')
        self.assertFalse(b.loop_pass or b.loop_review)
        self.assertFalse(b.looping[0])
        np.testing.assert_array_equal(b.audio[0],attacks())
