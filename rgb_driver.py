"""Socket-activated CrowPi2 LED writer. No sampler code runs in this process."""
import signal
import socket
import time

PIXELS = 64
SIZE = 1 + PIXELS * 3


def serve(conn, strip):
    conn.settimeout(3)
    strip.begin()
    try:
        conn.sendall(b'R')
        while True:
            frame = bytearray()
            while len(frame) < SIZE:
                chunk = conn.recv(SIZE - len(frame))
                if not chunk:
                    return
                frame.extend(chunk)
            strip.setBrightness(min(20, frame[0]))
            for i in range(PIXELS):
                start = 1 + 3*i
                strip.setPixelColor(i, int.from_bytes(frame[start:start+3], 'big'))
            strip.show()
            conn.sendall(b'K')
            time.sleep(.025)
    finally:
        for i in range(PIXELS):
            strip.setPixelColor(i, 0)
        strip.show()


def stop(*args):
    raise SystemExit


if __name__ == '__main__':
    from rpi_ws281x import PixelStrip
    signal.signal(signal.SIGTERM, stop)
    with socket.socket(fileno=0) as client:
        try:
            serve(client, PixelStrip(PIXELS, 12, 800000, 10, False, 20, 0))
        except (ConnectionError, socket.timeout):
            pass
