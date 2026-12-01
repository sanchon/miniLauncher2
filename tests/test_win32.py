"""Capa Win32 del modo residente. Solo se ejecuta en Windows."""
import os
import threading
import uuid

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="solo Windows")

if os.name == "nt":
    import launcher_win32
    from launcher_win32 import InstanceGuard, create_shortcut, startup_folder


def test_apply_font_devuelve_cadena():
    assert isinstance(launcher_win32.apply_font("Consolas", 16), str)


def test_instance_guard_segunda_no_es_primera():
    name = f"ml-test-{uuid.uuid4().hex}"
    a, b = InstanceGuard(name), InstanceGuard(name)
    assert a.is_first()
    assert not b.is_first()


def test_notify_llega_al_callback():
    name = f"ml-test-{uuid.uuid4().hex}"
    a, b = InstanceGuard(name), InstanceGuard(name)
    evento = threading.Event()
    a.on_notify(evento.set)
    b.notify_first()
    assert evento.wait(2)


def test_create_shortcut_crea_lnk(tmp_path):
    lnk = tmp_path / "x.lnk"
    create_shortcut(lnk, r"C:\Windows\System32\notepad.exe", '"C:\\ruta con espacios\\a.ini"')
    assert lnk.exists()


def test_startup_folder_termina_en_startup():
    assert startup_folder().name == "Startup"


def test_current_font_size_tras_apply_font():
    launcher_win32.apply_font("Consolas", 18)
    assert isinstance(launcher_win32.current_font_size(), int)


def test_saved_rect_ida_y_vuelta():
    launcher_win32.set_saved_rect((10, 20, 900, 320))
    assert launcher_win32.get_saved_rect() == (10, 20, 900, 320)
    launcher_win32.set_saved_rect(None)
    assert launcher_win32.get_saved_rect() is None
