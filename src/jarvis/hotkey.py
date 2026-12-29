"""Горячая клавиша через низкоуровневые хуки Windows.

Хук WH_KEYBOARD_LL / WH_MOUSE_LL видит каждое нажатие в системе раньше всех
программ (и игр) и может его «съесть» — тогда никто, кроме Jarvis, его не получит.
"""
from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass

log = logging.getLogger(__name__)

FORBIDDEN_VK = {1, 2}  # левая и правая кнопки мыши
MOUSE_VK = {4, 5, 6}   # колёсико и боковые кнопки
# Автоповтор зажатой клавиши шлёт key-down каждые ~30 мс. Если повторный key-down пришёл
# после паузы больше этой, значит отпускание мы пропустили (Win+L, окно UAC) — это новое нажатие.
REPEAT_GAP_S = 1.0

_NAMES = {
    4: "Колёсико мыши",
    5: "Боковая кнопка мыши 1",
    6: "Боковая кнопка мыши 2",
    20: "Caps Lock",
    160: "Левый Shift",
    161: "Правый Shift",
    162: "Левый Ctrl",
    163: "Правый Ctrl",
    164: "Левый Alt",
    165: "Правый Alt",
}


@dataclass
class HotkeyState:
    vk: int
    enabled: bool = True
    pressed: bool = False
    last_down: float = 0.0


def needs_mouse_hook(vk: int, capturing: bool) -> bool:
    """Мышиный хук ставим только когда он реально нужен: он видит каждое движение мыши."""
    return capturing or vk in MOUSE_VK


def handle_event(state: HotkeyState, vk: int, is_down: bool, injected: bool,
                 now: float | None = None) -> tuple[str | None, bool]:
    """Решает, что делать с событием клавиши: (действие, съесть ли его)."""
    if injected or vk != state.vk:
        return None, False
    if now is None:
        now = time.monotonic()
    is_mouse = vk in MOUSE_VK
    if is_down:
        if not state.enabled:
            return None, False
        # у кнопок мыши автоповтора нет, у клавиатуры — только с короткими паузами
        if state.pressed and not is_mouse and now - state.last_down < REPEAT_GAP_S:
            state.last_down = now
            return None, True
        state.pressed = True
        state.last_down = now
        return "press", True
    if not state.pressed:          # отпустили то, что мы не ловили (например, нажали на паузе)
        return None, False
    state.pressed = False
    # Отпускание клавиши пропускаем дальше: лишний key-up безвреден, а вот съеденный key-up
    # после «протёкшего» key-down оставил бы Shift залипшим в игре.
    # Отпускание кнопки мыши съедаем: браузер на отпускание боковой кнопки делает «Назад».
    return "release", is_mouse


# ---------------------------------------------------------------- WinAPI
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT = 0x0012
WM_APP_SYNC = 0x8001  # наше сообщение потоку хука: «пересмотри, нужен ли мышиный хук»
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_MBUTTONDOWN, WM_MBUTTONUP, WM_XBUTTONDOWN, WM_XBUTTONUP = 0x207, 0x208, 0x20B, 0x20C
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetKeyNameTextW.argtypes = [wintypes.LONG, wintypes.LPWSTR, ctypes.c_int]
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def vk_name(vk: int) -> str:
    if vk in _NAMES:
        return _NAMES[vk]
    scan = user32.MapVirtualKeyW(vk, 0)
    if scan:
        buf = ctypes.create_unicode_buffer(64)
        if user32.GetKeyNameTextW(scan << 16, buf, 64):
            return buf.value
    return f"Клавиша {vk}"


