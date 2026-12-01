"""Opciones de CLI del modo residente, instancia única y autoarranque."""
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from launcher import main
from launcher_resident import autostart_command, install_autostart, start_resident, uninstall_autostart


@pytest.mark.skipif(os.name == "nt", reason="comprueba el error fuera de Windows")
@pytest.mark.parametrize("opcion", ["--resident", "--install-autostart", "--uninstall-autostart"])
def test_opciones_fuera_de_windows_fallan(runner, ini_path, opcion):
    r = runner.invoke(main, ["--config", str(ini_path), opcion])
    assert r.exit_code == 1
    assert "solo está disponible en Windows" in r.output


def test_autostart_command_por_defecto(tmp_path):
    exe, default = tmp_path / "mini-launcher.exe", tmp_path / "commands.ini"
    target, args = autostart_command(exe, None, default, default)
    assert target.lower().endswith("conhost.exe")
    assert args == f'"{exe}" --resident'


def test_autostart_command_entrecomilla_rutas_con_espacios(tmp_path):
    base = tmp_path / "Mis cosas"
    exe, cfg_ini = base / "mini-launcher.exe", base / "otra config.ini"
    _, args = autostart_command(exe, None, cfg_ini, tmp_path / "commands.ini")
    assert args == f'"{exe}" --resident --config "{cfg_ini.resolve()}"'


def test_autostart_command_modo_desarrollo(tmp_path):
    py, script, default = tmp_path / "python.exe", tmp_path / "launcher.py", tmp_path / "commands.ini"
    _, args = autostart_command(py, script, default, default)
    assert args == f'"{py}" "{script}" --resident'


def fake_win(own_console=True, first=True):
    win = MagicMock()
    win.has_own_console_window.return_value = own_console
    win.InstanceGuard.return_value.is_first.return_value = first
    return win


def test_segunda_instancia_avisa_y_sale(cfg, ini_path):
    win = fake_win(first=False)
    with patch("launcher_resident.run_resident") as run:
        assert start_resident(cfg, ini_path, ["exe", "--resident"], win) == 0
    win.InstanceGuard.return_value.notify_first.assert_called_once()
    run.assert_not_called()


def test_sin_conhost_propio_se_relanza(cfg, ini_path):
    win = fake_win(own_console=False)
    with patch("launcher_resident.run_resident") as run:
        assert start_resident(cfg, ini_path, ["exe", "--resident"], win) == 0
    win.relaunch_in_conhost.assert_called_once_with(["exe", "--resident"])
    win.InstanceGuard.assert_not_called()
    run.assert_not_called()


def test_primera_instancia_arranca_bucle(cfg, ini_path):
    win = fake_win()
    with patch("launcher_resident.run_resident", return_value=0) as run:
        assert start_resident(cfg, ini_path, [], win) == 0
    win.InstanceGuard.return_value.on_notify.assert_called_once_with(win.show_window)
    run.assert_called_once_with(cfg, ini_path, win)


def test_install_autostart_crea_lnk(tmp_path):
    win = MagicMock()
    win.startup_folder.return_value = tmp_path
    exe = tmp_path / "mini-launcher.exe"
    assert install_autostart(win, exe, None, tmp_path / "commands.ini", tmp_path / "commands.ini") == 0
    lnk, target, args = win.create_shortcut.call_args[0]
    assert lnk == tmp_path / "mini-launcher.lnk" and args == f'"{exe}" --resident'


def test_uninstall_autostart_borra_lnk(tmp_path):
    win = MagicMock()
    win.startup_folder.return_value = tmp_path
    (tmp_path / "mini-launcher.lnk").write_text("x")
    assert uninstall_autostart(win) == 0
    assert not (tmp_path / "mini-launcher.lnk").exists()


def test_uninstall_autostart_sin_lnk_no_falla(tmp_path, capsys):
    win = MagicMock()
    win.startup_folder.return_value = tmp_path
    assert uninstall_autostart(win) == 0
    assert "No había" in capsys.readouterr().out
