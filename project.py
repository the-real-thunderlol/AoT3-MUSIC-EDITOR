"""
The game's music, a mod folder of replacements, and patching one into the other.

Game        every music track of an AoT3 install, read without extracting anything
Mod         a folder with music_mod.json + one .ka1a file per replaced track
Game.patch  writes a mod into the game, Game.restore takes it out again

The game is only ever changed by patch / restore:
    <game>/music_toolkit_backup/    made by patch, holds the untouched copy of every file it changes
        root.rdb, data/??/0x????????.file    same relative paths as asset/fdata/release
        created.json                         files patch added, restore deletes them

A patched bank is two loose files (.srst rebuilt, .srsa with the new offsets, sizes, lengths and loops)
plus their records in root.rdb. While a backup exists, original audio is read from it.
"""

import csv
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from archive import ktsr
from archive.rdb import Rdb
from codec import ka1a

RELEASE_FOLDER = "asset/fdata/release"
BACKUP_FOLDER = "music_toolkit_backup"
CREATED_FILE = "created.json"
MANIFEST_FILE = "music_mod.json"
MUSIC_NAME = "bgm"  # every music bank has it in its name, not case sensitive
TITLES_FILE = Path(__file__).parent / "data" / "track_names.csv"


@dataclass
class Bank:
    name: str
    sounds: object       # rdb entry of the .srsa
    streams: object      # rdb entry of the .srst


@dataclass
class Track:
    bank: Bank
    stream: ktsr.Stream
    copies: list = field(default_factory=list)  # the same stream shipped again in other banks, as Tracks
    title: str = None    # the song title the game's music gallery shows, None when it lists none

    @property
    def key(self):
        """how a mod names the track, stays the same whatever order tracks are listed in"""
        return f"{self.bank.name}/0x{self.stream.id:08x}"

    @property
    def everywhere(self):
        """the track and its copies: the game may play any of them, so a replacement goes into all"""
        return [self, *self.copies]

    @property
    def name(self):
        return self.stream.name

    @property
    def loops(self):
        return any(sound.loop_start != ktsr.NO_LOOP for sound in self.stream.sounds)


def bank_name(entry):
    """R_SRSA［SE1_Common_bgm_1］ -> SE1_Common_bgm_1"""
    return re.search("［(.+)］", entry.name).group(1)


def track_titles():
    """stream id (0x????????) -> song title, from data/track_names.csv.
    The titles are the game's own: its music gallery table links a sound id to a line of the BGMName text table"""
    if not TITLES_FILE.exists():
        return {}
    with open(TITLES_FILE, encoding="utf-8", newline="") as file:
        return {row["track"]: row["title"] for row in csv.DictReader(file)}


def music_banks(rdb):
    streams = {bank_name(entry): entry for entry in rdb.find("Sound2::StreamAssetData", MUSIC_NAME)}
    return [Bank(bank_name(entry), entry, streams[bank_name(entry)])
            for entry in rdb.find("Sound2::AssetData", MUSIC_NAME) if bank_name(entry) in streams]


class Mod:
    """a folder of replacement tracks. music_mod.json: {"tracks": {track key: {"name": ..., "file": ...}}}"""

    def __init__(self, folder):
        self.folder = Path(folder)
        manifest = self.folder / MANIFEST_FILE
        self.tracks = json.loads(manifest.read_text("utf-8"))["tracks"] if manifest.exists() else {}

    def _save(self):
        (self.folder / MANIFEST_FILE).write_text(json.dumps({"tracks": self.tracks}, indent=2, ensure_ascii=False), "utf-8")

    def _listed_key(self, track):
        """the key the manifest lists the track under (its own or one of its copies'), None if it is not replaced"""
        return next((copy.key for copy in track.everywhere if copy.key in self.tracks), None)

    def file(self, track):
        """the track's replacement .ka1a, None if it has none"""
        key = self._listed_key(track)
        return key and self.folder / self.tracks[key]["file"]

    def store(self, track, stream):
        file_name = re.sub(r"[^\w.-]+", "_", f"{track.name}_{track.stream.id:08x}") + ".ka1a"
        (self.folder / file_name).write_bytes(stream)
        self.tracks.pop(self._listed_key(track), None)
        self.tracks[track.key] = {"name": track.name, "file": file_name}
        self._save()

    def remove(self, track):
        (self.folder / self.tracks.pop(self._listed_key(track))["file"]).unlink(missing_ok=True)
        self._save()


