"""
AoT3 (KTGL2) RDB archive: find files, read them, replace them with loose files.

    <game>/asset/fdata/release/
        root.rdb              table of contents, one IDRK record per file
        root.rdx              container number -> 0x????????.fdata
        0x????????.fdata      containers, a file is an IDRK record inside one
        data/??/0x<ktid>.file loose files, one IDRK record each (the game ships sound streams this way)

IDRK record (0x30 bytes, then parameters, then data or location):
    0x00  4   magic "IDRK"
    0x04  4   version "0000"
    0x08  8   record size
    0x10  8   in the .rdb: location size        in a container: stored data size
    0x18  8   file size (decompressed)
    0x20  4   unknown
    0x24  4   file ktid
    0x28  4   type ktid
    0x2C  4   flags (0x00400000 = stored as zlib chunks)
    in a container the parameters are: crc32 of the stored data (4) | 0 (4)

location (last 13 bytes of an .rdb record):
    01 | kind (bit 0x08 = loose file) | offset (4) | stored size (4) | container number (2) | 00
    for a loose file the stored size is the size of the whole .file

A replaced file is always written as an uncompressed loose file. Compressed chunks carry 8 bytes
nobody has identified, loose files need nothing but the crc32.

Reading logic comes from the AoT3 extractor (rdb_extract.py).
"""

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

IDRK = struct.Struct("<4s4sQQQIIII")
RDB_HEADER = struct.Struct("<4s4sIIII")
NAME_HEADER = struct.Struct("<4s4sIII")
CONTAINER_PARAMETERS = struct.Struct("<II")  # crc32 of the stored data, 0
LOOSE_HEADER_SIZE = IDRK.size + CONTAINER_PARAMETERS.size

FLAG_COMPRESSED = 0x00400000
KIND_LOOSE = 0x08
SHORT_LOCATION = struct.Struct("<BBIIHB")  # 01, kind, offset, stored size, container number, 00
COPY_BLOCK = 1024 * 1024


@dataclass
class Entry:
    record: int          # where its record starts in the .rdb
    record_size: int
    location_size: int
    file_size: int
    file_ktid: int
    type_ktid: int
    flags: int
    name: str = ""
    type_name: str = ""


def align4(size):
    return (size + 3) & ~3


