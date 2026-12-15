"""
AOT3 Audio Editor: listen to, replace, trim and loop the game's music, then patch it into the game.

    python player.py

    Open Game          pick AOT3.exe, then the mod folder to work in. Every music track is listed (nothing is extracted)
    Load Folder        switch to another mod folder: music_mod.json + the replacement .ka1a files, edits are saved there
    Export All Music   every track to WAV
    Apply Patch        write the mod folder's tracks into the game (a backup is made first)
    Restore            put the game's original files back

Requires: numpy, soundfile, sounddevice, dearpygui
"""

import math
import queue
import re
import threading
import traceback
import webbrowser
from pathlib import Path

import dearpygui.dearpygui as dpg

import audio
import dialogs
import settings
import theme
from codec import decoder, encoder, ka1a
from playback import Engine
from project import MANIFEST_FILE, Game, Mod

TITLE = "AOT3 Audio Editor"
ICON = str(Path(__file__).parent / "icon" / "icon.ico")
AUDIO_FILES = [("Audio", "*.wav;*.flac;*.ogg;*.mp3;*.aiff"), ("All files", "*.*")]
GAME_EXE = "AOT3.exe"
GAME_FILES = [("AOT3", GAME_EXE), ("Programs", "*.exe")]
LINKS = [("Reddit: u/_Thunderlol_", "https://reddit.com/u/_Thunderlol_"),
         ("AOT2 Discord", "https://discord.com/invite/t8SwB7kkjy")]

LIST_WIDTH = 340
BOTTOM_BAR_HEIGHT = 46
BELOW_PLOT_HEIGHT = 398  # everything under the waveform, which takes the height that is left: nothing scrolls
TIME_WIDTH = 150         # room right of the playback slider for the time
TIME_LABEL_WIDTH = 84    # "Loop Time:", "Start Time:", "End Time:" share one column
TIME_ENTRY_WIDTH = 130
WAVE_BUCKETS = 3000   # waveform columns, recomputed for whatever part of the track is on screen
WAVE_MARGIN = 0.5     # of the view, also drawn past both its ends: a pan or zoom shows up one frame before its redraw
SKIP_SECONDS = 5
END_PREVIEW_SECONDS = 0.1
FRAMES_TO_SHOW_LIMITS = 2
ZOOM_STEP = 1.5
SHORTEST_VIEW_SECONDS = 0.05
READY = "Ready | Right-click waveform to set loop point"
MARKERS = {"trim_start": theme.TRIM_START_LINE, "trim_end": theme.TRIM_END_LINE, "loop": theme.LOOP_LINE}


def clock(seconds):
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:06.3f}"


def stamp(seconds):
    """HH:MM:SS.mmm, what the time entries show"""
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}:{rest:06.3f}"


def parse_stamp(text):
    """seconds of HH:MM:SS.mmm, MM:SS.mmm or SS.mmm"""
    seconds = 0.0
    for part in text.strip().split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


