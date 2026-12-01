"""Lógica del modo residente que no depende de Windows."""
import sys
from unittest.mock import patch

import pytest

from launcher_resident import (
    DEFAULT_THEME,
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    THEMES,
    handle_line,
    hides_after_success,
    palette_style,
    parse_hotkey,
    resolve_palette,
)

# ---------------------------------------------------------------------------
# parse_hotkey
# ---------------------------------------------------------------------------


def test_parse_hotkey_alt_space():
    assert parse_hotkey("alt+space") == (MOD_ALT, 0x20)


def test_parse_hotkey_ignora_mayusculas_y_espacios():
    assert parse_hotkey(" Ctrl + Shift + K ") == (MOD_CONTROL | MOD_SHIFT, ord("K"))


def test_parse_hotkey_f12():
    assert parse_hotkey("win+f12") == (MOD_WIN, 0x7B)


def test_parse_hotkey_digito():
    assert parse_hotkey("alt+1") == (MOD_ALT, ord("1"))


@pytest.mark.parametrize("spec", ["", "alt", "alt+space+k", "alt+nada", "f25"])
def test_parse_hotkey_invalido(spec):
    with pytest.raises(ValueError, match="Atajo inválido"):
        parse_hotkey(spec)


# ---------------------------------------------------------------------------
# resolve_palette / palette_style
# ---------------------------------------------------------------------------

PROPIA = ",".join(f"#{i:02x}{i:02x}{i:02x}" for i in range(16))


def test_palette_por_defecto():
    assert resolve_palette("catppuccin-macchiato", "") == (THEMES["catppuccin-macchiato"], [])


def test_catppuccin_valores_exactos():
    assert THEMES[DEFAULT_THEME][0] == "#24273A"
    assert THEMES[DEFAULT_THEME][7] == "#CAD3F5"
    assert THEMES[DEFAULT_THEME][15] == "#A5ADCB"
    assert len(THEMES[DEFAULT_THEME]) == 16


def test_tema_desconocido_avisa_y_usa_default():
    colors, avisos = resolve_palette("solarized", "")
    assert colors == THEMES[DEFAULT_THEME]
    assert len(avisos) == 1 and "solarized" in avisos[0]


def test_palette_propia_gana():
    colors, avisos = resolve_palette("catppuccin-macchiato", PROPIA)
    assert colors == [f"#{i:02X}{i:02X}{i:02X}" for i in range(16)]
    assert avisos == []


def test_palette_con_15_colores_avisa():
    quince = ",".join(PROPIA.split(",")[:15])
    colors, avisos = resolve_palette("catppuccin-macchiato", quince)
    assert colors == THEMES[DEFAULT_THEME]
    assert len(avisos) == 1 and "palette" in avisos[0]


def test_palette_style_usa_colores():
    style = palette_style(THEMES[DEFAULT_THEME])
    assert "#5b6078" in str(style.style_rules).lower()


# ---------------------------------------------------------------------------
# hides_after_success
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cmd,esperado", [
    ("buscar", True), ("abrir", True), ("editor", True), ("deploy", False), ("git_log", False),
])
def test_hides_after_success_por_modo(cfg, cmd, esperado):
    assert hides_after_success(cfg["commands"][cmd]) is esperado


def test_keep_open_true_manda(cfg):
    cfg["commands"]["buscar"]["keep_open"] = True
    assert hides_after_success(cfg["commands"]["buscar"]) is False


def test_keep_open_false_manda(cfg):
    cfg["commands"]["deploy"]["keep_open"] = False
    assert hides_after_success(cfg["commands"]["deploy"]) is True


# ---------------------------------------------------------------------------
# handle_line
# ---------------------------------------------------------------------------


def test_comando_que_abre_con_exito_esconde(cfg):
    with patch("launcher.run_command", return_value=0):
        assert handle_line(cfg, "buscar hola") == ("hide", "")


def test_comando_que_muestra_con_exito_queda_visible(cfg):
    with patch("launcher.run_command", return_value=0):
        assert handle_line(cfg, "deploy dev 1.0") == ("show", "")


def test_comando_que_falla_muestra_error_sin_limpiar(cfg):
    with patch("launcher.click.clear") as clear:
        accion, texto = handle_line(cfg, "deploy")
    assert accion == "show"
    assert "Faltan parámetros" in texto
    clear.assert_not_called()


def test_salida_de_python_no_se_cuela_en_consola(cfg, capsys):
    def ruidoso(*_):
        print("Ejecutando (shell): algo")
        return 0

    with patch("launcher.run_command", side_effect=ruidoso):
        handle_line(cfg, "deploy dev 1.0")
    assert capsys.readouterr().out == ""


def test_comando_desconocido_muestra_error(cfg):
    accion, texto = handle_line(cfg, "noexiste")
    assert accion == "show" and "desconocido" in texto


@pytest.mark.parametrize("linea", ["q", "exit", "quit", " q "])
def test_salir_solo_esconde(cfg, linea):
    assert handle_line(cfg, linea) == ("hide", "")


def test_quit_resident(cfg):
    assert handle_line(cfg, "quit-resident") == ("quit", "")


def test_reload(cfg):
    assert handle_line(cfg, "reload") == ("reload", "")


def test_list_queda_visible(cfg):
    accion, texto = handle_line(cfg, "list")
    assert accion == "show" and "deploy" in texto


def test_help_menciona_comandos_residentes(cfg):
    accion, texto = handle_line(cfg, "help")
    assert accion == "show" and "reload" in texto and "quit-resident" in texto


def test_linea_vacia_no_esconde(cfg):
    assert handle_line(cfg, "   ") == ("show", "")
