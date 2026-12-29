"""Печать текста в активное окно через SendInput."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_CONTROL = 0x11
VK_V = 0x56


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT


def build_unicode_inputs(text: str) -> list[tuple[int, int]]:
    """Каждая UTF-16 единица = нажатие + отпускание (эмодзи — это две единицы)."""
    raw = text.encode("utf-16-le")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    out: list[tuple[int, int]] = []
    for u in units:
        out.append((u, KEYEVENTF_UNICODE))
        out.append((u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return out


def choose_mode(text: str, configured: str) -> str:
    """Символы вне BMP (эмодзи) многие программы принимают через SendInput криво —
    например, Qt вставляет их не туда. Такой текст всегда вставляем через буфер."""
    if any(ord(ch) > 0xFFFF for ch in text):
        return "paste"
    return configured


def _send(inputs: list[INPUT]) -> None:
    if not inputs:
        return
    arr = (INPUT * len(inputs))(*inputs)
    sent = _user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise OSError(f"SendInput отправил {sent} из {len(inputs)} (ошибка {ctypes.get_last_error()})")


def _key(vk: int, scan: int, flags: int) -> INPUT:
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))


def type_unicode(text: str) -> None:
    _send([_key(0, scan, flags) for scan, flags in build_unicode_inputs(text)])


def send_ctrl_v() -> None:
    _send([
        _key(VK_CONTROL, 0, 0), _key(VK_V, 0, 0),
        _key(VK_V, 0, KEYEVENTF_KEYUP), _key(VK_CONTROL, 0, KEYEVENTF_KEYUP),
    ])
