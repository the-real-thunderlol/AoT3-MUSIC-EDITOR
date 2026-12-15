"""
KA1A (Koei Tecmo) stream format: header, frame layout, quantiser and transform.
Shared by decoder.py and encoder.py.

Format knowledge comes from vgmstream's reverse engineered decoder
(src/coding/libs/ka1a_dec.c, by bnnm with Kelebek1 and AceKombat).

stream:
    header (0x28 bytes, little endian)
        0x00  4   magic "KA1A"
        0x04  4   data size (everything after the header)
        0x08  4   channels
        0x0C  4   tracks (layers, each has "channels" channels)
        0x10  4   sample rate
        0x14  4   sample count
        0x18  4   loop start (samples)
        0x1C  4   loop length (samples), 0 = no loop
        0x20  4   bitrate mode, -5..5
        0x24  4   reserved
    then blocks, one block = 512 samples of every channel:
        one frame per channel (tracks * channels frames), fixed size per bitrate mode

    the first block only primes the overlap, so blocks = ceil(samples / 512) + 1

frame (mono, constant size):
    scalefactor (float32)     negative = per frame band reallocation (see FrameLayout)
    positions   (bitstream)   where each kept coefficient of bands 8..20 goes, LSB first
    codes       (bytes)       bands 0..7: one code per coefficient, all 40 coded
                              then one main code per band 8..20
                              then the other codes of bands 8..20, 8 bit (mode > 0) or 4 bit (mode <= 0)

transform: 512 coefficient MDCT, 1024 sample Kaiser-Bessel-derived window (alpha 4), 50% overlap.
"""

import struct
from dataclasses import dataclass, replace

import numpy as np

MAGIC = b"KA1A"
HEADER = struct.Struct("<4sI7i4x")

FRAME_SAMPLES = 512
BLOCK_SAMPLES = 2 * FRAME_SAMPLES
BLOCKS_PER_PASS = 1024       # blocks transformed at once by the decoder and encoder, keeps memory flat on long tracks
LOW_BANDS = 8                # bands 0..7 have implicit positions
BITRATE_INDEX_MODIFIER = 5   # header mode -5..5 -> table index 0..10
LAST_NIBBLE_INDEX = 5        # table indexes up to this one use 4 bit codes relative to the band's main code