class Player:
    def __init__(self):
        self.engine = Engine()
        self.game = None
        self.mod = None

        self.track = None       # the loaded Track and what was decoded from it
        self.stream = b""
        self.header = None
        self.samples = None
        self.signal = None
        self.markers = {}       # trim_start, trim_end, loop: samples
        self.loaded_markers = {}
        self.unapplied = set()  # keys of tracks with an uploaded sound that Apply Changes has not confirmed yet
        self.view = None        # time axis limits the waveform was last drawn for
        self.free_axis_at = None  # frame at which the time axis stops being locked to the whole track

        self.selected = None    # index of the selected track
        self.selection = 0      # counts selections, a slow load that was overtaken is dropped
        self.busy = threading.Lock()
        self.tasks = queue.SimpleQueue()

        self.build()

    # ------------------------------------------------------------------ threads

    def post(self, task):
        """run something on the interface thread, at the next frame"""
        self.tasks.put(task)

    def start(self, action):
        """run a slow action in the background, one at a time. Errors end up in a message box"""
        if not self.busy.acquire(blocking=False):
            return

        def work():
            try:
                action()
            except Exception as error:
                traceback.print_exc()
                hint = "\n\nA file is in use. Close the game, then try again." if isinstance(error, PermissionError) else ""
                self.status(f"Failed: {error}")
                dialogs.error(TITLE, f"{error}{hint}")
            finally:
                self.busy.release()

        threading.Thread(target=work, daemon=True).start()

    def status(self, text):
        self.post(lambda: dpg.set_value("status", text))

    # ------------------------------------------------------------------ interface

    def build(self):
        dpg.create_context()
        _, heading_font, title_font = theme.load_fonts()
        theme.apply()
        accent = theme.accent_button()
        dim = theme.text_colour(theme.TEXT_DIM)
        self.replaced_theme = theme.text_colour(theme.REPLACED)

        def dim_text(text, **options):
            dpg.bind_item_theme(dpg.add_text(text, **options), dim)

        def heading(text):
            item = dpg.add_text(text)
            if heading_font:
                dpg.bind_item_font(item, heading_font)

        with dpg.window(tag="main"):
            with dpg.group(horizontal=True):
                dpg.add_button(label="Open Game", callback=lambda: self.start(self.open_game))
                dpg.add_button(label="Load Folder", callback=lambda: self.start(self.load_folder))
                dpg.add_button(label="About", callback=lambda: dpg.configure_item("about", show=True))
                dpg.add_spacer(width=10)
                dim_text("Open the game to list its music", tag="paths")
                with dpg.tooltip("paths"):
                    dpg.add_text("", tag="full_paths")

            with dpg.group(horizontal=True):
                with dpg.child_window(width=LIST_WIDTH, height=-BOTTOM_BAR_HEIGHT):
                    dpg.add_input_text(tag="search", hint="Search tracks", width=-1, callback=lambda: self.filter_tracks())
                    dpg.add_child_window(tag="tracks", border=False)

                with dpg.child_window(height=-BOTTOM_BAR_HEIGHT):
                    title = dpg.add_text("No track selected", tag="title")
                    if title_font:
                        dpg.bind_item_font(title, title_font)
                    dim_text("", tag="details")

                    self.build_waveform()
                    self.build_transport()
                    self.build_editing(accent, heading)

            with dpg.table(header_row=False):
                dpg.add_table_column(width_fixed=True)
                dpg.add_table_column(width_stretch=True)
                dpg.add_table_column(width_fixed=True)
                with dpg.table_row():
                    dpg.add_button(label="Export All Music", callback=lambda: self.start(self.export_all_music))
                    dim_text(READY, tag="status")
                    with dpg.group(horizontal=True):
                        dpg.bind_item_theme(dpg.add_button(label="Apply Patch", callback=lambda: self.start(self.patch_game)), accent)
                        dpg.add_button(label="Restore", callback=lambda: self.start(self.restore_game))

        with dpg.window(tag="about", label="About", modal=True, show=False, no_resize=True, width=380, height=270, pos=(420, 220)):
            dpg.add_text(TITLE)
            dim_text("Made by thunderlol")
            dim_text("KA1A and KTSR formats from vgmstream (bnnm, Kelebek1, AceKombat)", wrap=350)
            for label, link in LINKS:
                dpg.add_button(label=label, width=-1, callback=lambda sender, value, link: webbrowser.open(link), user_data=link)
            dpg.add_button(label="Close", width=-1, callback=lambda: dpg.configure_item("about", show=False))

        with dpg.handler_registry():
            dpg.add_key_press_handler(dpg.mvKey_Spacebar, callback=lambda: self.on_space())
            dpg.add_mouse_click_handler(button=dpg.mvMouseButton_Right, callback=lambda: self.on_right_click())

        dpg.create_viewport(title=TITLE, width=1260, height=860, min_width=1000, min_height=820,
                            small_icon=ICON, large_icon=ICON)
        dpg.setup_dearpygui()
        dpg.set_primary_window("main", True)

    def build_waveform(self):
        with dpg.group(horizontal=True):
            dpg.add_text("Waveform:")
            dpg.add_button(label="Fit", width=40, callback=lambda: self.zoom_fit())
            dpg.add_button(label="+", width=32, callback=lambda: self.zoom(1 / ZOOM_STEP))
            dpg.add_button(label="-", width=32, callback=lambda: self.zoom(ZOOM_STEP))
            dpg.add_text("100%", tag="zoom")

        # left click / drag seeks (see update), middle drag pans, wheel zooms, right click sets the loop point
        with dpg.plot(tag="plot", height=-BELOW_PLOT_HEIGHT, width=-1, no_title=True, no_menus=True, no_box_select=True, no_mouse_pos=True,
                      pan_button=dpg.mvMouseButton_Middle, fit_button=dpg.mvMouseButton_Middle):
            dpg.add_plot_axis(dpg.mvXAxis, tag="time_axis", tick_format="%gs", no_gridlines=True)
            with dpg.plot_axis(dpg.mvYAxis, tag="level_axis", no_tick_marks=True, no_tick_labels=True, no_gridlines=True,
                               lock_min=True, lock_max=True):
                dpg.add_shade_series([0, 1], [0, 0], y2=[0, 0], tag="wave")
                dpg.add_line_series([0, 1], [0, 0], tag="extent")  # centre line, spans the whole track
                dpg.bind_item_theme("extent", theme.plot_line(theme.WAVE_CENTER))

            for name, colour in MARKERS.items():
                dpg.add_drag_line(tag=f"{name}_line", color=colour, thickness=2, no_fit=True, no_inputs=True, show_label=False)
            dpg.add_drag_line(tag="position_line", color=theme.POSITION_LINE, thickness=1, no_fit=True, no_inputs=True, show_label=False)

        dpg.set_axis_limits("level_axis", -1, 1)

        with dpg.group(horizontal=True):
            dpg.add_text("Playback:")
            dpg.add_slider_float(tag="seek", width=-TIME_WIDTH, format="", max_value=1, callback=lambda sender, seconds: self.seek(seconds))
            dpg.add_text("0:00.000 / 0:00.000", tag="time")

    def build_transport(self):
        with dpg.group(horizontal=True):
            dpg.add_button(label="|<", width=40, callback=lambda: self.seek_sample(self.markers["trim_start"]))
            dpg.add_button(label="<<", width=40, callback=lambda: self.skip(-SKIP_SECONDS))
            dpg.add_button(label="Play", tag="play", width=80, callback=lambda: self.toggle_play())
            dpg.bind_item_theme("play", theme.outlined_button())
            dpg.add_button(label=">>", width=40, callback=lambda: self.skip(SKIP_SECONDS))
            dpg.add_button(label=">|", width=40, callback=lambda: self.skip_to_end())
            dpg.add_button(label="Stop", width=56, callback=lambda: self.stop())
            dpg.add_spacer(width=4)
            dpg.add_checkbox(label="Loop", tag="loop_playback", default_value=True, callback=lambda: self.sync_markers())
            dpg.add_spacer(width=4)
            dpg.add_text("Vol:")
            dpg.add_slider_int(tag="volume", width=110, max_value=100, default_value=round(self.engine.volume * 100),
                               format="%d%%", callback=lambda sender, percent: setattr(self.engine, "volume", percent / 100))

    def build_editing(self, accent, heading):
        def time_rows(rows):
            """label, entry and buttons of each marker in columns, the same in every section so the rows line up"""
            with dpg.table(header_row=False, policy=dpg.mvTable_SizingFixedFit):
                dpg.add_table_column(init_width_or_weight=TIME_LABEL_WIDTH)
                for _ in range(4):
                    dpg.add_table_column()

                for name, label in rows.items():
                    with dpg.table_row(tag=f"{name}_row"):
                        dpg.add_text(label)
                        dpg.add_input_text(tag=f"{name}_input", width=TIME_ENTRY_WIDTH, default_value=stamp(0), on_enter=True,
                                           callback=lambda sender, value, name: self.update_time(name), user_data=name)
                        dpg.add_button(label="Update Time", callback=lambda sender, value, name: self.update_time(name), user_data=name)
                        dpg.bind_item_theme(dpg.add_button(label="Set to Playback Position", user_data=name, callback=lambda sender, value, name:
                                            self.move_marker(name, self.engine.position / self.header.sample_rate)),
                                            theme.coloured_button(MARKERS[name]))

        with dpg.group() as sections:
            with dpg.child_window(border=True, auto_resize_y=True):
                heading("Replace Sound")
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Upload Sound", callback=lambda: self.start(self.upload_sound))
                    dpg.add_button(label="Revert", callback=lambda: self.start(self.revert_sound))
                    dpg.bind_item_theme(dpg.add_text("", tag="replace_label"), self.replaced_theme)

            with dpg.child_window(border=True, auto_resize_y=True):
                heading("Edit Loop Point")
                time_rows({"loop": "Loop Time:"})

            with dpg.child_window(border=True, auto_resize_y=True):
                heading("Trim Points (for Replace)")
                time_rows({"trim_start": "Start Time:", "trim_end": "End Time:"})
                dpg.add_button(label="Reset", parent="trim_end_row", callback=lambda: self.reset_trim())

        dpg.bind_item_theme(sections, theme.card())  # the sections are boxes of their own inside the panel

        dpg.bind_item_theme(dpg.add_button(label="Apply Changes", width=-1, callback=lambda: self.start(self.apply_changes)), accent)

    def run(self):
        dpg.show_viewport()
        self.start(self.reopen_last)
        while dpg.is_dearpygui_running():
            self.update()
            dpg.render_dearpygui_frame()

        self.engine.pause()
        dpg.destroy_context()

    def update(self):
        """once per frame: finished background work, then everything that follows the playhead"""
        while not self.tasks.empty():
            self.tasks.get()()

        if self.track is None:
            return

        seconds = self.engine.position / self.header.sample_rate
        dpg.set_value("position_line", seconds)
        if not dpg.is_item_active("seek"):
            dpg.set_value("seek", seconds)
        dpg.set_value("time", f"{clock(seconds)} / {clock(len(self.samples) / self.header.sample_rate)}")
        dpg.set_item_label("play", "Pause" if self.engine.playing else "Play")

        if self.free_axis_at is not None and dpg.get_frame_count() >= self.free_axis_at:
            dpg.set_axis_limits_auto("time_axis")
            self.free_axis_at = None

        if dpg.is_item_hovered("plot") and dpg.is_mouse_button_down(dpg.mvMouseButton_Left):
            self.seek(dpg.get_plot_mouse_pos()[0])

        view = tuple(dpg.get_axis_limits("time_axis"))
        if view != self.view:
            self.view = view
            self.draw_wave(*view)
            dpg.set_value("zoom", f"{self.seconds() / max(view[1] - view[0], SHORTEST_VIEW_SECONDS) * 100:.0f}%")

    def draw_wave(self, first_second, last_second):
        rate = self.header.sample_rate
        start = max(int(first_second * rate), 0)
        stop = min(math.ceil(last_second * rate), len(self.signal))
        if stop - start < 2:
            return

        edges, lowest, highest = audio.peaks(self.signal, start, stop, WAVE_BUCKETS, WAVE_MARGIN)
        dpg.configure_item("wave", x=(edges / rate).tolist(), y1=highest.tolist(), y2=lowest.tolist())

    def seconds(self):
        """length of the loaded track"""
        return max(len(self.samples) / self.header.sample_rate, SHORTEST_VIEW_SECONDS)

    def show_seconds(self, first, last):
        """put a stretch of the track on screen. Set limits lock the axis, update() frees it once they are shown"""
        dpg.set_axis_limits("time_axis", first, last)
        self.free_axis_at = dpg.get_frame_count() + FRAMES_TO_SHOW_LIMITS

    def zoom(self, factor):
        """widen (factor > 1) or narrow what is on screen, around the playhead when it is visible"""
        if not self.track:
            return

        first, last = dpg.get_axis_limits("time_axis")
        playhead = self.engine.position / self.header.sample_rate
        centre = playhead if first <= playhead <= last else (first + last) / 2
        span = min(max((last - first) * factor, SHORTEST_VIEW_SECONDS), self.seconds())
        first = min(max(centre - span / 2, 0), self.seconds() - span)
        self.show_seconds(first, first + span)

    def zoom_fit(self):
        if self.track:
            self.show_seconds(0, self.seconds())

    def update_time(self, name):
        """a time entry was confirmed"""
        try:
            self.move_marker(name, parse_stamp(dpg.get_value(f"{name}_input")))
        except ValueError:
            dpg.set_value("status", "Invalid time, use HH:MM:SS.mmm")
            self.sync_markers()

    # ------------------------------------------------------------------ track list

    def track_label(self, index):
        track = self.game.tracks[index]
        replaced = track.key in self.unapplied
        return f"{index + 1:03d} - {track.title or track.name or track.key}" + ("   [REPLACED]" if replaced else ""), replaced

    def refresh_label(self, index):
        label, replaced = self.track_label(index)
        dpg.set_item_label(f"track_{index}", label)
        dpg.bind_item_theme(f"track_{index}", self.replaced_theme if replaced else 0)

    def fill_tracks(self):
        dpg.delete_item("tracks", children_only=True)
        for index in range(len(self.game.tracks)):
            dpg.add_selectable(tag=f"track_{index}", parent="tracks", user_data=index,
                               callback=lambda sender, value, index: self.select(index))
            self.refresh_label(index)

        if self.selected is not None:
            dpg.set_value(f"track_{self.selected}", True)
        self.filter_tracks()
        self.show_paths()

    def filter_tracks(self):
        if not self.game:
            return

        wanted = dpg.get_value("search").lower()
        for index, track in enumerate(self.game.tracks):
            # a titled track is still found by its internal name
            searched = f"{self.track_label(index)[0]} {track.name}".lower()
            dpg.configure_item(f"track_{index}", show=wanted in searched)

    def show_paths(self):
        mod = f"Mod: {self.mod.folder.name}" if self.mod else "No mod folder loaded"
        patched = "   |   GAME IS PATCHED" if self.game.patched else ""
        dpg.set_value("paths", f"Game: {self.game.folder.name}   |   {mod}{patched}")
        dpg.set_value("full_paths", "\n".join(str(folder) for folder in (self.game.folder, self.mod and self.mod.folder) if folder))

    def select(self, index):
        """load a track in the background and show it once decoded"""
        if self.selected is not None:
            dpg.set_value(f"track_{self.selected}", False)
        dpg.set_value(f"track_{index}", True)

        self.selected = index
        self.selection += 1
        self.engine.pause()
        self.status(f"Loading {self.track_label(index)[0]}...")

        def load(selection=self.selection, track=self.game.tracks[index], mod=self.mod):
            try:
                stream = self.game.read(track, mod)
                samples, header = decoder.decode(stream)
                shown = (track, stream, header, samples, audio.mono(samples), audio.stereo(samples))
            except Exception as error:
                traceback.print_exc()
                return self.status(f"Failed to load {track.name}: {error}")

            self.post(lambda: selection == self.selection and self.show_track(*shown))

        threading.Thread(target=load, daemon=True).start()

    def show_track(self, track, stream, header, samples, signal, stereo):
        self.track, self.stream, self.header, self.samples, self.signal = track, stream, header, samples, signal
        self.engine.load(stereo, header.sample_rate)
        self.engine.volume = dpg.get_value("volume") / 100

        seconds = len(samples) / header.sample_rate
        replaced = self.mod and self.mod.file(track)
        dpg.set_value("title", track.title or track.name or track.key)
        dpg.set_value("details", "   |   ".join(([track.name] if track.title else []) + [
            " + ".join(copy.bank.name for copy in track.everywhere), f"{header.frames_per_block} channels", f"{header.sample_rate} Hz", clock(seconds),
            "loops in game" if track.loops else "plays once in game", "REPLACED" if replaced else "original"]))

        self.markers = {"trim_start": 0, "trim_end": len(samples), "loop": header.loop_start}
        self.loaded_markers = dict(self.markers)
        dpg.set_value("replace_label", "[REPLACED]" if track.key in self.unapplied else "")
        dpg.configure_item("seek", max_value=seconds)
        self.sync_markers()

        dpg.configure_item("extent", x=[0, self.seconds()], y=[0, 0])
        dpg.set_axis_limits_constraints("time_axis", 0, self.seconds())
        self.zoom_fit()
        self.view = None
        dpg.set_value("status", f"Loaded {track.name}")

    def reload(self):
        self.post(lambda: (self.refresh_label(self.selected), self.select(self.selected)))

    # ------------------------------------------------------------------ playhead and markers

    def seek(self, seconds):
        if self.track:
            self.engine.seek(seconds * self.header.sample_rate)

    def seek_sample(self, sample):
        if self.track:
            self.engine.seek(sample)

    def skip(self, seconds):
        if self.track:
            self.engine.seek(self.engine.position + seconds * self.header.sample_rate)

    def skip_to_end(self):
        if self.track:
            self.engine.seek(self.markers["trim_end"] - END_PREVIEW_SECONDS * self.header.sample_rate)

    def toggle_play(self):
        if self.engine.playing:
            self.engine.pause()
        else:
            self.engine.play()

    def stop(self):
        if self.track:
            self.engine.pause()
            self.engine.seek(self.markers["trim_start"])

    def on_space(self):
        if not dpg.is_item_active("search"):
            self.toggle_play()

    def on_right_click(self):
        if self.track and dpg.is_item_hovered("plot"):
            self.move_marker("loop", dpg.get_plot_mouse_pos()[0])

    def move_marker(self, name, seconds):
        """move a trim point or the loop point, keeping 0 <= trim start <= loop < trim end <= track end"""
        if not self.track:
            return

        markers = {**self.markers, name: round(seconds * self.header.sample_rate)}
        last = len(self.samples)
        markers["trim_start"] = min(max(markers["trim_start"], 0), max(last - 1, 0))
        markers["trim_end"] = min(max(markers["trim_end"], markers["trim_start"] + 1), last)
        markers["loop"] = min(max(markers["loop"], markers["trim_start"]), max(markers["trim_end"] - 1, 0))

        self.markers = markers
        self.sync_markers()

    def reset_trim(self):
        if self.track:
            self.markers.update(trim_start=0, trim_end=len(self.samples))
            self.sync_markers()

    def sync_markers(self):
        """show the markers and make playback follow them"""
        if not self.track:
            return

        for name, sample in self.markers.items():
            dpg.set_value(f"{name}_line", sample / self.header.sample_rate)
            dpg.set_value(f"{name}_input", stamp(sample / self.header.sample_rate))

        self.engine.start, self.engine.end = self.markers["trim_start"], self.markers["trim_end"]
        self.engine.loop_to = self.markers["loop"] if dpg.get_value("loop_playback") else None

    # ------------------------------------------------------------------ actions (background)

    def pick_mod(self):
        """ask for the folder to work in: one with a music_mod.json continues that mod, any other starts a new one"""
        folder = dialogs.pick_folder("Select or create the mod folder to work in")
        return folder and Mod(folder)

    def show_mod(self, mod):
        self.mod = mod
        self.unapplied.clear()
        self.post(self.fill_tracks)
        if self.selected is not None:
            self.reload()  # the folder may replace the track on screen

        found = f"{MANIFEST_FILE} found, {len(mod.tracks)} replaced tracks" if mod.tracks else f"no {MANIFEST_FILE} yet, new mod"
        self.status(f"{len(self.game.tracks)} music tracks | Mod folder: {mod.folder} ({found})")
        settings.save(game=self.game.folder, mod=mod.folder)

    def show_game(self, exe_path, mod):
        self.status("Reading the game's music...")
        self.game = Game(exe_path)
        self.track = self.selected = None
        self.show_mod(mod)

    def open_game(self):
        path = dialogs.open_file("Select AOT3.exe", GAME_FILES)
        if not path:
            return
        if not (Path(path).parent / "asset").exists():
            raise FileNotFoundError(f"{path} has no asset folder next to it, this is not an AOT3 install")

        mod = self.pick_mod()
        if not mod:
            return self.status("Not opened: a mod folder is needed to work in")
        self.show_game(path, mod)

    def reopen_last(self):
        """on start: the game and mod folder of the last session, when both are still there"""
        paths = settings.load()
        game, mod = Path(paths.get("game", "")), Path(paths.get("mod", ""))
        if paths and (game / "asset").exists() and mod.is_dir():
            self.show_game(game / GAME_EXE, Mod(mod))

    def load_folder(self):
        if not self.game:
            return self.status("Open the game first")

        mod = self.pick_mod()
        if mod:
            self.show_mod(mod)

    def need_track(self):
        if not self.track:
            self.status("Select a track first")
        return self.track

    def upload_sound(self):
        track = self.need_track()
        path = track and dialogs.open_file(f"Choose the new music for {track.name}", AUDIO_FILES)
        if not path:
            return

        self.status(f"Encoding {Path(path).name}...")
        samples = audio.read_for_track(path, self.header.sample_rate, self.header.frames_per_block)
        loop_start = 0 if track.loops else None
        self.mod.store(track, encoder.encode(samples, self.header.sample_rate, loop_start, self.header.bitrate_mode))
        self.unapplied.add(track.key)
        self.reload()

    def revert_sound(self):
        track = self.track
        if not (track and self.mod and self.mod.file(track)):
            return self.status("This track is not replaced")

        self.mod.remove(track)
        self.unapplied.discard(track.key)
        self.reload()

    def apply_changes(self):
        track = self.need_track()
        if not track:
            return
        if self.markers == self.loaded_markers:
            if track.key not in self.unapplied:
                return self.status("Nothing to apply, move the loop point or a trim point first")

            self.unapplied.discard(track.key)
            self.post(lambda: (dpg.set_value("replace_label", ""), self.refresh_label(self.selected)))
            return self.status("Applied changes")

        start, end = self.markers["trim_start"], self.markers["trim_end"]
        loop_start = self.markers["loop"] - start if track.loops else None

        if (start, end) == (0, len(self.samples)):
            # only the loop moved: the audio stays as it is, no second encode
            stream = self.header.with_loop(loop_start).pack(len(self.stream) - ka1a.HEADER.size) + self.stream[ka1a.HEADER.size:]
        else:
            self.status("Encoding the trimmed track...")
            stream = encoder.encode(self.samples[start:end], self.header.sample_rate, loop_start, self.header.bitrate_mode)

        self.mod.store(track, stream)
        self.unapplied.discard(track.key)
        self.reload()

    def export_tracks(self, indexes):
        """decode tracks (replacements where the mod folder has them) to <number>_<name>.wav in a folder the user picks"""
        folder = dialogs.pick_folder("Pick the folder for the WAV files")
        if not folder:
            return

        for count, index in enumerate(indexes, 1):
            track = self.game.tracks[index]
            self.status(f"Exporting {count} / {len(indexes)}: {track.name}")
            wav = Path(folder) / (re.sub(r"[^\w.-]+", "_", f"{index + 1:03d}_{track.title or track.name}") + ".wav")

            if not wav.exists():  # a rerun continues where the last one stopped
                samples, header = decoder.decode(self.game.read(track, self.mod))
                unfinished = wav.with_suffix(".part")
                audio.write_wav(unfinished, samples, header.sample_rate)
                unfinished.replace(wav)

        self.status(f"Exported {len(indexes)} tracks to {folder}")

    def export_all_music(self):
        if not self.game:
            return self.status("Open the game first")
        self.export_tracks(range(len(self.game.tracks)))

    def patch_game(self):
        if not self.game:
            return self.status("Open the game first")

        count = sum(1 for track in self.game.tracks if self.mod.file(track))
        if not dialogs.confirm(TITLE, f"Patch {count} replaced tracks from\n{self.mod.folder}\ninto the game?\n\n"
                                      "Close the game first. Any earlier patch is restored before this one is written."):
            return

        self.status("Patching the game...")
        patched = self.game.patch(self.mod)
        self.post(self.show_paths)
        self.status(f"Patched {patched} tracks into the game" if patched else "The game is unpatched, the mod folder replaces nothing")

    def restore_game(self):
        if not self.game:
            return self.status("Open the game first")
        if not self.game.patched:
            return self.status("The game is not patched")
        if not dialogs.confirm(TITLE, "Restore the game's original music files?\n\nClose the game first."):
            return

        self.status("Restoring the game...")
        self.game.restore()
        self.post(self.show_paths)
        self.status("The game's original music is restored")


if __name__ == "__main__":
    Player().run()
