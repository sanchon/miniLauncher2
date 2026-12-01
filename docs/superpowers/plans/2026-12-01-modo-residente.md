# Modo residente para Windows — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `mini-launcher --resident` deja un proceso residente en Windows que muestra el prompt `l>` al instante con Alt+Espacio y se esconde tras lanzar comandos.

**Architecture:** Un proceso en una consola `conhost` propia que se muestra y esconde con la API Win32 (`ctypes`). La lógica que no depende del sistema operativo (parseo del atajo, paletas, decisión de esconder, bucle) va en `launcher_resident.py` y se prueba en Linux. Las llamadas Win32 van en `launcher_win32.py`, aisladas detrás de una interfaz pequeña que el bucle recibe inyectada, para que los tests usen un doble. `launcher.py` solo lee las claves nuevas del INI y añade las opciones de CLI.

**Tech Stack:** Python ≥ 3.10, click, prompt_toolkit, ctypes (user32/kernel32), pytest, PyInstaller.

**Spec:** `docs/superpowers/specs/2026-12-01-modo-residente-design.md`

## Global Constraints

- Sin dependencias nuevas: nada de `pywin32`; Win32 solo vía `ctypes`.
- `import launcher` debe seguir funcionando en Linux; `launcher_win32` solo se importa en Windows (import perezoso).
- Modos existentes (`--list`, ejecución directa, shell `l>`, completados, plugin omz) sin cambios de comportamiento: los 294 tests actuales siguen pasando.
- Valores por defecto: `hotkey = alt+space`, `font = CaskaydiaCove NFM`, `font_size = 22`, `theme = catppuccin-macchiato`.
- Paleta `catppuccin-macchiato` (orden de la tabla de conhost, índice 0 = fondo, 7 = texto): `#24273A, #8AADF4, #A6DA95, #8BD5CA, #ED8796, #F5BDE6, #EED49F, #CAD3F5, #5B6078, #8AADF4, #A6DA95, #8BD5CA, #ED8796, #F5BDE6, #EED49F, #A5ADCB`.
- Ventana: siempre encima, centrada en horizontal, a 1/5 de la altura de pantalla, 900×320 px.
- Mensajes al usuario, comentarios y docstrings en español, como el resto del repo.
- Tests en Linux: `uv run --with pytest --with pytest-cov --with click --with prompt_toolkit python -m pytest -q`
- Tests en Windows (desde WSL): crear una vez el venv `cmd.exe /c 'C:\Users\p5567\.local\bin\uv.exe venv --python C:\Python311\python.exe C:\Users\p5567\mini-launcher-wintest'` y `uv pip install --python C:\Users\p5567\mini-launcher-wintest\Scripts\python.exe click prompt_toolkit pytest pytest-cov pyinstaller`; ejecutar con `cd /mnt/c/Users/p5567 && cmd.exe /c 'C:\Users\p5567\mini-launcher-wintest\Scripts\python.exe -m pytest -q -p no:cacheprovider \\wsl.localhost\Ubuntu\home\p5567\tools\miniLauncher2\tests'` (si las rutas UNC dan guerra, copiar el repo a `C:\Users\p5567\mini-launcher-wintest\src` con `rsync` y ejecutar allí).

## Review Focus

1. **Atajo con la ventana visible y texto a medio escribir** → se esconde y la próxima vez aparece con la línea vacía. Test en Task 4 (`test_hotkey_visible_esconde_y_vacia_linea`).
2. **`reload` con un INI que ahora tiene un error** → el proceso sigue vivo con la configuración anterior y muestra el error. Test en Task 4 (`test_reload_con_ini_roto_conserva_config`).
3. **Comando `shell` que falla tras imprimir salida** → la ventana sigue visible y no se borra lo impreso. Test en Task 2 (`test_comando_que_falla_muestra_error_sin_limpiar`).
4. **Segunda instancia lanzada (autoarranque + doble clic)** → avisa a la primera y sale con 0, sin registrar el atajo. Test en Task 5 (`test_segunda_instancia_avisa_y_sale`).
5. **Rutas con espacios en el acceso directo de autoarranque** → el `.lnk` lanza el exe y el `--config` correctos. Test en Task 5 (`test_autostart_command_entrecomilla_rutas_con_espacios`).