class HotkeyHook:
    """Ловит назначенную клавишу во всей системе. Колбэки вызываются из отдельного потока."""

    def __init__(self, vk: int, on_press: Callable[[], None], on_release: Callable[[], None]) -> None:
        self._state = HotkeyState(vk=vk)
        self._on_press, self._on_release = on_press, on_release
        self._lock = threading.Lock()
        self._capture: Callable[[int], None] | None = None
        self._swallow_up_vk: int | None = None
        self._events: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._kb_hook = None
        self._ms_hook = None
        self.ok = False  # удалось ли поставить клавиатурный хук
        # ссылки на колбэки держим в объекте, иначе сборщик мусора их удалит и Windows упадёт
        self._kb_proc = HOOKPROC(self._keyboard_proc)
        self._mouse_proc = HOOKPROC(self._mouse_proc_impl)

    # ---------------------------------------------------------- управление
    def start(self) -> None:
        threading.Thread(target=self._dispatch_loop, name="hotkey-dispatch", daemon=True).start()
        self._thread = threading.Thread(target=self._hook_loop, name="hotkey-hook", daemon=True)
        self._thread.start()
        self._ready.wait(5)

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._events.put(None)

    def set_vk(self, vk: int) -> None:
        with self._lock:
            self._state = HotkeyState(vk=vk, enabled=self._state.enabled)
        self._post_sync()

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._state.enabled = enabled

    def capture_next(self, callback: Callable[[int], None]) -> None:
        with self._lock:
            self._capture = callback
        self._post_sync()

    def cancel_capture(self) -> None:
        with self._lock:
            had = self._capture is not None
            self._capture = None
        if had:
            self._post_sync()

    def _post_sync(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_APP_SYNC, 0, 0)

    # ---------------------------------------------------------- внутренности
    def _on_event(self, vk: int, is_down: bool, injected: bool) -> bool:
        """Возвращает True, если событие нужно съесть. Должна работать очень быстро."""
        with self._lock:
            if not injected and self._capture is not None and is_down and vk not in FORBIDDEN_VK:
                cb, self._capture = self._capture, None
                if vk in MOUSE_VK:
                    self._swallow_up_vk = vk  # иначе браузер на отпускание сделает «Назад»
                self._events.put(lambda: cb(vk))
                self._events.put(self._post_sync)
                return True
            if not is_down and vk == self._swallow_up_vk:
                self._swallow_up_vk = None
                return True
            action, suppress = handle_event(self._state, vk, is_down, injected)
        if action == "press":
            self._events.put(self._on_press)
        elif action == "release":
            self._events.put(self._on_release)
        return suppress

    def _keyboard_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code == 0 and w_param in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
            kb = KBDLLHOOKSTRUCT.from_address(l_param)
            is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
            try:
                if self._on_event(kb.vkCode, is_down, bool(kb.flags & LLKHF_INJECTED)):
                    return 1
            except Exception:  # исключение внутри хука не должно ронять систему ввода
                log.exception("ошибка в клавиатурном хуке")
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _mouse_proc_impl(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code == 0 and w_param in (WM_MBUTTONDOWN, WM_MBUTTONUP, WM_XBUTTONDOWN, WM_XBUTTONUP):
            ms = MSLLHOOKSTRUCT.from_address(l_param)
            if w_param in (WM_MBUTTONDOWN, WM_MBUTTONUP):
                vk = 4
            else:
                vk = 4 + ((ms.mouseData >> 16) & 0xFFFF)  # XBUTTON1 -> 5, XBUTTON2 -> 6
            is_down = w_param in (WM_MBUTTONDOWN, WM_XBUTTONDOWN)
            try:
                if self._on_event(vk, is_down, bool(ms.flags & LLMHF_INJECTED)):
                    return 1
            except Exception:
                log.exception("ошибка в мышином хуке")
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _sync_mouse_hook(self) -> None:
        """Ставит или снимает мышиный хук. Вызывается только из потока хука."""
        with self._lock:
            need = needs_mouse_hook(self._state.vk, self._capture is not None)
        if need and not self._ms_hook:
            self._ms_hook = user32.SetWindowsHookExW(
                WH_MOUSE_LL, self._mouse_proc, kernel32.GetModuleHandleW(None), 0)
            if not self._ms_hook:
                log.error("Не удалось поставить мышиный хук: %s", ctypes.get_last_error())
        elif not need and self._ms_hook:
            user32.UnhookWindowsHookEx(self._ms_hook)
            self._ms_hook = None

    def _hook_loop(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        hmod = kernel32.GetModuleHandleW(None)
        self._kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, hmod, 0)
        self.ok = bool(self._kb_hook)
        if not self.ok:
            log.error("Не удалось поставить клавиатурный хук: %s", ctypes.get_last_error())
        self._sync_mouse_hook()
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_APP_SYNC:
                self._sync_mouse_hook()
        if self._kb_hook:
            user32.UnhookWindowsHookEx(self._kb_hook)
        if self._ms_hook:
            user32.UnhookWindowsHookEx(self._ms_hook)

    def _dispatch_loop(self) -> None:
        while True:
            fn = self._events.get()
            if fn is None:
                return
            try:
                fn()
            except Exception:
                log.exception("ошибка в обработчике горячей клавиши")
