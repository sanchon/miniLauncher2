"""Claves del modo residente en [mini-launcher] y keep_open por comando."""
from pathlib import Path

import pytest

from launcher import load_config


def ini(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "commands.ini"
    p.write_text(content, encoding="utf-8")
    return p


def test_resident_por_defecto(cfg):
    assert cfg["resident"] == {
        "hotkey": "alt+space",
        "font": "CaskaydiaCove NFM",
        "font_size": 22,
        "theme": "catppuccin-macchiato",
        "palette": "",
    }


def test_resident_lee_claves(tmp_path):
    p = ini(tmp_path, (
        "[mini-launcher]\n"
        "hotkey = ctrl+shift+k\n"
        "font = Cascadia Mono \n"
        "font_size = 18\n"
        "theme = otro\n"
        "palette = #000000, #111111\n"
        "[x]\ntemplate = echo x\n"
    ))
    assert load_config(p)["resident"] == {
        "hotkey": "ctrl+shift+k",
        "font": "Cascadia Mono",
        "font_size": 18,
        "theme": "otro",
        "palette": "#000000, #111111",
    }


def test_font_size_no_numerico_es_error(tmp_path):
    p = ini(tmp_path, "[mini-launcher]\nfont_size = grande\n[x]\ntemplate = echo x\n")
    with pytest.raises(ValueError, match="font_size"):
        load_config(p)


def test_keep_open_por_defecto_none(cfg):
    assert cfg["commands"]["deploy"]["keep_open"] is None


@pytest.mark.parametrize("raw,esperado", [
    ("true", True), ("yes", True), ("1", True), ("on", True),
    ("false", False), ("no", False), ("0", False), ("off", False),
])
def test_keep_open_lee_valor(tmp_path, raw, esperado):
    p = ini(tmp_path, f"[x]\ntemplate = echo x\nkeep_open = {raw}\n")
    assert load_config(p)["commands"]["x"]["keep_open"] is esperado


def test_keep_open_invalido_es_error(tmp_path):
    p = ini(tmp_path, "[x]\ntemplate = echo x\nkeep_open = quizas\n")
    with pytest.raises(ValueError, match="x"):
        load_config(p)
