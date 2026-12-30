"""Pirate Audio Speaker strip controls. No GPIO work on the audio thread."""
from contextlib import contextmanager
import time

MOVES = {'A': (-1, 0), 'B': (1, 0), 'X': (0, -1), 'Y': (0, 1)}


class Keys:
    def __init__(self):
        self.ready = set()
        self.down = {}
        self.released = {}

    def update(self, pressed, now, move):
        for key, delta in MOVES.items():
            if key not in self.ready:
                if key not in pressed:
                    self.ready.add(key)
                continue
            if key not in pressed:
                if key in self.down and now - self.released.setdefault(key, now) >= .025:
                    del self.down[key], self.released[key]
                continue
            self.released.pop(key, None)
            if key not in self.down:
                self.down[key] = now + .45
                move(*delta)
            elif now >= self.down[key]:
                self.down[key] = now + .12
                move(*delta)


@contextmanager
def buttons(mode, panel=None):
    import gpiod
    import gpiodevice
    from gpiod.line import Direction, Bias, Value
    pins = (5, 6, 16, 20 if mode == 'legacy' else 24)
    settings = gpiod.LineSettings(direction=Direction.INPUT, bias=Bias.PULL_UP, active_low=True)
    with gpiodevice.find_chip_by_platform() as chip, chip.request_lines(
            consumer='sampi-buttons', config={pins: settings}) as lines:
        from panel_controls import Gestures
        keys = Gestures(panel) if panel else Keys()
        def poll(move):
            values = lines.get_values(list(pins))
            pressed = {k for k, v in zip(MOVES, values) if v == Value.ACTIVE}
            if panel:
                keys.update(pressed)
            else:
                keys.update(pressed, time.monotonic(), move)
        try:
            yield poll
        finally:
            if panel:
                panel.b.cancel_modifiers('hat')
                panel.hat_hint = None


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Test Pirate Audio buttons with Sampi closed')
    parser.add_argument('--legacy', action='store_true', help='Y on GPIO 20')
    args = parser.parse_args()
    names = {v:k for k,v in MOVES.items()}
    try:
        with buttons('legacy' if args.legacy else 'standard') as poll:
            print('Press A B X Y. Ctrl+C exits.', flush=True)
            while True:
                poll(lambda x,y: print(names[x,y], flush=True))
                time.sleep(.01)
    except KeyboardInterrupt:
        pass
