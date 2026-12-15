"""
Sample helpers between audio files, the KA1A codec and the player.
Samples are always float32 arrays of shape (sample, channel).
"""

import math

import numpy as np
import soundfile

REAR_GAIN = 0.33  # game music is quad, its rear pair is the front pair about 10 dB quieter


def resample(samples, source_rate, target_rate):
    """band limited resampling of the whole signal through its spectrum"""
    if source_rate == target_rate:
        return samples

    # silence is added up to a length whose transforms are fast, both ways: an awkward length takes many times longer
    divisor = math.gcd(source_rate, target_rate)
    unit = fast_length(-(-len(samples) * divisor // source_rate))
    source_length, target_length = unit * source_rate // divisor, unit * target_rate // divisor

    spectrum = np.fft.rfft(samples, source_length, axis=0)
    resampled = np.fft.irfft(spectrum, target_length, axis=0)[:round(len(samples) * target_rate / source_rate)]
    return (resampled * (target_length / source_length)).astype(np.float32)


def fast_length(length):
    """the first length from here up that is only made of factors 2, 3 and 5"""
    while True:
        rest = length
        for factor in (2, 3, 5):
            while rest % factor == 0:
                rest //= factor
        if rest == 1:
            return length
        length += 1


def map_channels(samples, channels):
    """fit any channel count to a game track: the stereo image goes to the front pair and, quieter, to the rear pair"""
    if samples.shape[1] == channels:
        return samples

    stereo = samples[:, :2] if samples.shape[1] >= 2 else np.repeat(samples, 2, axis=1)
    if channels == 1:
        return stereo.mean(axis=1, keepdims=True)

    mapped = np.zeros((len(samples), channels), np.float32)
    mapped[:, :2] = stereo
    mapped[:, 2:4] = stereo[:, :channels - 2] * REAR_GAIN
    return mapped


def read_for_track(path, sample_rate, channels):
    """any audio file soundfile can read, made to fit a track's sample rate and channel count"""
    samples, source_rate = soundfile.read(path, dtype="float32", always_2d=True)
    return map_channels(resample(samples, source_rate, sample_rate), channels)


def stereo(samples):
    """what the player sends to the speakers: the front pair. No copy of it, a long track would take 70 ms to copy"""
    return map_channels(samples[:, :2], 2)


def mono(samples):
    """one channel to draw: the mix of the front pair. Added column by column, mean() along the short axis takes 6 times as long"""
    front = samples[:, :2]
    return (front[:, 0] + front[:, -1]) * 0.5


def peaks(signal, start, stop, buckets, margin=0.0):
    """(time of, lowest, highest) sample in each of up to "buckets" equal slices of signal[start:stop], for a waveform.
    The same slices go on for "margin" times as many before and after, as far as the signal reaches"""
    count = min(buckets, stop - start)
    extra = int(count * margin)
    edges = np.arange(-extra, count + extra + 1) * ((stop - start) / count) + start
    edges[extra + count] = stop  # not a rounding error short of it
    edges = np.unique(edges.clip(0, len(signal)).astype(np.int64))
    return edges[:-1], np.minimum.reduceat(signal[:edges[-1]], edges[:-1]), np.maximum.reduceat(signal[:edges[-1]], edges[:-1])


def write_wav(path, samples, sample_rate):
    soundfile.write(path, samples, sample_rate, subtype="PCM_16", format="WAV")
