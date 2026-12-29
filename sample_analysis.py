"""Bounded, offline analysis of mono PCM. Never call from an audio callback."""
from math import log2
from typing import NamedTuple

import numpy as np


class Pitch(NamedTuple):
    note: int
    cents: int
    hz: float
    confidence: float


class Loop(NamedTuple):
    start: int
    end: int
    match: float


def _peaks(audio, hop):
    # Reduce before widening. abs(int16(-32768)) would wrap.
    idx = np.arange(0, len(audio), hop)
    return np.maximum(np.maximum.reduceat(audio, idx).astype(np.int32),
                      -np.minimum.reduceat(audio, idx).astype(np.int32))


def transients(audio, rate, sensitivity=1):
    """Attack positions, strongest first. The caller chooses how many to use."""
    hop = max(1, round(.002*rate))
    if len(audio) < hop*8:
        return ()
    peaks = _peaks(audio, hop)
    high = peaks.max()
    if high < 20:
        return ()
    # Compare each attack with its local floor. Average two bins to avoid
    # zero crossings splitting an otherwise steady low note.
    env = np.convolve(peaks, [.5,.5])[:-1]
    prior = np.pad(env, (12,0))
    sums = np.cumsum(np.r_[0., prior])
    floor = (sums[10:len(env)+10]-sums[:len(env)])/10
    rise = env-floor
    threshold = high*(.24,.095,.035)[sensitivity]
    candidates = np.flatnonzero((rise >= threshold) & (env > 1.65*floor) &
                                (rise >= np.r_[0., rise[:-1]]) &
                                (rise > np.r_[rise[1:], 0.]))
    # A refractory window suppresses secondary peaks in one drum strike.
    blocked = np.zeros(len(peaks), bool)
    gap = (40,24,14)[sensitivity]
    found = []
    for j in candidates[np.argsort(-rise[candidates], kind='stable')]:
        if blocked[j]:
            continue
        blocked[max(0,j-gap):j+gap+1] = True
        first = max(0, j-5)
        last = min(len(audio), (j+1)*hop)
        span = np.abs(audio[first*hop:last].astype(np.int32))
        threshold = max(4, min(.65*env[j], floor[j]+.1*rise[j]))
        candidates_in_span = np.flatnonzero(span >= threshold)
        if not len(candidates_in_span):
            continue
        # Keep a millisecond of lead-in for the hard attack.
        found.append(max(0, int(first*hop+candidates_in_span[0])-rate//1000))
        if len(found) == 64:
            break
    return tuple(found)


def cuts(points, length, count):
    """Split at actual attacks. Ignore leading silence, keep the final tail."""
    starts = sorted(points[:count])
    return tuple(zip(starts, starts[1:]+[length]))


def _frequency(window, rate):
    # Squared difference over overlapping spans, normalized by both energies.
    x = window.astype(np.float64)
    x -= x.mean()
    if x.std() < 12:
        return None
    size = 1 << (2*len(x)-1).bit_length()
    fft = np.fft.rfft(x, size)
    max_lag = min(len(x)//3, int(rate/32))
    min_lag = max(2, int(rate/2100))
    if max_lag <= min_lag+1:
        return None
    lag = np.arange(max_lag+1)
    sq = np.cumsum(np.r_[0., x*x])
    energy = sq[len(x)-lag] + sq[-1]-sq[lag]
    corr = np.fft.irfft(fft*fft.conj(), size)[:len(lag)]
    score = 2*corr/np.maximum(energy,1.)
    peaks = np.flatnonzero((score[1:-1] >= score[:-2]) & (score[1:-1] > score[2:]))+1
    peaks = peaks[(peaks >= min_lag) & (score[peaks] >= .78)]
    if not len(peaks):
        return None
    # Pick the first near-best period, avoiding octave-down multiples.
    left, mid, right = score[peaks-1], score[peaks], score[peaks+1]
    strength = mid - .125*(left-right)**2/(left-2*mid+right)
    t = peaks[strength >= strength.max()-.065][0]
    a, b, c = score[t-1:t+2]
    shift = .5*(a-c)/(a-2*b+c)
    return rate/(t+shift), min(1., b)


def pitch(audio, rate):
    """Consensus estimate from separate sustained windows, A4 = 440 Hz."""
    n = len(audio)
    if n < max(32, rate//32):
        return None
    length = min(n, max(32, round(.14*rate)))
    stride = max(1, rate//20000)
    starts = set(np.linspace(0, n-length, 9, dtype=int).tolist())
    # Include the loudest region even when most of the recording is quiet.
    hop = max(1, rate//100)
    center = int(np.argmax(_peaks(audio,hop)))*hop
    starts.add(min(n-length,max(0,center-length//4)))
    candidates = []
    for j in sorted(starts):
        window = audio[j:j+length]
        if stride > 1:
            window = window[:length//stride*stride].reshape(-1,stride).mean(axis=1)
        result = _frequency(window, rate/stride)
        if result:
            hz, confidence = result
            candidates.append((69+12*log2(hz/440), confidence))
    if not candidates:
        return None
    keys = np.array([p for p, _ in candidates])
    center = np.median(keys)
    agreed = np.abs(keys-center) < .45
    if np.count_nonzero(agreed) < .6*len(keys):
        return None
    key = float(np.median(keys[agreed]))
    note = round(key)
    if not 0 <= note <= 127:
        return None
    return Pitch(note, round(100*(key-note)), 440*2**((key-69)/12),
                 float(np.median([c for (_, c), ok in zip(candidates,agreed) if ok])))


def _matches(x, query):
    """Waveform similarity. Penalize both phase and level discontinuities."""
    n = len(query)
    sq = np.cumsum(np.r_[0., x*x])
    return 2*np.correlate(x, query, 'valid')/np.maximum(1., sq[n:]-sq[:-n]+np.sum(query*query))


def loops(audio, rate):
    """Find up to three candidate sustain seams inside the trimmed clip."""
    size = len(audio)
    if size < max(64, rate//18):
        return ()
    hop = max(1, rate//200)
    peaks = _peaks(audio, hop)
    active = np.flatnonzero(peaks >= max(24, int(peaks.max())*.15))
    if not len(active):
        return ()
    a, z = int(active[0])*hop, min(size, int(active[-1]+1)*hop)
    radius = min(max(4, rate//125), (z-a)//10)
    if radius < 4 or z-a < rate//24:
        return ()
    stride = max(1, rate//8000)
    matches = []
    for fraction in (.06, .16, .28, .4):
        # Prefer starting near a zero crossing in the sustained sound.
        mid = a+max(radius, int((z-a)*fraction))
        near = audio[mid:mid+radius].astype(np.int32)
        start = mid+int(np.argmin(np.abs(near)))
        ref = audio[start-radius:start+radius].astype(np.float64)
        if ref.std() < 12:
            continue
        # Bound the end search independently of sample duration. Refine the
        # best decimated candidate in full-rate frames for phase accuracy.
        left = max(start+max(2*radius,rate//40), z-radius-int(.35*rate), a+int(.6*(z-a)))
        if left > z-radius:
            continue
        search = audio[left-radius:z:stride].astype(np.float64)
        coarse = _matches(search, ref[::stride])
        end = left + int(np.argmax(coarse))*stride
        low, high = max(left,end-stride), min(z-radius,end+stride)
        if low > high:
            continue
        exact = _matches(audio[low-radius:high+radius].astype(np.float64), ref)
        j = int(np.argmax(exact))
        if exact[j] >= .55:
            matches.append(Loop(start,low+j,min(1.,float(exact[j]))))
    return tuple(sorted(matches, key=lambda x: (-round(x.match,3), x.start-x.end))[:3])