---

### Task 1: Claves nuevas en el INI

**Files:**
- Modify: `launcher.py` (`load_config`, ~443-549)
- Modify: `docs/configuracion-ini.md` (tabla de `[mini-launcher]` y claves por comando)
- Test: `tests/test_config_resident.py` (nuevo)

**Interfaces:**
- Produces: `cfg["resident"]: dict` con claves `hotkey: str`, `font: str`, `font_size: int`, `theme: str`, `palette: str` (texto crudo; se valida en Task 2). Cada `cfg["commands"][x]["keep_open"]: bool | None` (`None` = no indicado). Los comandos de accesos directos también llevan `"keep_open": None`.

- [ ] **Step 1: Tests que fallan**

```python
def test_resident_por_defecto(cfg):
    assert cfg["resident"] == {"hotkey": "alt+space", "font": "CaskaydiaCove NFM",
                               "font_size": 22, "theme": "catppuccin-macchiato", "palette": ""}

def test_resident_lee_claves(tmp_path):  # [mini-launcher] hotkey = ctrl+shift+k, font = Cascadia Mono, font_size = 18, theme = otro, palette = #000000,...
    assert load_config(p)["resident"]["font_size"] == 18  # y el resto, tal cual (strip)

def test_font_size_no_numerico_es_error(tmp_path):
    with pytest.raises(ValueError, match="font_size"): load_config(p)

def test_keep_open_por_defecto_none(cfg):
    assert cfg["commands"]["deploy"]["keep_open"] is None

@pytest.mark.parametrize("raw,esperado", [("true", True), ("yes", True), ("1", True), ("false", False), ("no", False), ("0", False)])
def test_keep_open_lee_valor(tmp_path, raw, esperado): ...
```

- [ ] **Step 2: Ejecutar y ver que fallan** — `... pytest tests/test_config_resident.py -q` → FAIL (`KeyError: 'resident'`).
- [ ] **Step 3: Implementar en `load_config`.** `font_size` con `int()`; si falla, `ValueError("[mini-launcher] font_size debe ser un número entero de píxeles: ...")`. `keep_open`: vacío → `None`; `1/true/yes/on` → `True`; `0/false/no/off` → `False`; otro valor → `ValueError` nombrando la sección. Devolver `{"commands", "defaults", "resident"}`.
- [ ] **Step 4: Documentar** en `docs/configuracion-ini.md` las claves `hotkey`, `font`, `font_size`, `theme`, `palette` (solo Windows, solo modo residente; recordar que `font` es el nombre corto GDI, p. ej. `CaskaydiaCove NFM`; aviso de Ctrl+Alt = AltGr en teclado español) y `keep_open` por comando.
- [ ] **Step 5: Suite completa en Linux** → todo PASS.
- [ ] **Step 6: Commit** `feat(config): claves del modo residente y keep_open`

---

### Task 2: Lógica pura del modo residente

**Files:**
- Create: `launcher_resident.py`
- Modify: `pyproject.toml` (`py-modules = ["launcher", "launcher_resident", "launcher_win32"]`)
- Test: `tests/test_resident_logic.py`

**Interfaces:**
- Consumes: `launcher.run_command`, `launcher.run_interactive_line`, `launcher.split_cli_line`, `cfg["commands"][x]["keep_open"]`.
- Produces:
  - `THEMES: dict[str, list[str]]`, `DEFAULT_THEME = "catppuccin-macchiato"`.
  - `MOD_ALT=0x1, MOD_CONTROL=0x2, MOD_SHIFT=0x4, MOD_WIN=0x8`.
  - `parse_hotkey(spec: str) -> tuple[int, int]` → `(modificadores, código virtual)`. Tokens separados por `+`, sin distinguir mayúsculas ni espacios. Teclas: `space`=0x20, `enter`=0x0D, `tab`=0x09, `a`-`z` → `ord(upper)`, `0`-`9` → `ord`, `f1`-`f24` → `0x70+n-1`. Exactamente una tecla no modificadora; si no, `ValueError("Atajo inválido: '<spec>'")`.
  - `resolve_palette(theme: str, palette: str) -> tuple[list[str], list[str]]` → `(16 colores "#RRGGBB" en mayúsculas, avisos)`. `palette` no vacía con 16 colores válidos gana; si es inválida → aviso y se usa el tema. Tema desconocido → aviso y `DEFAULT_THEME`.
  - `palette_style(colors: list[str]) -> prompt_toolkit.styles.Style`: `completion-menu` (fondo `colors[8]`, texto `colors[7]`), `completion-menu.completion.current` (fondo `colors[1]`, texto `colors[0]`), `bottom-toolbar` (`noreverse`, fondo `colors[8]`, texto `colors[7]`).
  - `hides_after_success(cmd_info: dict) -> bool`: `keep_open` True → False; False → True; `None` → True si `mode` es `browser` u `open`, o es `exec` con `detach`; False para `shell` y `exec` sin `detach`.
  - `handle_line(cfg: dict, line: str) -> tuple[str, str]` → `(acción, texto)`, acción en `{"hide", "show", "quit", "reload"}`.

