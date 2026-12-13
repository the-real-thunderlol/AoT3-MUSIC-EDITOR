"""
KTSR sound banks: .srsa (sound table) + .srst (the streams).

both files: 0x10 byte wrapper, then a KTSR block. Offsets below are from the KTSR block.

    wrapper     magic "ASRS" / "TSRS" | 0 | file size (4) | 0
    KTSR header (0x40)
        0x00  4   magic "KTSR"
        0x0C  4   audio id (also the seed of encrypted names)
        0x18  4   KTSR size (file size - 0x10), stored twice
        0x1C  4
    then chunks: type (4) | size (4) | ...

.srsa chunks used here:
    sound (0x70CBCCC5)
        0x08  4   sound id
        0x0C  4   flags (0x08 = encrypted name)
        0x14  4   offset of the stream header offset
        0x18  4   offset of the name
    config (0x368C88BD), one per sound, has the nicer name
        0x08  4   sound id
        0x0C  4   flags (0x200 = encrypted name)
        0x28  4   offset of the name
    stream header of an external stream (0x7C002264), inside the sound chunk
        0x0C  4   channels
        0x14  4   format (0x1001 = KA1A)
        0x18  4   sample rate
        0x1C  4   sample count
        0x24  4   loop start, -1 = no loop
        0x34  4   stream offset in the .srst
        0x38  4   stream size

.srst chunks: one per sound, padded to 0x10 bytes
    0x00  4   type 0x15F4D409
    0x04  4   chunk size
    0x08  4   sound id
    0x0C  4   header size (0x20)
    0x10  4   stream size
    0x20  ..  the KA1A stream (see codec/ka1a.py)

Several sounds can play the same stream (an intro and its looping version), each with its own loop start.
The first one's chunk holds the stream, the others follow it as header only chunks.

Format knowledge comes from vgmstream (src/meta/ktsr.c).
"""

import struct
from dataclasses import dataclass

WRAPPER_SIZE = 0x10
KTSR_HEADER_SIZE = 0x40
CHUNK_SOUND = 0x70CBCCC5
CHUNK_CONFIG = 0x368C88BD
CHUNK_STREAM = 0x15F4D409
STREAM_HEADER_EXTERNAL = 0x7C002264
FORMAT_KA1A = 0x1001
SOUND_NAME_ENCRYPTED = 0x08
CONFIG_NAME_ENCRYPTED = 0x200

STREAM_HEADER = struct.Struct("<7IiIi5I")
STREAM_CHUNK_HEADER = struct.Struct("<5I12x")
STREAM_CHUNK_ALIGNMENT = 0x10
NO_LOOP = -1


@dataclass
class Sound:
    id: int
    name: str
    header: int          # where its stream header starts in the .srsa file
    channels: int
    sample_rate: int
    num_samples: int
    loop_start: int      # NO_LOOP or a sample


@dataclass
class Stream:
    offset: int          # of the KA1A stream in the .srst file
    size: int
    sounds: list         # every Sound that plays it

    @property
    def id(self):
        return self.sounds[0].id

    @property
    def name(self):
        return " / ".join(dict.fromkeys(sound.name for sound in self.sounds))


def read_name(data, offset, encrypted, seed):
    """null terminated string, optionally xored with a rand() sequence seeded by the audio id"""
    name = bytearray()

    for byte in data[offset: data.index(0, offset)]:
        if encrypted:
            seed = (0x343FD * seed + 0x269EC3) & 0xFFFFFFFF
            byte ^= (seed >> 16) & 0xFF
            if not byte:
                break
        name.append(byte)

    return name.decode("shift-jis", errors="replace")


def chunks(data):
    """(type, offset) of every chunk of a wrapped KTSR file"""
    offset = WRAPPER_SIZE + KTSR_HEADER_SIZE
    while offset < len(data):
        chunk_type, size = struct.unpack_from("<II", data, offset)
        yield chunk_type, offset
        offset += size


