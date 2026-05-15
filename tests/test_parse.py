import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tts_book import clean_text, detect_chapters, Chapter


def test_clean_text_dehyphenates():
    raw = "pro-\nceso de apren-\ndizaje"
    assert clean_text(raw) == "proceso de aprendizaje"


def test_clean_text_strips_lone_page_numbers():
    raw = "texto normal\n42\nmás texto"
    result = clean_text(raw)
    assert "42" not in result


def test_clean_text_fixes_ligatures():
    raw = "ﬁlter and ﬂow"
    assert clean_text(raw) == "filter and flow"


def test_detect_chapters_finds_capitulo():
    blocks = [
        {"text": "Capítulo 1\nEl Inicio", "size": 18.0, "body_size": 11.0},
        {"text": "Texto del capítulo uno.", "size": 11.0, "body_size": 11.0},
        {"text": "Capítulo 2\nEl Final", "size": 18.0, "body_size": 11.0},
        {"text": "Texto del capítulo dos.", "size": 11.0, "body_size": 11.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 2
    assert chapters[0].title.startswith("Capítulo 1")
    assert "Texto del capítulo uno" in chapters[0].text


def test_detect_chapters_fallback_single():
    blocks = [
        {"text": "Solo hay texto aquí.", "size": 11.0, "body_size": 11.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 1
    assert chapters[0].title == "full_book"