- [ ] **Step 1: Tests que fallan**

```python
def test_parse_hotkey_alt_space(): assert parse_hotkey("alt+space") == (MOD_ALT, 0x20)
def test_parse_hotkey_ignora_mayusculas_y_espacios(): assert parse_hotkey(" Ctrl + Shift + K ") == (MOD_CONTROL | MOD_SHIFT, ord("K"))
def test_parse_hotkey_f12(): assert parse_hotkey("win+f12") == (MOD_WIN, 0x7B)
@pytest.mark.parametrize("spec", ["", "alt", "alt+space+k", "alt+nada"])
def test_parse_hotkey_invalido(spec): with pytest.raises(ValueError, match="Atajo inválido"): parse_hotkey(spec)

def test_palette_por_defecto(): assert resolve_palette("catppuccin-macchiato", "") == (THEMES["catppuccin-macchiato"], [])
def test_tema_desconocido_avisa_y_usa_default(): colors, avisos = resolve_palette("solarized", ""); assert colors == THEMES[DEFAULT_THEME] and "solarized" in avisos[0]
def test_palette_propia_gana(): ...16 colores → los devuelve en mayúsculas, sin avisos
def test_palette_con_15_colores_avisa(): ... → tema, 1 aviso
def test_palette_style_usa_colores(): style = palette_style(THEMES[DEFAULT_THEME]); assert "#5b6078" in str(style.style_rules).lower()

@pytest.mark.parametrize("cmd,esperado", [("buscar", True), ("abrir", True), ("editor", True), ("deploy", False), ("git_log", False)])
def test_hides_after_success_por_modo(cfg, cmd, esperado): assert hides_after_success(cfg["commands"][cmd]) is esperado
def test_keep_open_manda(cfg): cfg["commands"]["buscar"]["keep_open"] = True; assert hides_after_success(cfg["commands"]["buscar"]) is False

def test_comando_que_abre_con_exito_esconde(cfg):  # patch launcher.run_command -> 0
    assert handle_line(cfg, "buscar hola")[0] == "hide"
def test_comando_que_muestra_con_exito_queda_visible(cfg):  # deploy, run_command -> 0
    assert handle_line(cfg, "deploy dev 1.0") == ("show", "")
def test_comando_que_falla_muestra_error_sin_limpiar(cfg):  # run_command imprime en stderr y devuelve 2
    accion, texto = handle_line(cfg, "deploy"); assert accion == "show" and "Faltan parámetros" in texto
def test_comando_desconocido_muestra_error(cfg): assert handle_line(cfg, "noexiste")[0] == "show"
@pytest.mark.parametrize("linea", ["q", "exit", "quit"])
def test_salir_solo_esconde(cfg, linea): assert handle_line(cfg, linea) == ("hide", "")
def test_quit_resident(cfg): assert handle_line(cfg, "quit-resident") == ("quit", "")
def test_reload(cfg): assert handle_line(cfg, "reload") == ("reload", "")
def test_list_queda_visible(cfg): accion, texto = handle_line(cfg, "list"); assert accion == "show" and "deploy" in texto
def test_linea_vacia_no_esconde(cfg): assert handle_line(cfg, "   ") == ("show", "")
```