def read_streams(srsa):
    """every KA1A stream of a .srsa with the sounds that play it, in .srst order"""
    audio_id = struct.unpack_from("<I", srsa, WRAPPER_SIZE + 0x0C)[0]
    config_names = {}
    streams = {}

    for chunk_type, chunk in chunks(srsa):
        if chunk_type == CHUNK_CONFIG:
            sound_id, flags = struct.unpack_from("<II", srsa, chunk + 0x08)
            name_offset = struct.unpack_from("<I", srsa, chunk + 0x28)[0]
            if name_offset:
                config_names[sound_id] = read_name(srsa, chunk + name_offset, flags & CONFIG_NAME_ENCRYPTED, audio_id)

        elif chunk_type == CHUNK_SOUND:
            sound_id, flags, _, header_pointer, name_offset = struct.unpack_from("<5I", srsa, chunk + 0x08)
            header = chunk + struct.unpack_from("<I", srsa, chunk + header_pointer)[0]

            (header_type, _, _, channels, _, stream_format, sample_rate, num_samples, _, loop_start,
             _, _, _, offset, size) = STREAM_HEADER.unpack_from(srsa, header)

            if header_type != STREAM_HEADER_EXTERNAL or stream_format != FORMAT_KA1A:
                continue

            name = read_name(srsa, chunk + name_offset, flags & SOUND_NAME_ENCRYPTED, audio_id) if name_offset else ""
            stream = streams.setdefault(offset, Stream(WRAPPER_SIZE + offset, size, []))
            stream.sounds.append(Sound(sound_id, name, header, channels, sample_rate, num_samples, loop_start))

    for stream in streams.values():
        for sound in stream.sounds:
            sound.name = config_names.get(sound.id) or sound.name

    return [streams[offset] for offset in sorted(streams)]


def write_stream(srsa, stream):
    """store a stream's place and its sounds' sample counts and loops back into the .srsa (a bytearray)"""
    for sound in stream.sounds:
        struct.pack_into("<i4xi", srsa, sound.header + 0x1C, sound.num_samples, sound.loop_start)
        struct.pack_into("<II", srsa, sound.header + 0x34, stream.offset - WRAPPER_SIZE, stream.size)


def build_stream_file(original_head, streams, sizes, read_stream):
    """lay the streams out again as a .srst and update their offsets and sizes to match.

    original_head  first bytes of the original .srst (wrapper + KTSR header)
    streams        in .srst order, with the size of each one's new KA1A data in sizes
    read_stream    read_stream(stream) gives a stream's KA1A data, called while the pieces are consumed
    gives back the pieces of the new file, one stream in memory at a time"""
    offset = WRAPPER_SIZE + KTSR_HEADER_SIZE
    chunk_sizes = []

    for stream, size in zip(streams, sizes):
        chunk_size = STREAM_CHUNK_HEADER.size + size
        chunk_sizes.append(chunk_size + -chunk_size % STREAM_CHUNK_ALIGNMENT)

        stream.offset = offset + STREAM_CHUNK_HEADER.size
        stream.size = size
        offset += chunk_sizes[-1] + STREAM_CHUNK_HEADER.size * (len(stream.sounds) - 1)

    head = bytearray(original_head[:WRAPPER_SIZE + KTSR_HEADER_SIZE])
    struct.pack_into("<I", head, 0x08, offset)
    struct.pack_into("<II", head, WRAPPER_SIZE + 0x18, offset - WRAPPER_SIZE, offset - WRAPPER_SIZE)

    def pieces():
        yield head
        for stream, chunk_size in zip(streams, chunk_sizes):
            yield STREAM_CHUNK_HEADER.pack(CHUNK_STREAM, chunk_size, stream.id, STREAM_CHUNK_HEADER.size, stream.size)
            yield read_stream(stream)
            yield bytes(chunk_size - STREAM_CHUNK_HEADER.size - stream.size)

            for sound in stream.sounds[1:]:
                yield STREAM_CHUNK_HEADER.pack(CHUNK_STREAM, STREAM_CHUNK_HEADER.size, sound.id,
                                               STREAM_CHUNK_HEADER.size, stream.size)

    return pieces()
