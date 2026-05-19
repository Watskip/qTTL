import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import tempfile
from pathlib import Path

from tts_book import (
    _sanitize_title,
    _output_filename,
    _text_filename,
    _write_chapter_texts,
    Chapter,
)


def test_sanitize_title_basic():
    assert _sanitize_title("Capítulo 1: El Inicio") == "Capitulo_1_El_Inicio"


def test_sanitize_title_truncates():
    long = "A" * 60
    assert len(_sanitize_title(long)) <= 40


def test_sanitize_title_strips_specials():
    assert _sanitize_title("¿Qué pasa?") == "Que_pasa"


def test_output_filename_format():
    name = _output_filename(3, "Capítulo 3")
    assert name == "chapter_03_Capitulo_3.mp3"


def test_output_filename_fallback():
    name = _output_filename(1, "full_book")
    assert name == "chapter_01_full_book.mp3"


def test_text_filename_matches_audio():
    assert _text_filename(3, "Capítulo 3") == "chapter_03_Capitulo_3.txt"


def test_write_chapter_texts_creates_files_and_index():
    chapters = [
        Chapter(title="Capítulo 1 — Inicio", text="Texto del capítulo uno."),
        Chapter(title="Capítulo 2 — Final", text="Texto del capítulo dos."),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        _write_chapter_texts(chapters, out)

        # Per-chapter text files exist with title header and body
        f1 = out / "chapter_01_Capitulo_1_Inicio.txt"
        assert f1.exists()
        body = f1.read_text(encoding="utf-8")
        assert "# Capítulo 1 — Inicio" in body
        assert "Texto del capítulo uno." in body

        # chapters.txt index lists all chapters with text + audio filenames
        index = (out / "chapters.txt").read_text(encoding="utf-8")
        assert "Table of contents" in index
        assert "Capítulo 1 — Inicio" in index
        assert "Capítulo 2 — Final" in index
        assert "chapter_01_Capitulo_1_Inicio.txt" in index
        assert "chapter_01_Capitulo_1_Inicio.mp3" in index
