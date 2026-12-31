"""Generate an original 16-pad kit and render a short offline audition."""
import wave
import numpy as np
from bank import Bank

NAMES = ('Kick', 'Snare', 'Closed hat', 'Open hat',
         'Low tom', 'Clap', 'Rim', 'Bell',
         'Bass C', 'Bass Eb', 'Bass F', 'Bass G',
         'Keys Cm7', 'Keys Ebmaj7', 'Keys Fm7', 'Keys Gm7')


def kit(rate, block=256, *, pad_ab=False):
    bank = Bank(rate * 2, block, pad_ab=pad_ab)
    bank.readonly = True
    bank.names = NAMES
    rng = np.random.default_rng(42)
    t = np.arange(2 * rate) / rate
    tau = 2*np.pi
    noise = rng.normal(size=len(t))
    bright = np.diff(noise, prepend=0)

    def tone(freq):
        return np.sin(tau * freq * t)

    def hit(freq, bend, speed):
        return np.sin(tau*(freq*t + bend*(1-np.exp(-speed*t))/speed))

    def put(i, signal, decay, duration, level=.28, attack=.001):
        n = int(rate*duration)
        x = signal[:n]*np.exp(-decay*t[:n])*np.minimum(1, t[:n]/attack)
        k = min(n, max(2, rate//100))
        x[-k:] *= np.linspace(1, 0, k)
        bank.audio[i, :n] = np.rint(x*(32767*level/np.max(np.abs(x))))
        bank.positions[i] = bank.lengths[i] = n

    put(0, hit(49, 150, 42)+.08*noise*np.exp(-280*t), 9, .65, .48)
    put(1, .6*noise+hit(180, 90, 60)*np.exp(-15*t), 16, .4, .44)
    put(2, bright, 65, .1, .21)
    put(3, bright, 9, .55, .19)
    put(4, hit(98, 65, 33)+.22*tone(158), 10, .58, .38)
    bursts = sum(np.where(t>=d, np.exp(-75*(t-d)), 0) for d in (0,.014,.028))
    put(5, noise*(bursts+.22), 12, .4, .38)
    put(6, tone(485)+.55*tone(1220)+.24*noise, 52, .12)
    put(7, tone(784)+.55*tone(1885)*np.exp(-8*t), 6, 1)
    for j, root in enumerate((0,3,5,7)):
        f = 440*2**((36+root-69)/12)
        put(8+j, tone(f)+.38*tone(2*f)+.15*tone(3*f), 3, 1, .32, .006)
        chord = (0,4,7,11) if j==1 else (0,3,7,10)
        keys = sum(tone(4*f*2**(step/12)) for step in chord)
        put(12+j, keys*(1+.1*tone(5)), 2.4, 2, .23, .012)
    return bank


def preview(path, rate=48000):
    bank = kit(rate)
    step = round(rate * 60/104/4)
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((2, 2, rate, 0, 'NONE', ''))
        for tick in range(72):
            bar, beat = divmod(tick, 16)
            if bar < 4:
                if beat == 0:
                    bank.play(12+bar)
                if beat in (0, 7, 10):
                    bank.play(0)
                    bank.play(8+bar)
                if beat in (4,12):
                    bank.play(1)
                    if bar%2:
                        bank.play(5)
                if beat%2 == 0:
                    bank.play(3 if beat==14 else 2)
                if beat == 11:
                    bank.play(6)
                if beat == 15:
                    bank.play(4 if bar%2 else 7)
            for offset in range(0, step, 256):
                block = np.empty((min(256,step-offset),2), dtype=np.int16)
                bank.render(block, 2)
                wav.writeframesraw(block.astype('<i2', copy=False).tobytes())


if __name__ == '__main__':
    preview('Sampi-preview.wav')
