"""Fixed-size Sampi canvas in a resizable terminal. Sizes are columns x rows."""
import curses

PRESETS = ('auto', '60x20', '80x24', '100x32', '120x40', 'custom')


class TransportWindow:
    """Keep the live sequencer lamp in the spare last column of every page."""
    def __init__(self, win, controls=None):
        self.win, self.performance = win, controls

    def __getattr__(self, name):
        return getattr(self.win, name)

    def refresh(self):
        c = self.performance
        if c is not None and c.bank.seq.overdub:
            rows, cols = self.win.getmaxyx()
            if isinstance(self.win, Canvas):
                height, width = self.win.screen.getmaxyx()
                rows, cols = min(rows, height), min(cols, width)
            if rows > 1 and cols > 1:
                ink = c.colors.get('REC', 0) | curses.A_BOLD
                for mark in ('●', '*'):
                    try:
                        self.win.addnstr(0, cols-1, mark, 1, ink)
                        break
                    except UnicodeError:
                        continue  # ASCII-only terminal.
                    except curses.error:
                        break  # The SSH window may have resized.
        self.win.refresh()


def size(options):
    preset = options.get('terminal_size', 'auto')
    if preset == 'auto':
        return None
    if preset == 'custom':
        return options['terminal_rows'], options['terminal_columns']
    width, height = preset.split('x')
    return int(height), int(width)


def blocked_editor(controls):
    """Use the same visible area for input and paint, even after an SSH resize."""
    name = 'Audio warnings' if controls.monitor else {
        'live': 'Slot mixer' if controls.slot_page else 'Session',
        'trim': 'Trim',
    }.get(controls.mode)
    win = getattr(controls, 'win', None)
    if not name or win is None:
        return None
    size = win.getmaxyx()
    if not isinstance(size, tuple):
        return None
    rows, cols = size
    # A fixed canvas can be larger than its real window. Keypad Window
    # delegates attribute access to its wrapped curses window.
    canvas = win if isinstance(win, Canvas) else getattr(win, 'win', win)
    if isinstance(canvas, Canvas):
        height, width = canvas.screen.getmaxyx()
        rows, cols = min(rows, height), min(cols, width)
    if rows < 16 or cols < 60:
        return name, cols, rows


class Canvas:
    """Draw at fixed dimensions, keeping input and refresh on the real screen."""
    def __init__(self, screen, dimensions):
        self.screen = screen
        self.dimensions = dimensions
        self.pad = curses.newpad(*dimensions)
        self.origin = (0, 0)

    def __getattr__(self, key):
        return getattr(self.screen, key)

    def getmaxyx(self):
        return self.dimensions

    def bkgdset(self, *args):
        self.pad.bkgdset(*args)
        self.screen.bkgdset(*args)

    def erase(self):
        self.pad.erase()

    def clear(self):
        self.pad.erase()
        self.screen.clear()

    def addnstr(self, *args):
        self.pad.addnstr(*args)

    def refresh(self):
        height, width = self.screen.getmaxyx()
        rows, cols = self.dimensions
        top, left = max(0, (height-rows)//2), max(0, (width-cols)//2)
        self.origin = top, left
        self.screen.erase()
        try:
            self.pad.overwrite(self.screen, 0, 0, top, left,
                               top+min(rows, height)-1, left+min(cols, width)-1)
            if rows > height or cols > width:
                message = f'Ctrl+L fit | Need {cols}x{rows} | Terminal {width}x{height}'
                self.screen.addnstr(height-1, 0, message.ljust(width), width-1, curses.A_REVERSE)
            self.screen.refresh()
        except curses.error:
            # SIGWINCH can change the destination bounds before overwrite.
            pass