- [ ] **Step 2: Ejecutar y ver que fallan** (`ModuleNotFoundError: launcher_resident`).
- [ ] **Step 3: Implementar.** `handle_line`: si la primera palabra es un comando de `cfg["commands"]` (y la palabra no es `list`, `help`, `clear`, `q`, `exit`, `quit`, `quit-resident` ni `reload`), llamar a `launcher.run_command` redirigiendo `stdout`/`stderr` de Python a un `StringIO`. La salida de los subprocesos va directa a la consola y no se toca. Con código ≠ 0 → `("show", texto capturado)`. Con 0 → `"hide"` o `"show"` según `hides_after_success`, sin texto (se descartan los `Ejecutando ...`). El resto se delega en `launcher.run_interactive_line`. `handle_line` nunca limpia la pantalla: de eso se encarga el bucle (Task 4), que limpia **antes** de ejecutar.
- [ ] **Step 4: Tests en verde** + suite completa.
- [ ] **Step 5: Commit** `feat(resident): lógica de atajo, paleta y decisión de esconder`

---

### Task 3: Capa Win32

**Files:**
- Create: `launcher_win32.py`
- Test: `tests/test_win32.py` (todo con `pytestmark = pytest.mark.skipif(os.name != "nt", reason="solo Windows")`)

**Interfaces:**
- Produces (todas solo en Windows; el módulo crea `ctypes.WinDLL` al importarse, por eso solo se importa en Windows):
  - `has_own_console_window() -> bool`: `GetConsoleWindow()` ≠ 0 y su clase (`GetClassNameW`) es `ConsoleWindowClass` (bajo Windows Terminal es `PseudoConsoleWindow`).
  - `relaunch_in_conhost(argv: list[str]) -> None`: `subprocess.Popen([%SystemRoot%\System32\conhost.exe, *argv])`.
  - `enable_vt() -> None`: añade `ENABLE_VIRTUAL_TERMINAL_PROCESSING` (0x0004) al modo de `STD_OUTPUT_HANDLE`.
  - `apply_font(face: str, px: int) -> str`: `SetCurrentConsoleFontEx` (`FontFamily=54`, `FontWeight=400`) y devuelve el nombre leído con `GetCurrentConsoleFontEx`.
  - `apply_palette(colors: list[str]) -> None`: `SetConsoleScreenBufferInfoEx` con la tabla (COLORREF `r | g<<8 | b<<16`), `wAttributes=0x07`, `wPopupAttributes=0x78` y `srWindow.Right/Bottom += 1`.
  - `show_window() -> None` (`ShowWindow SW_SHOW`, `SetWindowPos HWND_TOPMOST` con la geometría de Global Constraints, `SetForegroundWindow`), `hide_window() -> None`, `is_window_visible() -> bool`.
  - `class HotkeyListener: __init__(self, mods: int, vk: int, on_hotkey: Callable[[], None])`, `start(self) -> bool`: lanza un hilo *daemon* que hace `RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk)` y un bucle `GetMessageW`; devuelve si el registro fue bien (espera con `threading.Event`). `on_hotkey` se llama **desde ese hilo**, que es el que tiene derecho a `SetForegroundWindow`.
  - `class InstanceGuard: __init__(self, name: str = "mini-launcher-resident")`, `is_first(self) -> bool` (`CreateMutexW` + `GetLastError() == ERROR_ALREADY_EXISTS` → False), `notify_first(self) -> None` (`SetEvent` sobre `OpenEventW` del evento `Local\<name>-show`), `on_notify(self, callback: Callable[[], None]) -> None` (hilo daemon que espera ese evento, de reinicio automático, y llama al callback).
  - `startup_folder() -> Path`: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`.
  - `create_shortcut(lnk: Path, target: str, arguments: str) -> None`: PowerShell `-NoProfile` con `WScript.Shell`, `WindowStyle = 7` (minimizada); las rutas van como argumentos/variables de entorno, nunca interpoladas en el script.
- Del spike (`C:\Users\p5567\mini-launcher-spike\spike_resident.py`) se pueden copiar las estructuras `ctypes` (`COORD`, `SMALL_RECT`, `CONSOLE_FONT_INFOEX`, `CONSOLE_SCREEN_BUFFER_INFOEX`) y las llamadas que ya se sabe que funcionan.

- [ ] **Step 1: Tests (solo Windows)**

```python
def test_apply_font_devuelve_cadena(): assert isinstance(launcher_win32.apply_font("Consolas", 16), str)
def test_instance_guard_segunda_no_es_primera():
    a, b = InstanceGuard("ml-test-x"), InstanceGuard("ml-test-x"); assert a.is_first() and not b.is_first()
