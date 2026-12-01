# miniLauncher2

Launcher de comandos personalizados para terminal. Define tus comandos en un fichero INI, ejecútalos con `--param valor`, y usa **Tab** para autocompletar en Bash, PowerShell o la shell interactiva incluida.

Ideal para acortar tareas repetitivas (despliegues, abrir URLs, lanzar herramientas) con una interfaz coherente y sin escribir scripts a cada ruta.

[![Demo](https://asciinema.org/a/N44JIajcRdYkMggo.svg)](https://asciinema.org/a/N44JIajcRdYkMggo)

---

## Instalación (binario portable)

1. Descarga el ejecutable para tu plataforma desde la [página de releases](../../releases).
2. Coloca en la **misma carpeta** que el binario estos ficheros (ya incluidos en el release):
   - `commands.ini` — tu configuración de comandos
   - `launcher-completion.bash` y `launcher-completion.ps1` — scripts de autocompletado
3. **Activa el autocompletado** (opcional):
   - Git Bash: `./mini-launcher --install-bash-completion`, luego reinicia la terminal.
   - PowerShell: `./mini-launcher --install-powershell-completion`, luego `. $PROFILE`.

---

## Guía de uso

### Listar los comandos disponibles

```text
mini-launcher --list
```

### Ejecutar un comando

Los parámetros se pasan como opciones largas:

```text
mini-launcher deploy --env dev --version 1.0
mini-launcher buscar --termino "python asyncio"
```

### Shell interactiva

Sin argumentos se abre un prompt `l>` con historial persistente y Tab:

```text
mini-launcher
```

Dentro: `list` para ver comandos, `help` para ayuda, `q` o `exit` para salir.

### Cómo se ve el autocompletado

```
l> dep█
       └─ Tab → completa el nombre del comando
l> deploy █
       └─ Tab → ofrece --env=  --version=  …
l> deploy --env█
       └─ Tab → si hay choices: dev, staging, prod …
l> deploy --env=dev --version=1.0█
```

La misma lógica funciona en **Git Bash** y **PowerShell** tras instalar los scripts de completado.

### Usar un fichero de configuración alternativo

```text
mini-launcher --config /ruta/mi_config.ini deploy --env prod
```

---

## Referencia de `commands.ini`

Toda la documentación sobre los modos (`shell`, `browser`, `open`, `exec`), parámetros, `choices`, `path`, `detach` y ejemplos está en:

**[docs/configuracion-ini.md](docs/configuracion-ini.md)**

---

## Accesos directos de Windows

En Windows puedes indexar una carpeta de accesos directos (`.lnk`) y scripts (`.cmd`, `.bat`) y convertirlos automáticamente en comandos invocables, sin declararlos uno a uno. En la sección `[mini-launcher]` de `commands.ini`:

```ini
[mini-launcher]
shortcuts_dir = C:\Users\TU_USUARIO\Desktop\Accesos Directos
```

- Cada fichero se lanza con `mode = open`, como un doble clic: un `.lnk` resuelve destino, argumentos y directorio de trabajo, y un script abre su propia consola.
- El nombre del comando se deriva del fichero en **minúsculas-con-guiones**: `Google Chrome.lnk` → `google-chrome`, `db.cmd` → `db`.
- Si un acceso directo coincide de nombre con un comando definido a mano, **gana el del INI**.
- Admite varias carpetas separadas por coma o salto de línea. Solo tiene efecto en Windows.

Detalles en [docs/configuracion-ini.md](docs/configuracion-ini.md#indexado-de-accesos-directos-windows).

---

## Modo residente (Windows)

Como *Executor*: mini-launcher queda arrancado en segundo plano y **Alt+Espacio** muestra al instante el prompt `l>` (con el mismo Tab, `--param` y `choices`). Al lanzar un comando la ventana se esconde.

```text
mini-launcher --resident              # arranca el modo residente (se esconde en seguida)
mini-launcher --install-autostart     # que arranque solo al iniciar sesión
mini-launcher --uninstall-autostart
```

- Si lo lanzas desde Windows Terminal se relanza solo en una consola clásica (`conhost`), que es la que se puede mostrar y esconder.
- Solo hay una instancia: lanzarlo de nuevo muestra la ventana de la que ya está corriendo.
- **Cuándo se esconde:** los comandos que *abren algo* (`browser`, `open`, accesos directos y `exec` con `detach`) la esconden; los que *muestran algo* (`shell` y `exec` sin `detach`) la dejan visible con su salida. Se cambia por comando con `keep_open = true|false`. Si un comando falla, se queda visible con el error.
- **Teclas y comandos internos:** `Esc` (o `q`, `exit`) esconde · Alt+Espacio con la ventana visible también la esconde · `reload` vuelve a leer `commands.ini` · `quit-resident` termina el proceso.
- **Aspecto:** por defecto fuente `CaskaydiaCove NFM` y tema Catppuccin Macchiato. Se configuran en `[mini-launcher]` con `hotkey`, `font`, `font_size`, `theme` y `palette` (véase [docs/configuracion-ini.md](docs/configuracion-ini.md#sección-mini-launcher-opcional)).

La ventana **recuerda su posición, su tamaño y el tamaño de letra** (cámbialo con Ctrl+rueda o desde *Propiedades*) entre usos y entre arranques. Se guardan en `.resident_state.json`, junto al ejecutable. Si cambias `font_size` en el INI, manda el INI. Para volver a los valores por defecto, borra ese fichero.

Si Alt+Espacio está ocupado (por ejemplo por Executor), la ventana lo avisa: cierra el otro programa o elige otro `hotkey`.

---

## Plugin para Zsh / oh-my-zsh

El plugin expone cada comando de `commands.ini` como una función zsh con autocompletado nativo (Tab). Dado que los comandos son personales, el plugin se genera en local a partir de tu propia configuración.

### Instalar

**1.** Descarga el binario desde la [página de releases](../../releases) y colócalo en tu `PATH`.

**2.** Genera e instala el plugin:

```zsh
mini-launcher --install-omz-plugin
```

Esto crea `~/.oh-my-zsh/custom/plugins/mini-launcher/mini-launcher.plugin.zsh`.

**3.** Añade `mini-launcher` a la lista de plugins en `~/.zshrc`:

```zsh
plugins=(... mini-launcher)
```

**4.** Recarga el shell:

```zsh
source ~/.zshrc
```

### Actualizar el plugin tras cambiar `commands.ini`

```zsh
mini-launcher --install-omz-plugin
source ~/.zshrc
```

---

## Construcción del binario (desarrolladores)

```text
pip install ".[build]"
```

- **Windows:** `.\scripts\build_windows.ps1`
- **Linux / macOS:** `chmod +x scripts/build_unix.sh && ./scripts/build_unix.sh`

El resultado queda en `dist/mini-launcher` (o `.exe` en Windows).

El workflow [`.github/workflows/release.yml`](.github/workflows/release.yml) compila en paralelo para Windows, Linux y macOS al hacer push de un tag `vX.Y.Z`.