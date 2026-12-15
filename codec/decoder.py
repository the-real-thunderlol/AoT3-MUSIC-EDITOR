"""
KA1A decoder: .ka1a stream -> samples / wav.

    python -m codec.decoder input.ka1a output.wav

See ka1a.py for the format.
"""

import argparse
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import soundfile

from . import ka1a


@dataclass(frozen=True)
class Fields:
    """the position fields of a layout's bands 8..20, in stream order (per band: its main code, then its other codes).
    One array entry per field, so a whole frame is unpacked in one go instead of field by field"""
    byte: np.ndarray     # frame byte the field's bits start in
    shift: np.ndarray    # and the bit inside that byte
    mask: np.ndarray     # its position_bits lowest bits set
    start: np.ndarray    # first coefficient of its band
    band: np.ndarray     # its band, counted from band 8
    is_sub: np.ndarray   # not the band's main code
    sub: np.ndarray      # number of the sub code that gives its value (meaningless for main codes)


@lru_cache(maxsize=None)
def frame_plan(bitrate_index, submode):
    layout = ka1a.FrameLayout(bitrate_index, submode)
    rows = []
    bit = 0

    for number, band in enumerate(layout.bands):
        for kept in range(band.codes):
            rows.append((layout.positions.start + bit // 8, bit % 8, (1 << band.position_bits) - 1, band.start, number, kept > 0))
            bit += band.position_bits

    byte, shift, mask, start, band, is_sub = (np.array(column) for column in zip(*rows))
    return layout, Fields(byte, shift, mask, start, band, is_sub, np.cumsum(is_sub) - 1)


def unpack_layout(frames, scalefactor, layout, fields):
    """frames that share one layout -> coefficients"""
    scale = scalefactor[:, None]
    codes = frames[:, layout.codes].view(np.int8)

    # a field is at most 7 bits from any bit of a byte, so it sits inside that byte and the next
    two_bytes = frames[:, fields.byte] | (frames[:, fields.byte + 1].astype(np.uint16) << 8)
    positions = fields.start + ((two_bytes >> fields.shift) & fields.mask)

    if layout.nibbles:
        # 4 bit sub codes scale their band's main coefficient
        sub_codes = codes[:, layout.main_codes.stop:]
        nibbles = np.stack([sub_codes & 0x0F, (sub_codes >> 4) & 0x0F], axis=2).reshape(len(frames), -1)
        factors = np.where(fields.is_sub, nibbles[:, fields.sub].astype(np.float32) * ka1a.NIBBLE_STEP - 1, np.float32(1))
        values = ka1a.codes_to_coefs(codes[:, layout.main_codes], scale)[:, fields.band] * factors
    else:
        code = np.where(fields.is_sub, layout.main_codes.stop + fields.sub, layout.main_codes.start + fields.band)
        values = ka1a.codes_to_coefs(codes[:, code], scale)

    # positions can go past the last coefficient, the spare room is cut off at the end
    coefs = np.zeros((len(frames), ka1a.BLOCK_SAMPLES), np.float32)
    coefs[:, :layout.low_codes] = ka1a.codes_to_coefs(codes[:, :layout.low_codes], scale)
    # later codes overwrite earlier ones on the same position, like the game does: numpy assigns in field order
    coefs[np.arange(len(frames))[:, None], positions] = values
    return coefs[:, :ka1a.FRAME_SAMPLES]


def unpack_frames(frames, bitrate_index):
    """(frames, frame size) bytes -> (frames, 512) coefficients"""
    scalefactor = frames[:, :4].copy().view("<f4")[:, 0]
    coefs = np.empty((len(frames), ka1a.FRAME_SAMPLES), np.float32)

    for submode in (False, True):
        selected = (scalefactor < 0) == submode
        if selected.all():
            return unpack_layout(frames, np.abs(scalefactor), *frame_plan(bitrate_index, submode))
        if selected.any():
            coefs[selected] = unpack_layout(frames[selected], np.abs(scalefactor[selected]), *frame_plan(bitrate_index, submode))

    return coefs


def decode(data):
    """KA1A stream bytes -> (samples float32 (sample, channel), Header)"""
    header, data_size = ka1a.Header.unpack(data)
    channels = header.frames_per_block
    frame_size = ka1a.FrameLayout(header.bitrate_index).frame_size

    blocks = data_size // (channels * frame_size)
    frames = np.frombuffer(data, np.uint8, blocks * channels * frame_size, ka1a.HEADER.size)
    frames = frames.reshape(blocks, channels, frame_size)

    # every block gives 1024 samples, its first half lands on the second half of the block before
    halves = np.zeros((blocks + 1, channels, ka1a.FRAME_SAMPLES), np.float32)

    for start in range(0, blocks, ka1a.BLOCKS_PER_PASS):
        chunk = frames[start: start + ka1a.BLOCKS_PER_PASS]
        coefs = unpack_frames(chunk.reshape(-1, frame_size), header.bitrate_index)
        block_samples = (coefs @ ka1a.SYNTHESIS.T).reshape(len(chunk), channels, ka1a.BLOCK_SAMPLES)

        halves[start: start + len(chunk)] += block_samples[:, :, :ka1a.FRAME_SAMPLES]
        halves[start + 1: start + len(chunk) + 1] += block_samples[:, :, ka1a.FRAME_SAMPLES:]

    # the first half has no block before it and the last has none after it
    samples = halves[1:blocks].transpose(0, 2, 1).reshape(-1, channels)
    return samples[:header.num_samples], header


def main():
    parser = argparse.ArgumentParser(description="KA1A stream to wav")
    parser.add_argument("input", help=".ka1a file")
    parser.add_argument("output", help=".wav file")
    arguments = parser.parse_args()

    with open(arguments.input, "rb") as file:
        samples, header = decode(file.read())

    soundfile.write(arguments.output, samples, header.sample_rate, subtype="PCM_16")
    print(f"{arguments.output}: {header.frames_per_block} channels, {header.sample_rate} Hz, {len(samples)} samples, "
          f"bitrate mode {header.bitrate_mode}, loop {header.loop_start} + {header.loop_length}")


if __name__ == "__main__":
    main()