# kept coefficients per band, for each bitrate index
BAND_CODES = (
    (5, 5, 5, 5, 5, 5, 5, 5, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3),
    (5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 3, 3, 3, 3, 3, 3, 3, 3, 3),
    (5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 3, 3, 3, 3),
    (5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
    (5, 5, 5, 5, 5, 5, 5, 5, 7, 7, 7, 7, 7, 7, 7, 5, 5, 5, 5, 5, 5),
    (5, 5, 5, 5, 5, 5, 5, 5, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7),
    (5, 5, 5, 5, 5, 5, 5, 5, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6),
    (5, 5, 5, 5, 5, 5, 5, 5, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7),
    (5, 5, 5, 5, 5, 5, 5, 5, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8),
    (5, 5, 5, 5, 5, 5, 5, 5, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9, 9),
    (5, 5, 5, 5, 5, 5, 5, 5, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10),
)
# a frame with a negative scalefactor moves this many codes from bands 17..20 to bands 8..11
BITRATE_SUBMODE = (0, 0, 0, 2, 2, 2, 4, 3, 2, 1, 0)
SUBMODE_GAIN_BANDS = range(8, 12)
SUBMODE_LOSS_BANDS = range(17, 21)

BAND_STARTS = (0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 100, 120, 140, 170, 200, 240, 300, 390)
BAND_POSITION_BITS = (0, 0, 0, 0, 0, 0, 0, 0, 4, 4, 4, 4, 5, 5, 5, 5, 5, 6, 6, 7, 7)

CODE_LOG_STEP = np.float32(np.log(2) / 8)  # one code step = 1/8 octave below the scalefactor
CODE_MAX = 127                             # code magnitude of a coefficient equal to the scalefactor
NIBBLE_STEP = np.float32(1 / 7)            # 4 bit codes 0..14 -> -1.0..1.0 of the band's main coefficient


@dataclass(frozen=True)
class Header:
    channels: int
    tracks: int
    sample_rate: int
    num_samples: int
    loop_start: int
    loop_length: int
    bitrate_mode: int

    @property
    def bitrate_index(self):
        return self.bitrate_mode + BITRATE_INDEX_MODIFIER

    @property
    def frames_per_block(self):
        return self.channels * self.tracks

    @property
    def blocks(self):
        return -(-self.num_samples // FRAME_SAMPLES) + 1

    def with_loop(self, loop_start):
        """loop from a sample to the end, None = no loop"""
        if loop_start is None:
            return replace(self, loop_start=0, loop_length=0)
        return replace(self, loop_start=loop_start, loop_length=self.num_samples - loop_start)

    def pack(self, data_size):
        return HEADER.pack(MAGIC, data_size, self.channels, self.tracks, self.sample_rate, self.num_samples,
                           self.loop_start, self.loop_length, self.bitrate_mode)

    @classmethod
    def unpack(cls, data):
        magic, data_size, *fields = HEADER.unpack_from(data)
        header = cls(*fields)

        if magic != MAGIC:
            raise ValueError("not a KA1A stream")
        if not 0 <= header.bitrate_index < len(BAND_CODES):
            raise ValueError(f"unknown KA1A bitrate mode {header.bitrate_mode}")

        return header, data_size


@dataclass(frozen=True)
class Band:
    start: int           # first coefficient
    width: int           # coefficients an encoder may address
    position_bits: int   # bits of one position in the bitstream
    codes: int           # coefficients kept


class FrameLayout:
    """where everything sits inside one frame, for a bitrate index (and its negative scalefactor variant)"""

    def __init__(self, bitrate_index, submode=False):
        default_codes = BAND_CODES[bitrate_index]
        codes = list(default_codes)

        if submode:
            for band in SUBMODE_GAIN_BANDS:
                codes[band] += BITRATE_SUBMODE[bitrate_index]
            for band in SUBMODE_LOSS_BANDS:
                codes[band] -= BITRATE_SUBMODE[bitrate_index]

        band_ends = BAND_STARTS[1:] + (FRAME_SAMPLES,)

        self.nibbles = bitrate_index <= LAST_NIBBLE_INDEX
        self.low_codes = BAND_STARTS[LOW_BANDS]
        self.bands = [Band(BAND_STARTS[band], min(band_ends[band] - BAND_STARTS[band], 1 << BAND_POSITION_BITS[band]),
                           BAND_POSITION_BITS[band], codes[band])
                      for band in range(LOW_BANDS, len(codes))]

        # sizes never change with the submode, it only moves codes between bands
        position_bits = sum(bits * count for bits, count in zip(BAND_POSITION_BITS, default_codes))
        sub_codes = sum(default_codes[LOW_BANDS:]) - len(self.bands)

        self.positions_size = (position_bits + 7) // 8
        self.main_codes = slice(self.low_codes, self.low_codes + len(self.bands))
        self.sub_codes_size = (sub_codes + 1) // 2 if self.nibbles else sub_codes
        self.frame_size = 4 + self.positions_size + self.main_codes.stop + self.sub_codes_size

        self.positions = slice(4, 4 + self.positions_size)
        self.codes = slice(self.positions.stop, self.frame_size)


def _code_coefs():
    """the coefficient of every code byte at scalefactor 1, a table so decoding is a lookup and not an exp per code"""
    codes = np.arange(256, dtype=np.uint8).view(np.int8)
    magnitude = np.abs(codes.astype(np.int16))
    coefs = np.exp((magnitude - CODE_MAX).astype(np.float32) * CODE_LOG_STEP)
    return np.where(codes == 0, np.float32(0), np.copysign(coefs, codes)).astype(np.float32)


CODE_COEFS = _code_coefs()


def codes_to_coefs(codes, scalefactor):
    """signed 8 bit codes -> coefficients, code 0 = silence"""
    return CODE_COEFS[codes.view(np.uint8)] * scalefactor


def coefs_to_codes(coefs, scalefactor):
    """coefficients -> signed 8 bit codes, anything too quiet to represent becomes 0"""
    with np.errstate(divide="ignore", invalid="ignore"):
        steps = np.log(np.abs(coefs) / scalefactor) / CODE_LOG_STEP

    magnitude = np.clip(np.nan_to_num(np.rint(steps), nan=-CODE_MAX, neginf=-CODE_MAX) + CODE_MAX, 0, CODE_MAX)
    return np.copysign(magnitude, coefs).astype(np.int8)


def _kaiser_bessel_derived_window():
    kaiser_sum = np.cumsum(np.kaiser(FRAME_SAMPLES + 1, 4 * np.pi))
    rising = np.sqrt(kaiser_sum[:FRAME_SAMPLES] / kaiser_sum[-1])
    return np.concatenate([rising, rising[::-1]])


def _mdct_basis():
    sample = np.arange(BLOCK_SAMPLES)[:, None] + 0.5 + FRAME_SAMPLES / 2
    coef = np.arange(FRAME_SAMPLES)[None, :] + 0.5
    return np.cos(np.pi / FRAME_SAMPLES * sample * coef)


# windowed transforms, (1024 samples, 512 coefficients):
#   coefficients = samples @ ANALYSIS          samples = coefficients @ SYNTHESIS.T
# overlap-adding the second half of one block with the first half of the next gives the signal back
_WINDOWED_BASIS = _kaiser_bessel_derived_window()[:, None] * _mdct_basis()
ANALYSIS = (2 * _WINDOWED_BASIS).astype(np.float32)
SYNTHESIS = (_WINDOWED_BASIS / FRAME_SAMPLES).astype(np.float32)
