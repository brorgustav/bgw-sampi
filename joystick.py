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
    released, left, right, up, down = points
    center = released.copy()
    # Some sticks report a rail voltage at rest. Infer the active midpoint
    # only when both perpendicular readings corroborate the opposite pair.
    for i in range(2):
        if 45 < released[i] < 978:
            continue
        ordered = sorted(p[i] for p in (left, right, up, down))
        lo, mid1, mid2, hi = ordered
        if (mid2-mid1 <= 45 and abs((mid1+mid2)-(lo+hi)) <= 90
                and min(mid1-lo, hi-mid2) >= 100
                and min(abs(released[i]-v) for v in ordered) >= 100):
            center[i] = (mid1+mid2)//2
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


def read_point(read):
    """Wait for a stable cluster of paired readings, ignoring isolated spikes."""
    from statistics import median
    import time
    time.sleep(.2)
    for _ in range(3):
        readings = []
        for _ in range(25):
            readings.append((read(1), read(0)))
            time.sleep(.01)
        xs, ys = zip(*readings)
        x, y = median(xs), median(ys)
        stable = sum(abs(a-x) <= 45 and abs(b-y) <= 45 for a, b in readings)
        if stable >= 21:
            return [x, y]
    print(f'Last window: X {min(xs)}..{max(xs)}, Y {min(ys)}..{max(ys)}, '
          f'{stable}/25 steady pairs. Need 21. Check the axes with sampi-joystick-calibrate --test.')
    return None


def calibrate(read):
    points = []
    for direction in STEPS:
        prompt = 'Release the stick' if direction == 'center' else 'Hold fully ' + direction.upper()
        while True:
            input(prompt + ' and press Enter. Keep still until the reading appears. ')
            point = read_point(read)
            if point is not None:
                break
            print(f'Retrying {direction} only. Ctrl+C cancels without saving.')
        print(direction, *point)
        points.append(point)
    axes(points)
    audio_settings.save(FILE, json.dumps(points))
    print('Calibration saved. Restart Sampi to apply it.')


class Stick:
    def __init__(self, threshold=82):
        self.threshold = threshold * 512 / 100
        self.neutral_since = None
        self.axes = None
        try:
            points = json.loads(audio_settings.read(FILE, 'null'))
            if points is not None:
                self.axes = axes(points)
                self.released = points[0]
        except (ValueError, OSError) as exc:
            print(f'Using default joystick settings ({exc}). Run sampi-joystick-calibrate.', file=sys.stderr)
        self.events = deque(maxlen=8)
        self.block_repeats = False
        self.repeat_target = None
        self.ready = False
        self.direction = None
        self.sent = False

    def update(self, x, y, now):
        if self.axes:
            raw = (x, y)
            if abs(x-self.released[0]) <= 45 and abs(y-self.released[1]) <= 45:
                dx = dy = 0
            else:
                dx, dy = normalized(raw, self.axes[0]), normalized(raw, self.axes[1])
        else:
            dx, dy = x-512, y-512
        magnitude = max(abs(dx), abs(dy))
        if magnitude < 170:
            if self.neutral_since is None:
                self.neutral_since = now
            if not self.sent or now - self.neutral_since >= .035:
                self.ready = True
                self.direction = None
                self.sent = False
            return
        self.neutral_since = None
        # Reject diagonals and implausible excursions beyond calibrated travel.
        valid = (self.threshold <= magnitude <= 1.35 * 512
                 and min(abs(dx), abs(dy)) < magnitude * .65)
        direction = ('right' if dx > 0 else 'left') if abs(dx) > abs(dy) else (
            'down' if dy > 0 else 'up')
        if not self.ready or not valid:
            if not self.sent:
                self.direction = None
            return
        if self.direction != direction:
            if not self.sent:
                self.direction = direction
                self.next = now + .018
            return
        if now >= self.next:
            if not self.sent or direction in ('up', 'down'):
                if not self.sent:
                    self.started = now
                self.events.append((direction, now-self.started))
                self.next = now + (.095 if self.sent else .28)
                self.sent = True

    def lcd(self, menu):
        import grid_keys
        while self.events:
            direction, held = self.events.popleft()
            if not held:
                self.block_repeats = False
                self.repeat_target = grid_keys.navigation_target(menu.b)
            elif self.repeat_target != grid_keys.navigation_target(menu.b):
                self.block_repeats = True
            if menu.b.arrow_modifier and not getattr(menu, 'modal', menu.open):
                # Stay blocked after releasing Key Mode until the stick has
                # returned to neutral and produced another fresh direction.
                self.block_repeats = True
            if not (held and (self.block_repeats or self.events)):
                menu.move(*DIRECTIONS[direction], held=held)


DIRECTIONS = {'left': (-1, 0), 'right': (1, 0), 'up': (0, -1), 'down': (0, 1)}


def test_stick():
    import time
    from button_matrix import reader

    import preferences
    threshold = preferences.load()['joystick_threshold']
    print(f'Stick threshold: {threshold}%')
    stick = Stick(threshold)
    print('Center the stick, then move in each direction and release. Ctrl+C exits.')
    with reader() as read:
        while True:
            x, y = read(1), read(0)
            stick.update(x, y, time.monotonic())
            action = stick.events.popleft()[0] if stick.events else ''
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