def test_notify_llega_al_callback():  # a.on_notify(evento.set); b.notify_first(); assert evento.wait(2)
def test_create_shortcut_crea_lnk(tmp_path): create_shortcut(tmp_path / "x.lnk", r"C:\Windows\System32\notepad.exe", '"C:\\ruta con espacios\\a.ini"'); assert (tmp_path / "x.lnk").exists()
def test_startup_folder_termina_en_startup(): assert startup_folder().name == "Startup"
```

- [ ] **Step 2: Ejecutar en Windows** (comando de Global Constraints) → FAIL; **en Linux** → SKIPPED.
- [ ] **Step 3: Implementar `launcher_win32.py`.**
- [ ] **Step 4: Tests en verde en Windows; suite de Linux sin cambios.**
- [ ] **Step 5: Commit** `feat(win32): consola, atajo global, instancia única y accesos directos`

---

### Task 4: Bucle residente

**Files:**
- Modify: `launcher_resident.py`
- Test: `tests/test_resident_loop.py`

**Interfaces:**
- Consumes: Task 2 completa; de Task 3, los nombres `has_own_console_window`, `enable_vt`, `apply_font`, `apply_palette`, `show_window`, `hide_window`, `is_window_visible`, `HotkeyListener` (llegan en el parámetro `win`, cualquier objeto con esos atributos); `launcher.load_config`, `launcher.LauncherCompleter`, `launcher._make_positional_toolbar`, `launcher.DEFAULT_HISTORY`.
- Produces: `run_resident(cfg: dict, config_path: Path, win, session_factory=PromptSession) -> int`.

Comportamiento:
1. `win.enable_vt()`; `colors, avisos = resolve_palette(...)`; `win.apply_palette(colors)`; `aplicada = win.apply_font(font, font_size)`. Si `aplicada.lower() != font.lower()`, añadir el aviso `"La fuente '<font>' no está disponible (conhost usa '<aplicada>'). Usa el nombre corto, p. ej. 'CaskaydiaCove NFM'."`.
2. `parse_hotkey(cfg["resident"]["hotkey"])`; si es inválido o `HotkeyListener.start()` devuelve False → `win.show_window()`, imprimir `"No se pudo registrar el atajo <hotkey>: ¿lo usa otro programa (p. ej. Executor)?"`, esperar Enter y devolver 1.
3. Si hay avisos: mostrar la ventana con los avisos y seguir (sin esconder). Si no: limpiar la pantalla y `win.hide_window()`.
4. Estado compartido: `busy` (hay un comando en marcha), `cfg` actual. `on_hotkey` (hilo del atajo): si `busy` → nada; si la ventana está visible → `hide_window()` y vaciar la línea con `app.loop.call_soon_threadsafe(app.current_buffer.reset)`; si no → `show_window()`.
5. `PromptSession(completer=LauncherCompleter(cfg), history=FileHistory(DEFAULT_HISTORY), bottom_toolbar=<toolbar que lee el cfg actual>, key_bindings=<Esc eager y c-c: reset + hide>, style=palette_style(colors))`.
6. Bucle: `line = session.prompt("l> ")`; limpiar la pantalla **antes** de ejecutar; `busy = True`; `acción, texto = handle_line(cfg, line)`; `busy = False`. `hide` → `hide_window()`; `show` → imprimir el texto; `quit` → devolver 0; `reload` → `load_config(config_path)`; si va bien, sustituir `cfg` y el completer e imprimir `"Recargado: N comandos."` (más `"Reinicia para aplicar cambios de atajo, fuente o tema."` si `cfg["resident"]` ha cambiado); si falla, imprimir el error y conservar el `cfg` anterior. `EOFError` → devolver 0.

- [ ] **Step 1: Tests que fallan.** Doble `FakeWin` (registra llamadas; `apply_font` devuelve el nombre recibido salvo que se configure otro; `HotkeyListener` falso que guarda `on_hotkey` y devuelve lo configurado en `start`). `FakeSession` cuyo `prompt` devuelve líneas de una lista y al acabar lanza `EOFError`. Parchear `launcher.run_command` donde haga falta.

```python
def test_arranque_esconde_ventana(cfg, tmp_path): run_resident(cfg, ini, win, sesion([])); assert "hide_window" in win.calls
def test_atajo_ocupado_avisa_y_sale_1(cfg, monkeypatch, capsys):  # start -> False, input -> ""
    assert run_resident(...) == 1 and "No se pudo registrar el atajo alt+space" in capsys.readouterr().out
