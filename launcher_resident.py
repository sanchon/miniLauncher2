"""Modo residente (Windows): ventana de consola que se muestra con un atajo global.

Aquí vive la lógica que no depende del sistema operativo (atajo, paletas, decisión de
esconder la ventana y el bucle). Las llamadas Win32 están en ``launcher_win32``, que el
bucle recibe como parámetro ``win`` para poder probarlo con un doble.
"""
import io
import json
import os
import re
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
from prompt_toolkit.styles import Style

import launcher

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
_MODIFIERS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "shift": MOD_SHIFT, "win": MOD_WIN}
_NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09}

DEFAULT_THEME = "catppuccin-macchiato"
# Orden de la tabla de colores de conhost: 0 = fondo, 7 = texto por defecto.
THEMES: dict[str, list[str]] = {
    "catppuccin-macchiato": [
        "#24273A", "#8AADF4", "#A6DA95", "#8BD5CA", "#ED8796", "#F5BDE6", "#EED49F", "#CAD3F5",
        "#5B6078", "#8AADF4", "#A6DA95", "#8BD5CA", "#ED8796", "#F5BDE6", "#EED49F", "#A5ADCB",
    ],
}

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

RESIDENT_HELP = (
    "Modo residente:\n"
    "  Esc / q / exit       esconde la ventana\n"
    "  reload               vuelve a leer el INI\n"
    "  quit-resident        termina el proceso residente\n"
)


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Convierte ``"alt+space"`` en ``(modificadores, código de tecla virtual)``."""
    mods = 0
    key: int | None = None
    tokens = [t.strip().lower() for t in spec.split("+")]
    for token in tokens:
        if token in _MODIFIERS:
            mods |= _MODIFIERS[token]
            continue
        if key is not None:
            raise ValueError(f"Atajo inválido: '{spec}' (más de una tecla).")
        if token in _NAMED_KEYS:
            key = _NAMED_KEYS[token]
        elif len(token) == 1 and token.isascii() and token.isalnum():
            key = ord(token.upper())
        elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", token):
            key = 0x70 + int(token[1:]) - 1
        else:
            raise ValueError(f"Atajo inválido: '{spec}' (tecla desconocida '{token}').")
    if key is None:
        raise ValueError(f"Atajo inválido: '{spec}' (falta la tecla).")
    return mods, key


def resolve_palette(theme: str, palette: str) -> tuple[list[str], list[str]]:
    """Devuelve los 16 colores a aplicar y los avisos para el usuario."""
    warnings: list[str] = []
    if palette.strip():
        colors = [c.strip() for c in palette.split(",") if c.strip()]
        if len(colors) == 16 and all(_HEX_COLOR.match(c) for c in colors):
            return [c.upper() for c in colors], warnings
        warnings.append("palette debe tener 16 colores #RRGGBB separados por comas; se usa el tema.")
    if theme not in THEMES:
        warnings.append(f"Tema desconocido '{theme}'; se usa '{DEFAULT_THEME}'.")
        theme = DEFAULT_THEME
    return list(THEMES[theme]), warnings


def palette_style(colors: list[str]) -> Style:
    """Estilo de prompt_toolkit para que menú de completado y barra casen con la paleta."""
    return Style.from_dict({
        "completion-menu": f"bg:{colors[8]} {colors[7]}",
        "completion-menu.completion.current": f"bg:{colors[1]} {colors[0]}",
        "bottom-toolbar": f"noreverse bg:{colors[8]} {colors[7]}",
    })


def hides_after_success(cmd_info: dict) -> bool:
    """¿Se esconde la ventana cuando el comando termina bien?"""
    keep_open = cmd_info.get("keep_open")
    if keep_open is not None:
        return not keep_open
    mode = cmd_info.get("mode", "shell")
    if mode in ("browser", "open"):
        return True
    return mode == "exec" and bool(cmd_info.get("detach"))


_HIDE_WORDS = {"q", "exit", "quit"}
_INTERNAL_WORDS = _HIDE_WORDS | {"quit-resident", "reload", "list", "help", "?", "clear"}


def handle_line(cfg: dict, line: str) -> tuple[str, str]:
    """Procesa una línea del prompt residente: ``(acción, texto)``.

    Acciones: ``hide``, ``show`` (dejar visible el texto), ``quit`` y ``reload``.
    No limpia la pantalla: la salida de los subprocesos va directa a la consola.
    """
    stripped = line.strip()
    if stripped in _HIDE_WORDS:
        return "hide", ""
    if stripped == "quit-resident":
        return "quit", ""
    if stripped == "reload":
        return "reload", ""

    parts = launcher.split_cli_line(stripped) if stripped else []
    if parts and parts[0] not in _INTERNAL_WORDS and parts[0] in cfg["commands"]:
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = launcher.run_command(cfg, parts[0], parts[1:])
        if code != 0:
            return "show", buf.getvalue()
        if hides_after_success(cfg["commands"][parts[0]]):
            return "hide", ""
        return "show", ""

    _, text = launcher.run_interactive_line(cfg, stripped)
    if stripped in {"help", "?"}:
        text += RESIDENT_HELP
    return "show", text


STATE_FILE = launcher._APP_DIR / ".resident_state.json"


def load_window_state(path: Path, ini_font_size: int) -> tuple[tuple[int, int, int, int] | None, int]:
    """``(rectángulo, tamaño de letra)`` guardados. Si el ``font_size`` del INI ha
    cambiado desde que se guardó, manda el del INI."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, ini_font_size
    rect = data.get("rect")
    if not (isinstance(rect, list) and len(rect) == 4 and all(isinstance(v, int) for v in rect)):
        rect = None
    font_size = data.get("font_size")
    if data.get("ini_font_size") != ini_font_size or not isinstance(font_size, int):
        font_size = ini_font_size
    return (tuple(rect) if rect else None), font_size


