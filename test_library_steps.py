"""Grid shortcut through real controller routing, WAV loading and rendering."""
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np

import audio_settings
import calculator
import controllers
from pad_navigation import Router
from sample_library import Library, LAST_SAMPLE
import samples
from terminal_ui import Controls
from test_sequence_notes import render
from test_standalone import fixture


class LibraryShortcut(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        prefs = patch.object(audio_settings, 'ROOT', self.root/'config')
        prefs.start()
        self.addCleanup(prefs.stop)
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.b.sample_dir = str(self.root/'WAVs')
        self.steps = self.b.library_steps
        self.c = self.p.controls = Controls(self.b, self.p.gain, True)
        self.hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(self.hub.close)
        self.router = Router(self.hub, {'nav_enabled': True}, headless=True)
        self.pad = controllers.profile('test', True)
        self.pad['keys'].update({'0': 'Sample library', '+': 'Navigate Up', '-': 'Navigate Down',
                                 '2': 'Page pad 2'})
        self.wav('A', 1000)
        self.wav('B', 2000)
        self.wav('C', 3000)

    def wav(self, name, value, frames=500):
        path = Path(self.b.sample_dir)/(name+'.wav')
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), 'wb') as out:
            out.setparams((1, 2, self.b.sample_rate, frames, 'NONE', ''))
            out.writeframes(np.full(frames, value, '<i2').tobytes())
        return path

    def send(self, key, src='pad:a'):
        self.router.handle((key, self.pad, src), 1)
        self.p.poll()

    def tap(self, key):
        self.send(key)
        self.send(calculator.KeyUp(key))

    def settle(self):
        for _ in range(3):
            self.p.poll()
            if self.steps.job is None:
                return
            self.steps.job.exception(timeout=2)  # Let the panel handle failed reads.
        self.fail('Library did not settle')

    def test_tap_browses_but_hold_replaces_only_the_selected_pad_and_previews(self):
        b = self.b
        b.select_slot(3)
        b.sample_preview = False  # This command is an explicit audition.
        original = samples.snapshot(b, 3)
        samples.copy_slot(b, 0)
        clipboard = b.clipboard
        initial = b.version
        self.send('0')
        self.assertFalse(self.p.modal)
        self.assertEqual(self.p.shortcut.title, 'Sample library')
        self.send('+')
        self.send(calculator.KeyUp('0'))
        self.router.tick(5)
        self.send(calculator.KeyUp('+'))
        self.settle()
        self.assertFalse(self.p.modal or self.router.strip_repeat or self.router.held)
        self.assertEqual((b.control_slot, b.version, b.pads[3].name), (3, initial+1, 'A'))
        self.assertEqual(b.library_notice[1:], ('Pad 04', 'A'))
        self.assertIs(b.clipboard, clipboard)
        self.assertFalse(any(b.looping))
        np.testing.assert_array_equal(render(b,16), 1000)
        self.assertTrue(b.restore())
        self.assertIsNone(b.library_preview)
        self.assertEqual(b.pads[3], original[2])
        np.testing.assert_array_equal(b.audio[3,:b.lengths[3]], original[1])
        self.tap('0')
        self.assertTrue(self.p.library_open)
        self.assertEqual(self.p.tool.highlight.name, 'A.wav')

    def test_mapping_both_directions_wrap_and_reuse_one_folder_index(self):
        b = self.b
        self.router.headless = self.c.headless = False
        self.pad['keys'] = {'Row 0':'Sample library', 'Escape':'Navigate Up', 'Tab':'Navigate Down'}
        self.send('Row 0')
        with patch.object(samples, 'library_files', wraps=samples.library_files) as scan:
            for key, name, value in [('Tab','C',3000), ('Escape','A',1000),
                                     ('Escape','B',2000), ('Tab','A',1000)]:
                self.tap(key)
                self.settle()
                self.assertEqual(b.pads[0].name, name)
                self.assertEqual(int(render(b, 1)[0,0]), value)
                self.assertFalse(self.p.modal)
            self.assertEqual(scan.call_count, 1)
        self.send(calculator.KeyUp('Row 0'))
        self.assertFalse(self.p.modal)
        self.assertEqual(Library(b).cursor, 0)

    def test_shortcut_skips_browser_labels_and_sees_files_added_between_holds(self):
        with patch.object(Library, 'label', side_effect=AssertionError('built hidden browser rows')):
            self.send('0')
            self.tap('+')
            self.settle()
            self.assertEqual(self.b.pads[0].name, 'A')
            self.send(calculator.KeyUp('0'))
            self.wav('AA', 1500)
            self.send('0')
            self.tap('+')
            self.settle()
            self.assertEqual(self.b.pads[0].name, 'AA')
            self.send(calculator.KeyUp('0'))
        browser = Library(self.b)
        self.assertEqual(browser.labels, ['A', '[01] AA', 'B', 'C'])
        self.assertIs(browser.labels, browser.labels)
        self.b.select_slot(1)
        browser.follow_pad()
        self.assertEqual(browser.labels, ['A', 'AA', 'B', 'C'])

    def test_tap_again_closes_the_file_menu_and_cuts_the_preview(self):
        self.tap('0')
        self.p.navigate('B')
        self.assertEqual(self.p.tool.kind, 'file')
        self.p.navigate('B')
        self.assertIsNotNone(self.b.library_preview)
        self.tap('0')
        self.assertFalse(self.p.modal)
        self.assertIsNone(self.b.library_preview)
        self.assertFalse(self.steps.button or self.router.owner or self.b.trigger_count)

    def test_switch_wavs_in_key_mode_preserves_octave_and_second_sound(self):
        b = self.b
        b.gate_ms = 1
        samples.put(b, 1, np.full(1200, 4000, 'i2'), samples.Pad(mode='gate'), 100)
        b.set_key_layers(0, 1)
        b.key_octave = 1
        b.layer_balance = 37
        self.send('0')
        for key, name, value in (('+', 'A', 1000), ('+', 'B', 2000), ('-', 'A', 1000)):
            self.tap(key)
            self.settle()
            self.assertEqual((b.chromatic, b.layer_slot, b.key_octave, b.layer_balance), (0, 1, 1, 37))
            self.assertEqual((b.pads[0].name, render(b, 1)[0, 0]), (name, value))
        self.send(calculator.KeyUp('0'))
        self.send('2')
        self.assertIsNone(b.library_preview)
        self.assertEqual({i for i,_,_,_ in b.voices.values()}, {0, 1})
        for _, _, speed, _ in b.voices.values():
            self.assertAlmostEqual(speed, 2**(13/12))
        self.assertTrue(render(b, 32).any())
        self.send(calculator.KeyUp('2'))
        render(b, 500)  # Allow the imported sample's release to finish.
        self.assertFalse(b.voices or b.key_group.down)
        self.assertTrue(b.restore())
        self.assertEqual((b.chromatic, b.layer_slot, b.pads[0].name), (0, 1, 'B'))

    def test_first_hid_key_closes_and_keeps_real_note_release_in_key_mode(self):
        b = self.b
        samples.put(b, 0, np.full(1200, 4000, 'i2'), samples.Pad(mode='gate'), 100)
        b.key_mode(True)
        b.key_octave = 1
        self.tap('0')
        self.tap('-')  # Navigation owner and cursor should both be released.
        self.assertTrue(self.p.library_open)
        self.send('2')
        self.assertFalse(self.p.modal)
        self.assertIsNone(self.router.owner)
        self.assertIsNone(b.library_preview)
        self.assertEqual((b.trigger_count, b.chromatic), (1, 0))
        self.assertAlmostEqual(b.voices['pad:a', '2'][2], 2**(13/12))
        self.assertTrue(render(b, 32).any())
        self.send(calculator.KeyUp('2'))
        self.assertFalse(b.voices or b.key_group.down)

    def test_midi_note_on_stops_preview_before_panel_poll_and_note_off_does_not_close(self):
        from test_sequence_notes import note
        b = self.b
        self.tap('0')
        self.p.tool.preview_due = 0
        self.p.poll()
        if self.p.tool.preview_job:
            self.p.tool.preview_job.result(timeout=2)
        self.p.poll()
        self.assertIsNotNone(b.library_preview)
        note(b, b.mapping['play'], 0)
        self.p.poll()
        self.assertTrue(self.p.library_open)
        note(b, b.mapping['play'], 90)
        self.assertIsNone(b.library_preview)
        self.assertEqual(b.trigger_count, 1)
        self.p.poll()
        self.assertFalse(self.p.modal)
        self.assertTrue(render(b, 32).any())

    def test_terminal_toggle_and_piano_press_do_not_replace_the_pad(self):
        b, c = self.b, self.c
        b.pad_layout = 'Piano'
        c.letters['q'] = 'Sample library'
        c.press('q')
        self.assertTrue(self.p.library_open)
        c.press('q')
        self.assertFalse(self.p.modal)
        before = b.version
        c.press('q')
        c.press('c')  # A lower-case Piano note, not Copy.
        self.assertFalse(self.p.modal)
        self.assertIsNone(b.clipboard)
        self.assertEqual((b.control_slot, b.trigger_count, b.version), (4, 1, before))

    def test_holding_steps_from_that_pads_file_even_after_another_load(self):
        b = self.b
        for i, name in enumerate(('A', 'C')):
            b.select_slot(i)
            path = Path(b.sample_dir)/(name+'.wav')
            Library(b).load(i, samples.WavPreview.read(b, path))
        b.select_slot(0)
        self.tap('0')
        self.assertEqual(self.p.tool.highlight.stem, 'A')
        self.assertEqual(self.p.tool.rows()[1][self.p.tool.index], '[01] A')
        self.tap('0')
        self.send('0')
        self.tap('+')
        self.settle()
        self.send(calculator.KeyUp('0'))
        self.assertEqual([p.name for p in b.pads[:2]], ['B', 'C'])

    def test_favorites_stay_filtered(self):
        b = self.b
        self.wav('Sub/F', 6000)
        self.wav('Sub/G', 7000)
        lib = Library(b)
        for path in lib.files[:]:
            if path.stem in ('C', 'G'):
                lib.toggle(path)
        lib.select(1)
        lib.load(0, samples.WavPreview.read(b, lib.files[0]))
        self.send('0')
        self.tap('+')
        self.settle()
        self.assertEqual((b.pads[0].name, Library(b).index), ('G', 1))
        self.tap('+')
        self.settle()
        self.assertEqual(b.pads[0].name, 'C')

    def test_long_wav_loads_in_full_and_a_new_hit_cuts_off_the_cue(self):
        b = self.b
        b.sample_rate = 8000
        self.wav('A', 6400, 20000)
        self.send('0')
        self.tap('+')
        self.settle()
        cue = b.library_preview
        self.assertEqual((len(cue), cue[-1]), (16000, 0))
        self.assertEqual(b.lengths[0], 20000)
        self.assertEqual(b.audio[0,15999], 6400)
        b.trigger(0)
        self.assertIsNone(b.library_preview)

    def test_rapid_steps_skip_stale_audio_and_only_commit_the_final_choice(self):
        from threading import Event
        b = self.b
        arrived, proceed = Event(), Event()
        read = samples.WavPreview.read
        def delayed(bank, path):
            arrived.set()
            self.assertTrue(proceed.wait(2))
            return read(bank, path)
        before = b.version
        with patch.object(samples.WavPreview, 'read', side_effect=delayed):
            self.send('0')
            self.tap('+')
            self.assertTrue(arrived.wait(2))
            self.tap('+')
            self.tap('+')
            self.send(calculator.KeyUp('0'))
            self.assertIsNone(b.library_preview)
            proceed.set()
            self.settle()
        self.assertEqual((b.pads[0].name, b.version), ('C', before+1))
        self.assertEqual(int(render(b,1)[0,0]), 3000)
        self.assertFalse(self.p.modal)

    def test_default_keypad_plus_minus_only_change_wavs_while_held(self):
        self.pad['keys'] = {}
        self.c.keymap['0'] = 'Sample library'
        self.send('0')
        self.tap('+')
        self.settle()
        self.assertEqual(self.b.pads[0].name, 'A')
        self.tap('-')
        self.settle()
        self.assertEqual(self.b.pads[0].name, 'C')
        self.assertFalse(self.b.taps)
        self.send(calculator.KeyUp('0'))
        self.tap('+')
        self.assertEqual(len(self.b.taps), 1)

    def test_held_mapped_directions_audition_each_file_and_stop_on_either_release(self):
        self.pad['keys'] = {'Row 0':'Sample library', 'Escape':'Navigate Up', 'Tab':'Navigate Down'}
        self.send('Row 0')
        with patch.object(samples, 'library_files', wraps=samples.library_files) as scan:
            for key, release, expected in [('Escape','Escape','ABC'), ('Tab','Row 0','BAC')]:
                self.send(key)
                self.settle()
                for now, name in zip((1.1, 1.4, 1.65), expected):
                    self.router.handle(None, now)
                    self.settle()
                    self.assertEqual(self.b.pads[0].name, name)
                    self.assertEqual(int(render(self.b, 1)[0,0]), 1000*('ABC'.index(name)+1))
                version = self.b.version
                self.send(calculator.KeyUp(release))
                self.router.tick(2.5)
                self.settle()
                self.assertEqual(self.b.version, version)
                self.assertFalse(self.steps.repeat_key or self.router.strip_repeat or self.p.modal)
            self.assertEqual(scan.call_count, 1)
        self.send(calculator.KeyUp('Tab'))

    def test_default_sign_hold_on_tui_stops_on_lost_direction_or_new_hit(self):
        self.router.headless = self.c.headless = False
        self.pad['keys'] = {}
        self.c.keymap['0'] = 'Sample library'
        self.send('0')
        self.send('-')
        self.settle()
        self.router.tick(1.4)
        self.settle()
        self.assertEqual(self.b.pads[0].name, 'B')
        with patch.object(self.hub, 'key_held', side_effect=lambda src, key: key == '0'):
            self.router.tick(1.7)
        self.assertFalse(self.steps.repeat_key or self.steps.pending)
        self.send('+')
        self.settle()
        self.b.trigger(0)
        self.router.tick(2.)
        self.assertFalse(self.steps.repeat_key or self.steps.pending or self.b.taps)
        self.assertEqual(self.b.pads[0].name, 'C')

    def test_slow_read_is_not_skipped_or_installed_after_repeat_release(self):
        import sample_library
        first, second = Future(), Future()
        with patch('sample_library.ThreadPoolExecutor') as pool:
            submit = pool.return_value.submit
            submit.side_effect = (first, second)
            self.send('0')
            self.send('+')
            for now in (1.4, 1.8, 2.2):
                self.router.tick(now)
                self.p.poll()
            self.assertEqual(self.steps.pending.offset, 1)
            first.set_result(sample_library._read_step(*submit.call_args.args[1:]))
            self.p.poll()
            self.router.tick(2.25)
            self.assertIsNone(self.steps.pending)
            self.assertEqual(self.b.pads[0].name, 'A')
            self.router.tick(2.5)
            self.p.poll()
            self.assertEqual(submit.call_count, 2)
            self.send(calculator.KeyUp('+'))
            second.set_result(sample_library._read_step(*submit.call_args.args[1:]))
            self.settle()
            self.assertEqual(self.b.pads[0].name, 'A')
            self.send(calculator.KeyUp('0'))
            self.assertFalse(self.p.modal)

    def test_hold_expires_and_disconnect_clears_the_direction(self):
        for cancel in ('timeout', 'disconnect', 'library up'):
            with self.subTest(cancel=cancel):
                self.send('0')
                self.send('+')
                self.settle()
                if cancel == 'disconnect':
                    self.hub.disconnect('pad:a')
                elif cancel == 'library up':
                    with patch.object(self.hub, 'key_held', side_effect=lambda src, key: key == '+'):
                        self.router.tick(2)
                self.router.tick(30)
                self.assertFalse(self.steps.pending or self.steps.repeat_key)
                self.send(calculator.KeyUp('+'))
                self.send(calculator.KeyUp('0'))
                self.assertFalse(self.p.modal)

    def test_stop_disconnect_record_menu_or_new_hit_beat_delayed_read(self):
        import sample_library
        for task in ('disconnect', 'stop', 'note', 'menu', 'arm', 'edit', 'lock'):
            with self.subTest(task=task):
                b = self.b
                initial = b.pads[0].name
                future = Future()
                with patch('sample_library.ThreadPoolExecutor') as pool:
                    pool.return_value.submit.return_value = future
                    self.send('0')
                    self.tap('+')
                    args = pool.return_value.submit.call_args.args
                    if task == 'disconnect':
                        self.hub.disconnect('pad:a')
                    elif task == 'stop':
                        b.stop()
                    elif task == 'note':
                        b.trigger(0)
                    elif task == 'menu':
                        self.p.enter()
                    elif task == 'arm':
                        b.record_button.press(b, 'test')
                    else:
                        samples.edit(b, 0, 'settings', {'locked':task=='lock', 'attack':17})
                    future.set_result(sample_library._read_step(*args[1:]))
                    self.p.poll()
                    self.send(calculator.KeyUp('0'))
                    self.assertEqual(b.pads[0].name, initial)
                    self.assertIsNone(b.library_preview)
                    self.assertFalse(self.p.library_open)
                    self.assertFalse((audio_settings.ROOT/LAST_SAMPLE).exists())
                    self.steps.pool = None
                    self.p.midi_menu(False)
                    b.stop()

    def test_lock_recording_empty_and_invalid_file_preserve_audio_and_bookmark(self):
        b = self.b
        self.send('0')
        for issue in ('locked', 'readonly', 'overdub', 'pending', 'empty', 'invalid'):
            with self.subTest(issue=issue):
                if issue == 'locked':
                    samples.edit(b, 0, 'settings', {'locked': True})
                elif issue == 'readonly':
                    b.readonly = True
                elif issue == 'overdub':
                    b.seq.overdub = True
                elif issue == 'pending':
                    b.pending_take[0] = 123
                elif issue == 'empty':
                    b.sample_dir = str(self.root/'missing')
                elif issue == 'invalid':
                    b.sample_dir = str(self.root/'WAVs')
                    (Path(b.sample_dir)/'A.wav').write_bytes(b'bad')
                initial = b.version
                self.tap('+')
                self.settle()
                self.assertEqual(b.version, initial)
                self.assertIsNone(b.library_preview)
                self.assertTrue(b.looping[1])
                self.assertIn('unchanged', b.library_notice[1])
                self.assertIsNone(b.library_resume)
                b.readonly = b.seq.overdub = False
                b.pending_take[0] = None
                samples.edit(b, 0, 'settings', {'locked': False})
        self.tap('+')
        self.settle()
        self.assertEqual(b.pads[0].name, 'B')

    def test_midi_direction_after_hid_hold_is_a_single_step(self):
        b = self.b
        self.send('0')
        for value in (127, 126, 0):
            b.midi(SimpleNamespace(type='control_change', channel=0,
                                   control=b.mapping['strip_up'], value=value))
        self.send(calculator.KeyUp('0'))
        self.settle()
        self.assertEqual(b.pads[0].name, 'A')
        self.assertFalse(b.held_cc or b.strip_moves or b.arrow_holds)

    def test_hat_library_plus_minus_consumes_chords_repeat_and_release(self):
        from panel_controls import Gestures
        p = self.p
        p.options.update(hat_A='Sample library', hat_double_tap=True)
        gestures = Gestures(p)
        gestures.update(set(), 0)
        gestures.update({'A'}, .1)
        gestures.update({'A'}, .9)
        for t, key, expected in [(1,'X','A'), (2,'Y','C')]:
            gestures.update({'A',key}, t)
            gestures.update({'A',key}, t+.6)
            gestures.update({'A'}, t+.7)
            gestures.update({'A'}, t+.8)
            self.settle()
            self.assertEqual(self.b.pads[0].name, expected)
            self.assertFalse(p.modal or self.b.record_button.source)
        gestures.update(set(), 3)
        gestures.update(set(), 3.1)
        gestures.update(set(), 3.5)
        self.assertFalse(p.modal or self.b.arrow_modifier or gestures.pending or gestures.repeat)
        gestures.update({'A'}, 4)
        gestures.update(set(), 4.1)
        gestures.update(set(), 4.2)
        gestures.update(set(), 4.6)
        self.assertTrue(p.library_open)
        gestures.update({'A'}, 5)
        gestures.update(set(), 5.1)
        gestures.update(set(), 5.6)
        self.assertFalse(p.modal)

    def test_lost_release_and_disconnect_cannot_overwrite_a_pad(self):
        self.send('0')
        with patch.object(self.hub, 'key_held', return_value=False):
            self.tap('+')
        self.assertFalse(self.steps.button or self.steps.pending or self.steps.job)
        self.assertIsNone(self.b.library_resume)
        self.send('0')
        self.hub.disconnect('pad:a')
        self.send(calculator.KeyUp('0'))
        self.assertFalse(self.p.modal or self.steps.button)

    def test_hat_repeat_does_not_spill_into_the_strip_after_library_release(self):
        from panel_controls import Gestures
        self.p.options.update(hat_A='Sample library', hat_hold_X='Repeat')
        gestures = Gestures(self.p)
        gestures.update(set(), 0)
        gestures.update({'A'}, .1)
        gestures.update({'A','X'}, .2)
        self.settle()
        self.assertEqual(self.b.pads[0].name, 'A')
        gestures.update({'A','X'}, .7)
        self.settle()
        self.assertEqual(self.b.pads[0].name, 'B')
        version = self.b.version
        for now in (.8, .9, 1.5):
            gestures.update({'X'}, now)
            self.settle()
        self.assertFalse(self.steps.repeat_key or gestures.repeat)
        self.assertEqual(self.b.version, version)

    def test_mapped_gamepad_steps_an_empty_slot_without_opening_a_menu(self):
        import gamepad
        self.b.select_slot(6)
        self.pad.update(gamepad=True, offset=0, keys=gamepad.bindings({'gamepad_tl':'Sample library'}))
        self.send('Button TL')
        self.tap('Button DPAD_DOWN')
        self.send(calculator.KeyUp('Button TL'))
        self.settle()
        self.assertEqual((self.b.pads[6].name, self.b.levels[6]), ('C', 100))
        self.assertFalse(self.p.modal or self.steps.button)
