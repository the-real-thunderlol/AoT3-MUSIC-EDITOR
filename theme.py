"""
The look of the player: colours, spacing and fonts for Dear PyGui.
"""

from pathlib import Path

import dearpygui.dearpygui as dpg

BACKGROUND = (17, 19, 23)
PANEL = (24, 27, 33)
CONTROL = (36, 40, 49)
CONTROL_HOVER = (48, 53, 65)
CONTROL_ACTIVE = (60, 66, 80)
BORDER = (44, 48, 58)
TEXT = (226, 229, 235)
TEXT_DIM = (132, 140, 155)
ACCENT = (198, 68, 54)
ACCENT_HOVER = (218, 86, 70)
ACCENT_ACTIVE = (172, 54, 42)

# waveform colours of the AOT2 Audio Editor
WAVE = (78, 204, 163)
WAVE_BACKGROUND = (26, 26, 46)
WAVE_CENTER = (51, 51, 51)
PLAYBACK_BAR = (22, 33, 62)
POSITION_LINE = (255, 255, 255)
LOOP_LINE = (255, 107, 107)
TRIM_START_LINE = (0, 255, 0)
TRIM_END_LINE = (255, 165, 0)

# "Set to Playback Position" buttons of the AOT2 Audio Editor
LOOP_BUTTON = (255, 165, 0)
TRIM_START_BUTTON = (78, 204, 163)
TRIM_END_BUTTON = (255, 107, 107)
BUTTON_TEXT_ON_COLOUR = (20, 20, 20)

FONT_FOLDER = Path("C:/Windows/Fonts")
FONT = "segoeui.ttf"
FONT_BOLD = "seguisb.ttf"
FONT_SIZE = 17
TITLE_SIZE = 26


def load_fonts():
    """(normal, title) fonts, None for both when Segoe UI is missing and Dear PyGui's own font stays"""
    if not (FONT_FOLDER / FONT).exists() or not (FONT_FOLDER / FONT_BOLD).exists():
        return None, None

    with dpg.font_registry():
        normal = dpg.add_font(str(FONT_FOLDER / FONT), FONT_SIZE)
        title = dpg.add_font(str(FONT_FOLDER / FONT_BOLD), TITLE_SIZE)

    dpg.bind_font(normal)
    return normal, title


def apply():
    """the global theme"""
    with dpg.theme() as theme, dpg.theme_component(dpg.mvAll):
        for colour, value in {
            dpg.mvThemeCol_WindowBg: BACKGROUND, dpg.mvThemeCol_ChildBg: PANEL, dpg.mvThemeCol_PopupBg: PANEL,
            dpg.mvThemeCol_Border: BORDER, dpg.mvThemeCol_Text: TEXT, dpg.mvThemeCol_TextDisabled: TEXT_DIM,
            dpg.mvThemeCol_FrameBg: CONTROL, dpg.mvThemeCol_FrameBgHovered: CONTROL_HOVER, dpg.mvThemeCol_FrameBgActive: CONTROL_ACTIVE,
            dpg.mvThemeCol_Button: CONTROL, dpg.mvThemeCol_ButtonHovered: CONTROL_HOVER, dpg.mvThemeCol_ButtonActive: CONTROL_ACTIVE,
            dpg.mvThemeCol_Header: CONTROL, dpg.mvThemeCol_HeaderHovered: CONTROL_HOVER, dpg.mvThemeCol_HeaderActive: CONTROL_ACTIVE,
            dpg.mvThemeCol_SliderGrab: ACCENT, dpg.mvThemeCol_SliderGrabActive: ACCENT_HOVER, dpg.mvThemeCol_CheckMark: ACCENT,
            dpg.mvThemeCol_ScrollbarBg: PANEL, dpg.mvThemeCol_ScrollbarGrab: CONTROL_HOVER,
            dpg.mvThemeCol_ScrollbarGrabHovered: CONTROL_ACTIVE, dpg.mvThemeCol_ScrollbarGrabActive: ACCENT,
            dpg.mvThemeCol_TitleBgActive: PANEL, dpg.mvThemeCol_TitleBg: PANEL, dpg.mvThemeCol_Separator: BORDER,
            dpg.mvThemeCol_ModalWindowDimBg: (0, 0, 0, 150),
        }.items():
            dpg.add_theme_color(colour, value)

        for style, value in {
            dpg.mvStyleVar_WindowPadding: (14, 12), dpg.mvStyleVar_FramePadding: (10, 6), dpg.mvStyleVar_ItemSpacing: (8, 8),
            dpg.mvStyleVar_WindowRounding: (8,), dpg.mvStyleVar_ChildRounding: (8,), dpg.mvStyleVar_FrameRounding: (6,),
            dpg.mvStyleVar_GrabRounding: (6,), dpg.mvStyleVar_PopupRounding: (8,), dpg.mvStyleVar_ScrollbarRounding: (8,),
            dpg.mvStyleVar_ScrollbarSize: (12,), dpg.mvStyleVar_GrabMinSize: (14,), dpg.mvStyleVar_WindowBorderSize: (0,),
            dpg.mvStyleVar_ChildBorderSize: (0,),
        }.items():
            dpg.add_theme_style(style, *value)

        for colour, value in {
            dpg.mvPlotCol_PlotBg: WAVE_BACKGROUND, dpg.mvPlotCol_FrameBg: PANEL, dpg.mvPlotCol_PlotBorder: BORDER,
            dpg.mvPlotCol_AxisGrid: (255, 255, 255, 18), dpg.mvPlotCol_AxisText: TEXT_DIM, dpg.mvPlotCol_AxisTick: BORDER,
            dpg.mvPlotCol_Line: WAVE, dpg.mvPlotCol_Fill: WAVE,
        }.items():
            dpg.add_theme_color(colour, value, category=dpg.mvThemeCat_Plots)

    dpg.bind_theme(theme)


def accent_button():
    """theme of the buttons that change something for good"""
    with dpg.theme() as theme, dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Button, ACCENT)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, ACCENT_HOVER)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, ACCENT_ACTIVE)
    return theme


def text_colour(colour):
    with dpg.theme() as theme, dpg.theme_component(dpg.mvAll):
        dpg.add_theme_color(dpg.mvThemeCol_Text, colour)
    return theme


def coloured_button(colour):
    """a button filled with one colour, dark text"""
    lighter = tuple(min(channel + 25, 255) for channel in colour)
    with dpg.theme() as theme, dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Button, colour)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, lighter)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, colour)
        dpg.add_theme_color(dpg.mvThemeCol_Text, BUTTON_TEXT_ON_COLOUR)
    return theme


def plot_line(colour):
    with dpg.theme() as theme, dpg.theme_component(dpg.mvLineSeries):
        dpg.add_theme_color(dpg.mvPlotCol_Line, colour, category=dpg.mvThemeCat_Plots)
    return theme


def playback_bar():
    with dpg.theme() as theme, dpg.theme_component(dpg.mvSliderFloat):
        dpg.add_theme_color(dpg.mvThemeCol_FrameBg, PLAYBACK_BAR)
        dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, PLAYBACK_BAR)
        dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, PLAYBACK_BAR)
        dpg.add_theme_color(dpg.mvThemeCol_SliderGrab, WAVE)
        dpg.add_theme_color(dpg.mvThemeCol_SliderGrabActive, WAVE)
    return theme