def save_window_state(path: Path, rect: tuple[int, int, int, int] | None, font_size: int, ini_font_size: int) -> None:
    previous, _ = load_window_state(path, ini_font_size)
    rect = rect or previous
    data = {"rect": list(rect) if rect else None, "font_size": font_size, "ini_font_size": ini_font_size}
    try:
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _reset_line(session) -> None:
    """Vacía la línea del prompt; se llama desde el hilo del atajo."""
    app = session.app
    loop = getattr(app, "loop", None)
    if loop is not None and loop.is_running():
        loop.call_soon_threadsafe(app.current_buffer.reset)
    else:
        app.current_buffer.reset()


def _reload(state: dict, config_path: Path, session) -> str:
    try:
        new_cfg = launcher.load_config(config_path)
    except (FileNotFoundError, ValueError) as exc:
        return f"No se pudo recargar: {exc}\n"
    look_changed = new_cfg["resident"] != state["cfg"]["resident"]
    state["cfg"] = new_cfg
    session.completer = launcher.LauncherCompleter(new_cfg)
    text = f"Recargado: {len(new_cfg['commands'])} comandos.\n"
    if look_changed:
        text += "Reinicia para aplicar cambios de atajo, fuente o tema.\n"
    return text


def run_resident(cfg: dict, config_path: Path, win, session_factory=PromptSession,
                 state_path: Path | None = None) -> int:
    """Bucle del modo residente. ``win`` es ``launcher_win32`` o un doble con sus nombres."""
    settings = cfg["resident"]
    state_path = state_path or STATE_FILE
    saved_rect, font_size = load_window_state(state_path, settings["font_size"])
    win.set_saved_rect(saved_rect)
    win.enable_vt()
    colors, warnings = resolve_palette(settings["theme"], settings["palette"])
    win.apply_palette(colors)
    applied = win.apply_font(settings["font"], font_size)
    if applied.lower() != settings["font"].lower():
        warnings.append(
            f"La fuente '{settings['font']}' no está disponible (conhost usa '{applied}'). "
            "Usa el nombre corto, p. ej. 'CaskaydiaCove NFM'."
        )

    state: dict = {"cfg": cfg, "busy": False, "session": None}

    def hide() -> None:
        """Esconde y recuerda posición, tamaño y letra para la próxima vez."""
        win.hide_window()
        save_window_state(state_path, win.get_saved_rect(), win.current_font_size(), settings["font_size"])

    def on_hotkey() -> None:
        if state["busy"]:
            return
        if win.is_window_visible():
            hide()
            if state["session"] is not None:
                _reset_line(state["session"])
        else:
            win.show_window()

    try:
        mods, vk = parse_hotkey(settings["hotkey"])
        registered = win.HotkeyListener(mods, vk, on_hotkey).start()
        reason = "¿lo usa otro programa (p. ej. Executor)?"
    except ValueError as exc:
        registered, reason = False, str(exc)
    if not registered:
        win.show_window()
        print(f"No se pudo registrar el atajo {settings['hotkey']}: {reason}")
        input("Pulsa Enter para salir.")
        return 1

    bindings = KeyBindings()

    @bindings.add("escape", eager=True)
    @bindings.add("c-c")
    def _(event) -> None:
        event.app.current_buffer.reset()
        hide()

    session = session_factory(
        completer=launcher.LauncherCompleter(cfg),
        history=FileHistory(str(launcher.DEFAULT_HISTORY)),
        bottom_toolbar=lambda: launcher._make_positional_toolbar(state["cfg"])(),
        key_bindings=merge_key_bindings([launcher.accept_with_unique_completion_bindings(), bindings]),
        style=palette_style(colors),
    )
    state["session"] = session

    launcher.click.clear()
    if warnings:
        win.show_window()
        print("\n".join(warnings))
    else:
        win.hide_window()
        win.set_saved_rect(saved_rect)  # la posición inicial de conhost no cuenta

    while True:
        try:
            line = session.prompt("l> ")
        except KeyboardInterrupt:
            continue
        except EOFError:
            return 0
        launcher.click.clear()
        state["busy"] = True
        try:
            action, text = handle_line(state["cfg"], line)
        finally:
            state["busy"] = False
        if action == "quit":
            hide()
            return 0
        if action == "hide":
            hide()
            continue
        if action == "reload":
            text = _reload(state, config_path, session)
        if text:
            print(text, end="" if text.endswith("\n") else "\n")


