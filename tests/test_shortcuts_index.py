"""Indexado de accesos directos y scripts (.lnk, .cmd, .bat) de shortcuts_dir."""
from launcher import index_shortcut_commands


def carpeta(tmp_path, *nombres):
    for n in nombres:
        (tmp_path / n).write_text("x")
    return [str(tmp_path)]


def test_indexa_lnk_cmd_y_bat(tmp_path):
    cmds = index_shortcut_commands(carpeta(tmp_path, "Google Chrome.lnk", "db.cmd", "Cmder.bat"), windows=True)
    assert sorted(cmds) == ["cmder", "db", "google-chrome"]
    assert cmds["db"]["mode"] == "open"
    assert cmds["db"]["template"] == str((tmp_path / "db.cmd").resolve())
    assert cmds["db"]["shortcut"] is True


def test_descripcion_distingue_script_de_acceso_directo(tmp_path):
    cmds = index_shortcut_commands(carpeta(tmp_path, "Google Chrome.lnk", "db.cmd"), windows=True)
    assert cmds["google-chrome"]["description"] == "Acceso directo: Google Chrome"
    assert cmds["db"]["description"] == "Script: db.cmd"


def test_ignora_otras_extensiones(tmp_path):
    cmds = index_shortcut_commands(carpeta(tmp_path, "mini-launcher.exe", "notas.txt", "x.ps1"), windows=True)
    assert cmds == {}


def test_extension_sin_distinguir_mayusculas(tmp_path):
    assert "simbolosys" in index_shortcut_commands(carpeta(tmp_path, "simbolosys.BAT"), windows=True)


def test_mismo_nombre_con_distinta_extension_no_se_pisa(tmp_path):
    cmds = index_shortcut_commands(carpeta(tmp_path, "chrome.cmd", "chrome.lnk"), windows=True)
    assert sorted(cmds) == ["chrome", "chrome-2"]


def test_fuera_de_windows_no_indexa(tmp_path):
    assert index_shortcut_commands(carpeta(tmp_path, "db.cmd"), windows=False) == {}