class Game:
    def __init__(self, exe_path):
        self.folder = Path(exe_path).parent
        self.release = self.folder / RELEASE_FOLDER
        self.backup = self.folder / BACKUP_FOLDER

        # the game as shipped: files a patch changed are read from the backup
        self.rdb = Rdb(self.release, overlay=self.backup)
        # some streams ship in two banks (same id, same data): they are one track with copies
        tracks = {}
        titles = track_titles()
        for bank in music_banks(self.rdb):
            for stream in ktsr.read_streams(self.rdb.read(bank.sounds)):
                track = Track(bank, stream, title=titles.get(f"0x{stream.id:08x}"))
                first = tracks.setdefault((stream.id, stream.size), track)
                if first is not track:
                    first.copies.append(track)

        self.tracks = sorted(tracks.values(), key=lambda track: track.name)

    def read_original(self, track):
        """the track's KA1A stream as shipped"""
        return self.rdb.read(track.bank.streams, track.stream.offset, track.stream.size)

    def read(self, track, mod=None):
        """the track's KA1A stream: its replacement if the mod has one, else the original"""
        replacement = mod and mod.file(track)
        return replacement.read_bytes() if replacement else self.read_original(track)

    @property
    def patched(self):
        """created.json marks a backup that still has to go back into the game"""
        return (self.backup / CREATED_FILE).exists()

    def restore(self):
        """put every backed up file back and delete the backup"""
        if not self.patched:
            return

        created_file = self.backup / CREATED_FILE
        for relative in json.loads(created_file.read_text("utf-8")):
            (self.release / relative).unlink(missing_ok=True)

        for file in self.backup.rglob("*"):
            if file.is_file() and file != created_file:
                shutil.copy2(file, self.release / file.relative_to(self.backup))

        # the game is original again from here on, even if Windows keeps the folder (open in Explorer)
        created_file.unlink()
        shutil.rmtree(self.backup, ignore_errors=True)

    def _back_up(self, rdb, banks):
        """make the backup hold the original of everything a patch of these banks will change, and nothing else.
        Originals an earlier patch put there stay. Files are moved, not copied: a move takes no time and the patch
        writes them again anyway"""
        marker = self.backup / CREATED_FILE
        created = {Path(relative) for relative in json.loads(marker.read_text("utf-8"))} if self.patched else set()
        backed = {file.relative_to(self.backup) for file in self.backup.rglob("*") if file.is_file() and file != marker}

        rdb_file = Path(rdb.rdb_file)
        changed = {rdb_file} | {Path(rdb.loose_file(entry)) for bank in banks for entry in (bank.sounds, bank.streams)}

        # what the earlier patch changed and this one leaves alone goes back to how it shipped
        for relative in created - changed:
            (self.release / relative).unlink(missing_ok=True)
        for relative in backed - changed:
            (self.backup / relative).replace(self.release / relative)

        new = changed - backed - created
        created = (created & changed) | {relative for relative in new if not (self.release / relative).exists()}

        self.backup.mkdir(exist_ok=True)
        if rdb_file in new:
            shutil.copy2(self.release / rdb_file, self.backup / rdb_file)  # the game keeps its table of contents throughout

        # from the marker on, restore puts back whatever has reached the backup
        marker.write_text(json.dumps(sorted(relative.as_posix() for relative in created)), "utf-8")
        for relative in new - created - {rdb_file}:
            (self.backup / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.release / relative).replace(self.backup / relative)

    def _patch_bank(self, rdb, bank, replacements):
        srsa = bytearray(rdb.read(bank.sounds))
        streams = ktsr.read_streams(srsa)
        originals = {stream.id: (stream.offset, stream.size) for stream in streams}
        original_streams = self.rdb.entries[bank.streams.file_ktid]

        def read_stream(stream):
            replacement = replacements.get(stream.id)
            # the .srst is being rewritten, so originals come from its backup
            return replacement.read_bytes() if replacement else self.rdb.read(original_streams, *originals[stream.id])

        for stream in streams:
            if stream.id not in replacements:
                continue

            header, _ = ka1a.Header.unpack(replacements[stream.id].read_bytes()[:ka1a.HEADER.size])
            for sound in stream.sounds:
                if header.frames_per_block != sound.channels or header.sample_rate != sound.sample_rate:
                    raise ValueError(f"{replacements[stream.id].name} does not fit {stream.name}: "
                                     f"{header.frames_per_block} channels at {header.sample_rate} Hz, "
                                     f"the game expects {sound.channels} at {sound.sample_rate} Hz")

                sound.num_samples = header.num_samples
                if sound.loop_start != ktsr.NO_LOOP:
                    sound.loop_start = header.loop_start

        sizes = [replacements[stream.id].stat().st_size if stream.id in replacements else stream.size for stream in streams]
        head = self.rdb.read(original_streams, 0, ktsr.WRAPPER_SIZE + ktsr.KTSR_HEADER_SIZE)
        rdb.write_loose(bank.streams, ktsr.build_stream_file(head, streams, sizes, read_stream))

        for stream in streams:
            ktsr.write_stream(srsa, stream)
        rdb.write_loose(bank.sounds, [srsa])

    def patch(self, mod):
        """write every track the mod lists into the game as shipped. Gives back how many tracks went in.
        The backup of an earlier patch is kept and patched from, so nothing is copied back and forth"""
        if not self.patched:
            shutil.rmtree(self.backup, ignore_errors=True)  # leftovers of a backup that could not be deleted

        replaced = [track for track in self.tracks if mod.file(track)]
        replacements = {}  # bank name -> {stream id: .ka1a path}
        for track in replaced:
            for copy in track.everywhere:
                replacements.setdefault(copy.bank.name, {})[copy.stream.id] = mod.file(track)

        rdb = Rdb(self.release, overlay=self.backup)  # the table of contents as shipped
        banks = [bank for bank in music_banks(rdb) if bank.name in replacements]
        if not banks:
            self.restore()
            return 0

        self._back_up(rdb, banks)
        try:
            for bank in banks:
                self._patch_bank(rdb, bank, replacements[bank.name])
            rdb.save()
        except BaseException:
            self.restore()
            raise

        return len(replaced)
