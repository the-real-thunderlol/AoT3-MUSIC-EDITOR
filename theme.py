"""
The look of the player: colours, spacing and fonts for Dear PyGui.
"""

from pathlib import Path

import dearpygui.dearpygui as dpg

# neutral greys, each step clearly apart from the one below it
BACKGROUND = (19, 19, 19)       # #131313, the window and the entries sunk into it
PANEL = (31, 31, 31)            # #1F1F1F, the track list and the track's side
CARD = (39, 39, 39)             # #272727, the sections inside a panel
CONTROL = (52, 52, 52)          # #343434, buttons
CONTROL_HOVER = (66, 66, 66)    # #424242
CONTROL_ACTIVE = (82, 82, 82)   # #525252
BORDER = (58, 58, 58)           # #3A3A3A
TEXT = (238, 238, 238)
TEXT_DIM = (163, 163, 163)
TEXT_ON_COLOUR = (16, 16, 16)

# the one accent: actions that change something for good, slider grabs, the check mark, the selected track
ACCENT = (78, 204, 163)
ACCENT_HOVER = (110, 222, 185)
ACCENT_ACTIVE = (60, 172, 136)
SELECTED = (34, 78, 65)

# waveform of the AOT2 Audio Editor
WAVE = (78, 204, 163)
WAVE_CENTER = (64, 64, 64)
POSITION_LINE = (255, 255, 255)

# one colour per marker, shared by its line in the waveform and its "Set to Playback Position" button
LOOP_LINE = (92, 164, 255)
TRIM_START_LINE = (240, 208, 92)
TRIM_END_LINE = (242, 110, 160)

REPLACED = (190, 160, 255)

FONT_FOLDER = Path("C:/Windows/Fonts")
FONT = "segoeui.ttf"
FONT_BOLD = "seguisb.ttf"
FONT_SIZE = 17
TITLE_SIZE = 26


def load_fonts():
    """(normal, heading, title) fonts, None for all when Segoe UI is missing and Dear PyGui's own font stays"""
    if not (FONT_FOLDER / FONT).exists() or not (FONT_FOLDER / FONT_BOLD).exists():
        return None, None, None

    with dpg.font_registry():
        normal = dpg.add_font(str(FONT_FOLDER / FONT), FONT_SIZE)
        heading = dpg.add_font(str(FONT_FOLDER / FONT_BOLD), FONT_SIZE)
        title = dpg.add_font(str(FONT_FOLDER / FONT_BOLD), TITLE_SIZE)

    dpg.bind_font(normal)
    return normal, heading, title


