"""
Sample helpers between audio files, the KA1A codec and the player.
Samples are always float32 arrays of shape (sample, channel).
"""

import numpy as np
import soundfile

REAR_GAIN = 0.33  # game music is quad, its rear pair is the front pair about 10 dB quieter


def resample(samples, source_rate, target_rate):
    """band limited resampling of the whole signal through its spectrum"""
    if source_rate == target_rate:
        return samples

    target_length = round(len(samples) * target_rate / source_rate)
    spectrum = np.fft.rfft(samples, axis=0)
    return (np.fft.irfft(spectrum, target_length, axis=0) * (target_length / len(samples))).astype(np.float32)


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
    """what the player sends to the speakers: the front pair"""
    return np.ascontiguousarray(map_channels(samples[:, :2], 2))


def mono(samples):
    """one channel to draw: the mix of the front pair"""
    return samples[:, :2].mean(axis=1)


def peaks(signal, start, stop, buckets):
    """(time of, lowest, highest) sample in each of up to "buckets" equal slices of signal[start:stop], for a waveform"""
    edges = np.linspace(start, stop, min(buckets, stop - start) + 1).astype(np.int64)[:-1]
    return edges, np.minimum.reduceat(signal[:stop], edges), np.maximum.reduceat(signal[:stop], edges)


def write_wav(path, samples, sample_rate):
    soundfile.write(path, samples, sample_rate, subtype="PCM_16", format="WAV")
