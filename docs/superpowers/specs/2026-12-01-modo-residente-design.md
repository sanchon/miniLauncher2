# Modo residente para Windows (estilo Executor)

## Intención

El usuario usa en Windows *Executor*: un programa siempre arrancado que, al pulsar
**Alt+Espacio**, muestra al instante una línea de comandos. mini-launcher le gusta más
(INI, parámetros `--param`, `choices`, completado con Tab), pero no es lo bastante
rápido: cada uso exige arrancar el `.exe` (PyInstaller `--onefile`, que descomprime en
cada arranque) o tener una consola abierta.

El objetivo es que mini-launcher se comporte como Executor: residente, invisible, y que
Alt+Espacio muestre al momento el prompt `l>` de siempre, con todo su completado, y se
esconda al lanzar un comando.

Una prueba de concepto (desechable, en `C:\Users\p5567\mini-launcher-spike\`) ha
validado el enfoque: la ventana aparece con foco en < 20 ms, el completado actual
funciona sin cambios, y la fuente y colores de la consola se pueden configurar.

## Objetivos

- Modo residente, **solo Windows**, activado con `mini-launcher --resident`.
- Atajo global (por defecto Alt+Espacio) que muestra la ventana con el foco en el prompt.
- Dentro, la misma experiencia que la shell interactiva actual: `LauncherCompleter`,
  barra de orden posicional (`_make_positional_toolbar`), historial, comandos internos.
- Se esconde al ejecutar un comando con éxito y con Esc / Ctrl+C.
- Aspecto moderno: fuente y paleta de colores configurables; por defecto la Nerd Font
  y el tema Catppuccin Macchiato que el usuario usa en Windows Terminal.
- Arranque automático al iniciar sesión, instalable con una opción de línea de comandos.
- Una sola instancia.
- Recargar `commands.ini` sin reiniciar el proceso.

## No objetivos

- Esconderse al perder el foco (clic fuera).
- Quitar la barra de título, transparencia, ligaduras, márgenes interiores.
- Modo residente en Linux/macOS.
- Usar Windows Terminal como contenedor (el usuario lo ha probado y lo descarta por sus
  limitaciones; ver Enfoques).
- Tamaño/posición de ventana configurables.

## Anti-objetivos (sería un fracaso aunque "funcione")

- Que se note espera al pulsar el atajo, o que haya que hacer clic para poder escribir.
- Que la ventana aparezca detrás de otras o sin foco.
- Romper o cambiar los modos existentes (`--list`, ejecución directa, shell interactiva
  `l>`, completado Bash/PowerShell/zsh, plugin oh-my-zsh).
- Que el proceso residente muera por un despiste del usuario (p. ej. teclear `q`).

## Restricciones

- Python ≥ 3.10, dependencias actuales (`click`, `prompt_toolkit`); la API Win32 se usa
  vía `ctypes` (sin `pywin32`).
- Se distribuye como binario PyInstaller (`scripts/build_windows.ps1`); el modo
  residente debe funcionar desde ese `.exe`.
- La suite de tests (pytest) se ejecuta también fuera de Windows: el código Win32 no
  puede romper la importación de `launcher` en Linux.
- La consola debe ser una ventana `conhost` propia: bajo Windows Terminal,
  `GetConsoleWindow()` no devuelve una ventana que se pueda esconder.

## Enfoques considerados

1. **Proceso residente en una consola `conhost` que se muestra/esconde** (elegido).
   Reutiliza tal cual el prompt de `prompt_toolkit` y toda la lógica de completado; el
   coste de arranque se paga una vez. Contra: `conhost` dibuja peor que Windows
   Terminal (sin ligaduras ni transparencia). Validado con la prueba de concepto.
2. **Ventana `globalSummon`/quake de Windows Terminal** con el perfil `minilauncher`.
   Daría el aspecto exacto de la consola del usuario sin código de fuentes, pero la
   ventana no es nuestra y esconderla tras ejecutar no es fiable. El usuario ya lo ha
   probado y lo descarta.
3. **Ventana gráfica propia (tkinter u otra)**. Habría que reimplementar el completado
   de `--param`, `choices` y rutas que hoy da `prompt_toolkit`. Descartado: mucho más
   trabajo para la misma experiencia.

## Comportamiento decidido

### Arranque y ventana

- `mini-launcher --resident [--config RUTA]`. En sistemas que no son Windows: mensaje
  de error y código de salida ≠ 0.
- Si el proceso no tiene una ventana `conhost` propia (p. ej. se lanzó desde Windows
  Terminal), se relanza a sí mismo con `%SystemRoot%\System32\conhost.exe` y el
  proceso original termina.
- Al arrancar: activa `ENABLE_VIRTUAL_TERMINAL_PROCESSING` en la salida (si no,
  `click.clear()` imprime `←[2J←[1;1H`), aplica fuente y paleta, carga el INI, registra
  el atajo y esconde la ventana.
- Al mostrarse: ventana siempre encima (`HWND_TOPMOST`), centrada en horizontal, a 1/5
  de la altura de la pantalla, unos 900×320 px, con foco (`SetForegroundWindow` desde
  el hilo que recibe `WM_HOTKEY`, que es lo que validó la prueba).

### Atajo

- Clave `hotkey` en `[mini-launcher]`, por defecto `alt+space`. Formato
  `mod+mod+tecla` con modificadores `ctrl`, `alt`, `shift`, `win`.
- Si no se puede registrar (otro programa lo tiene, p. ej. Executor), la ventana queda
  visible con un mensaje claro que nombra el atajo y el proceso espera Enter para salir.
- Nota de la prueba: con teclado español, Ctrl+Alt+Espacio no llegó a dispararse
  (probablemente Ctrl+Alt = AltGr). Conviene mencionarlo en la documentación.

### Esconder / mostrar

- La decisión depende del **modo del comando** (decidido por el usuario):
  - Comandos que *abren algo* — `browser`, `open`, accesos directos `.lnk` y `exec`
    con `detach = true` — si terminan con código 0, se limpia la pantalla y se esconde.
  - Comandos que *muestran algo* — `shell` y `exec` sin `detach` — al terminar la
    ventana sigue visible con su salida hasta que el usuario pulse Esc o lance otro
    comando.
  - Clave opcional por comando `keep_open = true|false` que fuerza uno u otro
    comportamiento, sea cual sea el modo.
- Comando que falla (código ≠ 0: desconocido, faltan parámetros, error al lanzar) → la
  ventana sigue visible mostrando el error, sea cual sea el modo.
- El atajo con la ventana ya visible la esconde (como Executor). Mientras un comando se
  está ejecutando, el atajo se ignora. *(Decisión del diseñador.)*
- `run_interactive_line` hoy descarta el código de salida de `run_command`; el modo
  residente necesita conocerlo. Cambiarlo sin alterar lo que ve el usuario en la shell
  `l>` normal.
- `list`, `help` → visibles (son para leer).
- Esc o Ctrl+C → vacía la línea y esconde.
- `q`, `exit`, `quit` → **esconden** (no terminan el proceso).
- `quit-resident` → termina el proceso residente.
- `reload` → vuelve a leer el INI (comandos y accesos directos) y reconstruye el
  completado; muestra cuántos comandos hay. Cambios de `hotkey`, fuente o tema
  requieren reiniciar (se avisa al recargar si han cambiado).
- Comandos `mode = shell` que bloquean: la ventana sigue visible mientras se ejecutan y
  su salida va directa a la consola; al acabar se aplica la regla de código de salida.

### Fuente y colores

- Claves en `[mini-launcher]`: `font` (por defecto `CaskaydiaCove NFM`), `font_size`
  en píxeles de alto (por defecto `22`), `theme` (por defecto `catppuccin-macchiato`) y
  `palette` opcional: 16 colores `#RRGGBB` separados por comas que sustituyen al tema.
- Se aplican con `SetCurrentConsoleFontEx` y `SetConsoleScreenBufferInfoEx`.
- Solo se incluye el tema `catppuccin-macchiato`; para otros, `palette`. Un `theme`
  desconocido muestra un aviso visible y se usa el predeterminado. *(Decisión del
  diseñador.)*
- La paleta de `conhost` no afecta a lo que `prompt_toolkit` pinta con colores propios
  (menú de completado, barra inferior). Se genera un `Style` de `prompt_toolkit` a partir
  de la paleta activa para que esas zonas casen con el tema; solo en modo residente.
  *(Decisión del diseñador.)*
- `conhost` solo entiende el **nombre corto GDI** de la fuente (`CaskaydiaCove NFM`,
  no `CaskaydiaCove Nerd Font Mono`); con el largo cae en silencio a Courier New. Tras
  aplicarla se lee la fuente efectiva (`GetCurrentConsoleFontEx`) y, si no coincide, se
  muestra un aviso visible en la ventana. Funciona con fuentes instaladas solo para el
  usuario.
- Paleta Catppuccin Macchiato, en el orden de la tabla de `conhost` (índice 0 = fondo,
  7 = texto por defecto):
  `#24273A, #8AADF4, #A6DA95, #8BD5CA, #ED8796, #F5BDE6, #EED49F, #CAD3F5,
  #5B6078, #8AADF4, #A6DA95, #8BD5CA, #ED8796, #F5BDE6, #EED49F, #A5ADCB`.
  Consecuencia asumida: el "negro" ANSI coincide con el fondo.
- Hay que compensar el defecto conocido de `SetConsoleScreenBufferInfoEx` que encoge la
  ventana una celda (`srWindow.Right/Bottom += 1`).

### Una sola instancia

- Si al lanzar `--resident` ya hay una instancia para el mismo usuario, la nueva le pide
  que se muestre y termina con código 0.

### Arranque automático

- `--install-autostart`: crea en la carpeta Inicio del usuario (`shell:startup`) un
  acceso directo que lanza `conhost.exe "<ruta del exe>" --resident` (más `--config`
  si se indicó uno distinto del predeterminado), con ventana minimizada.
- `--uninstall-autostart`: lo elimina. En otros sistemas, ambas dan error claro.

### Documentación

- README: sección "Modo residente (Windows)". `docs/configuracion-ini.md`: nuevas
  claves de `[mini-launcher]` (`hotkey`, `font`, `font_size`, `theme`, `palette`) y la
  clave por comando `keep_open`.

## Lo que queda al criterio de quien implemente

- Organización del código: preferencia por un módulo aparte (p. ej.
  `launcher_resident.py`) importado de forma perezosa solo en Windows, actualizando
  `py-modules` en `pyproject.toml` y comprobando que PyInstaller lo incluye. Mantenerlo
  en `launcher.py` también es aceptable si queda limpio.
- Mecanismo de instancia única y de aviso a la instancia existente (mutex con nombre +
  evento, mensaje registrado, etc.).
- Cómo crear el `.lnk` sin `pywin32` (p. ej. PowerShell + `WScript.Shell`).
- Cómo repartir el trabajo entre el hilo del atajo y el bucle de `prompt_toolkit`.
- Qué tests escribir: como mínimo, la lógica pura (parseo de `hotkey` y `palette`,
  lectura de las claves nuevas, decisión de esconder/mostrar según el resultado) con
  tests que corran en Linux; las llamadas Win32 pueden quedar sin tests automáticos.
