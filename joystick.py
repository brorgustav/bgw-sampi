"""CrowPi2 analog navigation. Neutral must be observed before any action."""
from collections import deque


class Stick:
    def __init__(self):
        self.events = deque(maxlen=8)
        self.ready = False
        self.direction = None
        self.sent = False

    def update(self, x, y, now):
        dx, dy = x-512, y-512
        magnitude = max(abs(dx), abs(dy))
        if magnitude < 170:
            if self.direction and not self.sent and now-self.start >= .025:
                self.events.append(self.direction)
            self.ready = True
            self.direction = None
            return
        if not self.ready or magnitude < 310:
            return
        if self.direction is None:
            self.direction = ('right' if dx > 0 else 'left') if abs(dx) > abs(dy) else (
                'down' if dy > 0 else 'up')
            self.start = now
            self.sent = False
            self.next = now + (.55 if self.direction in ('left','right') else .035)
        elif now >= self.next:
            if self.direction in ('left', 'right'):
                if not self.sent:
                    self.events.append('ok' if self.direction == 'right' else 'back')
            else:
                self.events.append(self.direction)
                self.next = now + (.15 if self.sent else .45)
            self.sent = True

    def key(self):
        import curses
        if self.events:
            return {'left': curses.KEY_LEFT, 'right': curses.KEY_RIGHT,
                    'up': curses.KEY_UP, 'down': curses.KEY_DOWN,
                    'ok': 10, 'back': 27}[self.events.popleft()]

    def lcd(self, menu):
        while self.events:
            direction = self.events.popleft()
            if not menu.open:
                if direction in ('right', 'ok'):
                    menu.enter()
            else:
                previous = 'down' if menu.edit else 'up'
                menu.events.put(0 if direction in ('left','back') else
                                3 if direction in ('right','ok') else
                                1 if direction == previous else 2)
                menu.poll()


class Dialog:
    def __init__(self, win, stick):
        self.win, self.stick = win, stick

    def __getattr__(self, name):
        return getattr(self.win, name)

    def getch(self):
        code = self.stick.key()
        return self.win.getch() if code is None else code


def test_stick():
    import time
    from button_matrix import reader

    stick = Stick()
    print('Center the stick, then move in each direction and release. Ctrl+C exits.')
    with reader() as read:
        while True:
            x, y = read(1), read(0)
            stick.update(x, y, time.monotonic())
            action = stick.events.popleft() if stick.events else ''
            print(f'\rX {x:4}  Y {y:4}  {action:8}', end='\n' if action else '', flush=True)
            time.sleep(.02)


if __name__ == '__main__':
    try:
        test_stick()
    except KeyboardInterrupt:
        print()
