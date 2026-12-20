"""CrowPi2 analog navigation. Neutral must be observed before any action."""
from collections import deque
import json
import sys
import audio_settings

FILE = 'joystick.json'
STEPS = ('center', 'left', 'right', 'up', 'down')


def axes(points):
    if (not isinstance(points, list) or len(points) != 5 or
            any(not isinstance(p, list) or len(p) != 2 or
                any(type(v) is not int or not 0 <= v <= 1023 for v in p) for p in points)):
        raise ValueError('Expected five pairs of joystick readings')
    center, left, right, up, down = points
    result = []
    for low, high in ((left, right), (up, down)):
        axis = max(range(2), key=lambda i: abs(high[i]-low[i]))
        a, b = low[axis]-center[axis], high[axis]-center[axis]
        if a*b >= 0 or min(abs(a), abs(b)) < 100:
            raise ValueError('Hold each direction fully, with the stick released for center')
        if any(abs(p[1-axis]-center[1-axis]) >= abs(p[axis]-center[axis]) for p in (low, high)):
            raise ValueError('Move straight along each axis, avoiding diagonals')
        result.append((axis, center[axis], a, b))
    if result[0][0] == result[1][0]:
        raise ValueError('Horizontal and vertical readings overlap')
    return result


def normalized(raw, calibration):
    axis, center, low, high = calibration
    delta = raw[axis]-center
    return delta*512/high if delta*high > 0 else -delta*512/low


def calibrate(read):
    from statistics import median
    import time
    points = []
    for direction in STEPS:
        prompt = 'Release the stick' if direction == 'center' else 'Hold fully ' + direction.upper()
        input(prompt + ' and press Enter. Keep still until the reading appears. ')
        readings = []
        for _ in range(25):
            readings.append((read(1), read(0)))
            time.sleep(.01)
        if any(max(values)-min(values) > 65 for values in zip(*readings)):
            raise ValueError('Unstable reading. Keep the stick still and retry')
        point = [median(values) for values in zip(*readings)]
        print(direction, *point)
        points.append(point)
    axes(points)
    audio_settings.save(FILE, json.dumps(points))
    print('Calibration saved. Restart Sampi to apply it.')


class Stick:
    def __init__(self, menu_mode=False):
        self.menu_mode = menu_mode
        self.axes = None
        try:
            points = json.loads(audio_settings.read(FILE, 'null'))
            if points is not None:
                self.axes = axes(points)
        except (ValueError, OSError) as exc:
            print(f'Using default joystick settings ({exc}). Run sampi-joystick-calibrate.', file=sys.stderr)
        self.events = deque(maxlen=8)
        self.ready = False
        self.direction = None
        self.sent = False

    def update(self, x, y, now):
        if self.axes:
            raw = (x, y)
            dx, dy = normalized(raw, self.axes[0]), normalized(raw, self.axes[1])
        else:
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
            horizontal = self.direction in ('left', 'right')
            self.next = now + (.55 if horizontal and not self.menu_mode else .035)
        elif now >= self.next:
            if self.direction in ('left', 'right'):
                if not self.sent:
                    self.events.append(self.direction if self.menu_mode else ('ok' if self.direction == 'right' else 'back'))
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
                if direction in ('right', 'ok', 'up', 'down'):
                    menu.enter()
                    if direction in ('up', 'down'):
                        menu.press(1 if direction == 'up' else 2)
                        menu.poll()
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


def main():
    import argparse
    from button_matrix import reader
    parser = argparse.ArgumentParser(description='Calibrate the CrowPi2 joystick')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--calibrate', action='store_true', help='learn center and four directions')
    modes.add_argument('--reset', action='store_true', help='restore default calibration')
    modes.add_argument('--test', action='store_true', help='display raw readings and gestures')
    args = parser.parse_args()
    try:
        if args.reset:
            audio_settings.save(FILE, 'null')
            print('Default joystick calibration restored. Restart Sampi.')
        elif args.calibrate:
            with reader() as read:
                calibrate(read)
        else:
            test_stick()
    except (ImportError, OSError, ValueError, EOFError) as exc:
        parser.error(f'{exc}. Check SPI0 and the joystick setting in sampi-config.')
    except KeyboardInterrupt:
        print()


if __name__ == '__main__':
    main()
