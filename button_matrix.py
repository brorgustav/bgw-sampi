"""CrowPi2 analog keypad on MCP3008 channel 4, SPI0 CE1."""
import argparse
from bisect import bisect_right
from contextlib import contextmanager
import json
import sys
import threading
import time

import audio_settings

# Nominal thresholds from the CrowPi2 button_matrix example linked in README.
LIMITS = (30, 90, 160, 230, 280, 330, 400, 470, 530, 590, 650, 720, 780, 840, 890, 960)
PADS = (12, 13, 14, 15, 8, 9, 10, 11, 6, 5, 4, 7, 0, 1, 2, 3)
FILE = 'button-matrix.json'
SOURCE = 'crowpi2-buttons'


def decoder(values=None):
    if values is None:
        return lambda raw: (PADS + (None,))[bisect_right(LIMITS, raw)]
    if (not isinstance(values, list) or len(values) != 17 or
            any(type(v) is not int or not 0 <= v <= 1023 for v in values)):
        raise ValueError('Expected 16 button readings and one idle reading')
    ordered = sorted(values)
    if any(b-a < 16 for a, b in zip(ordered, ordered[1:])):
        raise ValueError('Readings overlap. Repeat calibration with one button at a time.')
    limits = [(a+b+1)//2 for a, b in zip(ordered, ordered[1:])]
    pads = [None if v == values[-1] else values.index(v) for v in ordered]
    return lambda raw: pads[bisect_right(limits, raw)]


@contextmanager
def reader():
    import spidev
    spi = spidev.SpiDev()
    spi.open(0, 1)
    try:
        spi.max_speed_hz = 1000000

        def read(channel=4):
            _, hi, lo = spi.xfer2([1, (8+channel)<<4, 0])
            return ((hi & 3) << 8) | lo
        yield read
    finally:
        spi.close()


class Buttons:
    def __init__(self, bank, matrix=True):
        self.matrix = matrix
        self.stick = getattr(bank, "joystick", None)
        self.bank = bank
        self.done = threading.Event()
        self.held = self.candidate = None
        self.count = 0
        self.ready = False
        self.menu = getattr(bank, 'lcd_menu', None)
        self.menu_at = None
        self.menu_press = False

    def update(self, pad):
        if pad != self.candidate:
            self.candidate, self.count = pad, 0
        self.count += 1
        if (pad == 15 and self.held == pad and self.menu_at is not None
                and time.monotonic() >= self.menu_at):
            self.menu_at = None
            self.menu.enter()
        if self.count != 3:
            return
        if pad is None:
            self.ready = True
        if not self.ready or pad == self.held:
            return
        b = self.bank
        with b.lock:
            if self.menu_press and self.held == 4:
                b.record_button.release(b, 'lcd')
            if self.held is not None and not self.menu_press:
                b.release_gate((SOURCE, self.held))
            self.held = pad
            self.menu_at = None
            self.menu_press = False
            if pad is not None:
                if self.menu and self.menu.open:
                    self.menu_press = True
                    if pad == 4:
                        b.live_notice = b.record_button.press(b, 'lcd')
                    elif b.record_button.source == 'lcd' and not b.record_button.used:
                        self.menu_press = False
                        b.trigger(pad, key=(SOURCE, pad))
                    else:
                        self.menu.events.put(pad)
                    return
                if self.menu and pad == 15:
                    self.menu_at = time.monotonic() + getattr(b, 'lcd_hold_ms', 1200) / 1000
                b.trigger(pad, key=(SOURCE, pad))

    def poll(self):
        try:
            warn_at = time.monotonic() + 3
            while not self.done.wait(.003):
                if self.matrix:
                    self.update(self.decode(self.read()))
                if self.stick:
                    x, y = self.read(1), self.read(0)
                    now = time.monotonic()
                    self.stick.update(x, y, now)
                    if not self.stick.ready and now >= warn_at:
                        warn_at = float('inf')
                        print(f'Joystick not centered (X {x}, Y {y}). Release it or run sampi-joystick-calibrate.', file=sys.stderr)
        except OSError as exc:
            print(f'CrowPi2 SPI controls offline: {exc}', file=sys.stderr)
        finally:
            self.bank.disconnect(SOURCE)

    def __enter__(self):
        if self.matrix:
            self.decode = decoder(json.loads(audio_settings.read(FILE, 'null')))
        self.device = reader()
        self.read = self.device.__enter__()
        self.thread = threading.Thread(target=self.poll, daemon=True, name='Sampi buttons')
        try:
            self.thread.start()
        except BaseException:
            self.device.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, *exc):
        self.done.set()
        self.thread.join()
        self.device.__exit__(*exc)


def calibrate(read):
    values = []
    for pad in range(17):
        prompt = (f'Hold pad {pad+1:02} (row {pad//4+1} from bottom, column {pad%4+1} from left)'
                  if pad < 16 else 'Release all buttons')
        input(prompt + ' and press Enter. ')
        samples = []
        for _ in range(15):
            samples.append(read())
            time.sleep(.003)
        if max(samples)-min(samples) > 14:
            raise ValueError('Unstable reading. Hold the button through the reading and retry.')
        values.append(sorted(samples)[7])
        print('ADC', values[-1])
    decoder(values)
    audio_settings.save(FILE, json.dumps(values))
    print('Calibration saved. Restart Sampi to use it.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--calibrate', action='store_true')
    args = parser.parse_args()
    try:
        with reader() as read:
            if args.calibrate:
                return calibrate(read)
            decode = decoder(json.loads(audio_settings.read(FILE, 'null')))
            print('Press one button at a time. Ctrl+C exits.')
            previous = -1
            while True:
                raw = read()
                pad = decode(raw)
                if pad != previous:
                    print(f'ADC {raw:4}  ' + ('released' if pad is None else f'pad {pad+1:02}'), flush=True)
                    previous = pad
                time.sleep(.01)
    except (KeyboardInterrupt, EOFError):
        return
    except (ImportError, OSError, ValueError) as exc:
        raise SystemExit(f'{exc}. Check SPI0 CE1 and run bash setup-pi.sh --button-matrix.') from None


if __name__ == '__main__':
    main()
