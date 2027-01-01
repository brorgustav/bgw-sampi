"""Screen snapshots and real controller events without a Pi, MIDI port or speaker."""
import curses
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import pickle
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np
import controllers
import graphic_display
import grid_keys
from input_router import Inputs
import pad_layout
from pad_navigation import Router
from panel_controls import keyboard_menu
import panel_draw
import panel_view
import panel_widgets
import rgb_matrix
import samples
import waveform
from screen_colors import ACCENTS
from sound_layers import B_OFFSET as B
from terminal_size import Canvas
from terminal_ui import Controls, draw
from test_standalone import fixture
from test_ui_simplicity import Screen


class InteractiveDisplay(unittest.TestCase):
    def setUp(self):
        p = self.p = fixture(pad_ab=True)
        self.addCleanup(p.close)
        b = self.b = p.b
        b.ensure_b()
        b.pads[0] = replace(b.pads[0],name='Cello',attack=5)
        samples.put(b, B, b.audio[0,:9300].copy(), samples.Pad(name='Tape Flute',attack=140),100)
        b.pad_balances[0] = 33.7
        b.select_slot(0)
        self.c = p.controls = Controls(b,p.gain)

    def frame(self):
        self.p.poll()
        return panel_view.snapshot(self.p, time.monotonic())

    def show(self, key):
        self.b.strip_index = grid_keys.control_items(self.b).index(key)
        self.p.show_strip()
        return self.frame()

    def test_whole_pad_clipboard_names_both_sides_while_editing_b(self):
        b, p = self.b, self.p
        b.select_layer('B')
        p.enter()
        p.group = tuple(p.groups).index('Pad')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Pad tools')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Copy / paste')
        p.navigate('B')
        for key, title in [('copy_both', 'Copy 01 · A+B'), ('paste_both', 'Paste 01 · A+B'),
                           ('paste', 'Paste 01 · To B')]:
            p.row = p.groups['Pad'].index(key)
            self.assertEqual(self.frame().menu[0], title)

    def test_piano_sides_and_real_b_only_progress(self):
        b = self.b
        b.resize_slots(19)
        b.pad_layout = 'Piano'
        b.piano_start = 57
        samples.put(b,B+5,np.ones(1000,'i2'),samples.Pad(name='Kick'),100)
        b.positions[0] = b.lengths[0]
        b.positions[B+5] = 540
        b.select_slot(5)
        v = self.frame()
        self.assertEqual(v.matrix.sides[:7],('AB','A','A','A','A','B',''))
        self.assertEqual(v.home.piano_detail,'B plays  ·  Edit A')
        self.assertEqual(v.progress[5],54)
        self.assertFalse(rgb_matrix.snapshot(b,0,leds=True).sides)
        rows = self.terminal().rows
        self.assertIn('· B',''.join(rows))
        self.assertIn('###..',''.join(rows))
        b.select_slot(6)
        self.assertEqual(self.frame().home.piano_detail,'Record or load a sound')
        b.select_slot(0)
        b.key_mode(True)
        self.assertFalse(self.frame().matrix.sides)
        self.assertNotIn('· B',''.join(self.terminal().rows))

    def test_blend_orders_both_clips_and_reuses_their_peaks(self):
        b,p = self.b,self.p
        b.launch_settings = {'pirate_audio':True}
        b.positions[B] = 4650
        before = b.trigger_count, b.version
        frame = self.show('layer_balance')
        a,other = frame.blend
        self.assertEqual((a.name,other.name),('Cello','Tape Flute'))
        self.assertIs(a.bars,frame.wave)
        self.assertEqual((a.start,other.start,other.end,other.cursor),(2,0,100,50))
        self.assertEqual(pickle.loads(pickle.dumps(frame)),frame)
        self.assertIn('A 66.3%  B 33.7%',''.join(self.terminal().rows))
        with patch.object(waveform,'_magnitudes',side_effect=AssertionError('rescanned PCM')):
            b.positions[B] = 6975
            moved = self.frame()
            self.assertEqual(moved.blend[1].cursor,75)
            self.assertIs(moved.blend[1].bars,other.bars)
            self.assertIs(moved.blend[0].bars,a.bars)
            b.select_layer('B')
            second = self.show('layer_balance')
        self.assertIs(second.wave,second.blend[1].bars)
        self.assertEqual(second.blend, moved.blend)
        self.assertEqual(before,(b.trigger_count,b.version))
        self.show('trim_start')
        self.assertIsNone(p.blend_cache)
        b.launch_settings['pirate_audio'] = False
        self.assertIsNone(self.show('layer_balance').blend)
        self.assertIsNone(p.blend_cache)

    def test_linked_edit_labels_both_units_and_wave_side(self):
        b = self.b
        b.select_layer('B')
        self.assertEqual(self.show('attack').layer_edit,('B',()))
        b.select_layer('A+B')
        self.assertEqual(self.show('attack').layer_edit,('B',('5 ms','140 ms')))
        self.assertEqual(self.show('trim_start').layer_edit,('B',('2.5%','0%')))
        self.assertIsNone(self.show('mute').layer_edit)
        b.key_mode(True)
        b.pads[B] = replace(b.pads[B],transpose=-7)
        self.assertEqual(self.show('transpose_both').layer_edit.values,('+0 st','-7 st'))

    def test_layer_message_yields_to_arming_waiting_and_recording(self):
        b,p = self.b,self.p
        b.inputs = Inputs(b,128,'Mic',None,None)
        b.inputs.set_monitor(35)
        b.trigger_db,b.trigger_level = -20,3277
        b.select_layer('B')
        self.assertTrue(self.frame().home.selecting)
        p.action('Record')
        p.release('Record')
        ready = self.frame().capture
        self.assertEqual((ready.target,ready.state,ready.action),('Layer B','ARM','Hold pad'))
        self.assertIsNone(ready.take)
        b.trigger(6, key=('pad',6))
        waiting = self.frame()
        self.assertFalse(waiting.wave)
        self.assertEqual((waiting.capture.state,waiting.capture.target,waiting.capture.trigger),
                         ('WAIT','Pad 07 B',-20))
        b.capture(np.full(2400,16384,'i2'),1)
        take = self.frame().capture
        self.assertEqual((take.state,take.source,take.monitor,take.action),
                         ('REC','Mic','Mon LIVE 35%','Release pad'))
        self.assertEqual(take.take.slot,B+6)
        self.assertEqual(take.peak,16384)
        p.notice('Temporary status')
        self.assertEqual(self.frame().capture, take)
        p.show_strip()
        self.assertEqual(self.frame().capture,take)
        b.release_gate(('pad',6))
        self.assertIsNone(self.frame().capture)

    def terminal(self, width=80, height=24):
        win = Screen(width, height)
        draw(win,self.c,12000,self.p.monitor,'USB',False)
        return win

    def click(self, action, offset=(0,0)):
        win = self.terminal()
        y,x,end,_ = next(r for r in self.c.grid_buttons if r[-1] == action)
        self.assertEqual(win.rows[y][x], '[')
        self.assertEqual(win.rows[y][end-1], ']')
        if offset != (0,0):
            with patch('terminal_size.curses.newpad'):
                self.c.win = Canvas(Mock(),(24,80))
            self.c.win.origin = offset
        event = (0,x+1+offset[1],y+offset[0],0,curses.BUTTON1_PRESSED)
        with patch('curses.getmouse',return_value=event):
            self.c.press(curses.KEY_MOUSE)

    def test_selecting_layers_keeps_grid_and_character_message(self):
        p,b = self.p,self.b
        before = b.trigger_count,b.version
        for side in ('B','A+B','A'):
            self.c.controller_notice(b.select_layer(side))
            view = self.frame()
            self.assertEqual(view.page,'Pads')
            self.assertFalse(view.menu)
            self.assertTrue(view.home.selecting)
            self.assertEqual(view.home.layers.focus,side)
            self.assertEqual(view.home.layers.ratio,'66.3:33.7')
            self.assertEqual(panel_view.compact(view,p.display),p.display)
            self.assertEqual(pickle.loads(pickle.dumps(view)),view)
            if side == 'A+B':
                self.assertEqual(view.home.layers.files,'B')
                self.assertIn('on B',p.display[1])
        self.assertEqual(before,(b.trigger_count,b.version))
        p.notice('Input offline'.ljust(16)+'Connect mic')
        self.assertEqual(self.frame().menu_kind,'notice')
        p.until = 0
        b.select_slot(4)
        p.action('Layer B')
        self.assertEqual(self.frame().home.value,'Empty')
        b.lcd_view = 'text'
        p.until = 0
        self.assertEqual(self.frame().page,'Text')

    def test_link_during_strip_keeps_envelopes_in_view(self):
        p,b = self.p,self.b
        b.strip_index = grid_keys.control_items(b).index('attack')
        p.show_strip()
        self.frame()
        for side, expected in (('B','140 ms'),('A+B','5/140 ms'),('A','5 ms')):
            self.c.controller_notice(b.select_layer(side))
            view = self.frame()
            self.assertEqual(view.strip.key,'attack')
            self.assertEqual(view.strip.value,expected)
            self.assertEqual(view.guide.linked,side == 'A+B')
            self.assertFalse(view.menu)

    def test_buttons_follow_canvas_and_never_play_a_pad(self):
        b = self.b
        before = b.trigger_count
        self.click('B', (6,13))
        self.assertEqual(b.layer_label,'B')
        self.click('A+B')
        self.assertEqual(b.layer_label,'A+B')
        self.click(curses.KEY_UP)
        self.assertEqual((b.levels[0],b.levels[B]),(105,105))
        self.click(curses.KEY_RIGHT)
        self.assertEqual(grid_keys.strip_key(b),'layer_balance')
        self.click('A')
        self.assertEqual((b.layer_label,b.trigger_count),('A',before))
        self.p.enter()
        self.p.poll()
        self.terminal()
        self.assertFalse(self.c.grid_buttons)

    def test_click_targets_survive_resize_and_clear_on_arm(self):
        for size in ((60,16),(80,24),(120,40),(25,8)):
            win = self.terminal(*size)
            for y,x,z,action in self.c.grid_buttons:
                self.assertTrue(0 <= x < z < size[0])
                self.assertTrue(win.rows[y][x:z].startswith('['),action)
                self.assertTrue(win.rows[y][x:z].endswith(']'),action)
        self.b.record_button.press(self.b,'test',False)
        self.terminal()
        self.assertNotIn('B',[r[-1] for r in self.c.grid_buttons])

    def test_linked_overview_reuses_each_waveform_and_yields_to_trim(self):
        b,c = self.b,self.c
        b.select_layer('A+B')
        rows = self.terminal().rows
        self.assertTrue(any(row.startswith('A  ') and '[' in row for row in rows))
        self.assertTrue(any(row.startswith('B  ') and '[' in row for row in rows))
        a,other = c.overview,c.second_overview
        self.assertIs(a[0],b.audio.clips[0])
        self.assertIs(other[0],b.audio.clips[B])
        self.terminal()
        self.assertIs(c.overview,a)
        self.assertIs(c.second_overview,other)
        b.strip_index = grid_keys.control_items(b).index('trim_start')
        self.terminal()
        self.assertIsNone(c.second_overview)
        self.assertEqual(c.overview[2],78)

    def test_pad_values_edit_and_controller_specific_prompts(self):
        c,p = self.c,self.p
        router = Router(controllers.Hub(c,'',False,[]),{},headless=True)
        router.owner = 'pad:test'
        router.device_keys = {'4':'Navigate Left','6':'Navigate Right',
                              '+':'Navigate Up','-':'Navigate Down'}
        self.b.select_layer('A+B')
        p.enter()
        self.assertEqual(self.frame().buttons,(('4','Back'),('+/-','Move'),('6','Open')))
        self.assertIn('Record to A.', keyboard_menu(self.frame().menu)[3])
        p.navigate('B')
        p.row = p.groups['Pad'].index('Playback')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Envelope')
        p.navigate('B')
        p.row = p.groups['Pad'].index('attack')
        v = self.frame()
        self.assertEqual(v.menu_kind,'fields')
        self.assertIn('Attack  5/140 ms',v.menu[1])
        self.assertEqual(v.envelope, (('A', 5), ('B', 140)))
        self.assertIn('A 5 ms  ·  B 140 ms', ''.join(self.terminal(25,8).rows))
        self.assertTrue(v.menu[1][p.row+1].startswith('Release  '))
        self.assertEqual(v.menu[3],'4 Back  6 adjust')
        self.assertEqual(v.buttons[-1],('6','Adjust'))
        self.assertEqual(keyboard_menu(p.detail)[3],'Esc Back  Enter adjust')
        p.navigate('B')
        v = self.frame()
        self.assertEqual((v.menu_kind,v.menu[3]),('edit','+/- adjust  6 done'))
        self.assertEqual(v.buttons,(('4','Back'),('+/-','Adjust'),('6','Done')))
        self.assertEqual(keyboard_menu(p.detail)[3],'Up/Down adjust  Enter done')
        router.owner = None
        p.options['screen_rotate'] = 180
        self.assertEqual(self.frame().menu[3],'A/B adjust  X done')
        p.confirm = ('paste',B,self.b.version)
        confirm = self.frame()
        self.assertEqual(confirm.menu_kind,'confirm')
        self.assertEqual(confirm.menu[3],'Layer B')
        self.assertEqual(confirm.buttons,(('Y','Back'),('A/B','Move'),('X','Choose')))
        p.navigate('A')
        self.assertIsNone(p.confirm)
        self.assertEqual(keyboard_menu(('Pad',(),0,'Layer B empty'))[3],'Layer B empty')

    def test_piano_lcd_notes_follow_the_visible_keys_and_korg_chord(self):
        b = self.b
        b.resize_slots(19)
        b.pad_layout = 'Piano'
        b.piano_start = 57
        b.key_mode(True)
        self.assertEqual(panel_widgets.piano_notes(self.frame().matrix), 'A3 – D#5')
        for i, expected in ((3,'C4'), (7,'C4 E4'), (10,'C4 E4 G4'),
                            (14,'C4 E4 G4 B4'), (17,'C4 E4 G4 B4 +1')):
            b.trigger(i, key=('hid',i))
            self.assertEqual(panel_widgets.piano_notes(self.frame().matrix), expected)
        b.stop()
        b.chords.configure(b,dict(chord_enabled=True,chord_preset='Korg'))
        b.trigger(4,key=('hid',4))
        view = self.frame()
        self.assertEqual(view.home.status,'Cmaj7')
        self.assertEqual(panel_widgets.piano_notes(view.matrix),'C4 E4 G4 B4')

    def display_font(self):
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        mac = Path('/System/Library/Fonts/SFNSMono.ttf')
        if mac.exists():
            self.enterContext(patch.object(graphic_display,'font_at',
                              lru_cache()(lambda px: ImageFont.truetype(str(mac),px))))
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('Display font unavailable')

    def test_grid_layer_marks_follow_theme_without_changing_leds_or_notes(self):
        self.display_font()
        from PIL import ImageColor
        b = self.b
        b.pad_colors = {'selected':0}  # Disable dimming on the physical LEDs.
        b.resize_slots(19)
        b.pad_layout = 'Piano'
        samples.put(b,B+5,np.ones(1000,'i2'),samples.Pad(name='Kick'),100)
        for root in (57,59):
            b.piano_start = root
            v = self.frame()
            self.assertEqual(v.matrix.pixels,rgb_matrix.snapshot(b,0,leds=True).pixels)
            for name in ('Mint','Amber'):
                tone = ACCENTS[name].rgb
                palette = [ImageColor.getrgb(c) for c in (tone,panel_widgets.secondary(tone))]
                im = panel_draw.render(self.p.display,v,True,name)
                for i,truth in ((0,(True,True)),(1,(True,False)),(5,(False,True)),(6,(False,False))):
                    x,_,right,bottom = graphic_display.piano_box(v.matrix.grid,i,True)
                    left = (x+right-11)//2
                    for j,lit in enumerate(truth):
                        color = im.getpixel((left+2+6*j,27+bottom-9))
                        self.assertEqual(color==palette[j],lit,(name,root,i,j))
        b.key_mode(True)
        notes = self.frame()
        with patch.object(graphic_display,'layer_marks') as marks:
            panel_draw.grid_image.cache_clear()
            panel_draw.render(self.p.display,notes,True)
            marks.assert_not_called()

    def test_lcd_frames_keep_both_readouts_and_oled_fallback(self):
        self.display_font()
        from PIL import ImageDraw
        b,p = self.b,self.p
        b.inputs = Inputs(b,128,'Mic',None,None)
        blend = self.show('layer_balance')
        p.strip_until = 0
        self.c.press('r')
        armed = self.frame()
        self.c.press('7')
        b.capture(np.full(2400,32767,'i2'),1)
        recording = self.frame()
        b.record_button.index = 1
        p.show_strip()
        gain = self.frame()
        self.c.press('r')
        p.enter()
        root = self.frame()
        p.confirm = ('record',B,b.version)
        decision = self.frame()
        original = ImageDraw.ImageDraw.text
        def capture(draw,point,value,*args,**kw):
            labels.add(value)
            return original(draw,point,value,*args,**kw)
        for v,want in ((blend,{'Cello','Tape Flute','A 66.3%','B 33.7%'}),
                       (armed,{'ARMED','Layer A','Choose a pad'}),
                       (recording,{'REC','Pad 07 A','CLIP','0.0 dBFS','R to finish'}),
                       (gain,{'REC','Pad 07 A','CLIP','Input gain'}),
                       (root,{'Back','Move','Open'}),
                       (decision,{'Layer B','Back','Cancel','Record here','Choose'})):
            for large in (True,False):
                with self.subTest(page=v.page,title=v.title,large=large):
                    labels = set()
                    with patch.object(ImageDraw.ImageDraw,'text',capture):
                        result = panel_draw.render(p.display,v,True,large=large)
                    self.assertEqual(result.size,(240,240))
                    self.assertFalse(want-labels,labels)
                    plain = replace(v,blend=None,buttons=(),capture=None)
                    def oled(view):
                        return panel_draw.render(p.display,view,False,large=large).tobytes()
                    self.assertEqual(oled(v),oled(plain))

    def test_large_piano_lcd_stacks_names_and_keeps_all_nineteen_keys(self):
        self.display_font()
        from PIL import ImageDraw
        b = self.b
        b.resize_slots(19)
        b.pad_layout = 'Piano'
        b.piano_start = 57
        b.pads[0] = replace(b.pads[0],name='Mellotron Flute')
        b.select_layer('B')
        view = self.frame()
        self.assertEqual([i+1 for i in range(19) if view.matrix.grid.cell(i)[0]==0],
                         [2,5,7,10,12,14,17,19])
        labels = {}
        original = ImageDraw.ImageDraw.text
        def capture(draw, point, value, *args, **kw):
            # A temporary footer can repeat the active sound's name.
            labels.setdefault(value,point)
            return original(draw,point,value,*args,**kw)
        with patch.object(ImageDraw.ImageDraw,'text',capture):
            panel_draw.render(self.p.display,view,True)
            self.assertTrue({'A 66.3%', 'Blend', '33.7% B'} <= labels.keys())
            a, z = labels['Mellotron Flute'], labels['Tape Flute']
            self.assertEqual(a[0],z[0])
            self.assertLess(a[1],z[1])
            boxes = [graphic_display.piano_box(view.matrix.grid,i,True) for i in range(19)]
            self.assertLess(labels['Blend'][1],min(y for _,y,_,_ in boxes)+27)
            self.assertGreater(a[1],max(y for _,_,_,y in boxes)+27)
            labels.clear()
            panel_draw.render(self.p.display,view,True,large=False)
            self.assertNotIn('Blend',labels)
            self.assertEqual(labels['A'][1],labels['B'][1])

    def test_sequence_lamp_follows_record_even_on_a_stationary_menu(self):
        self.display_font()
        b, p = self.b, self.p
        p.locked = True
        b.seq.start()
        self.assertFalse(self.frame().seq_recording)
        b.seq.record(True)
        views = []
        for page in ('Pads','Mixer','Waveform','Recording','Dashboard','Sequence'):
            p.base = p.page = page
            views.append(self.frame())
            self.assertEqual(views[-1].page, page)
        views.append(self.show('level'))
        p.midi_menu(True)
        menu = self.frame()
        self.assertTrue(menu.menu)
        views.extend((menu, replace(menu, page='Text', menu=())))
        for view in views:
            self.assertTrue(view.seq_recording)
            for large in (True, False):
                with self.subTest(page=view.page, large=large):
                    image = panel_draw.render(p.display,view,True,large=large)
                    self.assertEqual(image.getpixel((229,13)),(255,53,75))
        b.seq.record(False)
        stopped = self.frame()
        self.assertTrue(b.seq.running)
        self.assertEqual(menu.menu, stopped.menu)
        self.assertFalse(stopped.seq_recording)
        self.assertNotEqual(panel_draw.render(p.display,stopped,True).getpixel((229,13)),
                            (255,53,75))
        b.seq.record(True)
        b.seq.stop()
        self.assertFalse(self.frame().seq_recording)

    def test_rendered_layer_badges_and_edit_focus(self):
        self.display_font()
        b,p = self.b,self.p
        b.select_layer('A+B')
        for layout in pad_layout.LAYOUTS:
            b.pad_layout = layout
            view = self.frame()
            self.assertEqual(panel_draw.render(p.display,view,False).size,(128,64))
            for theme in ACCENTS:
                im = panel_draw.render(p.display,view,True,theme)
                self.assertEqual(im.size,(240,240))
                self.assertNotEqual(im.getpixel((9,188)),im.getpixel((126,188)))
        p.enter()
        p.navigate('B')
        p.row = p.groups['Pad'].index('Playback')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Envelope')
        p.navigate('B')
        p.row = p.groups['Pad'].index('attack')
        browse = self.frame()
        p.navigate('B')
        edit = self.frame()
        for colour in (True,False):
            a = panel_draw.render(p.display,browse,colour)
            z = panel_draw.render(p.display,edit,colour)
            self.assertNotEqual(a.tobytes(),z.tobytes())
