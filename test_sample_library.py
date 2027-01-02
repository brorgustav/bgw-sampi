import curses
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np
import audio_settings
from bank import Bank
import panel_tools
from sample_library import Library, STARS, LAST_SAMPLE
import sampler_menu
import samples


class Browser(unittest.TestCase):
    def test_import_and_library_paste_follow_record_threshold_on_both_sides(self):
        from sound_layers import B_OFFSET
        b = self.b
        b.pad_ab = True
        b.ensure_b()
        for frames, threshold, mode in ((47, 1, 'one-shot'), (48, 1, 'gate'),
                                        (49, 1, 'gate'), (49, 0, 'one-shot')):
            b.gate_ms = threshold
            samples.put(b, 0, np.full(frames, 500, 'i2'), samples.Pad(mode='loop'), 100)
            path = samples.save_sample(b, 0, 'Test' + str(frames) + str(threshold))
            wav = samples.WavPreview.browse(b, path)
            for dest in (1, 1+B_OFFSET):
                samples.edit(b, dest, 'import', wav)
                self.assertEqual(b.pads[dest].mode, mode)
                samples.copy_wav(b, wav)
                samples.edit(b, dest, 'paste', None)
                self.assertEqual(b.pads[dest].mode, mode)
                samples.copy_slot(b, 0)
                samples.edit(b, dest, 'paste', None)
                self.assertEqual(b.pads[dest].mode, 'loop')

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        settings = patch.object(audio_settings, 'ROOT', self.root / 'config')
        settings.start()
        self.addCleanup(settings.stop)
        self.b = Bank(128, 16, 48000)
        self.b.sample_dir = str(self.root / 'samples')
        self.original = np.array([100, 200, 300, 400], dtype=np.int16)
        samples.put(self.b, 0, self.original, samples.Pad(name='Kick'), 100)
        self.path = samples.save_sample(self.b, 0, 'Drums/Kick')
        self.win = Mock()
        self.win.getmaxyx.return_value = (16, 60)

    def panel(self, auto=True):
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        p.b.sample_dir = self.b.sample_dir
        p.b.sample_preview = auto
        p.action('Sample library')
        return p

    def settle(self, p):
        # Advance only the debounce timer. Exercise the real control-thread
        # poll and WAV worker without relying on wall-clock sleeps.
        p.poll()
        p.tool.preview_due = 0
        p.poll()
        if p.tool.preview_job:
            p.tool.preview_job.result(timeout=2)
            p.poll()

    def test_scrolling_the_display_previews_only_the_current_row_once(self):
        extra = samples.save_sample(self.b, 0, 'First')
        p = self.panel()
        self.assertTrue(p.b.looping[1])
        self.assertEqual(p.tool.highlight, extra)
        self.settle(p)
        self.assertFalse(any(p.b.looping))
        self.assertIs(p.b.library_preview, p.tool.wav.audio)
        p.navigate('Y')
        p.poll()
        self.assertIsNone(p.b.library_preview)
        self.settle(p)
        self.assertEqual(p.tool.wav.path, self.path)
        from test_sequence_notes import render
        self.assertEqual(render(p.b, 16)[0, 0], self.original[0])
        p.poll()
        self.assertIsNone(p.b.library_preview)
        p.navigate('B')
        p.navigate('B')
        self.assertIs(p.b.library_preview, p.tool.wav.audio)
        p.navigate('A')
        p.poll()
        self.assertIsNone(p.b.library_preview)
        self.assertIsNone(Library(p.b).cursor)

    def test_disable_automatic_preview_but_keep_manual_play_on_both_displays(self):
        p = self.panel(auto=False)
        self.settle(p)
        self.assertTrue(p.b.looping[1])
        self.assertIsNone(p.b.library_preview)
        p.navigate('B')
        p.navigate('B')
        self.assertFalse(any(p.b.looping))
        self.assertIsNotNone(p.b.library_preview)
        b = self.b
        b.sample_preview = False
        b.seq.start()
        calls = []
        def replay():
            calls.append((b.seq.running, b.library_preview is not None))
            return ord('p') if len(calls) == 1 else 27
        self.win.getch.side_effect = replay
        self.assertIsNone(sampler_menu.pick_sample(self.win, b))
        self.assertEqual(calls, [(True, False), (False, True)])

    def test_delayed_wav_never_interrupts_pad_or_new_selection(self):
        from concurrent.futures import Future
        from sample_library import play_pad
        samples.save_sample(self.b, 0, 'First')
        for action in ('pad', 'knob', 'back', 'stop', 'empty'):
            with self.subTest(action=action):
                p = self.panel()
                tool = p.tool
                job = Future()
                job.set_running_or_notify_cancel()
                with patch.object(tool, 'submit', return_value=job):
                    tool.preview_due = 0
                    p.poll()
                    self.assertIs(tool.preview_job, job)
                    job.set_result(samples.WavPreview.browse(p.b, tool.highlight))
                    if action == 'pad':
                        p.b.trigger(0)
                    elif action == 'empty':
                        play_pad(p.b, 8)
                    elif action == 'knob':
                        tool.knob(0)
                    elif action == 'back':
                        p.navigate('A')
                    else:
                        p.b.stop()
                    p.poll()
                    self.assertIsNone(p.b.library_preview)
                    self.assertIsNone(tool.preview_job)
                    if action != 'stop':
                        self.assertTrue(p.b.looping[1])

    def test_invalid_file_and_active_takes_do_not_stop_playback(self):
        self.path.write_bytes(b'bad wav')
        p = self.panel()
        tool = p.tool
        tool.preview_due = 0
        p.poll()
        if tool.preview_job:
            tool.preview_job.exception(timeout=2)
            p.poll()
        self.assertIn('Preview failed', p.detail)
        self.assertTrue(p.b.looping[1])
        b = self.b
        b.seq.record(True)
        with self.assertRaisesRegex(ValueError, 'recording'):
            b.audition_library(self.original)
        self.assertTrue(b.seq.overdub)
        b.seq.stop()
        b.record(1)
        with self.assertRaisesRegex(ValueError, 'recording'):
            b.audition_library(self.original)
        self.assertTrue(b.recording)

    def test_exclusive_preview_clears_all_voices_and_keeps_settings(self):
        from test_sequence_notes import render
        b = self.b
        data = np.full(120, 4000, dtype=np.int16)
        for i in range(3):
            samples.put(b, i, data, samples.Pad(mode='gate'), 100)
        b.trigger(0, key='pad')
        b.toggle_loop(1)
        b.select_slot(2)
        b.key_mode(True)
        b.trigger(0, key=('hid',1))
        b.trigger(4, key=('hid',2))
        b.seq.start()
        self.assertTrue(b.key_group.groups)
        self.assertTrue(render(b,16).any())
        version = b.version
        b.arrow_holds['down'] = 1
        b.audition_library(self.original)
        self.assertFalse(b.seq.running or b.key_group.groups or any(b.looping) or any(b.gates))
        self.assertEqual(b.positions, b.lengths)
        self.assertEqual(b.chromatic, 2)
        self.assertEqual(b.version, version)
        self.assertEqual(b.arrow_holds['down'], 1)
        expected = np.pad(self.original, (0, 12))
        for channel in render(b, 16, 2).T:
            np.testing.assert_array_equal(channel, expected)
        self.assertFalse(render(b, 16).any())

    def test_long_audition_is_bounded_and_only_the_complete_file_can_be_loaded(self):
        b = Bank(48000, 127, 12000)
        b.sample_dir = self.b.sample_dir
        whole = np.full(36000, 1500, dtype=np.int16)
        samples.put(b, 0, whole, samples.Pad(), 100)
        path = samples.save_sample(b, 0, 'Long')
        cue = samples.WavPreview.browse(b, path)
        self.assertEqual((len(cue.audio), cue.full_frames), (24000, 36000))
        self.assertEqual(cue.audio[-1], 0)
        with self.assertRaises(ValueError):
            samples.wav_slot(b, cue)
        lib = Library(b)
        lib.copy(cue)
        np.testing.assert_array_equal(b.clipboard[1], whole)
        b.select_slot(1)
        lib.load(1, cue)
        np.testing.assert_array_equal(b.audio[1,:36000], whole)
        small = samples.WavPreview.browse(self.b, path)
        self.assertEqual(len(small.audio), 96000)
        with self.assertRaisesRegex(ValueError, 'too long'):
            Library(self.b).load(0, small)
        self.assertEqual(self.b.version, 0)
        path.write_bytes(b'replaced')
        with self.assertRaisesRegex(ValueError, 'changed'):
            Library(b).copy(cue)

    def test_resume_follows_successful_pastes_and_survives_restart(self):
        b = self.b
        b.select_slot(1)  # No pad source, use the library-wide bookmark.
        other = samples.save_sample(b, 0, 'Another')
        lib = Library(b)
        lib.toggle(self.path)
        lib.select(1)
        lib.copy(samples.WavPreview.browse(b, self.path))
        self.assertIsNone(Library(b).cursor)
        samples.edit(b, 2, 'paste', None)
        fresh = Bank(128, 16, 48000)
        fresh.sample_dir = b.sample_dir
        restored = Library(fresh)
        self.assertEqual(restored.index, 1)
        self.assertEqual(restored.files[restored.cursor], self.path)
        restored.select(0)
        restored.copy(samples.WavPreview.browse(fresh, other))
        samples.copy_slot(b, 0)
        samples.edit(b, 3, 'paste', None)
        self.assertEqual(Library(fresh).index, 1)
        restored.load(0, samples.WavPreview.browse(fresh, other))
        p = self.panel()
        self.assertEqual(p.tool.highlight, other)
        other.unlink()
        self.assertIsNone(Library(fresh).cursor)
        audio_settings.save(LAST_SAMPLE, 'invalid')
        self.assertIsNone(Library(p.b).cursor)

    def test_category_restored_by_path_and_failed_edit_keeps_last_choice(self):
        b = self.b
        lib = Library(b)
        lib.select(2)
        lib.load(0, samples.WavPreview.read(b, self.path))
        another = samples.save_sample(b, 0, 'Drums/A')
        samples.edit(b, 0, 'settings', {'locked':True})
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            Library(b).load(0, samples.WavPreview.read(b, another))
        restored = Library(b)
        self.assertEqual((restored.category, restored.cursor), ('Drums', 1))
        self.win.getch.side_effect = [10]
        sampler_menu.sample_action(self.win, b, 1, 'load_sample')
        self.assertEqual(b.pads[1].name, 'Kick')

    def test_pad_source_beats_last_browse_and_follows_project_clipboard_and_presets(self):
        import storage
        import slot_presets
        b = self.b
        other = samples.save_sample(b, 0, 'Other/Kick')
        samples.save_sample(b, 0, 'Drums/A')
        for i, path in enumerate((self.path, other)):
            b.select_slot(i)
            Library(b).load(i, samples.WavPreview.read(b, path))
        samples.edit(b, 0, 'settings', {'name': 'My renamed sample'})
        samples.copy_slot(b, 0)
        samples.edit(b, 2, 'paste', None)
        samples.edit(b, 1, 'paste_audio', None)
        self.assertEqual(b.pads[1].library_file, 'Drums/Kick.wav')
        self.assertTrue(b.restore())
        self.assertEqual(b.pads[1].library_file, 'Other/Kick.wav')
        slot_presets.save(b, 0, 'Kick settings')
        slot_presets.load(b, 3, 'Kick settings')
        project = self.root/'Kit.zip'
        storage.save(b, b.sample_rate, project)
        fresh = Bank(128, 16, 48000)
        fresh.sample_dir = str(self.root/'relocated')
        Path(b.sample_dir).rename(fresh.sample_dir)
        storage.load(fresh, fresh.sample_rate, project)
        for i, folder in enumerate(('Drums', 'Other', 'Drums', 'Drums')):
            fresh.select_slot(i)
            lib = Library(fresh)
            self.assertEqual(lib.files[lib.cursor], Path(fresh.sample_dir)/folder/'Kick.wav')
            self.assertTrue(lib.labels[lib.cursor].startswith(f'[{i+1:02}] '))
            lib.select(0)
            self.assertEqual([x for x in lib.labels if '[' in x], [f'[{i+1:02}] {folder}/Kick'])
        self.win.getch.return_value = 27
        with patch.object(sampler_menu, 'screen') as draw:
            sampler_menu.pick_sample(self.win, fresh, 0)
        _, title, rows, cursor, _ = draw.call_args.args
        self.assertIn('Pad 01', title)
        self.assertEqual(rows[cursor], '[01] Kick')

    def test_legacy_versions_prefer_exact_trim_then_full_and_never_guess_a_tie(self):
        b = self.b
        def version(label, count):
            samples.put(b, 1, np.arange(count, dtype='i2'), samples.Pad(), 100)
            return samples.save_sample(b, 1, f'Set/Guitar ({label})')
        original = version('Original', 60)
        low = version('Low C', 61)
        data = np.arange(61, dtype='i2')
        samples.put(b, 0, data, samples.Pad(name='Gtr', trim_start=1), 100)
        self.assertEqual(Library(b).source, original)
        samples.put(b, 0, data, samples.Pad(name='Guitar'), 100)
        self.assertEqual(Library(b).source, low)
        version('Another', 61)
        self.assertIsNone(Library(b).source)

    def test_missing_and_replaced_sources_never_mark_an_unrelated_file(self):
        b = self.b
        for value in ('../Kick.wav', '/Kick.wav', 'one/two/Kick.wav', 42):
            with self.assertRaises(ValueError):
                samples.Pad(library_file=value)
        other = samples.save_sample(b, 0, 'Other/Kick')
        Library(b).load(0, samples.WavPreview.read(b, other))
        other.unlink()
        self.assertIsNone(Library(b).source)
        samples.edit(b, 0, 'import', self.path)
        b.record(0)
        b.capture(np.full(32, 8000, 'i2'), 1)
        b.release()
        self.assertIsNone(Library(b).source)
        self.assertEqual(b.pads[0].name, 'Kick')
        saved = samples.save_sample(b, 0, 'Takes/Today')
        self.assertEqual(Library(b).source, saved)
        self.assertTrue(b.restore())
        self.assertEqual(Library(b).source, self.path)

    def test_nested_picker_closes_on_shortcut_piano_and_external_midi(self):
        from pad_navigation import PollingWindow
        from sample_library import LibraryClosed
        from terminal_ui import Controls
        from test_sequence_notes import note
        b = self.b
        win = PollingWindow(self.win, lambda: True)
        c = win.performance = Controls(b, None)
        c.letters['q'] = 'Sample library'
        b.pad_layout = 'Piano'
        b.dialog_open = True
        b.key_mode(True)
        def interrupt():
            note(b, b.mapping['root'], 88)
            self.assertIsNone(b.library_preview)
            return -1
        for keys, hits in (([curses.KEY_UP, ord('q')], 0), ([ord('z')], 1), (interrupt, 2)):
            self.win.getch.side_effect = keys
            with self.assertRaises(LibraryClosed):
                sampler_menu.pick_sample(win, b, 0)
            self.assertEqual(b.trigger_count, hits)
            self.assertEqual(b.chromatic, 0)
            self.assertFalse(b.browsing_wavs)
            self.assertIsNone(b.library_preview)

    def test_terminal_copies_preview_without_replacing_current_pad(self):
        def choose():
            self.assertTrue(self.b.browsing_wavs)
            self.path.write_bytes(b'changed')
            return ord('c')
        self.win.getch.side_effect = choose
        self.assertEqual(sampler_menu.sample_action(self.win, self.b, 0, 'load_sample'), 'Copied Kick')
        self.assertFalse(self.b.browsing_wavs)
        self.assertIsNone(self.b.library_preview)
        self.assertEqual(self.b.version, 0)
        self.assertIsNone(self.b.clipboard[0])
        samples.edit(self.b, 2, 'paste', None)
        self.b.audio[2,0] = 0
        samples.edit(self.b, 3, 'paste', None)
        np.testing.assert_array_equal(self.b.audio[3,:4], self.original)
        self.assertEqual(self.b.pads[3].name, 'Kick')
        self.assertEqual(self.b.levels[3], 100)

    def test_library_on_panel_copies_preview_and_exits(self):
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        p.b.sample_dir = self.b.sample_dir
        p.action('Sample library')
        self.assertEqual(p.tool.index, 1)
        p.navigate('B')
        p.navigate('B')
        heard = p.b.library_preview
        self.assertIsNotNone(heard)
        self.path.unlink()
        p.tool.index = p.tool.rows()[1].index('Copy sound')
        p.navigate('B')
        self.assertFalse(p.modal)
        self.assertIsNone(p.b.library_preview)
        self.assertIs(p.b.clipboard[1], heard)
        self.assertEqual(p.b.clipboard[2].name, 'Kick')

    def test_mapped_copy_uses_highlighted_file_with_navigation_owner(self):
        from test_standalone import fixture
        from terminal_ui import Controls
        import calculator
        import controllers
        from pad_navigation import Router
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.sample_dir = self.b.sample_dir
        samples.save_sample(b, 0, 'Other')
        c = p.controls = Controls(b, p.gain, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled': True}, headless=True)
        pad = controllers.profile('test', True)
        pad['keys'].update({'/':'Sample library', '+':'Copy pad', '-':'Paste pad',
                            '*':'Navigate Down', '9':'Undo', '2':'Page pad 2', '3':'Page pad 3'})
        def tap(key):
            for event in (key, calculator.KeyUp(key)):
                router.handle((event, pad, 'pad:a'), 1)
                p.poll()
        before = b.version
        tap('/')
        self.assertTrue(p.library_open)
        tap('*')
        self.assertEqual(router.owner, 'pad:a')
        self.assertEqual(p.tool.index, 2)
        tap('+')
        self.assertFalse(p.modal)
        self.assertFalse(router.owner)
        self.assertEqual(c.notice, 'Copied Kick')
        self.assertEqual(b.version, before)
        def paste(key):
            router.handle(('-', pad, 'pad:a'), 2)
            tap(key)
            router.handle((calculator.KeyUp('-'), pad, 'pad:a'), 2)

        tap('-')
        self.assertEqual(b.version, before)
        paste('2')
        self.assertFalse(p.modal)
        self.assertEqual(b.pads[1].name, 'Kick')
        self.assertFalse(b.trigger_count)
        tap('9')
        self.assertEqual(b.lengths[1], 12000)
        samples.edit(b, 2, 'settings', {'locked':True})
        paste('3')
        self.assertEqual(b.lengths[2], 12000)
        self.assertIn('Unlock', c.notice)
        b.browsing_wavs = True
        self.assertEqual(router.handle(('+', pad, 'pad:a'), 2, nested=True), 25)

    def test_library_owner_can_play_then_reopen_to_paste_on_that_pad(self):
        from test_standalone import fixture
        from terminal_ui import Controls
        import calculator
        import controllers
        from pad_navigation import Router
        p = fixture(pad_ab=True)
        self.addCleanup(p.close)
        b = p.b
        b.sample_dir = self.b.sample_dir
        b.confirm_paste = True  # A separate setting for the pad clipboard.
        samples.copy_slot(b, 0)
        old = b.clipboard
        c = p.controls = Controls(b, p.gain, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        pad = controllers.profile('test', True)
        pad['keys'].update({'/':'Sample library', '-':'Paste pad', '*':'Navigate Down',
                            '8':'Play slot 16', '9':'Navigate Up', 'Key A':'Layer A', 'Key B':'Layer B',
                            '0':'Switch page', '1':'Page pad 1', '4':'Page pad 4'})
        def tap(key):
            for event in (key, calculator.KeyUp(key)):
                router.handle((event, pad, 'pad:a'), 1)
                p.poll()
        tap('/')
        tap('*')
        tap('9')
        self.assertEqual(router.owner, 'pad:a')
        tap('Key B')
        self.assertEqual(b.edit_layer, 'B')
        self.assertIn('Pad 01B', p.tool.rows()[0])
        tap('Key A')
        self.assertEqual(b.edit_layer, 'A')
        tap('4')
        self.assertEqual(b.control_slot, 3)
        self.assertEqual(b.trigger_count, 1)
        self.assertFalse(p.modal)
        self.assertIsNone(router.owner)
        tap('/')
        self.assertEqual(p.tool.index, 1)
        self.assertIn('Pad 04', p.tool.rows()[0])
        tap('-')
        self.assertFalse(p.modal)
        self.assertIsNone(router.owner)
        self.assertEqual((p.page,b.control_slot), ('Pads',3))
        self.assertEqual(b.pads[3].name, 'Kick')
        tap('/')
        tap('0')
        tap('1')
        self.assertEqual(b.control_slot, 9)
        self.assertFalse(p.modal)
        tap('/')
        tap('-')
        self.assertFalse(p.modal)
        tap('/')
        tap('8')
        self.assertFalse(p.modal)
        tap('/')
        tap('-')
        self.assertEqual(b.control_slot, 15)
        self.assertEqual(b.pads[9].name, 'Kick')
        self.assertEqual(b.pads[15].name, 'Kick')
        self.assertIs(b.clipboard, old)
        self.assertTrue(b.restore())
        self.assertFalse(b.lengths[15])
        # The panel fixture resamples our four 48 kHz frames to one at 12 kHz.
        self.assertEqual(b.lengths[9], 1)

    def test_library_load_keeps_key_mode_and_chords_for_the_next_midi_key(self):
        from test_sequence_notes import note, render
        b = self.b
        b.key_mode(True)
        b.chords.configure(b, dict(chord_enabled=True, chord_timing='Off'))
        note(b, 61, 110)
        self.assertTrue(b.voices)
        self.win.getch.side_effect = [10]
        sampler_menu.sample_action(self.win, b, 0, 'load_sample')
        self.assertFalse(b.voices or b.chords.held)
        self.assertEqual(b.chromatic, 0)
        note(b, 61, 0)
        note(b, 66, 110)
        self.assertEqual(len(b.voices), 4)
        render(b, 16)
        note(b, 66, 0)
        self.assertFalse(b.voices or b.chords.held or b.key_group.down)

    def test_library_load_leaves_slices_of_the_replaced_sound(self):
        b = self.b
        b.key_mode(True)
        b.slice_count = 4
        Library(b).load(0, samples.WavPreview.read(b, self.path))
        self.assertEqual((b.chromatic, b.slice_count, b.selected), (None, 0, 0))

    def test_panel_library_paste_keeps_key_mode_and_the_target_layer(self):
        from sound_layers import B_OFFSET
        from test_standalone import fixture
        p = fixture(pad_ab=True)
        self.addCleanup(p.close)
        b = p.b
        b.sample_dir = self.b.sample_dir
        b.select_slot(3)
        b.key_mode(True)
        b.key_octave = -1
        b.select_layer('B')
        original = b.pads[3]
        p.action('Sample library')
        p.action('Paste')
        p.poll()
        self.assertFalse(p.modal)
        self.assertEqual((b.chromatic, b.key_octave, b.edit_slot), (3, -1, 3+B_OFFSET))
        self.assertEqual(b.pads[3], original)
        self.assertEqual(b.pads[3+B_OFFSET].name, 'Kick')
        self.assertEqual(b.layer_slot, 3+B_OFFSET)

    def test_terminal_piano_and_function_keys_exit_before_reopening_to_paste(self):
        b = self.b
        b.pad_layout = 'Piano'
        b.key_mode(True)
        b.confirm_paste = True
        b.pads[0] = samples.Pad(name='Old')
        self.win.getch.side_effect = [ord('z'), ord('V'), ord('v'), ord('V'), curses.KEY_F1+18, 10]
        with patch.object(sampler_menu,'confirm_sample') as confirm:
            for expected in [0,5,18]:
                sampler_menu.sample_action(self.win, b, b.control_slot, 'load_sample')
                self.assertFalse(b.browsing_wavs)
                self.assertIsNone(b.library_preview)
                self.assertEqual(b.control_slot, expected)
                if expected == 0:
                    self.assertEqual(b.chromatic, 0)
                    self.assertEqual(b.trigger_count, 1)
                result = sampler_menu.sample_action(self.win, b, b.control_slot, 'load_sample')
                self.assertEqual(b.control_slot, expected)
                self.assertFalse(b.browsing_wavs)
                if expected == 0:
                    self.assertEqual(b.chromatic, 0)
                    b.key_mode(False)  # Return to pad selection for the next two destinations.
        confirm.assert_not_called()
        self.assertIn('Loaded pad 19',result)
        self.assertEqual(b.control_slot,18)
        self.assertIsNone(b.chromatic)
        self.assertIsNone(b.library_preview)
        self.assertEqual([b.pads[i].name for i in (0,5,18)], ['Kick']*3)
        self.assertIsNone(b.clipboard)
        for _ in range(3):
            self.assertTrue(b.restore())
        self.assertEqual(b.pads[0].name, 'Old')
        self.assertFalse(b.lengths[5])

    def test_library_paste_rejects_locked_changed_or_armed_destination(self):
        from dataclasses import replace
        b = self.b
        b.pads[0] = replace(b.pads[0], locked=True)
        tool = panel_tools.Tools(b,'library')
        tool.index = 1
        self.addCleanup(tool.close)
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            tool.paste_sound()
        b.select_slot(1)
        b.record_button.press(b, 'test', False)
        with self.assertRaisesRegex(ValueError, 'recording'):
            tool.paste_sound()
        b.record_button.disarm()
        b.version += 1
        with self.assertRaisesRegex(ValueError, 'changed'):
            tool.paste_sound()
        self.assertFalse(b.lengths[1])
        self.assertTrue(b.pads[0].locked)

    def test_bad_library_rows_and_files_leave_clipboard_intact(self):
        from test_standalone import fixture
        from terminal_ui import Controls
        import grid_keys
        p = fixture()
        self.addCleanup(p.close)
        p.b.sample_dir = self.b.sample_dir
        c = p.controls = Controls(p.b, p.gain, True)
        samples.copy_slot(p.b, 0)
        prior = p.b.clipboard
        grid_keys.run(c, 'Sample library')
        p.tool.index = 0
        c.press(chr(25))
        self.assertIs(p.b.clipboard, prior)
        self.assertTrue(p.modal)
        p.tool.index = 1
        self.path.write_bytes(b'bad')
        c.press('c')
        self.assertIs(p.b.clipboard, prior)
        self.assertTrue(p.modal)
        p.navigate('A')
        self.assertFalse(p.modal)

    def test_one_level_categories_and_favorites(self):
        root = samples.library_path(self.b)
        plain = samples.save_sample(self.b, 0, 'Kick')
        other = samples.save_sample(self.b, 0, 'Hat', category='Drums')
        (root / 'Link').symlink_to(self.path.parent)
        (root / 'Outside.wav').symlink_to(other)
        for name in ('/tmp/a', 'Kit//kick', 'Kit/../a', 'Kit/.bad', '../kick', 'Link/Kick2'):
            with self.assertRaises(ValueError):
                samples.save_sample(self.b, 0, name)
        lib = Library(self.b)
        self.assertEqual(lib.filters, ['All samples', 'Favorites', 'Drums'])
        self.assertEqual(lib.files, [plain, other, self.path])
        lib.toggle(self.path)
        lib = Library(self.b)
        lib.select(1)
        self.assertEqual(lib.files, [self.path])
        self.assertEqual(lib.labels, ['* Drums/Kick'])
        lib.select(2)
        self.assertEqual(lib.labels, ['Hat', '* Kick'])
        self.assertFalse(lib.toggle(self.path))
        lib.select(1)
        self.assertFalse(lib.files)
        self.assertTrue(self.path.is_file())

    def test_index_keeps_root_first_then_one_level_and_only_exact_bookmarks(self):
        root = samples.library_path(self.b)
        loose = root / 'Z.WAV'
        loose.touch()
        folder = root / 'A'
        folder.mkdir()
        (folder / 'Hat.Wav').touch()
        (folder / 'Hidden').mkdir()
        (folder / 'Hidden' / 'nested.wav').touch()
        (folder / '.skip.wav').touch()
        (folder / 'alias.wav').symlink_to(loose)
        self.b.select_slot(1)
        self.b.library_resume = dict(root=str(root.absolute()), file='A//Hat.Wav', category='A')
        library = Library(self.b)
        self.assertEqual(library.files, [loose, folder / 'Hat.Wav', self.path])
        self.assertIsNone(library.cursor)
        library.select(library.filters.index('A'))
        self.assertEqual(library.labels, ['Hat'])
        self.b.library_resume['file'] = 'A/Hat.Wav'
        restored = Library(self.b)
        self.assertEqual(restored.files, [folder / 'Hat.Wav'])
        self.assertEqual(restored.cursor, 0)

    def test_bad_settings_do_not_block_browsing_or_overwrite_preferences(self):
        audio_settings.save(STARS, 'damaged')
        library = Library(self.b)
        self.assertEqual(library.files, [self.path])
        with self.assertRaises(ValueError):
            library.toggle(self.path)
        self.assertEqual(audio_settings.read(STARS, ''), 'damaged')

    def test_filter_empty_favorites_and_cancel(self):
        self.b.select_slot(1)  # Start in All samples instead of a named pad's folder.
        self.win.getch.side_effect = [9, 9, ord('f'), 9, 9, ord('f'), 27]
        self.assertIsNone(sampler_menu.pick_sample(self.win, self.b))
        self.assertFalse(Library(self.b).favorites)
        self.assertIsNone(self.b.library_preview)
        self.assertEqual(self.b.version, 0)

    def test_cancelling_or_accepting_path_import(self):
        b = self.b
        with patch.object(sampler_menu, 'prompt', return_value=str(self.path)):
            self.win.getch.side_effect = [ord('p'), ord('s'), 10]
            self.assertEqual(sampler_menu.sample_action(self.win, b, 0, 'import'), 'Cancelled')
            self.assertEqual(b.version, 0)
            self.assertIsNone(b.library_preview)
            samples.put(b, 0, -self.original, samples.Pad(name='Old'), 50)
            keys = iter([curses.KEY_DOWN, 10])

            def choose():
                np.testing.assert_array_equal(b.library_preview, self.original)
                self.path.write_bytes(b'changed on disk')
                return next(keys)

            self.win.getch.side_effect = choose
            sampler_menu.sample_action(self.win, b, 0, 'import')
            np.testing.assert_array_equal(b.audio[0, :4], self.original)
            self.assertIsNone(b.library_preview)
            self.assertTrue(b.restore())
            np.testing.assert_array_equal(b.audio[0, :4], -self.original)

    def test_changed_bank_cannot_be_overwritten(self):
        b = self.b
        def choose():
            b.version += 1
            return 10
        self.win.getch.side_effect = choose
        with self.assertRaisesRegex(ValueError, 'changed'):
            sampler_menu.sample_action(self.win, b, 1, 'load_sample')
        self.assertEqual(b.lengths[1], 0)
        self.assertIsNone(b.library_preview)

    def test_older_preview_cannot_stop_a_newer_one(self):
        newer = np.ones(8, np.int16)
        def cancel():
            self.b.start_preview(newer)
            return 27
        self.win.getch.side_effect = cancel
        sampler_menu.pick_sample(self.win, self.b)
        self.assertIs(self.b.library_preview, newer)

    def test_panel_star_filter_and_load_exact_preview(self):
        self.b.select_slot(1)
        tool = panel_tools.Tools(self.b, 'library')
        self.addCleanup(tool.close)
        for key in 'YBYYBA':
            tool.key(key)
        self.assertTrue(Library(self.b).starred(self.path))
        for key in 'YBYB':
            tool.key(key)
        self.assertEqual(tool.library.index, 1)
        self.assertIn('* Drums/Kick', tool.rows()[1])
        tool.key('B')
        tool.key('B')
        self.path.unlink()
        for key in 'YB':
            result = tool.key(key)
        self.assertEqual(result, 'Loaded pad 02')
        np.testing.assert_array_equal(self.b.audio[1, :4], self.original)
        self.assertIsNone(self.b.library_preview)
