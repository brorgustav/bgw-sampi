from importlib.util import find_spec
import os
import tempfile
from pathlib import Path
import storage
import unittest
from unittest.mock import patch
from bank import Bank


@unittest.skipUnless(find_spec("pygame"), "optional GUI")
class DesktopTest(unittest.TestCase):
    def test_sequence_recording_lamp(self):
        import desktop
        pg = desktop.pg
        b = Bank(8000,64,8000)
        b.seq.record(True)

        def events():
            yield []
            self.assertEqual(pg.display.get_surface().get_at((686,16))[:3], (255,53,75))
            b.seq.record(False)
            yield []
            self.assertNotEqual(pg.display.get_surface().get_at((686,16))[:3], (255,53,75))
            yield [pg.event.Event(pg.QUIT)]

        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'), patch.object(pg.event, 'get', side_effect=events()):
            desktop.run(b,8000,lambda:True,(0,0))

    def test_shift_parenthesis_solos_b_without_arming_a_recording(self):
        import desktop
        import numpy as np
        import samples
        from sound_layers import B_OFFSET
        from test_sequence_notes import render
        b = Bank(8000, 64, 8000, pad_ab=True)
        b.select_layer('B')
        for i, pan in ((0,-100), (B_OFFSET,100)):
            samples.put(b, i, np.full(4000, 900, 'i2'), samples.Pad(mode='gate', pan=pan), 100)
        b.select_layer('A')
        b.pad_balances[0] = 0
        pg = desktop.pg
        def events():
            yield [pg.event.Event(pg.KEYDOWN, key=pg.K_LSHIFT),
                   pg.event.Event(pg.KEYDOWN, key=pg.K_0, unicode=')', mod=pg.KMOD_SHIFT),
                   pg.event.Event(pg.KEYDOWN, key=pg.K_1)]
            self.assertIsNone(b.record_button.source)
            self.assertFalse(b.recording)
            np.testing.assert_array_equal(render(b, 32, 2)[-1], [0, 900])
            yield [pg.event.Event(pg.KEYUP, key=k) for k in (pg.K_0, pg.K_LSHIFT, pg.K_1)]
            self.assertFalse(b.layer_holds)
            self.assertFalse(render(b, 32).any())
            yield [pg.event.Event(pg.KEYDOWN, key=pg.K_1)]
            np.testing.assert_array_equal(render(b, 32, 2)[-1], [900, 0])
            yield [pg.event.Event(pg.QUIT)]
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'), patch.object(pg.event, 'get', side_effect=events()):
            desktop.run(b, 8000, lambda:True, (0,0))

    def test_four_by_three_pad_targets(self):
        import desktop
        bank = Bank(64, 8)
        for layout, cols in (('4x3', 4), ('3x4', 3)):
            with self.subTest(layout=layout):
                bank.pad_layout = layout
                bank.select_slot(0)
                pads = dict(desktop.pad_rects(bank))
                self.assertEqual(list(pads), list(range(12)))
                for i in range(cols, 12):
                    self.assertLess(pads[i].bottom, pads[i-cols].top)
                    self.assertEqual(pads[i].left, pads[i-cols].left)
                bank.select_slot(12)
                last = dict(desktop.pad_rects(bank))
                self.assertEqual(last, {i+12:pads[i] for i in range(4)})

    def test_piano_hit_boxes_all_nineteen_pads_and_shortcuts(self):
        import desktop
        pg = desktop.pg
        bank = Bank(128, 16, 48000)
        bank.pad_layout = 'Piano'
        bank.lengths[:] = bank.positions[:] = [32]*bank.slot_count
        rects = dict(desktop.pad_rects(bank))
        self.assertEqual(len(rects), 19)
        above = min(rect.top for rect in rects.values()) - 220
        below = 562 - max(rect.bottom for rect in rects.values())
        self.assertAlmostEqual(above, below, delta=1)
        self.assertAlmostEqual(rects[0].height/rects[0].width, 2.1, delta=.02)
        self.assertEqual(len({r.size for r in rects.values()}), 1)
        for i, rect in rects.items():
            self.assertTrue(pg.Rect(28,220,646,342).contains(rect))
            self.assertFalse(any(rect.colliderect(other) for j,other in rects.items() if i!=j))
        self.assertLess(rects[0].centerx, rects[1].centerx)
        self.assertLess(rects[1].centerx, rects[2].centerx)
        self.assertLess(rects[1].bottom, rects[0].top)
        down = lambda key: pg.event.Event(pg.KEYDOWN, key=key)
        up = lambda key: pg.event.Event(pg.KEYUP, key=key)
        events = [[down(pg.K_s), up(pg.K_s)], [down(pg.K_COMMA), up(pg.K_COMMA)],
                  [down(pg.K_0), up(pg.K_0), down(pg.K_z), up(pg.K_z)],
                  [down(pg.K_l), up(pg.K_l)], [down(pg.K_PERIOD), up(pg.K_PERIOD)],
                  [down(pg.K_SLASH), up(pg.K_SLASH)], [down(pg.K_QUOTE), up(pg.K_QUOTE)],
                  [down(pg.K_BACKSLASH), up(pg.K_BACKSLASH)],
                  [pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=(rects[15].centerx, 225))],
                  [pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=rects[15].center)],
                  [pg.event.Event(pg.KEYDOWN, key=pg.K_l, mod=pg.KMOD_CTRL), up(pg.K_l)],
                  [down(pg.K_k), up(pg.K_k), down(pg.K_0), up(pg.K_0), down(pg.K_SEMICOLON)],
                  [up(pg.K_SEMICOLON), down(pg.K_LSHIFT), down(pg.K_l)],
                  [pg.event.Event(pg.QUIT)]]
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'), patch.object(
                pg.event, 'get', side_effect=events), patch.object(bank, 'trigger', wraps=bank.trigger) as hits:
            desktop.run(bank, 48000, lambda: True, (0,0))
        self.assertEqual([call.args[0] for call in hits.call_args_list], [1,12,0,13,14,16,17,18,15,27,13])
        self.assertEqual(bank.target, 13)

    def test_piano_pad_text_is_numeric_without_computer_key_labels(self):
        import desktop
        from unittest.mock import Mock
        pg = desktop.pg
        bank = Bank(64, 8, 48000)
        bank.pad_layout = 'Piano'
        make_font = pg.font.Font
        fonts = {}

        def track_font(path, size):
            fonts[size] = Mock(wraps=make_font(path, size))
            return fonts[size]

        with (patch.dict(os.environ, SDL_VIDEODRIVER='dummy'),
              patch.object(pg.font, 'Font', side_effect=track_font),
              patch.object(pg.event, 'get', side_effect=([],[pg.event.Event(pg.QUIT)]))):
            desktop.run(bank,48000,lambda:True,(0,0))
        labels = [call.args[0] for font in fonts.values() for call in font.render.call_args_list]
        self.assertEqual([label for label in labels if label.isdigit()], [f'{n:02}' for n in range(1,20)])
        self.assertTrue(set(labels).isdisjoint('ZSXDCVGBHNJM,L.;'))

    def test_quiet_final_frame_reaches_full_height(self):
        import desktop
        pg = desktop.pg
        b = Bank(48000, 128, 48000)
        b.lengths[0] = b.positions[0] = 47999
        b.audio[0, 47998] = -2
        with (patch.dict(os.environ, SDL_VIDEODRIVER='dummy'),
              patch.object(pg.event, 'get', side_effect=([], [pg.event.Event(pg.QUIT)])),
              patch.object(pg.draw, 'line', wraps=pg.draw.line) as line):
            desktop.run(b, 48000, lambda: True, (0, 0))
        self.assertTrue(any(c.args[2:4] == ((656, 111), (656, 187)) for c in line.call_args_list))

    def test_key_cycle(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            pg = desktop.pg
            bank = Bank(48000, 256, 48000)
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            path = Path(tmp.name) / 'test.zip'
            frames = iter(range(5))

            def active():
                frame = next(frames)
                if frame == 0:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_LSHIFT))
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_v))
                elif frame == 1:
                    self.assertEqual(bank.target, 15)
                    bank.capture(bytes([12,3])*1024, 1)
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_v))
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_LSHIFT))
                elif frame == 2:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_v))
                elif frame == 3:
                    self.assertEqual(bank.positions[15], 0)
                    self.assertEqual(bank.lengths[15], 1024)
                    self.assertEqual(bank.audio[15, 0], 0)
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_u, mod=pg.KMOD_GUI))
                elif frame == 4:
                    self.assertEqual(bank.audio[15, 0], 780)
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_s, mod=pg.KMOD_GUI))
                    pg.event.post(pg.event.Event(pg.QUIT))

                return True

            desktop.run(bank, 48000, active, [0,0], path)
            restored = Bank(48000, 256)
            storage.load(restored, 48000, path)
            self.assertEqual(restored.lengths[15], 1024)

    def test_first_piano_note_closes_the_library_and_plays(self):
        from test_standalone import fixture
        import desktop
        import samples
        pg = desktop.pg
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.pad_layout = 'Piano'
        b.key_mode(True)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            b.sample_dir = folder
            samples.save_sample(b, 0, 'Test')
            panel.open_library()
            self.assertTrue(panel.library_open)
            events = [[pg.event.Event(pg.KEYDOWN, key=pg.K_z)],
                      [pg.event.Event(pg.KEYUP, key=pg.K_z), pg.event.Event(pg.QUIT)]]
            with patch.object(pg.event, 'get', side_effect=events):
                desktop.run(b, b.sample_rate, lambda: True, [0,0])
        self.assertFalse(panel.modal)
        self.assertEqual((b.trigger_count, b.chromatic), (1, 0))
        self.assertIsNone(b.library_preview)

    def test_key_mode_in_the_open_panel(self):
        from test_standalone import fixture
        from test_bgwxchords import pitches
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            pg = desktop.pg
            panel = fixture()
            self.addCleanup(panel.close)
            b = panel.b
            panel.enter()
            frames = iter(range(3))
            def active():
                frame = next(frames)
                if frame == 0:
                    for kind, key in [(pg.KEYDOWN, pg.K_k), (pg.KEYUP, pg.K_k), (pg.KEYDOWN, pg.K_F1)]:
                        pg.event.post(pg.event.Event(kind, key=key))
                elif frame == 1:
                    self.assertTrue(panel.open)
                    self.assertEqual(b.chromatic, 0)
                    self.assertTrue(pitches(b))
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_F1))
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_k))
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_k))
                else:
                    self.assertTrue(panel.open)
                    self.assertIsNone(b.chromatic)
                    pg.event.post(pg.event.Event(pg.QUIT))
                return True
            desktop.run(b, b.sample_rate, active, [0,0])

    def test_key_mode_arrow_chord_and_tap(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            pg = desktop.pg
            bank = Bank(48000, 256, 48000)
            bank.lengths[0] = bank.positions[0] = 512
            frames = iter(range(3))
            def active():
                frame = next(frames)
                if frame == 0:
                    for kind, key in ((pg.KEYDOWN, pg.K_k), (pg.KEYDOWN, pg.K_DOWN),
                                      (pg.KEYUP, pg.K_DOWN), (pg.KEYDOWN, pg.K_RIGHT),
                                      (pg.KEYDOWN, pg.K_RIGHT), (pg.KEYUP, pg.K_k),
                                      (pg.KEYUP, pg.K_RIGHT)):
                        pg.event.post(pg.event.Event(kind, key=key))
                elif frame == 1:
                    self.assertIsNone(bank.chromatic)
                    self.assertEqual(bank.pads[0].transpose, -11)
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_k))
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_k))
                else:
                    self.assertEqual(bank.key_slot, 0)
                    pg.event.post(pg.event.Event(pg.QUIT))
                return True
            desktop.run(bank, 48000, active, [0,0], None)

    def test_save_after_program_change_targets_the_displayed_bank(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'), tempfile.TemporaryDirectory() as d:
            import desktop
            from midi_transport import Programs
            from types import SimpleNamespace
            pg = desktop.pg
            bank = Bank(512, 16, 48000)
            bank.project = first = Path(d)/'001 First.zip'
            second = Path(d)/'002 Second.zip'
            bank.bank_program = 'Numbered'
            storage.save(bank, 48000, first)
            storage.save(bank, 48000, second)
            original = first.read_bytes()
            player = Programs(bank)
            self.addCleanup(player.close)

            def active():
                bank.midi(SimpleNamespace(type='program_change', channel=0, program=1), 'Keyboard')
                player.poll()
                player.job.result(2)
                player.poll()
                self.assertEqual(bank.project, second)
                bank.change_level(0, -30)
                pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_s, mod=pg.KMOD_CTRL))
                pg.event.post(pg.event.Event(pg.QUIT))
                return True

            desktop.run(bank, 48000, active, [0,0], first)
            self.assertEqual(first.read_bytes(), original)
            restored = Bank(512, 16, 48000)
            storage.load(restored, 48000, second)
            self.assertEqual(restored.levels[0], 70)

    def test_live_font_change_keeps_pad_targets_and_shortcuts_visible(self):
        from types import SimpleNamespace
        import desktop
        pg = desktop.pg
        b = Bank(128, 16, 48000)
        b.panel = SimpleNamespace(options={}, modal=False, restart_request=None)
        b.pad_layout = 'Piano'
        pads = dict(desktop.pad_rects(b))
        sizes = []
        original = desktop.display_fonts
        def loaded(large):
            fonts = original(large)
            sizes.append(fonts[20].get_height())
            return fonts
        def events():
            yield []
            yield []
            self.assertEqual(len(sizes), 1)
            b.panel.options['screen_font'] = 'Compact'
            yield []
            self.assertGreater(sizes[0],sizes[1])
            self.assertEqual(dict(desktop.pad_rects(b)),pads)
            yield [pg.event.Event(pg.QUIT)]
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'), \
                patch.object(pg.event, 'get', side_effect=events()), \
                patch.object(desktop, 'display_fonts', side_effect=loaded), \
                patch.object(desktop, 'fit_text', wraps=desktop.fit_text) as fit:
            desktop.run(b, 48000, lambda:True, (0,0))
            hotkeys = [c.args for c in fit.call_args_list if 'Esc Stop' in c.args[1]]
            self.assertTrue(hotkeys)
            for font, text, width in hotkeys:
                self.assertLessEqual(font.size(text)[0],width)

    def test_live_meter_uses_accent_but_preserves_clip_warning(self):
        from types import SimpleNamespace
        from screen_colors import ACCENTS
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            pg = desktop.pg
            bank = Bank(128, 16, 48000)
            bank.panel = SimpleNamespace(options={'screen_theme':'Pink'}, modal=False, restart_request=None)
            bank.peak = 12000
            expected = iter([None, ACCENTS['Pink'].rgb, ACCENTS['White'].rgb, desktop.RED])

            def active():
                color = next(expected)
                if color:
                    self.assertEqual(pg.display.get_surface().get_at((485,35)), pg.Color(color))
                    if color == desktop.RED:
                        pg.event.post(pg.event.Event(pg.QUIT))
                    elif color == ACCENTS['White'].rgb:
                        bank.peak = 32767
                    else:
                        bank.panel.options['screen_theme'] = 'White'
                return True

            desktop.run(bank, 48000, active, [0,0])

    def test_demo_loop_controls(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            from demo import kit
            pg = desktop.pg
            bank = kit(48000)
            bank.pad_layout = "4x4"
            frames = iter(range(3))

            def active():
                frame = next(frames)
                if frame == 0:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_t))
                    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, button=3,
                                                 pos=dict(desktop.pad_rects(bank))[12].center))
                elif frame == 1:
                    self.assertTrue(bank.sync)
                    self.assertTrue(bank.looping[12])
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_l))
                else:
                    self.assertFalse(bank.looping[12])
                    pg.event.post(pg.event.Event(pg.QUIT))
                return True

            desktop.run(bank, 48000, active, [0,0])
