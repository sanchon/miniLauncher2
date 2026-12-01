"""Llamadas Win32 (vía ctypes) que necesita el modo residente. Solo se importa en Windows."""
import ctypes
import os
import subprocess
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

kernel32.GetConsoleWindow.restype = wintypes.HWND
kernel32.GetStdHandle.restype = wintypes.HANDLE
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.OpenEventW.restype = wintypes.HANDLE
kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
user32.MonitorFromRect.restype = wintypes.HANDLE
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]

STD_OUTPUT_HANDLE = -11
ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
SW_HIDE, SW_SHOW, SW_RESTORE = 0, 5, 9
HWND_TOPMOST = wintypes.HWND(-1)
SWP_SHOWWINDOW = 0x0040
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
INFINITE = 0xFFFFFFFF
ASFW_ANY = wintypes.DWORD(-1 & 0xFFFFFFFF)
WINDOW_WIDTH, WINDOW_HEIGHT = 900, 320
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
MONITOR_DEFAULTTONULL = 0


class COORD(ctypes.Structure):
    _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", wintypes.SHORT), ("Top", wintypes.SHORT),
                ("Right", wintypes.SHORT), ("Bottom", wintypes.SHORT)]


class CONSOLE_FONT_INFOEX(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.ULONG), ("nFont", wintypes.DWORD), ("dwFontSize", COORD),
                ("FontFamily", wintypes.UINT), ("FontWeight", wintypes.UINT),
                ("FaceName", wintypes.WCHAR * 32)]


class CONSOLE_SCREEN_BUFFER_INFOEX(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.ULONG), ("dwSize", COORD), ("dwCursorPosition", COORD),
                ("wAttributes", wintypes.WORD), ("srWindow", SMALL_RECT),
                ("dwMaximumWindowSize", COORD), ("wPopupAttributes", wintypes.WORD),
                ("bFullscreenSupported", wintypes.BOOL), ("ColorTable", wintypes.DWORD * 16)]


def _hwnd():
    return kernel32.GetConsoleWindow()


def _stdout():
    return kernel32.GetStdHandle(STD_OUTPUT_HANDLE)


def has_own_console_window() -> bool:
    """True si la consola es una ventana conhost propia (bajo Windows Terminal no lo es)."""
    hwnd = _hwnd()
    if not hwnd:
        return False
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, 64)
    return name.value == "ConsoleWindowClass"


def relaunch_in_conhost(argv: list[str]) -> None:
    conhost = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "conhost.exe"
    # Sin esto, un .exe --onefile relanzado reutiliza la carpeta temporal del original,
    # que se borra cuando este termina.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    flags = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        # Que no muera con la pestaña de Windows Terminal desde la que se lanzó.
        subprocess.Popen([str(conhost), *argv], env=env, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB)
    except OSError:
        subprocess.Popen([str(conhost), *argv], env=env, creationflags=flags)


def enable_vt() -> None:
    """Sin esto conhost no interpreta ANSI y click.clear() pinta ``←[2J``."""
    mode = wintypes.DWORD()
    if kernel32.GetConsoleMode(_stdout(), ctypes.byref(mode)):
        kernel32.SetConsoleMode(_stdout(), mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING)


def apply_font(face: str, px: int) -> str:
    """Aplica la fuente y devuelve la que la consola ha acabado usando."""
    font = CONSOLE_FONT_INFOEX()
    font.cbSize = ctypes.sizeof(font)
    font.dwFontSize = COORD(0, px)
    font.FontFamily = 54  # FF_MODERN | TMPF_TRUETYPE
    font.FontWeight = 400
    font.FaceName = face[:31]
    kernel32.SetCurrentConsoleFontEx(_stdout(), False, ctypes.byref(font))

    applied = CONSOLE_FONT_INFOEX()
    applied.cbSize = ctypes.sizeof(applied)
    kernel32.GetCurrentConsoleFontEx(_stdout(), False, ctypes.byref(applied))
    return applied.FaceName


def apply_palette(colors: list[str]) -> None:
    info = CONSOLE_SCREEN_BUFFER_INFOEX()
    info.cbSize = ctypes.sizeof(info)
    kernel32.GetConsoleScreenBufferInfoEx(_stdout(), ctypes.byref(info))
    for i, color in enumerate(colors[:16]):
        r, g, b = (int(color[j:j + 2], 16) for j in (1, 3, 5))
        info.ColorTable[i] = r | (g << 8) | (b << 16)
    info.wAttributes = 0x07
    info.wPopupAttributes = 0x78
    # Defecto conocido: SetConsoleScreenBufferInfoEx encoge la ventana una celda.
    info.srWindow.Right += 1
    info.srWindow.Bottom += 1
    kernel32.SetConsoleScreenBufferInfoEx(_stdout(), ctypes.byref(info))


