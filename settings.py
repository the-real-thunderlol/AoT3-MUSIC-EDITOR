"""
settings.ini next to the program: the game folder and mod folder opened last, so the next start reopens them.

    [paths]
    game = F:\\games\\AOT3
    mod = D:\\mods\\my_music
"""

import configparser
import sys
from pathlib import Path

SETTINGS_FILE = Path(sys.argv[0]).resolve().parent / "settings.ini"
SECTION = "paths"


def load():
    """the remembered paths, empty when nothing was saved yet"""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(SETTINGS_FILE, "utf-8")
    return dict(parser[SECTION]) if parser.has_section(SECTION) else {}


def save(**paths):
    parser = configparser.ConfigParser(interpolation=None)
    parser[SECTION] = {name: str(path) for name, path in paths.items()}
    with open(SETTINGS_FILE, "w", encoding="utf-8") as file:
        parser.write(file)
