"""Bucle del modo residente con dobles de la capa Win32 y de prompt_toolkit."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from launcher_resident import load_window_state, run_resident, save_window_state


class FakeListener:
    def __init__(self, win, mods, vk, on_hotkey):
        self.win, self.on_hotkey = win, on_hotkey
        win.listener = self

    def start(self):
        return self.win.hotkey_ok


class FakeWin:
    def __init__(self, applied_font=None, hotkey_ok=True, visible=False):
        self.calls: list[str] = []
        self.applied_font = applied_font
        self.hotkey_ok = hotkey_ok
        self.visible = visible
        self.listener = None
        self.saved_rect = None
        self.font_px = None
        self.rect_al_esconder = (5, 6, 700, 200)
        win = self

        class _Listener(FakeListener):
            def __init__(self, mods, vk, on_hotkey):
                super().__init__(win, mods, vk, on_hotkey)

        self.HotkeyListener = _Listener

    def enable_vt(self):
        self.calls.append("enable_vt")

    def apply_palette(self, colors):
        self.calls.append("apply_palette")

    def apply_font(self, face, px):
        self.calls.append("apply_font")
        self.font_px = px
        return self.applied_font or face

    def current_font_size(self):
        return self.font_px

    def get_saved_rect(self):
        return self.saved_rect

    def set_saved_rect(self, rect):
        self.saved_rect = rect

    def show_window(self):
        self.calls.append("show_window")
        self.visible = True

    def hide_window(self):
        self.calls.append("hide_window")
        if self.visible:
            self.saved_rect = self.rect_al_esconder
        self.visible = False

    def is_window_visible(self):
        return self.visible


class FakeSession:
    """``prompt`` devuelve las líneas en orden; un callable se ejecuta como si
    ocurriera mientras se espera la línea. Al acabar, EOFError."""

    def __init__(self, lines, **kwargs):
        self.lines = list(lines)
        self.kwargs = kwargs
        self.completer = kwargs.get("completer")
        self.app = SimpleNamespace(loop=None, current_buffer=MagicMock())

    def prompt(self, *_a, **_k):
        while self.lines:
            item = self.lines.pop(0)
            if callable(item):
                item()
                continue
            return item
        raise EOFError


def sesion(lines):
    holder = {}

    def factory(**kwargs):
        holder["s"] = FakeSession(lines, **kwargs)
        return holder["s"]

    factory.holder = holder
    return factory


def test_arranque_esconde_ventana(cfg, ini_path):
    win = FakeWin()
    assert run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion([])) == 0
    assert win.calls[:3] == ["enable_vt", "apply_palette", "apply_font"]
    assert "hide_window" in win.calls


def test_atajo_ocupado_avisa_y_sale_1(cfg, ini_path, capsys, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: "")
    win = FakeWin(hotkey_ok=False)
    assert run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion([])) == 1
    assert "No se pudo registrar el atajo alt+space" in capsys.readouterr().out
    assert "show_window" in win.calls


def test_atajo_invalido_avisa_y_sale_1(cfg, ini_path, capsys, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: "")
    cfg["resident"]["hotkey"] = "alt+nada"
    assert run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=FakeWin(), session_factory=sesion([])) == 1
    assert "Atajo inválido" in capsys.readouterr().out


def test_fuente_no_disponible_avisa_y_no_esconde(cfg, ini_path, capsys):
    win = FakeWin(applied_font="Courier New")
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion([]))
    out = capsys.readouterr().out
    assert "CaskaydiaCove NFM" in out and "Courier New" in out
    assert "hide_window" not in win.calls


def test_tema_desconocido_avisa(cfg, ini_path, capsys):
    cfg["resident"]["theme"] = "solarized"
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=FakeWin(), session_factory=sesion([]))
    assert "solarized" in capsys.readouterr().out


def test_comando_que_abre_esconde(cfg, ini_path):
    win = FakeWin()
    with patch("launcher.run_command", return_value=0):
        run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion(["buscar hola"]))
    assert win.calls.count("hide_window") == 2  # arranque + tras el comando


def test_comando_que_muestra_no_esconde(cfg, ini_path):
    win = FakeWin()
    with patch("launcher.run_command", return_value=0):
        run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion(["deploy dev 1.0"]))
    assert win.calls.count("hide_window") == 1  # solo el del arranque


def test_quit_resident_devuelve_0(cfg, ini_path):
    s = sesion(["quit-resident", "nunca"])
    assert run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=FakeWin(), session_factory=s) == 0
    assert s.holder["s"].lines == ["nunca"]


def test_hotkey_oculta_muestra(cfg, ini_path):
    win = FakeWin()
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion([lambda: win.listener.on_hotkey()]))
    assert win.calls[-1] == "show_window"


def test_hotkey_visible_esconde_y_vacia_linea(cfg, ini_path):
    win = FakeWin()
    s = sesion([lambda: win.show_window(), lambda: win.listener.on_hotkey()])
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=s)
    assert win.calls[-1] == "hide_window"
    s.holder["s"].app.current_buffer.reset.assert_called_once()


def test_hotkey_ignorado_si_hay_comando_en_marcha(cfg, ini_path):
    win = FakeWin()
    marcas = {}

    def comando(*_):
        marcas["antes"] = len(win.calls)
        win.listener.on_hotkey()
        marcas["despues"] = len(win.calls)
        return 0

    with patch("launcher.run_command", side_effect=comando):
        run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=win, session_factory=sesion(["deploy dev 1.0"]))
    assert marcas["antes"] == marcas["despues"]


def test_reload_aplica_comandos_nuevos(cfg, ini_path, capsys):
    ini_path.write_text(ini_path.read_text(encoding="utf-8") + "\n[nuevo]\ntemplate = echo n\n", encoding="utf-8")
    s = sesion(["reload"])
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=FakeWin(), session_factory=s)
    assert "Recargado: 8 comandos." in capsys.readouterr().out
    assert "nuevo" in s.holder["s"].completer.cfg["commands"]


def test_reload_avisa_si_cambia_el_aspecto(cfg, ini_path, capsys):
    ini_path.write_text(ini_path.read_text(encoding="utf-8").replace(
        "[mini-launcher]\n", "[mini-launcher]\nfont_size = 30\n"), encoding="utf-8")
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=FakeWin(), session_factory=sesion(["reload"]))
    assert "Reinicia" in capsys.readouterr().out


def test_reload_con_ini_roto_conserva_config(cfg, ini_path, capsys):
    ini_path.write_text(ini_path.read_text(encoding="utf-8") + "\n[roto]\nmode = raro\ntemplate = x\n", encoding="utf-8")
    run_resident(cfg, ini_path, state_path=ini_path.parent / 'st.json', win=FakeWin(), session_factory=sesion(["reload", "list"]))
    out = capsys.readouterr().out
    assert "No se pudo recargar" in out
    assert "deploy" in out.split("No se pudo recargar")[1]


def test_arranca_con_rect_y_letra_guardados(cfg, ini_path):
    st = ini_path.parent / "st.json"
    save_window_state(st, (1, 2, 800, 300), 28, 22)
    win = FakeWin()
    run_resident(cfg, ini_path, state_path=st, win=win, session_factory=sesion([]))
    assert win.font_px == 28
    assert win.saved_rect == (1, 2, 800, 300)


def test_al_esconder_guarda_rect_y_letra(cfg, ini_path):
    st = ini_path.parent / "st.json"
    win = FakeWin()
    with patch("launcher.run_command", return_value=0):
        run_resident(cfg, ini_path, state_path=st, win=win,
                     session_factory=sesion([lambda: win.show_window(), "buscar hola"]))
    assert load_window_state(st, 22) == ((5, 6, 700, 200), 22)


def test_quit_resident_guarda_estado(cfg, ini_path):
    st = ini_path.parent / "st.json"
    win = FakeWin()
    win.font_px = 26
    run_resident(cfg, ini_path, state_path=st, win=win,
                 session_factory=sesion([lambda: win.show_window(), "quit-resident"]))
    assert load_window_state(st, 22)[0] == (5, 6, 700, 200)


def test_esconder_al_arrancar_no_pisa_el_rect_guardado(cfg, ini_path):
    st = ini_path.parent / "st.json"
    save_window_state(st, (1, 2, 800, 300), 22, 22)
    win = FakeWin(visible=True)  # conhost recién abierto, en su posición por defecto
    run_resident(cfg, ini_path, state_path=st, win=win, session_factory=sesion([]))
    assert win.saved_rect == (1, 2, 800, 300)
