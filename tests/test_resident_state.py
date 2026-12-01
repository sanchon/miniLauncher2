"""Posición, tamaño y letra de la ventana residente recordados entre arranques."""
import json

from launcher_resident import load_window_state, save_window_state


def test_sin_fichero_usa_el_ini(tmp_path):
    assert load_window_state(tmp_path / "no.json", 22) == (None, 22)


def test_ida_y_vuelta(tmp_path):
    p = tmp_path / "s.json"
    save_window_state(p, (10, 20, 900, 320), 30, 22)
    assert load_window_state(p, 22) == ((10, 20, 900, 320), 30)


def test_si_cambia_font_size_en_el_ini_gana_el_ini(tmp_path):
    p = tmp_path / "s.json"
    save_window_state(p, (10, 20, 900, 320), 30, 22)
    assert load_window_state(p, 18) == ((10, 20, 900, 320), 18)


def test_fichero_corrupto_usa_el_ini(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{no es json", encoding="utf-8")
    assert load_window_state(p, 22) == (None, 22)


def test_rect_mal_formado_se_ignora(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"rect": [1, 2], "font_size": 30, "ini_font_size": 22}), encoding="utf-8")
    assert load_window_state(p, 22) == (None, 30)


def test_guardar_sin_rect_conserva_el_anterior(tmp_path):
    p = tmp_path / "s.json"
    save_window_state(p, (10, 20, 900, 320), 30, 22)
    save_window_state(p, None, 24, 22)
    assert load_window_state(p, 22) == ((10, 20, 900, 320), 24)