# Posición y tamaño (x, y, ancho, alto) con que se dejó la ventana al esconderla.
_saved_rect: tuple[int, int, int, int] | None = None


def get_saved_rect() -> tuple[int, int, int, int] | None:
    return _saved_rect


def set_saved_rect(rect: tuple[int, int, int, int] | None) -> None:
    global _saved_rect
    _saved_rect = tuple(rect) if rect else None


def _current_rect() -> tuple[int, int, int, int] | None:
    hwnd = _hwnd()
    if user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        return None
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _rect_on_some_monitor(rect: tuple[int, int, int, int]) -> bool:
    x, y, w, h = rect
    r = wintypes.RECT(x, y, x + w, y + h)
    return bool(user32.MonitorFromRect(ctypes.byref(r), MONITOR_DEFAULTTONULL))


def show_window() -> None:
    hwnd = _hwnd()
    # Si arrancó minimizada (acceso directo de Inicio), SW_SHOW la dejaría minimizada.
    user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)
    if _saved_rect and _rect_on_some_monitor(_saved_rect):
        x, y, w, h = _saved_rect
    else:
        screen_w, screen_h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        x, y, w, h = (screen_w - WINDOW_WIDTH) // 2, screen_h // 5, WINDOW_WIDTH, WINDOW_HEIGHT
    user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, SWP_SHOWWINDOW)
    user32.SetForegroundWindow(hwnd)


def hide_window() -> None:
    rect = _current_rect()
    if rect:
        set_saved_rect(rect)
    user32.ShowWindow(_hwnd(), SW_HIDE)


def current_font_size() -> int:
    font = CONSOLE_FONT_INFOEX()
    font.cbSize = ctypes.sizeof(font)
    kernel32.GetCurrentConsoleFontEx(_stdout(), False, ctypes.byref(font))
    return font.dwFontSize.Y


def is_window_visible() -> bool:
    return bool(user32.IsWindowVisible(_hwnd()))


class HotkeyListener:
    """Registra un atajo global en un hilo propio y llama a ``on_hotkey`` desde él.

    Ese hilo es el que recibe ``WM_HOTKEY`` y por eso Windows le deja traer la
    ventana al frente con ``SetForegroundWindow``.
    """

    def __init__(self, mods: int, vk: int, on_hotkey: Callable[[], None]):
        self.mods, self.vk, self.on_hotkey = mods, vk, on_hotkey

    def start(self) -> bool:
        ready = threading.Event()
        result: list[bool] = []

        def run() -> None:
            ok = bool(user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk))
            result.append(ok)
            ready.set()
            if not ok:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.on_hotkey()

        threading.Thread(target=run, daemon=True, name="hotkey").start()
        ready.wait()
        return result[0]


class InstanceGuard:
    """Instancia única por sesión de usuario, con aviso a la primera instancia."""

    def __init__(self, name: str = "mini-launcher-resident"):
        self._mutex_name = f"Local\\{name}"
        self._event_name = f"Local\\{name}-show"
        self._mutex = None

    def is_first(self) -> bool:
        self._mutex = kernel32.CreateMutexW(None, False, self._mutex_name)
        return ctypes.get_last_error() != ERROR_ALREADY_EXISTS

    def notify_first(self) -> None:
        # Quien acaba de lanzarnos tiene el foco: lo cedemos para que la primera
        # instancia pueda traer su ventana al frente.
        user32.AllowSetForegroundWindow(ASFW_ANY)
        handle = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, self._event_name)
        if handle:
            kernel32.SetEvent(handle)
            kernel32.CloseHandle(handle)

    def on_notify(self, callback: Callable[[], None]) -> None:
        event = kernel32.CreateEventW(None, False, False, self._event_name)

        def run() -> None:
            while kernel32.WaitForSingleObject(event, INFINITE) == 0:
                callback()

        threading.Thread(target=run, daemon=True, name="instance-notify").start()


def startup_folder() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def create_shortcut(lnk: Path, target: str, arguments: str) -> None:
    """Crea un ``.lnk`` (ventana minimizada) con WScript.Shell desde PowerShell."""
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:ML_LNK); "
        "$s.TargetPath = $env:ML_TARGET; $s.Arguments = $env:ML_ARGS; "
        "$s.WindowStyle = 7; $s.Save()"
    )
    env = {**os.environ, "ML_LNK": str(lnk), "ML_TARGET": target, "ML_ARGS": arguments}
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                   env=env, check=True, capture_output=True)