def start_resident(cfg: dict, config_path: Path, argv: list[str], win) -> int:
    """Punto de entrada de ``--resident``: conhost propio, instancia única y bucle."""
    if not win.has_own_console_window():
        # Bajo Windows Terminal no hay ventana que esconder: nos relanzamos en conhost.
        win.relaunch_in_conhost(argv)
        return 0
    guard = win.InstanceGuard()
    if not guard.is_first():
        guard.notify_first()
        return 0
    guard.on_notify(win.show_window)
    return run_resident(cfg, config_path, win)


AUTOSTART_LNK = "mini-launcher.lnk"


def autostart_command(executable: Path, script: Path | None, config: Path, default_config: Path) -> tuple[str, str]:
    """``(destino, argumentos)`` del acceso directo de Inicio."""
    conhost = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "conhost.exe"
    parts = [f'"{executable}"']
    if script is not None:
        parts.append(f'"{script}"')
    parts.append("--resident")
    if config.resolve() != default_config.resolve():
        parts.append(f'--config "{config.resolve()}"')
    return str(conhost), " ".join(parts)


def install_autostart(win, executable: Path, script: Path | None, config: Path, default_config: Path) -> int:
    lnk = win.startup_folder() / AUTOSTART_LNK
    target, arguments = autostart_command(executable, script, config, default_config)
    win.create_shortcut(lnk, target, arguments)
    print(f"Arranque automático instalado: {lnk}")
    return 0


def uninstall_autostart(win) -> int:
    lnk = win.startup_folder() / AUTOSTART_LNK
    if not lnk.exists():
        print(f"No había arranque automático instalado ({lnk}).")
        return 0
    lnk.unlink()
    print(f"Arranque automático eliminado: {lnk}")
    return 0