def apply():
    """the global theme"""
    with dpg.theme() as theme, dpg.theme_component(dpg.mvAll):
        for colour, value in {
            dpg.mvThemeCol_WindowBg: BACKGROUND, dpg.mvThemeCol_ChildBg: PANEL, dpg.mvThemeCol_PopupBg: PANEL,
            dpg.mvThemeCol_Border: BORDER, dpg.mvThemeCol_Text: TEXT, dpg.mvThemeCol_TextDisabled: TEXT_DIM,
            dpg.mvThemeCol_FrameBg: BACKGROUND, dpg.mvThemeCol_FrameBgHovered: BACKGROUND, dpg.mvThemeCol_FrameBgActive: BACKGROUND,
            dpg.mvThemeCol_Button: CONTROL, dpg.mvThemeCol_ButtonHovered: CONTROL_HOVER, dpg.mvThemeCol_ButtonActive: CONTROL_ACTIVE,
            dpg.mvThemeCol_Header: SELECTED, dpg.mvThemeCol_HeaderHovered: CONTROL, dpg.mvThemeCol_HeaderActive: CONTROL_HOVER,
            dpg.mvThemeCol_SliderGrab: ACCENT, dpg.mvThemeCol_SliderGrabActive: ACCENT_HOVER, dpg.mvThemeCol_CheckMark: ACCENT,
            dpg.mvThemeCol_ScrollbarBg: PANEL, dpg.mvThemeCol_ScrollbarGrab: CONTROL,
            dpg.mvThemeCol_ScrollbarGrabHovered: CONTROL_HOVER, dpg.mvThemeCol_ScrollbarGrabActive: CONTROL_ACTIVE,
            dpg.mvThemeCol_TitleBgActive: PANEL, dpg.mvThemeCol_TitleBg: PANEL, dpg.mvThemeCol_Separator: BORDER,
            dpg.mvThemeCol_TextSelectedBg: SELECTED, dpg.mvThemeCol_ModalWindowDimBg: (0, 0, 0, 150),
        }.items():
            dpg.add_theme_color(colour, value)

        for style, value in {
            dpg.mvStyleVar_WindowPadding: (14, 12), dpg.mvStyleVar_FramePadding: (10, 5), dpg.mvStyleVar_ItemSpacing: (8, 6),
            dpg.mvStyleVar_CellPadding: (4, 4), dpg.mvStyleVar_WindowRounding: (8,), dpg.mvStyleVar_ChildRounding: (8,),
            dpg.mvStyleVar_FrameRounding: (6,), dpg.mvStyleVar_GrabRounding: (6,), dpg.mvStyleVar_PopupRounding: (8,),
            dpg.mvStyleVar_ScrollbarRounding: (8,), dpg.mvStyleVar_ScrollbarSize: (12,), dpg.mvStyleVar_GrabMinSize: (14,),
            dpg.mvStyleVar_WindowBorderSize: (0,), dpg.mvStyleVar_ChildBorderSize: (1,), dpg.mvStyleVar_FrameBorderSize: (1,),
        }.items():
            dpg.add_theme_style(style, *value)

        for colour, value in {
            dpg.mvPlotCol_PlotBg: BACKGROUND, dpg.mvPlotCol_FrameBg: PANEL, dpg.mvPlotCol_PlotBorder: BORDER,
            dpg.mvPlotCol_AxisGrid: (255, 255, 255, 18), dpg.mvPlotCol_AxisText: TEXT_DIM, dpg.mvPlotCol_AxisTick: BORDER,
            dpg.mvPlotCol_Line: WAVE, dpg.mvPlotCol_Fill: WAVE,
        }.items():
            dpg.add_theme_color(colour, value, category=dpg.mvThemeCat_Plots)

    dpg.bind_theme(theme)


def card():
    """theme of a section: a lighter box inside its panel"""
    with dpg.theme() as theme, dpg.theme_component(dpg.mvChildWindow):
        dpg.add_theme_color(dpg.mvThemeCol_ChildBg, CARD)
        dpg.add_theme_style(dpg.mvStyleVar_WindowPadding, 12, 8)
    return theme


def text_colour(colour):
    with dpg.theme() as theme, dpg.theme_component(dpg.mvAll):
        dpg.add_theme_color(dpg.mvThemeCol_Text, colour)
    return theme


def coloured_button(colour, hover=None, active=None):
    """a button filled with one colour, dark text"""
    with dpg.theme() as theme, dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Button, colour)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, hover or tuple(min(channel + 25, 255) for channel in colour))
        dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, active or colour)
        dpg.add_theme_color(dpg.mvThemeCol_Border, colour)
        dpg.add_theme_color(dpg.mvThemeCol_Text, TEXT_ON_COLOUR)
    return theme


def accent_button():
    """theme of the buttons that change something for good"""
    return coloured_button(ACCENT, ACCENT_HOVER, ACCENT_ACTIVE)


def outlined_button():
    """the Play button: the accent as an outline, so it stands out without looking like an action that changes something"""
    with dpg.theme() as theme, dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Border, ACCENT)
        dpg.add_theme_color(dpg.mvThemeCol_Text, ACCENT)
    return theme


def plot_line(colour):
    with dpg.theme() as theme, dpg.theme_component(dpg.mvLineSeries):
        dpg.add_theme_color(dpg.mvPlotCol_Line, colour, category=dpg.mvThemeCat_Plots)
    return theme
