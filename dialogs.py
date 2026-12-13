"""
Native Windows dialogs through ctypes: pick a file, pick a folder, ask, tell.
Every function blocks until the dialog closes, call them from a worker thread.
"""

import ctypes
from ctypes import wintypes

comdlg32 = ctypes.WinDLL("comdlg32")
ole32 = ctypes.WinDLL("ole32")
user32 = ctypes.WinDLL("user32")

PATH_BUFFER = 4096

OFN_NOCHANGEDIR = 0x00000008
OFN_PATHMUSTEXIST = 0x00000800
OFN_FILEMUSTEXIST = 0x00001000
OFN_EXPLORER = 0x00080000

# IFileOpenDialog, the Explorer style picker. Numbers are positions in the COM method tables
CLSID_FILE_OPEN_DIALOG = "{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}"
IID_FILE_OPEN_DIALOG = "{D57C7288-D4AD-4768-BE02-9D969532D960}"
CLSCTX_INPROC_SERVER = 1
FOS_PICKFOLDERS = 0x20
FOS_FORCEFILESYSTEM = 0x40
SIGDN_FILESYSPATH = 0x80058000
COM_RELEASE = 2
FILE_DIALOG_SHOW = 3
FILE_DIALOG_SET_OPTIONS = 9
FILE_DIALOG_SET_TITLE = 17
FILE_DIALOG_GET_RESULT = 20
SHELL_ITEM_GET_DISPLAY_NAME = 5

MB_OK = 0x00
MB_YESNO = 0x04
MB_ICONERROR = 0x10
MB_ICONQUESTION = 0x20
MB_ICONINFORMATION = 0x40
MB_TASKMODAL = 0x2000
IDYES = 6


class OPENFILENAMEW(ctypes.Structure):
    _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
                ("lpstrFilter", ctypes.c_void_p), ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
                ("nFilterIndex", wintypes.DWORD), ("lpstrFile", ctypes.c_void_p), ("nMaxFile", wintypes.DWORD),
                ("lpstrFileTitle", wintypes.LPWSTR), ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
                ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD), ("nFileOffset", wintypes.WORD),
                ("nFileExtension", wintypes.WORD), ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
                ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR), ("pvReserved", ctypes.c_void_p),
                ("dwReserved", wintypes.DWORD), ("FlagsEx", wintypes.DWORD)]


comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p]
ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]


def open_file(title, filters):
    """filters: [(label, pattern)], eg. [("Audio", "*.wav;*.flac")]. Gives back the path or None"""
    filter_text = ctypes.create_unicode_buffer("".join(f"{label} ({pattern})\0{pattern}\0" for label, pattern in filters) + "\0")
    path = ctypes.create_unicode_buffer(PATH_BUFFER)

    dialog = OPENFILENAMEW(lStructSize=ctypes.sizeof(OPENFILENAMEW), lpstrFilter=ctypes.addressof(filter_text),
                           lpstrFile=ctypes.addressof(path), nMaxFile=PATH_BUFFER, lpstrTitle=title,
                           Flags=OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR)

    return path.value if comdlg32.GetOpenFileNameW(ctypes.byref(dialog)) else None


def guid(text):
    value = (ctypes.c_byte * 16)()
    ole32.CLSIDFromString(text, value)
    return value


def com_call(interface, method, *arguments):
    """call method number "method" of a COM interface pointer, gives back its HRESULT (0 = fine)"""
    methods = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    function = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *(type(argument) for argument in arguments))
    return function(methods[method])(interface, *arguments)


def pick_folder(title):
    """the Explorer folder picker (IFileOpenDialog). Gives back the folder or None. New folders can be made in it"""
    ole32.CoInitialize(None)
    dialog = ctypes.c_void_p()
    if ole32.CoCreateInstance(guid(CLSID_FILE_OPEN_DIALOG), None, CLSCTX_INPROC_SERVER, guid(IID_FILE_OPEN_DIALOG),
                              ctypes.byref(dialog)):
        raise OSError("the folder dialog could not be created")

    try:
        com_call(dialog, FILE_DIALOG_SET_OPTIONS, wintypes.DWORD(FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM))
        com_call(dialog, FILE_DIALOG_SET_TITLE, wintypes.LPCWSTR(title))
        if com_call(dialog, FILE_DIALOG_SHOW, wintypes.HWND(None)):
            return None  # cancelled

        item = ctypes.c_void_p()
        com_call(dialog, FILE_DIALOG_GET_RESULT, ctypes.pointer(item))
        try:
            path = ctypes.c_void_p()
            com_call(item, SHELL_ITEM_GET_DISPLAY_NAME, wintypes.DWORD(SIGDN_FILESYSPATH), ctypes.pointer(path))
            folder = ctypes.wstring_at(path.value)
            ole32.CoTaskMemFree(path)
            return folder
        finally:
            com_call(item, COM_RELEASE)
    finally:
        com_call(dialog, COM_RELEASE)


def confirm(title, text):
    return user32.MessageBoxW(None, text, title, MB_YESNO | MB_ICONQUESTION | MB_TASKMODAL) == IDYES


def error(title, text):
    user32.MessageBoxW(None, text, title, MB_OK | MB_ICONERROR | MB_TASKMODAL)


def info(title, text):
    user32.MessageBoxW(None, text, title, MB_OK | MB_ICONINFORMATION | MB_TASKMODAL)
