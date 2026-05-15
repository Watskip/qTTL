import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tts_book import _sanitize_title, _output_filename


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
