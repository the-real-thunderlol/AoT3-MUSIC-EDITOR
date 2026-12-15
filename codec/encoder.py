"""
KA1A encoder: samples / audio file -> .ka1a stream.

    python -m codec.encoder input.wav output.ka1a [--loop-start SAMPLE] [--bitrate-mode -5..5]

See ka1a.py for the format. Per frame the encoder keeps, in every band above the first 40
coefficients, the loudest coefficients the bitrate mode has room for.
"""

import argparse

import numpy as np
import soundfile

from . import ka1a

DEFAULT_BITRATE_MODE = 2  # what AoT3 music ships with, 194 bytes per channel per frame


def write_positions(position_bits, band, field, positions):
    """store the in-band position of the band's kept coefficient number "field", for every frame"""
    position_bits[:, field: field + band.position_bits] = (positions[:, None] >> np.arange(band.position_bits)) & 1


def pack_frames(coefs, layout):
    """(frames, 512) coefficients -> (frames, frame size) bytes"""
    rows = np.arange(len(coefs))[:, None]
    scalefactor = np.abs(coefs).max(axis=1).astype(np.float32)
    scale = scalefactor[:, None]

    frames = np.zeros((len(coefs), layout.frame_size), np.uint8)
    codes = frames[:, layout.codes].view(np.int8)
    position_bits = np.zeros((len(coefs), layout.positions_size * 8), np.uint8)
    sub_codes = []

    frames[:, :4] = scalefactor.astype("<f4")[:, None].view(np.uint8)
    codes[:, :layout.low_codes] = ka1a.coefs_to_codes(coefs[:, :layout.low_codes], scale)

    field = 0
    for band, main_code in zip(layout.bands, codes[:, layout.main_codes].T):
        band_coefs = coefs[:, band.start: band.start + band.width]
        loudest = np.argsort(-np.abs(band_coefs), axis=1)[:, :band.codes]
        kept_coefs = band_coefs[rows, loudest]

        main_code[:] = ka1a.coefs_to_codes(kept_coefs[:, 0], scalefactor)

        if layout.nibbles:
            # 4 bit codes are a fraction of the main coefficient as the decoder will see it
            main_coef = ka1a.codes_to_coefs(main_code, scalefactor)[:, None]
            with np.errstate(divide="ignore", invalid="ignore"):
                fractions = np.nan_to_num(kept_coefs[:, 1:] / main_coef, posinf=0, neginf=0)
            sub_codes.append(np.rint((np.clip(fractions, -1, 1) + 1) / ka1a.NIBBLE_STEP).astype(np.uint8))
        else:
            sub_codes.append(ka1a.coefs_to_codes(kept_coefs[:, 1:], scale).view(np.uint8))

        for kept in range(band.codes):
            write_positions(position_bits, band, field, loudest[:, kept])
            field += band.position_bits

    sub_codes = np.concatenate(sub_codes, axis=1)
    if layout.nibbles:
        sub_codes = np.pad(sub_codes, ((0, 0), (0, sub_codes.shape[1] % 2)))
        sub_codes = sub_codes[:, 0::2] | (sub_codes[:, 1::2] << 4)

    frames[:, layout.positions] = np.packbits(position_bits, axis=1, bitorder="little")
    frames[:, layout.codes.start + layout.main_codes.stop:] = sub_codes
    return frames


def encode(samples, sample_rate, loop_start=None, bitrate_mode=DEFAULT_BITRATE_MODE):
    """samples (sample, channel) in -1.0..1.0 -> KA1A stream bytes. loop_start None = no loop, else loops to the end"""
    samples = np.asarray(samples, np.float32)
    num_samples, channels = samples.shape

    header = ka1a.Header(channels=channels, tracks=1, sample_rate=sample_rate, num_samples=num_samples,
                         loop_start=0, loop_length=0, bitrate_mode=bitrate_mode).with_loop(loop_start)
    layout = ka1a.FrameLayout(header.bitrate_index)
    blocks = header.blocks

    # block N covers halves N and N + 1, half 0 is the silence in front of the first sample
    halves = np.zeros((blocks + 1, ka1a.FRAME_SAMPLES, channels), np.float32)
    halves[1:].reshape(-1, channels)[:num_samples] = samples
    # one row per frame and in one piece of memory: only then the transform below is a single fast matrix product
    halves = np.ascontiguousarray(halves.transpose(0, 2, 1))

    frames = np.empty((blocks, channels, layout.frame_size), np.uint8)

    for start in range(0, blocks, ka1a.BLOCKS_PER_PASS):
        stop = min(start + ka1a.BLOCKS_PER_PASS, blocks)
        coefs = (halves[start: stop].reshape(-1, ka1a.FRAME_SAMPLES) @ ka1a.ANALYSIS[:ka1a.FRAME_SAMPLES]
                 + halves[start + 1: stop + 1].reshape(-1, ka1a.FRAME_SAMPLES) @ ka1a.ANALYSIS[ka1a.FRAME_SAMPLES:])
        frames[start: stop] = pack_frames(coefs, layout).reshape(stop - start, channels, -1)

    data = frames.tobytes()
    return header.pack(len(data)) + data


def main():
    parser = argparse.ArgumentParser(description="audio file to KA1A stream")
    parser.add_argument("input", help="audio file (wav, flac, ogg...)")
    parser.add_argument("output", help=".ka1a file")
    parser.add_argument("--loop-start", type=int, help="loop from this sample to the end (default: no loop)")
    parser.add_argument("--bitrate-mode", type=int, default=DEFAULT_BITRATE_MODE,
                        choices=range(-ka1a.BITRATE_INDEX_MODIFIER, len(ka1a.BAND_CODES) - ka1a.BITRATE_INDEX_MODIFIER))
    arguments = parser.parse_args()

    samples, sample_rate = soundfile.read(arguments.input, dtype="float32", always_2d=True)
    data = encode(samples, sample_rate, arguments.loop_start, arguments.bitrate_mode)

    with open(arguments.output, "wb") as file:
        file.write(data)

    print(f"{arguments.output}: {samples.shape[1]} channels, {sample_rate} Hz, {len(samples)} samples, {len(data)} bytes")


if __name__ == "__main__":
    main()