def test_fuente_no_disponible_avisa_y_no_esconde(cfg, capsys):  # apply_font -> "Courier New"
    run_resident(...); assert "CaskaydiaCove NFM" in capsys.readouterr().out and win.calls[-1] != "hide_window"
def test_comando_que_abre_esconde(cfg): ...líneas ["buscar hola"], run_command -> 0 → hide_window llamado tras el prompt
def test_quit_resident_devuelve_0(cfg): assert run_resident(..., sesion(["quit-resident", "nunca"])) == 0
def test_hotkey_visible_esconde_y_vacia_linea(cfg):  # is_window_visible -> True; invocar win.listener.on_hotkey() desde un prompt falso con app simulada; assert hide_window y buffer.reset llamados
def test_hotkey_ignorado_si_hay_comando_en_marcha(cfg): ...on_hotkey dentro de un run_command parcheado → ni show ni hide
def test_reload_aplica_comandos_nuevos(cfg, ini_path): ...añadir sección al INI, línea "reload" → salida contiene "Recargado"
def test_reload_con_ini_roto_conserva_config(cfg, ini_path, capsys):  # escribir mode = raro → error impreso, el bucle sigue y la siguiente línea "list" sigue mostrando deploy
```

- [ ] **Step 2: Ejecutar y ver que fallan.**
- [ ] **Step 3: Implementar `run_resident`.** Para vaciar la línea desde el hilo del atajo, usar `session.app` (en tests, el `FakeSession` expone un `app` simulado).
- [ ] **Step 4: Tests en verde + suite completa.**
- [ ] **Step 5: Commit** `feat(resident): bucle residente con mostrar/esconder y reload`

---

### Task 5: Opciones de CLI, instancia única y autoarranque

**Files:**
- Modify: `launcher.py` (`main` y sus `@click.option`)
- Modify: `launcher_resident.py` (`autostart_command`, `start_resident`)
- Modify: `README.md` (sección "Modo residente (Windows)")
- Test: `tests/test_resident_cli.py`

**Interfaces:**
- Consumes: Task 3 (`InstanceGuard`, `has_own_console_window`, `relaunch_in_conhost`, `startup_folder`, `create_shortcut`), Task 4 (`run_resident`).
- Produces:
  - `autostart_command(executable: Path, script: Path | None, config: Path, default_config: Path) -> tuple[str, str]` → `(target, arguments)`. `target` es siempre `%SystemRoot%\System32\conhost.exe` ya expandido. `arguments` contiene `"<exe>" ["<script>"] --resident`, más `--config "<ruta absoluta>"` solo si `config` resuelto ≠ `default_config`. Las rutas van siempre entre comillas.
  - `start_resident(cfg: dict, config_path: Path, argv: list[str], win) -> int` (`win` es el módulo `launcher_win32` o un doble con los mismos nombres, incluida la clase `InstanceGuard`): en este orden: (1) si no tiene ventana `conhost` propia, `relaunch_in_conhost(argv)` y devolver 0, sin crear el mutex, para que la relanzada pueda cogerlo; (2) crear `win.InstanceGuard()`; si no es la primera, `notify_first()` y devolver 0; (3) si es la primera: `guard.on_notify(<mostrar la ventana>)` y `run_resident(...)`.
  - Opciones: `--resident`, `--install-autostart`, `--uninstall-autostart` (flags). En un sistema que no es Windows, cualquiera de ellas → `click.ClickException("El modo residente solo está disponible en Windows.")` (código 1). Nombre del `.lnk`: `mini-launcher.lnk` en `startup_folder()`. Desinstalar sin `.lnk` → mensaje informativo y código 0.
  - Ejecutable y script: con `sys.frozen`, `sys.executable` y sin script; en desarrollo, `sys.executable` + `launcher.py` (mismo criterio que `install_omz`).

- [ ] **Step 1: Tests que fallan**

```python
def test_resident_fuera_de_windows_falla(runner, ini_path, monkeypatch):  # monkeypatch launcher.os.name = "posix"
    r = runner.invoke(main, ["--config", str(ini_path), "--resident"]); assert r.exit_code == 1 and "solo está disponible en Windows" in r.output
