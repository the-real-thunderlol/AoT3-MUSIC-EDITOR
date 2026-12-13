"""
KA1A decoder: .ka1a stream -> samples / wav.

    python -m codec.decoder input.ka1a output.wav

See ka1a.py for the format.
"""

import argparse

import numpy as np
import soundfile

from . import ka1a



def read_positions(position_bits, band, field):
    """position of the band's kept coefficient number "field", for every frame"""
    bits = position_bits[:, field: field + band.position_bits]
    return band.start + bits @ (1 << np.arange(band.position_bits))


def unpack_layout(frames, scalefactor, layout):
    """frames that share one layout -> coefficients"""
    rows = np.arange(len(frames))
    scale = scalefactor[:, None]
    codes = frames[:, layout.codes].view(np.int8)
    position_bits = np.unpackbits(frames[:, layout.positions], axis=1, bitorder="little")

    sub_codes = codes[:, layout.main_codes.stop:]
    if layout.nibbles:
        nibbles = np.stack([sub_codes & 0x0F, (sub_codes >> 4) & 0x0F], axis=2).reshape(len(frames), -1)
        sub_factors = nibbles.astype(np.float32) * ka1a.NIBBLE_STEP - 1

    # positions can go past the last coefficient, the spare room is cut off at the end
    coefs = np.zeros((len(frames), ka1a.BLOCK_SAMPLES), np.float32)
    coefs[:, :layout.low_codes] = ka1a.codes_to_coefs(codes[:, :layout.low_codes], scale)
    main_coefs = ka1a.codes_to_coefs(codes[:, layout.main_codes], scale)

    field = 0
    sub_code = 0
    for band, main_coef in zip(layout.bands, main_coefs.T):
        coefs[rows, read_positions(position_bits, band, field)] = main_coef
        field += band.position_bits

        # later codes overwrite earlier ones on the same position, like the game does
        for _ in range(1, band.codes):
            if layout.nibbles:
                coef = sub_factors[:, sub_code] * main_coef
            else:
                coef = ka1a.codes_to_coefs(sub_codes[:, sub_code], scalefactor)

            coefs[rows, read_positions(position_bits, band, field)] = coef
            field += band.position_bits
            sub_code += 1

    return coefs[:, :ka1a.FRAME_SAMPLES]


def unpack_frames(frames, bitrate_index):
    """(frames, frame size) bytes -> (frames, 512) coefficients"""
    scalefactor = frames[:, :4].copy().view("<f4")[:, 0]
    coefs = np.empty((len(frames), ka1a.FRAME_SAMPLES), np.float32)

    for submode in (False, True):
        selected = (scalefactor < 0) == submode
        if selected.any():
            layout = ka1a.FrameLayout(bitrate_index, submode)
            coefs[selected] = unpack_layout(frames[selected], np.abs(scalefactor[selected]), layout)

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