class Rdb:
    """one .rdb of a release folder. Files found in "overlay" (same relative paths) are read instead of the game's"""

    def __init__(self, release_folder, name="root", overlay=None):
        self.release = Path(release_folder)
        self.overlay = overlay and Path(overlay)
        self.rdb_file = f"{name}.rdb"
        self.data = bytearray(self.resolve(self.rdb_file).read_bytes())

        magic, _, header_size, _, entry_count, self.ktid = RDB_HEADER.unpack_from(self.data)
        if magic != b"_DRK":
            raise ValueError(f"not an RDB file: {self.rdb_file}")

        self.loose_folder = self.data[RDB_HEADER.size:header_size].split(b"\0")[0].decode("ascii")
        self.containers = self._read_containers(self.release / f"{name}.rdx")
        self.entries = self._read_entries(header_size, entry_count)
        self._read_names()

    def resolve(self, relative):
        if self.overlay and (self.overlay / relative).exists():
            return self.overlay / relative
        return self.release / relative

    @staticmethod
    def _read_containers(rdx_file):
        rows = rdx_file.read_bytes()
        return {number: f"0x{fdata:08x}.fdata" for number, _, fdata in struct.iter_unpack("<HHI", rows)}

    def _read_entries(self, offset, entry_count):
        entries = {}
        for _ in range(entry_count):
            _, _, record_size, location_size, file_size, _, file_ktid, type_ktid, flags = IDRK.unpack_from(self.data, offset)
            entries[file_ktid] = Entry(offset, record_size, location_size, file_size, file_ktid, type_ktid, flags)
            offset += align4(record_size)
        return entries

    def _read_names(self):
        """the name database is the entry with the .rdb's own ktid: IRNK records of ktid + strings (name, type name)"""
        names = self.read(self.entries[self.ktid])
        _, _, offset, _, record_count = NAME_HEADER.unpack_from(names)

        for _ in range(record_count):
            _, _, record_size, ktid, string_count = NAME_HEADER.unpack_from(names, offset)
            strings = [names[offset + start: names.index(b"\0", offset + start)].decode("utf-8")
                       for start in struct.unpack_from(f"<{min(string_count, 2)}I", names, offset + NAME_HEADER.size)]

            entry = self.entries.get(ktid)
            if entry:
                entry.name, entry.type_name = (strings + [""])[:2]
            offset += align4(record_size)

    def find(self, type_suffix, name_contains):
        """entries of a type whose name contains a text (not case sensitive), sorted by name"""
        found = [entry for entry in self.entries.values()
                 if entry.type_name.endswith(type_suffix) and name_contains.lower() in entry.name.lower()]
        return sorted(found, key=lambda entry: entry.name)

    def _location(self, entry):
        end = entry.record + entry.record_size
        return self.data[end - entry.location_size: end]

    def loose_file(self, entry):
        return f"{self.loose_folder}{entry.file_ktid & 0xFF:02x}/0x{entry.file_ktid:08x}.file"

    def container(self, entry):
        """(relative path, record offset) of where the entry's data lives"""
        location = self._location(entry)

        if location[1] & KIND_LOOSE:
            return self.loose_file(entry), 0
        if entry.location_size == SHORT_LOCATION.size:
            _, _, offset, _, number, _ = SHORT_LOCATION.unpack(location)
        else:
            # offsets past 4 GB: high part first, its top bit is a marker
            high, offset, _, number = struct.unpack_from("<IIIH", location, 2)
            offset |= (high & 0x7FFFFFFF) << 32

        return self.containers[number], offset

    def read(self, entry, start=0, size=None):
        """file data, or "size" bytes of it from "start". Uncompressed files are not read whole"""
        relative, offset = self.container(entry)

        with open(self.resolve(relative), "rb") as file:
            file.seek(offset)
            magic, _, record_size, stored_size, _, _, _, _, flags = IDRK.unpack(file.read(IDRK.size))
            if magic != b"IDRK":
                raise ValueError(f"no IDRK record at {offset} in {relative}")

            # data sits at the end of the record
            file.seek(offset + record_size - stored_size)
            stop = None if size is None else start + size

            if not flags & FLAG_COMPRESSED:
                file.seek(start, 1)
                return file.read(stored_size - start if size is None else size)

            # chunk list: chunk size (2) | 8 unknown bytes | zlib data, ends with chunk size 0
            pieces = []
            while chunk_size := struct.unpack("<H", file.read(2))[0]:
                file.seek(8, 1)
                pieces.append(zlib.decompress(file.read(chunk_size)))
            return b"".join(pieces)[start:stop]

    def write_loose(self, entry, pieces):
        """replace the entry's data with an uncompressed loose file made of "pieces" and point its record at it.
        Gives back the relative path of the loose file. The .rdb itself is only written by save()"""
        if entry.location_size != SHORT_LOCATION.size:
            raise ValueError(f"{entry.name}: unsupported location size {entry.location_size}")

        relative = self.loose_file(entry)
        path = self.release / relative
        path.parent.mkdir(parents=True, exist_ok=True)

        size = 0
        checksum = 0
        with open(path, "wb") as file:
            file.seek(LOOSE_HEADER_SIZE)
            for piece in pieces:
                file.write(piece)
                size += len(piece)
                checksum = zlib.crc32(piece, checksum)

            file.seek(0)
            file.write(IDRK.pack(b"IDRK", b"0000", LOOSE_HEADER_SIZE + size, size, size, 0,
                                 entry.file_ktid, entry.type_ktid, 0))
            file.write(CONTAINER_PARAMETERS.pack(checksum, 0))

        entry.file_size = size
        entry.flags &= ~FLAG_COMPRESSED
        location = entry.record + entry.record_size - entry.location_size
        _, kind, offset, _, number, _ = SHORT_LOCATION.unpack_from(self.data, location)

        struct.pack_into("<Q", self.data, entry.record + 0x18, entry.file_size)
        struct.pack_into("<I", self.data, entry.record + 0x2C, entry.flags)
        SHORT_LOCATION.pack_into(self.data, location, 1, kind | KIND_LOOSE, offset, LOOSE_HEADER_SIZE + size, number, 0)
        return relative

    def save(self):
        (self.release / self.rdb_file).write_bytes(self.data)
