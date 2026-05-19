import sys
import os
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tts_from_text import _strip_header, load_chapters_from_dir


def test_strip_header_extracts_title_and_body():
    content = "# Capítulo 1 — El Inicio\n\nEste es el texto del capítulo."
    title, body = _strip_header(content)
    assert title == "Capítulo 1 — El Inicio"
    assert body == "Este es el texto del capítulo."


def test_strip_header_handles_multiple_blank_lines_after_title():
    content = "# Título\n\n\n\nCuerpo del texto."
    title, body = _strip_header(content)
    assert title == "Título"
    assert body == "Cuerpo del texto."


def test_strip_header_no_header_returns_empty_title():
    content = "Solo texto, sin encabezado."
    title, body = _strip_header(content)
    assert title == ""
    assert body == "Solo texto, sin encabezado."


def test_load_chapters_from_dir_reads_in_order_and_skips_index():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "chapter_02_Segundo.txt").write_text(
            "# Segundo\n\nCuerpo del segundo.", encoding="utf-8"
        )
        (d / "chapter_01_Primero.txt").write_text(
            "# Primero\n\nCuerpo del primero.", encoding="utf-8"
        )
        # The chapters.txt index should be ignored
        (d / "chapters.txt").write_text("Table of contents...", encoding="utf-8")

        items = load_chapters_from_dir(d)

        # Sorted alphabetically by filename
        assert len(items) == 2
        mp3_1, ch_1 = items[0]
        mp3_2, ch_2 = items[1]
        assert mp3_1.name == "chapter_01_Primero.mp3"
        assert mp3_2.name == "chapter_02_Segundo.mp3"
        assert ch_1.title == "Primero"
        assert ch_2.title == "Segundo"
        assert ch_1.text == "Cuerpo del primero."


def test_load_chapters_from_dir_skips_empty_files():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "chapter_01_Vacio.txt").write_text("# Vacío\n\n", encoding="utf-8")
        (d / "chapter_02_OK.txt").write_text(
            "# OK\n\nContenido.", encoding="utf-8"
        )
        items = load_chapters_from_dir(d)
        assert len(items) == 1
        assert items[0][1].title == "OK"


def test_load_chapters_from_dir_falls_back_to_filename_when_no_header():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "chapter_01_SinEncabezado.txt").write_text(
            "Solo contenido, sin línea de título.", encoding="utf-8"
        )
        items = load_chapters_from_dir(d)
        assert len(items) == 1
        _, ch = items[0]
        assert ch.title == "chapter_01_SinEncabezado"
        assert ch.text == "Solo contenido, sin línea de título."
