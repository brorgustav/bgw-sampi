"""Exercise the actual spawned LCD process with a display that owns no pins."""
from contextlib import contextmanager
import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest

from display_worker import pirate_screen, _ready
from pad_layout import GRIDS
from panel_view import Screen
from rgb_matrix import Display


@contextmanager
def _fake_lcd(pirate, oled, address, options):
    if options['screen_rotate'] == 180:
        raise OSError('SPI unavailable')
    seen = set()
    log = None
    def draw(lines, view, fps, *, urgent):
        nonlocal log
        if lines[0] == 'failed':
            raise OSError('SPI unplugged')
        log = Path(lines[0])
        seen.add(view)
        with log.open('a') as f:
            print(os.getpid(), pirate, oled, options['screen_rotate'],
                  options['screen_theme'], options['screen_font'], fps, urgent, len(seen), file=f)
    try:
        yield draw
    finally:
        if log:
            with log.open('a') as f:
                print('closed', file=f)


class Worker(unittest.TestCase):
    def setUp(self):
        self.children = {p.pid for p in multiprocessing.active_children()}

    def tearDown(self):
        self.assertFalse({p.pid for p in multiprocessing.active_children()} - self.children)

    def test_isolated_display_preserves_grid_cache_key_and_live_style(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp)/'frames'
            lines = (str(log),'Pad 01')
            view = Screen('Pads',100,matrix=Display((0,)*64,100,'pads',
                          grid=GRIDS['3x3','Bottom left']))
            opts = {'screen_rotate':270,'unrelated':lambda:None}
            with pirate_screen(opts, open_display=_fake_lcd) as show:
                show(lines,view,10)
                opts['screen_theme'] = 'Pink'
                opts['screen_font'] = 'Compact'
                show(lines,view,5,urgent=True)
            first, second, close = log.read_text().splitlines()
            pid = first.split()[0]
            self.assertNotEqual(int(pid),os.getpid())
            self.assertEqual(first, f'{pid} True False 270 Mint Large 10 False 1')
            self.assertEqual(second, f'{pid} True False 270 Pink Compact 5 True 1')
            self.assertEqual(close,'closed')

    def test_failure_is_reported_at_startup_or_during_draw(self):
        with self.assertRaisesRegex(RuntimeError,'SPI unavailable'):
            with pirate_screen({'screen_rotate':180},open_display=_fake_lcd):
                self.fail('Should not start')
        with self.assertRaisesRegex(RuntimeError,'SPI unplugged'):
            with pirate_screen({}, open_display=_fake_lcd) as show:
                show(('failed','test'))

    def test_lost_or_stalled_display_has_a_bounded_wait(self):
        parent, child = multiprocessing.Pipe()
        with parent, child:
            with self.assertRaises(TimeoutError):
                _ready(parent,0)
            child.close()
            with self.assertRaisesRegex(RuntimeError,'process exited'):
                _ready(parent,1)