def test_install_autostart_fuera_de_windows_falla(...): ...
def test_autostart_command_por_defecto(tmp_path): t, a = autostart_command(exe, None, default, default); assert t.lower().endswith("conhost.exe") and a == f'"{exe}" --resident'
def test_autostart_command_entrecomilla_rutas_con_espacios(tmp_path):  # exe y config bajo "Mis cosas"
    _, a = autostart_command(exe, None, cfg_ini, default); assert a == f'"{exe}" --resident --config "{cfg_ini.resolve()}"'
def test_autostart_command_modo_desarrollo(tmp_path): ...script presente → '"python" "launcher.py" --resident'
def test_segunda_instancia_avisa_y_sale(cfg, ini_path):  # FakeWin con guard.is_first -> False
    assert start_resident(cfg, ini_path, [], win) == 0 and win.guard.notified and not win.run_resident_called
def test_sin_conhost_propio_se_relanza(cfg, ini_path): ...has_own_console_window -> False → relaunch_in_conhost(argv) y 0, sin tocar el mutex
```

- [ ] **Step 2: Ejecutar y ver que fallan.**
- [ ] **Step 3: Implementar.** En `main`, gestionar `--install-autostart`/`--uninstall-autostart` junto a las demás instalaciones (antes de cargar el INI). `--resident` va después de `load_config` y antes de `--list`, e importa de forma perezosa `launcher_resident` y `launcher_win32`.
- [ ] **Step 4: README**: qué es, `--resident`, `--install-autostart` / `--uninstall-autostart`, comandos internos (`q`, `reload`, `quit-resident`), Esc, regla de esconder por modo con `keep_open`, y enlace a las claves en `docs/configuracion-ini.md`.
- [ ] **Step 5: Suite completa en Linux y tests de Windows en verde.**
- [ ] **Step 6: Commit** `feat(cli): --resident y autoarranque en Windows`

---

### Task 6: Binario y verificación real en Windows

**Files:**
- Modify (solo si PyInstaller no incluye los módulos nuevos): `scripts/build_windows.ps1`, `.github/workflows/release.yml` (`--hidden-import launcher_resident --hidden-import launcher_win32`)

- [ ] **Step 1: Construir el `.exe`** con el venv de Windows (mismos argumentos de PyInstaller que `scripts/build_windows.ps1`, ejecutados con `C:\Users\p5567\mini-launcher-wintest\Scripts\pyinstaller.exe`, sobre una copia del repo en `C:\Users\p5567\mini-launcher-wintest\src`). Correcto: existe `dist\mini-launcher.exe`.
- [ ] **Step 2: Parar el spike** si sigue corriendo (proceso `python.exe` con `spike_resident.py`), para que Alt+Espacio quede libre.
- [ ] **Step 3: Arrancar** `dist\mini-launcher.exe --resident` desde Windows Terminal. Correcto: se relanza en `conhost` y se esconde.
- [ ] **Step 4: Pedir al usuario que compruebe** (el agente no ve la pantalla): Alt+Espacio aparece al instante, con el foco, con CaskaydiaCove y los colores Catppuccin (menú de completado y barra incluidos); Tab, `--param` y `choices` funcionan; un comando `browser` esconde la ventana; uno `shell` deja visible su salida; Esc esconde; `q` esconde sin matar el proceso; `reload` funciona; una segunda ejecución de `--resident` solo muestra la ventana; `quit-resident` termina.
- [ ] **Step 5:** `--install-autostart` crea `mini-launcher.lnk` en la carpeta Inicio; comprobar su destino y argumentos con PowerShell (`(New-Object -ComObject WScript.Shell).CreateShortcut(<ruta>).Arguments`). `--uninstall-autostart` lo borra.
- [ ] **Step 6: Commit** (solo si hubo cambios en los scripts de build) `build: incluir módulos del modo residente`
