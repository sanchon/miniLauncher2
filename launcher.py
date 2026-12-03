#!/usr/bin/env python3
import configparser
import io
import itertools
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import unicodedata
import webbrowser
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from urllib.parse import quote_plus

import click
from prompt_toolkit import PromptSession
from prompt_toolkit.application import get_app
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, PathCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.enums import DEFAULT_BUFFER
from prompt_toolkit.filters import has_focus
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings


def application_directory() -> Path:
    """Carpeta de instalación portátil: junto al ejecutable (PyInstaller) o al proyecto (desarrollo)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


_APP_DIR = application_directory()
DEFAULT_CONFIG = _APP_DIR / "commands.ini"
DEFAULT_HISTORY = _APP_DIR / ".launcher_history"


def ensure_bundled_files_beside_executable() -> None:
    """Si es binario empaquetado, copia recursos desde el bundle a la carpeta del .exe si faltan."""
    if not getattr(sys, "frozen", False):
        return
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return
    src_root = Path(meipass)
    dst_root = application_directory()
    for name in ("commands.ini", "launcher-completion.bash", "launcher-completion.ps1", "launcher-completion.zsh"):
        src = src_root / name
        dst = dst_root / name
        if src.exists() and not dst.exists():
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass
ALLOWED_MODES = {"shell", "open", "browser", "exec"}
RESERVED_CONFIG_SECTIONS = frozenset({"mini-launcher"})
# Valores por defecto del modo residente (claves de [mini-launcher]).
RESIDENT_DEFAULTS = {
    "hotkey": "alt+space",
    "font": "CaskaydiaCove NFM",
    "font_size": 22,
    "theme": "catppuccin-macchiato",
    "palette": "",
}

_BANNER = """\
╔═════════════════════════════════════════╗
║  ╔╦╗╦╔╗╔╦  ╦  ╔═╗╦ ╦╔╗╔╔═╗╦ ╦╔═╗╦═╗     ║
║  ║║║║║║║║  ║  ╠═╣║ ║║║║║  ╠═╣╠═ ╠╦╝     ║
║  ╩ ╩╩╝╚╝╩  ╩═╝╩ ╩╚═╝╝╚╝╚═╝╩ ╩╚═╝╩╚═     ║
║      ⚡  help · list · q · exit  ⚡     ║
╚═════════════════════════════════════════╝"""


def split_cli_line(line: str) -> list[str]:
    """Parte una línea tipo shell para el modo interactivo y el autocompletado.

    En Windows, ``posix=False`` evita que ``\\`` en rutas (p.ej. ``C:\\Users\\...``)
    se interpreten como escapes POSIX (``\\U``, ``\\t``, etc.), que corrompen la ruta.
    """
    if not line.strip():
        return []
    posix = os.name != "nt"
    try:
        return shlex.split(line, posix=posix)
    except ValueError:
        return line.split()


def strip_outer_shell_quotes(args: list[str]) -> list[str]:
    """Quita una capa de comillas que envuelve un argumento entero.

    En Windows, ``shlex.split(..., posix=False)`` conserva ``"`` y ``'`` dentro
    del token; hace falta para no romper rutas con ``\\``. Si el usuario agrupa
    un argumento con comillas en ``commands.ini`` (p. ej. ``-c ":e {fichero}"``),
    sin esto Neovim recibiría las comillas como parte del comando ``-c``.
    """
    out: list[str] = []
    for a in args:
        if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'":
            out.append(a[1:-1])
        else:
            out.append(a)
    return out


def run_exec_detached(argv: list[str]) -> int:
    """Arranca ``argv`` sin bloquear; el hilo demonio hace ``wait()`` al terminar el hijo."""
    kwargs: dict = {
        "shell": False,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **kwargs)
    except OSError as exc:
        print(f"No se pudo ejecutar el proceso: {exc}", file=sys.stderr)
        return 1
    threading.Thread(target=proc.wait, daemon=True).start()
    return 0


BASHRC_BLOCK_START = "# <<< miniLauncher2 bash completion >>>"
BASHRC_BLOCK_END = "# <<< end miniLauncher2 bash completion >>>"

ZSHRC_BLOCK_START = "# <<< miniLauncher2 zsh completion >>>"
ZSHRC_BLOCK_END = "# <<< end miniLauncher2 zsh completion >>>"

POWERSHELL_BLOCK_START = "# <<< miniLauncher2 PowerShell completion >>>"
POWERSHELL_BLOCK_END = "# <<< end miniLauncher2 PowerShell completion >>>"


def path_for_bash(path: Path) -> str:
    """Ruta absoluta usable en Git Bash / MSYS (Windows: C:\\foo -> /c/foo)."""
    p = path.resolve()
    if sys.platform == "win32":
        s = str(p)
        if len(s) >= 2 and s[1] == ":":
            drive = s[0].lower()
            rest = s[2:].replace("\\", "/")
            return f"/{drive}{rest}"
    return str(p).replace("\\", "/")


def bashrc_block_content(app_dir: Path) -> str:
    """Bloque ~/.bashrc: alias ``l`` y ``source`` del script de Tab (misma carpeta que el launcher)."""
    app_dir = app_dir.resolve()
    completion_bash = app_dir / "launcher-completion.bash"
    cb = path_for_bash(completion_bash)
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        launcher_q = path_for_bash(exe)
        alias_line = f'alias mini-launcher=\'"{launcher_q}"\''
    else:
        py = path_for_bash(Path(sys.executable).resolve())
        launcher_py = (app_dir / "launcher.py").resolve()
        lp = path_for_bash(launcher_py)
        alias_line = f"alias mini-launcher='{py} \"{lp}\"'"
    lines = [
        BASHRC_BLOCK_START,
        f'export MINILAUNCHER_HOME="{path_for_bash(app_dir)}"',
        alias_line,
        f'if [ -f "{cb}" ]; then',
        f'  source "{cb}"',
        "fi",
        BASHRC_BLOCK_END,
    ]
    return "\n".join(lines) + "\n"


def install_bashrc(bashrc_path: Path) -> int:
    bashrc_path = bashrc_path.expanduser()
    block = bashrc_block_content(application_directory())
    existing = ""
    if bashrc_path.exists():
        existing = bashrc_path.read_text(encoding="utf-8")
    if BASHRC_BLOCK_START in existing:
        click.echo(f"Ya estaba registrado en: {bashrc_path}")
        return 0
    if existing and not existing.endswith("\n"):
        existing += "\n"
    bashrc_path.parent.mkdir(parents=True, exist_ok=True)
    bashrc_path.write_text(existing + block, encoding="utf-8")
    click.echo(f"Autocompletado Bash registrado en: {bashrc_path}")
    click.echo("Ejecuta: source ~/.bashrc   (o abre una nueva terminal Git Bash)")
    return 0


def uninstall_bashrc(bashrc_path: Path) -> int:
    bashrc_path = bashrc_path.expanduser()
    if not bashrc_path.exists():
        click.echo(f"No existe: {bashrc_path}", err=True)
        return 1
    text = bashrc_path.read_text(encoding="utf-8")
    if BASHRC_BLOCK_START not in text:
        click.echo(f"No hay bloque miniLauncher2 en: {bashrc_path}", err=True)
        return 1
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    skip = False
    for line in lines:
        if BASHRC_BLOCK_START in line:
            skip = True
            continue
        if skip and BASHRC_BLOCK_END in line:
            skip = False
            continue
        if not skip:
            out.append(line)
    bashrc_path.write_text("".join(out), encoding="utf-8")
    click.echo(f"Bloque miniLauncher2 eliminado de: {bashrc_path}")
    return 0


def zshrc_block_content(app_dir: Path) -> str:
    """Bloque ~/.zshrc: alias ``l``, compinit guard y ``source`` del script de Tab."""
    app_dir = app_dir.resolve()
    completion_zsh = app_dir / "launcher-completion.zsh"
    cz = path_for_bash(completion_zsh)
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        launcher_q = path_for_bash(exe)
        alias_line = f'alias mini-launcher=\'"{launcher_q}"\''
    else:
        py = path_for_bash(Path(sys.executable).resolve())
        launcher_py = (app_dir / "launcher.py").resolve()
        lp = path_for_bash(launcher_py)
        alias_line = f"alias mini-launcher='{py} \"{lp}\"'"
    lines = [
        ZSHRC_BLOCK_START,
        f'export MINILAUNCHER_HOME="{path_for_bash(app_dir)}"',
        alias_line,
        f'if [ -f "{cz}" ]; then',
        "  (( ${+functions[compdef]} )) || { autoload -Uz compinit && compinit }",
        f'  source "{cz}"',
        "fi",
        ZSHRC_BLOCK_END,
    ]
    return "\n".join(lines) + "\n"


def install_zshrc(zshrc_path: Path) -> int:
    zshrc_path = zshrc_path.expanduser()
    block = zshrc_block_content(application_directory())
    existing = ""
    if zshrc_path.exists():
        existing = zshrc_path.read_text(encoding="utf-8")
    if ZSHRC_BLOCK_START in existing:
        click.echo(f"Ya estaba registrado en: {zshrc_path}")
        return 0
    if existing and not existing.endswith("\n"):
        existing += "\n"
    zshrc_path.parent.mkdir(parents=True, exist_ok=True)
    zshrc_path.write_text(existing + block, encoding="utf-8")
    click.echo(f"Autocompletado Zsh registrado en: {zshrc_path}")
    click.echo("Ejecuta: source ~/.zshrc   (o abre una nueva terminal Zsh)")
    return 0


def uninstall_zshrc(zshrc_path: Path) -> int:
    zshrc_path = zshrc_path.expanduser()
    if not zshrc_path.exists():
        click.echo(f"No existe: {zshrc_path}", err=True)
        return 1
    text = zshrc_path.read_text(encoding="utf-8")
    if ZSHRC_BLOCK_START not in text:
        click.echo(f"No hay bloque miniLauncher2 en: {zshrc_path}", err=True)
        return 1
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    skip = False
    for line in lines:
        if ZSHRC_BLOCK_START in line:
            skip = True
            continue
        if skip and ZSHRC_BLOCK_END in line:
            skip = False
            continue
        if not skip:
            out.append(line)
    zshrc_path.write_text("".join(out), encoding="utf-8")
    click.echo(f"Bloque miniLauncher2 eliminado de: {zshrc_path}")
    return 0


def default_powershell_profile_path() -> Path:
    """Ruta tipica del perfil de PowerShell 6+ (Windows)."""
    return Path.home() / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"


def ps_single_quoted(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def powershell_profile_block_content(app_dir: Path) -> str:
    app_dir = app_dir.resolve()
    lines = [
        POWERSHELL_BLOCK_START,
        f"$MiniLauncherHome = {ps_single_quoted(str(app_dir))}",
    ]
    if getattr(sys, "frozen", False):
        exe = str(Path(sys.executable).resolve())
        lines += [
            f"$MiniLauncherExe = {ps_single_quoted(exe)}",
            "$MiniLauncherCompletionBlock = {",
            "    param(",
            "        [string]$wordToComplete,",
            "        [System.Management.Automation.Language.Ast]$commandAst,",
            "        [int]$cursorPosition",
            "    )",
            "    $line = $commandAst.Extent.Text",
            "    if ($null -eq $line) { return }",
            "    $env:COMP_LINE = $line",
            "    $env:COMP_POINT = [string]$cursorPosition",
            "    & $MiniLauncherExe --complete 2>$null | ForEach-Object { $_ }",
            "}.GetNewClosure()",
        ]
    else:
        py = ps_single_quoted(str(Path(sys.executable).resolve()))
        launcher_py = ps_single_quoted(str((app_dir / "launcher.py").resolve()))
        lines += [
            f"$MiniLauncherPython = {py}",
            f"$MiniLauncherScript = {launcher_py}",
            "$MiniLauncherCompletionBlock = {",
            "    param(",
            "        [string]$wordToComplete,",
            "        [System.Management.Automation.Language.Ast]$commandAst,",
            "        [int]$cursorPosition",
            "    )",
            "    $line = $commandAst.Extent.Text",
            "    if ($null -eq $line) { return }",
            "    $env:COMP_LINE = $line",
            "    $env:COMP_POINT = [string]$cursorPosition",
            "    & $MiniLauncherPython $MiniLauncherScript --complete 2>$null | ForEach-Object { $_ }",
            "}.GetNewClosure()",
        ]
    lines += [
        "Register-ArgumentCompleter -Native -CommandName 'mini-launcher' -ScriptBlock $MiniLauncherCompletionBlock",
        "Register-ArgumentCompleter -Native -CommandName 'l' -ScriptBlock $MiniLauncherCompletionBlock",
        POWERSHELL_BLOCK_END,
    ]
    return "\n".join(lines) + "\n"


def install_powershell_profile(profile_path: Path) -> int:
    profile_path = profile_path.expanduser()
    block = powershell_profile_block_content(application_directory())
    existing = ""
    if profile_path.exists():
        existing = profile_path.read_text(encoding="utf-8")
    if POWERSHELL_BLOCK_START in existing:
        click.echo(f"Ya estaba registrado en: {profile_path}")
        return 0
    if existing and not existing.endswith("\n"):
        existing += "\n"
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(existing + block, encoding="utf-8")
    click.echo(f"Autocompletado PowerShell registrado en: {profile_path}")
    click.echo("Cierra y abre PowerShell o ejecuta: . $PROFILE")
    return 0


def uninstall_powershell_profile(profile_path: Path) -> int:
    profile_path = profile_path.expanduser()
    if not profile_path.exists():
        click.echo(f"No existe: {profile_path}", err=True)
        return 1
    text = profile_path.read_text(encoding="utf-8")
    if POWERSHELL_BLOCK_START not in text:
        click.echo(f"No hay bloque miniLauncher2 en: {profile_path}", err=True)
        return 1
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    skip = False
    for line in lines:
        if POWERSHELL_BLOCK_START in line:
            skip = True
            continue
        if skip and POWERSHELL_BLOCK_END in line:
            skip = False
            continue
        if not skip:
            out.append(line)
    profile_path.write_text("".join(out), encoding="utf-8")
    click.echo(f"Bloque miniLauncher2 eliminado de: {profile_path}")
    return 0


def slugify_shortcut_name(stem: str) -> str:
    """Convierte el nombre de un acceso directo en un identificador invocable.

    "Google Chrome" -> "google-chrome" ; "SOAP UI 2020" -> "soap-ui-2020".
    Quita acentos, pasa a minúsculas y colapsa cualquier separador en '-'.
    """
    ascii_stem = (
        unicodedata.normalize("NFKD", stem)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_stem.lower())
    return re.sub(r"-{2,}", "-", slug).strip("-")


SHORTCUT_EXTENSIONS = (".lnk", ".cmd", ".bat")


def index_shortcut_commands(shortcuts_dirs: list[str], windows: bool | None = None) -> dict[str, dict]:
    """Indexa los accesos directos y scripts (``.lnk``, ``.cmd``, ``.bat``) de cada carpeta
    como comandos ``mode=open``.

    Solo tiene efecto en Windows: ``os.startfile`` los lanza exactamente como un
    doble clic (un ``.lnk`` resuelve destino, argumentos y directorio de trabajo;
    un script abre su propia consola). En otros sistemas devuelve un diccionario vacío.
    """
    commands: dict[str, dict] = {}
    if not (os.name == "nt" if windows is None else windows):
        return commands
    used: set[str] = set()
    for raw_dir in shortcuts_dirs:
        spec = raw_dir.strip()
        if not spec:
            continue
        base = Path(os.path.expanduser(os.path.expandvars(spec)))
        if not base.is_dir():
            continue
        entries = [p for p in base.iterdir() if p.is_file() and p.suffix.lower() in SHORTCUT_EXTENSIONS]
        for lnk in sorted(entries, key=lambda p: p.name.lower()):
            slug = slugify_shortcut_name(lnk.stem)
            if not slug:
                continue
            name = slug
            n = 2
            while name in used:
                name = f"{slug}-{n}"
                n += 1
            used.add(name)
            commands[name] = {
                "template": str(lnk.resolve()),
                "description": (
                    f"Acceso directo: {lnk.stem}" if lnk.suffix.lower() == ".lnk" else f"Script: {lnk.name}"
                ),
                "param_order": [],
                "mode": "open",
                "params": {},
                "executable": "",
                "arguments": "",
                "detach": False,
                "keep_open": None,
                "shortcut": True,
            }
    return commands


def load_config(config_path: Path) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(f"No existe el archivo de configuración: {config_path}")
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(config_path, encoding="utf-8")

    if not parser.sections():
        raise ValueError("La configuración INI debe tener al menos una sección de comando.")

    defaults = {"browser_executable": "", "browser_arguments": ""}
    resident = dict(RESIDENT_DEFAULTS)
    shortcuts_dirs: list[str] = []
    if parser.has_section("mini-launcher"):
        ml = parser["mini-launcher"]
        defaults["browser_executable"] = ml.get("browser_executable", "").strip()
        defaults["browser_arguments"] = ml.get("browser_arguments", "").strip()
        raw_dirs = ml.get("shortcuts_dir", "")
        shortcuts_dirs = [x.strip() for x in re.split(r"[\n,]", raw_dirs) if x.strip()]
        for key in ("hotkey", "font", "theme", "palette"):
            resident[key] = ml.get(key, resident[key]).strip() or resident[key]
        raw_size = ml.get("font_size", "").strip()
        if raw_size:
            try:
                resident["font_size"] = int(raw_size)
            except ValueError:
                raise ValueError(
                    f"[mini-launcher] font_size debe ser un número entero de píxeles: '{raw_size}'."
                ) from None

    commands: dict[str, dict] = {}
    for cmd_name in parser.sections():
        if cmd_name in RESERVED_CONFIG_SECTIONS:
            continue
        sec = parser[cmd_name]

        required = {
            x.strip()
            for x in sec.get("required", "").split(",")
            if x.strip()
        }
        params_list = [
            x.strip()
            for x in sec.get("params", "").split(",")
            if x.strip()
        ]

        choices_map: dict[str, list[str]] = {}
        path_map: dict[str, bool] = {}
        for key, raw_val in sec.items():
            if key.endswith(".choices"):
                param_name = key[: -len(".choices")].strip()
                values = [x.strip() for x in raw_val.split(",") if x.strip()]
                choices_map[param_name] = values
            elif key.endswith(".path"):
                param_name = key[: -len(".path")].strip()
                path_map[param_name] = raw_val.strip().lower() in ("1", "true", "yes", "on")

        all_params = set(params_list) | required | set(choices_map.keys()) | set(path_map.keys())
        # Preservar el orden definido en 'params = ...' del INI; luego el resto alfabético
        param_order: list[str] = list(params_list)
        for p in sorted(all_params - set(params_list)):
            param_order.append(p)
        params: dict[str, dict] = {}
        for p in param_order:
            params[p] = {
                "required": p in required,
                "choices": choices_map.get(p, []),
                "path": path_map.get(p, False),
            }

        description = sec.get("description", "").strip()
        mode = sec.get("mode", "shell").strip().lower()
        if mode not in ALLOWED_MODES:
            raise ValueError(
                f"La sección '{cmd_name}' tiene mode inválido '{mode}'. "
                f"Usa uno de: {', '.join(sorted(ALLOWED_MODES))}."
            )

        template = sec.get("template", "").strip()
        executable_line = sec.get("executable", "").strip()
        arguments_line = sec.get("arguments", "").strip()

        detach_line = sec.get("detach", "").strip().lower()
        detach = detach_line in ("1", "true", "yes", "on")

        keep_open_line = sec.get("keep_open", "").strip().lower()
        keep_open: bool | None = None
        if keep_open_line in ("1", "true", "yes", "on"):
            keep_open = True
        elif keep_open_line in ("0", "false", "no", "off"):
            keep_open = False
        elif keep_open_line:
            raise ValueError(
                f"La sección '{cmd_name}' tiene keep_open inválido '{keep_open_line}'. Usa true o false."
            )

        if mode == "exec":
            if not executable_line:
                raise ValueError(
                    f"La sección '{cmd_name}' con mode=exec debe definir 'executable' "
                    f"(ruta al ejecutable o nombre resoluble por el sistema, p. ej. git o C:\\\\...\\\\app.exe)."
                )
        elif not template:
            raise ValueError(f"La sección '{cmd_name}' debe definir 'template'.")

        commands[cmd_name] = {
            "template": template,
            "description": description,
            "param_order": param_order,
            "mode": mode,
            "params": params,
            "executable": executable_line,
            "arguments": arguments_line,
            "detach": detach if mode == "exec" else False,
            "keep_open": keep_open,
        }

    # Indexa accesos directos de Windows (.lnk) como comandos mode=open.
    # Los comandos definidos a mano en el INI tienen prioridad ante colisiones.
    for name, cmd in index_shortcut_commands(shortcuts_dirs).items():
        commands.setdefault(name, cmd)

    if not commands:
        raise ValueError(
            "La configuración INI debe incluir al menos un comando "
            "(una sección distinta de [mini-launcher])."
        )

    return {"commands": commands, "defaults": defaults, "resident": resident}


def list_command_names(cfg: dict, include_shortcuts: bool = True) -> list[str]:
    names = cfg["commands"].keys()
    if not include_shortcuts:
        names = [n for n in names if not cfg["commands"][n].get("shortcut")]
    return sorted(names)


def list_param_names(cfg: dict, cmd_name: str) -> list[str]:
    cmd = cfg["commands"].get(cmd_name, {})
    if "param_order" in cmd:
        return list(cmd["param_order"])
    params = cmd.get("params", {})
    if not isinstance(params, dict):
        return []
    return sorted(params.keys())


def list_param_values(cfg: dict, cmd_name: str, param_name: str) -> list[str]:
    cmd = cfg["commands"].get(cmd_name, {})
    params = cmd.get("params", {})
    p = params.get(param_name, {})
    choices = p.get("choices", [])
    if not isinstance(choices, list):
        return []
    return [str(x) for x in choices]


def parse_long_options(args: list[str], valid_params: set[str]) -> tuple[dict[str, str], list[str]]:
    """Parsea `--k v`, `--k=v`. Devuelve (valores, tokens no reconocidos / posicionales)."""
    values: dict[str, str] = {}
    unknown: list[str] = []
    i = 0
    while i < len(args):
        tok = args[i]
        if not tok.startswith("--"):
            unknown.append(tok)
            i += 1
            continue
        opt = tok[2:]
        if "=" in opt:
            key, val = opt.split("=", 1)
            if key not in valid_params:
                unknown.append(tok)
            else:
                values[key] = val
            i += 1
            continue
        key = opt
        if key not in valid_params:
            unknown.append(tok)
            i += 1
            continue
        if i + 1 < len(args) and not args[i + 1].startswith("--"):
            values[key] = args[i + 1]
            i += 2
        else:
            unknown.append(tok)
            i += 1
    return values, unknown


def _parse_rest_for_completion(
    rest: list[str], param_order: list[str] | None = None
) -> tuple[dict[str, str], str | None]:
    """used params; pending = nombre de param si falta el valor (--foo al final).

    Si se pasa ``param_order``, los tokens sin ``--`` se asignan posicionalmente
    al siguiente parámetro libre en ese orden.
    """
    used: dict[str, str] = {}
    pending: str | None = None
    param_order = param_order or []
    i = 0
    while i < len(rest):
        t = rest[i]
        if not t.startswith("--"):
            # Argumento posicional: asignar al siguiente parámetro libre
            unset = [p for p in param_order if p not in used]
            if unset:
                used[unset[0]] = t
            pending = None
            i += 1
            continue
        body = t[2:]
        if "=" in body:
            k, v = body.split("=", 1)
            used[k] = v
            pending = None
            i += 1
            continue
        k = body
        if i + 1 < len(rest) and not rest[i + 1].startswith("--"):
            used[k] = rest[i + 1]
            pending = None
            i += 2
        else:
            pending = k
            i += 1
    return used, pending


def completion_candidates_from_words(cfg: dict, words: list[str], line_ends_with_space: bool) -> tuple[str, list[str]]:
    if not words:
        return "", list_command_names(cfg)

    if len(words) == 1 and not line_ends_with_space:
        current = words[0]
        return current, list_command_names(cfg)

    if len(words) == 1 and line_ends_with_space:
        cmd_name = words[0]
        params = list_param_names(cfg, cmd_name)
        return "", [f"--{p}" for p in params]

    cmd_name = words[0]
    param_names = list_param_names(cfg, cmd_name)
    pname_set = set(param_names)

    if line_ends_with_space:
        current = ""
        rest = words[1:]
    else:
        current = words[-1]
        rest = words[1:-1]

    used, pending = _parse_rest_for_completion(rest, param_names)

    has_named = any(t.startswith("--") for t in rest)

    if line_ends_with_space:
        if pending:
            vals = list_param_values(cfg, cmd_name, pending)
            if vals:
                return "", vals
            return "", []
        unused = [p for p in param_names if p not in used]
        if not has_named and unused:
            # Modo posicional: ofrecer valores del siguiente slot libre
            vals = list_param_values(cfg, cmd_name, unused[0])
            if vals:
                return "", vals
        return "", [f"--{p}" for p in unused]

    if current.startswith("--"):
        if "=" in current:
            key, partial = current[2:].split("=", 1)
            if key not in pname_set:
                return current, []
            vals = list_param_values(cfg, cmd_name, key)
            if vals:
                return current, [f"--{key}={v}" for v in vals if str(v).startswith(partial)]
            return current, []
        prefix = current[2:]
        unused = [p for p in param_names if p not in used]
        matches = [f"--{p}" for p in unused if p.startswith(prefix)]
        return current, matches

    if pending:
        vals = list_param_values(cfg, cmd_name, pending)
        if vals:
            return current, [v for v in vals if str(v).startswith(current)]
        return current, []

    if not has_named:
        # Modo posicional: completar el slot que se está escribiendo ahora
        unused = [p for p in param_names if p not in used]
        if unused:
            vals = list_param_values(cfg, cmd_name, unused[0])
            if vals:
                return current, [v for v in vals if str(v).startswith(current)]

    return current, []


def path_completion_context(cfg: dict, text_before_cursor: str) -> str | None:
    """Si el cursor completa el valor de un parametro marcado como ruta, devuelve el fragmento de ruta (puede ser '')."""
    if not text_before_cursor.strip():
        return None
    line_ends_space = text_before_cursor[-1].isspace()
    words = split_cli_line(text_before_cursor.rstrip())
    if not words:
        return None
    cmd = words[0]
    if cmd not in cfg.get("commands", {}):
        return None

    params_meta = cfg["commands"][cmd]["params"]

    def is_path(name: str) -> bool:
        p = params_meta.get(name, {})
        return bool(p.get("path"))

    param_names = list_param_names(cfg, cmd)

    if line_ends_space:
        current = ""
        rest = words[1:]
    else:
        current = words[-1]
        rest = words[1:-1]

    used, pending = _parse_rest_for_completion(rest, param_names)

    has_named = any(t.startswith("--") for t in rest)

    if line_ends_space and pending and is_path(pending):
        return ""

    if not line_ends_space and pending and is_path(pending):
        if current.startswith("--"):
            return None
        return current

    if not line_ends_space and current.startswith("--") and "=" in current:
        key, partial = current[2:].split("=", 1)
        if key in params_meta and is_path(key):
            return partial

    # Modo posicional: detectar si el slot actual es una ruta
    if not line_ends_space and not current.startswith("--") and not has_named:
        unused = [p for p in param_names if p not in used]
        if unused and is_path(unused[0]):
            return current

    if line_ends_space and not has_named:
        unused = [p for p in param_names if p not in used]
        if unused and is_path(unused[0]):
            return ""

    return None


def substitute_placeholders(template: str, values: dict[str, str]) -> str:
    """Sustituye {clave} por el valor tal cual (sin comillas); para rutas y argumentos de proceso."""
    out = template
    for key, val in values.items():
        out = out.replace("{" + key + "}", val)
    return out


def apply_template(template: str, values: dict[str, str], mode: str) -> str:
    out = template
    for key, val in values.items():
        if mode == "shell":
            repl = shlex.quote(val)
        elif mode == "browser":
            repl = quote_plus(val)
        else:
            repl = val
        out = out.replace("{" + key + "}", repl)
    return out


def run_command(cfg: dict, command_name: str, args: list[str]) -> int:
    cmd_info = cfg["commands"].get(command_name)
    if cmd_info is None:
        print(f"Comando desconocido: {command_name}", file=sys.stderr)
        return 2

    mode = str(cmd_info.get("mode", "shell")).lower()
    template = cmd_info.get("template") or ""

    params_def = cmd_info.get("params", {})
    required = [k for k, v in params_def.items() if isinstance(v, dict) and v.get("required", False)]
    valid_names = set(params_def.keys())
    param_order = cmd_info.get("param_order", sorted(valid_names))

    values, positional_unknowns = parse_long_options(args, valid_names)

    # Asignar argumentos posicionales a los slots libres en el orden del INI
    unset_params = [p for p in param_order if p not in values]
    if len(positional_unknowns) > len(unset_params):
        print(
            f"Demasiados argumentos posicionales: se esperaban como máximo "
            f"{len(unset_params)} ({', '.join(unset_params)}), "
            f"se recibieron {len(positional_unknowns)}.",
            file=sys.stderr,
        )
        return 2
    for i, val in enumerate(positional_unknowns):
        values[unset_params[i]] = val

    missing = [k for k in required if k not in values]
    if missing:
        print(f"Faltan parámetros obligatorios: {', '.join(missing)}", file=sys.stderr)
        return 2

    for p_name, p_def in params_def.items():
        if p_name not in values:
            continue
        choices = p_def.get("choices", [])
        if choices and values[p_name] not in [str(c) for c in choices]:
            print(
                f"Valor inválido para '{p_name}': {values[p_name]}. "
                f"Opciones: {', '.join(str(c) for c in choices)}",
                file=sys.stderr,
            )
            return 2

    if mode == "exec":
        exe_t = cmd_info.get("executable", "").strip()
        arg_t = cmd_info.get("arguments", "").strip()
        exe_rendered = substitute_placeholders(exe_t, values)
        arg_rendered = substitute_placeholders(arg_t, values)
        posix = os.name != "nt"
        try:
            raw_args = shlex.split(arg_rendered, posix=posix) if arg_rendered.strip() else []
            arg_list = strip_outer_shell_quotes(raw_args)
        except ValueError as exc:
            print(f"No se pudo interpretar 'arguments' (revisa comillas): {exc}", file=sys.stderr)
            return 2
        exe_final = os.path.normpath(os.path.expanduser(os.path.expandvars(exe_rendered)))
        argv = [exe_final] + arg_list
        detach = bool(cmd_info.get("detach"))
        tag = "exec, segundo plano" if detach else "exec"
        print(f"Ejecutando ({tag}): {argv}", flush=True)
        try:
            if detach:
                return run_exec_detached(argv)
            proc = subprocess.run(argv, shell=False)
            return proc.returncode
        except OSError as exc:
            print(f"No se pudo ejecutar el proceso: {exc}", file=sys.stderr)
            return 1

    if not template:
        print(f"El comando '{command_name}' no tiene 'template'.", file=sys.stderr)
        return 2

    rendered = apply_template(template, values, mode)

    if mode == "shell":
        print(f"Ejecutando (shell): {rendered}")
        proc = subprocess.run(rendered, shell=True)
        return proc.returncode

    if mode == "browser":
        defs = cfg.get("defaults") or {}
        exe_t = (cmd_info.get("executable") or "").strip() or (defs.get("browser_executable") or "").strip()
        arg_t = (cmd_info.get("arguments") or "").strip() or (defs.get("browser_arguments") or "").strip()
        if not exe_t:
            print(f"Abriendo en navegador (predeterminado del sistema): {rendered}")
            ok = webbrowser.open(rendered)
            return 0 if ok else 1
        exe_rendered = substitute_placeholders(exe_t, values)
        exe_final = os.path.normpath(os.path.expanduser(os.path.expandvars(exe_rendered)))
        merged = dict(values)
        merged["url"] = rendered
        arg_rendered = substitute_placeholders(arg_t, merged) if arg_t else ""
        posix = os.name != "nt"
        if not arg_rendered.strip():
            argv = [exe_final, rendered]
        else:
            try:
                raw_args = shlex.split(arg_rendered, posix=posix)
                arg_list = strip_outer_shell_quotes(raw_args)
            except ValueError as exc:
                print(
                    f"No se pudo interpretar 'arguments' del navegador (revisa comillas y {{url}}): {exc}",
                    file=sys.stderr,
                )
                return 2
            argv = [exe_final] + arg_list
        print(f"Abriendo en navegador: {argv}", flush=True)
        return run_exec_detached(argv)

    if mode == "open":
        path = os.path.normpath(os.path.expanduser(os.path.expandvars(rendered)))
        print(f"Abriendo recurso: {path}")
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
                return 0
            if sys.platform == "darwin":
                return subprocess.run(["open", path], check=False).returncode
            return subprocess.run(["xdg-open", path], check=False).returncode
        except OSError as exc:
            print(f"No se pudo abrir '{path}': {exc}", file=sys.stderr)
            return 1

    print(f"Modo no soportado: {mode}", file=sys.stderr)
    return 2


def complete_mode(cfg: dict) -> int:
    line = os.environ.get("COMP_LINE", "")
    point = int(os.environ.get("COMP_POINT", str(len(line))))
    line = line[:point]

    line_ends_with_space = bool(line) and line[-1].isspace()
    words = split_cli_line(line) if line.strip() else []
    current, candidates = completion_candidates_from_words(cfg, words[1:], line_ends_with_space)

    for c in candidates:
        if c.startswith(current):
            print(c)
    return 0


def run_interactive_line(cfg: dict, line: str) -> tuple[bool, str]:
    """Procesa una línea de la shell interactiva. Devuelve (continuar, texto a mostrar).

    Si ``continuar`` es False, el bucle interactivo debe terminar. ``texto`` puede ser vacío.
    """
    stripped = line.strip()
    if not stripped:
        return True, ""
    if stripped in {"exit", "quit", "q"}:
        return False, ""
    if stripped in {"help", "?"}:
        return True, (
            "Uso:\n"
            '  <comando> valor1 valor2 ...          (modo posicional, en el orden del INI)\n'
            '  <comando> --param valor ...           (modo nombrado)\n'
            '  <comando> --param="valor con espacios"\n'
            "Comandos internos: list, help, clear, q, exit, quit\n"
        )
    if stripped == "clear":
        click.clear()
        return True, ""
    if stripped == "list":
        lines_out: list[str] = []
        for c in list_command_names(cfg, include_shortcuts=False):
            desc = cfg["commands"].get(c, {}).get("description", "")
            lines_out.append(f" - {c}: {desc}" if desc else f" - {c}")
        return True, "Comandos disponibles:\n" + "\n".join(lines_out) + "\n"

    parts = split_cli_line(stripped)
    if not parts:
        return True, ""
    command = parts[0]
    args = parts[1:]
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stderr(buf):
        run_command(cfg, command, args)
    out = buf.getvalue()
    return True, out


class LauncherCompleter(Completer):
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._path_completer = PathCompleter(expanduser=True)

    def get_completions(self, document, complete_event):
        text_before_cursor = document.text_before_cursor
        frag = path_completion_context(self.cfg, text_before_cursor)
        if frag is not None:
            sub = Document(frag, cursor_position=len(frag))
            yield from self._path_completer.get_completions(sub, complete_event)
            return

        line_ends_with_space = bool(text_before_cursor) and text_before_cursor[-1].isspace()
        words = split_cli_line(text_before_cursor) if text_before_cursor.strip() else []
        current, candidates = completion_candidates_from_words(
            self.cfg,
            words,
            line_ends_with_space,
        )
        for candidate in candidates:
            if candidate.startswith(current):
                yield Completion(candidate, start_position=-len(current))


def apply_unique_completion(buffer) -> None:
    """Aplica la sugerencia como haría Tab, pero sólo si hay una única para la palabra a medias.

    No toca la línea si está vacía, termina en espacio o ya hay una opción elegida en el menú.
    """
    text = buffer.document.text_before_cursor
    if not text or text[-1].isspace() or buffer.completer is None:
        return
    if buffer.complete_state is not None and buffer.complete_state.current_completion is not None:
        return
    completions = list(itertools.islice(buffer.completer.get_completions(buffer.document, CompleteEvent()), 2))
    if len(completions) == 1:
        buffer.apply_completion(completions[0])


def accept_with_unique_completion_bindings() -> KeyBindings:
    """Enter autocompleta la sugerencia única (si la hay) y ejecuta la línea."""
    bindings = KeyBindings()

    @bindings.add("enter", filter=has_focus(DEFAULT_BUFFER))
    def _(event) -> None:
        apply_unique_completion(event.current_buffer)
        event.current_buffer.validate_and_handle()

    return bindings


def _make_positional_toolbar(cfg: dict):
    """Devuelve un callable para ``bottom_toolbar`` que muestra el orden de parámetros
    cuando el usuario escribe en modo posicional (sin ``--``)."""

    def toolbar() -> FormattedText | str:
        try:
            text = get_app().current_buffer.text
        except Exception:
            return ""
        if not text.strip():
            return ""
        try:
            words = split_cli_line(text.rstrip())
        except Exception:
            return ""
        if not words:
            return ""
        cmd_name = words[0]
        if cmd_name not in cfg.get("commands", {}):
            return ""
        param_names = list_param_names(cfg, cmd_name)
        if not param_names:
            return ""

        # Solo mostrar en modo posicional (sin tokens --param tras el comando)
        rest = words[1:]
        if any(t.startswith("--") for t in rest):
            return ""

        # Cuántos posicionales ya se han completado
        positional_done = len(rest)
        if text and not text[-1].isspace():
            # El último token se está escribiendo todavía
            positional_done = max(0, positional_done - 1)

        # Necesitamos al menos haber escrito el comando + espacio para mostrar el hint
        if len(words) < 2 and not (text and text[-1].isspace()):
            return ""

        parts: list[tuple[str, str]] = [("class:bottom-toolbar", " orden: ")]
        for i, name in enumerate(param_names):
            if i < positional_done:
                parts.append(("class:bottom-toolbar", f"[{name}] "))
            elif i == positional_done:
                parts.append(("bg:ansiyellow fg:ansiblack bold", f" {name} "))
                parts.append(("class:bottom-toolbar", " "))
            else:
                parts.append(("class:bottom-toolbar", f"{name} "))
        return FormattedText(parts)

    return toolbar


def generate_omz_plugin_content(cfg: dict, launcher_argv: list[str]) -> str:
    """Genera el contenido del plugin oh-my-zsh a partir de la configuración."""
    # Representar el comando como array zsh para manejar correctamente
    # tanto el binario empaquetado (['mini-launcher']) como dev (['python', 'script.py'])
    zsh_array_items = " ".join(shlex.quote(a) for a in launcher_argv)
    lines: list[str] = []
    lines += [
        "# Auto-generado por mini-launcher. No editar manualmente.",
        "# Regenerar con:  mini-launcher --install-omz-plugin",
        "",
        '_mini_launcher_dir="${0:A:h}"',
        f'_mini_launcher_cmd=({zsh_array_items})',
        "",
        "function mini-launcher() {",
        '    "${_mini_launcher_cmd[@]}" "$@"',
        "}",
        "",
    ]

    for cmd_name, cmd_info in cfg["commands"].items():
        description = cmd_info.get("description", "")
        param_order: list[str] = cmd_info.get("param_order", [])
        params: dict[str, dict] = cmd_info.get("params", {})

        header = f"# {cmd_name}"
        if description:
            header += f" — {description}"
        lines.append(header)

        lines += [
            f"function {cmd_name}() {{",
            f'    "${{_mini_launcher_cmd[@]}}" {cmd_name} "$@"',
            "}",
        ]

        if param_order:
            lines.append(f"_{cmd_name}() {{")
            lines.append("    _arguments \\")

            specs: list[str] = []
            for i, pname in enumerate(param_order, 1):
                pdef = params.get(pname, {})
                choices = pdef.get("choices", [])
                is_path = pdef.get("path", False)
                required = pdef.get("required", False)
                colon = ":" if required else "::"

                # Positional slot
                if is_path:
                    action = "_files"
                elif choices:
                    action = "(" + " ".join(str(c) for c in choices) + ")"
                else:
                    action = " "
                specs.append(f"        '{i}{colon}{pname}:{action}'")

                # Named --param counterpart
                flag_desc = description if i == 1 else pname
                if is_path:
                    named = f"        '--{pname}[{pname}]:{pname}:_files'"
                elif choices:
                    choices_joined = " ".join(str(c) for c in choices)
                    named = f"        '--{pname}[{pname}]:{pname}:({choices_joined})'"
                else:
                    named = f"        '--{pname}[{pname}]:{pname}: '"
                specs.append(named)

            lines.append(" \\\n".join(specs))
            lines += [
                "}",
                f"compdef _{cmd_name} {cmd_name}",
            ]

        lines.append("")

    return "\n".join(lines)


def _add_plugin_to_zshrc(zshrc_path: Path, plugin_name: str) -> int:
    zshrc_path = zshrc_path.expanduser()
    if not zshrc_path.exists():
        click.echo(f"No se encontró {zshrc_path}; añade manualmente '{plugin_name}' a tu plugins=(...).", err=True)
        return 1

    text = zshrc_path.read_text(encoding="utf-8")
    match = re.search(r'(plugins\s*=\s*\()([^)]*?)(\))', text, re.DOTALL)
    if not match:
        click.echo(
            f"No se encontró 'plugins=(...)' en {zshrc_path}. Añade manualmente:\n"
            f"  plugins=( ... {plugin_name} )",
            err=True,
        )
        return 1

    inner = match.group(2)
    if plugin_name in inner.split():
        click.echo(f"'{plugin_name}' ya estaba en plugins en {zshrc_path}")
        return 0

    if '\n' in inner:
        last_nonempty = next((l for l in reversed(inner.splitlines()) if l.strip()), '')
        indent = re.match(r'^(\s*)', last_nonempty).group(1) if last_nonempty else '  '
        new_inner = inner.rstrip('\n') + f'\n{indent}{plugin_name}\n'
    else:
        sep = ' ' if inner.strip() else ''
        new_inner = inner + sep + plugin_name

    new_text = text[:match.start(2)] + new_inner + text[match.end(2):]
    zshrc_path.write_text(new_text, encoding="utf-8")
    click.echo(f"Plugin '{plugin_name}' añadido a plugins en {zshrc_path}")
    return 0


def install_omz_plugin(cfg: dict, launcher_argv: list[str]) -> int:
    omz_dir = Path.home() / ".oh-my-zsh" / "custom" / "plugins" / "mini-launcher"
    omz_dir.mkdir(parents=True, exist_ok=True)
    plugin_file = omz_dir / "mini-launcher.plugin.zsh"
    content = generate_omz_plugin_content(cfg, launcher_argv)
    plugin_file.write_text(content, encoding="utf-8")
    click.echo(f"Plugin generado en: {plugin_file}")

    zshrc = Path("~/.zshrc")
    rc = _add_plugin_to_zshrc(zshrc, "mini-launcher")
    click.echo("")
    click.echo("Recarga el shell:  source ~/.zshrc")
    return rc


def run_interactive_shell(cfg: dict) -> int:
    use_prompt_toolkit = sys.stdin.isatty() and sys.stdout.isatty()
    session = None
    if use_prompt_toolkit:
        session = PromptSession(
            completer=LauncherCompleter(cfg),
            history=FileHistory(str(DEFAULT_HISTORY)),
            bottom_toolbar=_make_positional_toolbar(cfg),
            key_bindings=accept_with_unique_completion_bindings(),
        )
    click.clear()
    click.echo(_BANNER)

    while True:
        try:
            if session is not None:
                line = session.prompt("l> ").strip()
            else:
                line = input("l> ").strip()
        except (EOFError, KeyboardInterrupt):
            click.echo("")
            return 0

        cont, text = run_interactive_line(cfg, line)
        if not cont:
            return 0
        if text:
            click.echo(text, nl=False)


def _launcher_argv() -> list[str]:
    """Cómo volver a invocar este launcher: el binario empaquetado o ``python launcher.py``."""
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).resolve())]
    return [str(Path(sys.executable).resolve()), str(Path(__file__).resolve())]


@click.command(
    context_settings={
        "help_option_names": ["-h", "--help"],
        # Las opciones del comando (p.ej. --env) no son opciones de Click
        "ignore_unknown_options": True,
    }
)
@click.argument("command", required=False)
@click.argument("params", nargs=-1)
@click.option(
    "--config",
    default=str(DEFAULT_CONFIG),
    show_default=True,
    help="Ruta al archivo de configuración INI",
)
@click.option("--list", "list_commands", is_flag=True, help="Lista comandos disponibles")
@click.option("--complete", is_flag=True, hidden=True)
@click.option(
    "--install-bash-completion",
    is_flag=True,
    help="Añade al ~/.bashrc el alias l y source de launcher-completion.bash (misma carpeta que el ejecutable)",
)
@click.option(
    "--uninstall-bash-completion",
    is_flag=True,
    help="Elimina del ~/.bashrc el bloque añadido por --install-bash-completion",
)
@click.option(
    "--bashrc",
    default="~/.bashrc",
    show_default=True,
    help="Fichero bashrc a modificar (por defecto ~/.bashrc)",
)
@click.option(
    "--install-powershell-completion",
    is_flag=True,
    help="Añade al perfil de PowerShell el autocompletado nativo (Tab)",
)
@click.option(
    "--uninstall-powershell-completion",
    is_flag=True,
    help="Elimina del perfil de PowerShell el bloque instalado",
)
@click.option(
    "--powershell-profile",
    type=click.Path(path_type=Path),
    default=None,
    help="Ruta al perfil de PowerShell (por defecto Documents/PowerShell/Microsoft.PowerShell_profile.ps1)",
)
@click.option(
    "--install-zsh-completion",
    is_flag=True,
    help="Añade al ~/.zshrc el alias l y source de launcher-completion.zsh (misma carpeta que el ejecutable)",
)
@click.option(
    "--uninstall-zsh-completion",
    is_flag=True,
    help="Elimina del ~/.zshrc el bloque añadido por --install-zsh-completion",
)
@click.option(
    "--zshrc",
    default="~/.zshrc",
    show_default=True,
    help="Fichero zshrc a modificar (por defecto ~/.zshrc)",
)
@click.option(
    "--install-omz-plugin",
    "install_omz",
    is_flag=True,
    help="Instala el plugin en ~/.oh-my-zsh/custom/plugins/mini-launcher/",
)
@click.option("--resident", is_flag=True, help="Windows: modo residente, se muestra con un atajo global (Alt+Espacio)")
@click.option(
    "--install-autostart",
    is_flag=True,
    help="Windows: arranca el modo residente al iniciar sesión (acceso directo en la carpeta Inicio)",
)
@click.option("--uninstall-autostart", is_flag=True, help="Windows: elimina el arranque automático del modo residente")
def main(
    command: str | None,
    params: tuple[str, ...],
    config: str,
    list_commands: bool,
    complete: bool,
    install_bash_completion: bool,
    uninstall_bash_completion: bool,
    bashrc: str,
    install_powershell_completion: bool,
    uninstall_powershell_completion: bool,
    powershell_profile: Path | None,
    install_zsh_completion: bool,
    uninstall_zsh_completion: bool,
    zshrc: str,
    install_omz: bool,
    resident: bool,
    install_autostart: bool,
    uninstall_autostart: bool,
) -> None:
    """Launcher CLI configurable."""
    ensure_bundled_files_beside_executable()
    if install_bash_completion and uninstall_bash_completion:
        raise click.ClickException("Usa solo una de: --install-bash-completion o --uninstall-bash-completion")
    if install_powershell_completion and uninstall_powershell_completion:
        raise click.ClickException(
            "Usa solo una de: --install-powershell-completion o --uninstall-powershell-completion"
        )
    if install_zsh_completion and uninstall_zsh_completion:
        raise click.ClickException("Usa solo una de: --install-zsh-completion o --uninstall-zsh-completion")

    if install_bash_completion:
        code = install_bashrc(Path(bashrc))
        if code != 0:
            raise SystemExit(code)
    if uninstall_bash_completion:
        code = uninstall_bashrc(Path(bashrc))
        if code != 0:
            raise SystemExit(code)

    ps_path = powershell_profile if powershell_profile is not None else default_powershell_profile_path()
    if install_powershell_completion:
        code = install_powershell_profile(ps_path)
        if code != 0:
            raise SystemExit(code)
    if uninstall_powershell_completion:
        code = uninstall_powershell_profile(ps_path)
        if code != 0:
            raise SystemExit(code)

    if install_zsh_completion:
        code = install_zshrc(Path(zshrc))
        if code != 0:
            raise SystemExit(code)
    if uninstall_zsh_completion:
        code = uninstall_zshrc(Path(zshrc))
        if code != 0:
            raise SystemExit(code)

    if (resident or install_autostart or uninstall_autostart) and os.name != "nt":
        raise click.ClickException("El modo residente solo está disponible en Windows.")
    if install_autostart or uninstall_autostart:
        import launcher_resident
        import launcher_win32

        if install_autostart:
            argv = _launcher_argv()
            script = Path(argv[1]) if len(argv) > 1 else None
            raise SystemExit(launcher_resident.install_autostart(
                launcher_win32, Path(argv[0]), script, Path(config), DEFAULT_CONFIG))
        raise SystemExit(launcher_resident.uninstall_autostart(launcher_win32))

    if (
        install_bash_completion
        or uninstall_bash_completion
        or install_powershell_completion
        or uninstall_powershell_completion
        or install_zsh_completion
        or uninstall_zsh_completion
    ):
        return

    try:
        cfg = load_config(Path(config))
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc

    if complete:
        raise SystemExit(complete_mode(cfg))

    if install_omz:
        raise SystemExit(install_omz_plugin(cfg, _launcher_argv()))

    if resident:
        import launcher_resident
        import launcher_win32

        argv = _launcher_argv() + ["--resident", "--config", str(Path(config).resolve())]
        raise SystemExit(launcher_resident.start_resident(cfg, Path(config), argv, launcher_win32))

    if list_commands:
        click.echo("Comandos disponibles:")
        for c in list_command_names(cfg, include_shortcuts=False):
            desc = cfg["commands"].get(c, {}).get("description", "")
            if desc:
                click.echo(f" - {c}: {desc}")
            else:
                click.echo(f" - {c}")
        return

    if not command:
        raise SystemExit(run_interactive_shell(cfg))

    raise SystemExit(run_command(cfg, command, list(params)))


if __name__ == "__main__":
    main()
