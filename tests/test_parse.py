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
        {"text": "Capítulo 1\nEl Inicio", "size": 18.0, "body_size": 11.0, "max_size": 18.0},
        {"text": "Texto del capítulo uno.", "size": 11.0, "body_size": 11.0, "max_size": 18.0},
        {"text": "Capítulo 2\nEl Final", "size": 18.0, "body_size": 11.0, "max_size": 18.0},
        {"text": "Texto del capítulo dos.", "size": 11.0, "body_size": 11.0, "max_size": 18.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 2
    # Title now includes the wrapped second line: "Capítulo 1 El Inicio"
    assert chapters[0].title == "Capítulo 1 El Inicio"
    assert "Texto del capítulo uno" in chapters[0].text


def test_detect_chapters_ignores_subheadings():
    """Section subheadings (smaller than the largest font) are kept as body text."""
    blocks = [
        # Real chapter heading at the largest size in the doc
        {"text": "Capítulo 1\nIntroducción", "size": 20.0, "body_size": 11.0, "max_size": 20.0},
        {"text": "Texto introductorio.", "size": 11.0, "body_size": 11.0, "max_size": 20.0},
        # Subheading — bigger than body but not at top tier; should NOT split
        {"text": "I. Primer punto", "size": 14.0, "body_size": 11.0, "max_size": 20.0},
        {"text": "Más texto del primer punto.", "size": 11.0, "body_size": 11.0, "max_size": 20.0},
        # Another real chapter heading at top tier
        {"text": "Capítulo 2\nDesarrollo", "size": 20.0, "body_size": 11.0, "max_size": 20.0},
        {"text": "Texto del desarrollo.", "size": 11.0, "body_size": 11.0, "max_size": 20.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 2
    assert chapters[0].title == "Capítulo 1 Introducción"
    # Subheading content should be inside chapter 1, not split into its own chapter
    assert "Primer punto" in chapters[0].text
    assert "Más texto del primer punto" in chapters[0].text


def test_detect_chapters_merges_subtitle_into_title():
    """When a sub-heading-size block follows a chapter heading, it joins the title."""
    blocks = [
        # Chapter heading at top tier
        {"text": "Capítulo 1", "size": 20.0, "body_size": 11.0, "max_size": 20.0},
        # Subtitle: bigger than body, smaller than top — should merge into title
        {"text": "La Consejería y la Teología", "size": 14.0, "body_size": 11.0, "max_size": 20.0},
        # Body
        {"text": "Texto del capítulo.", "size": 11.0, "body_size": 11.0, "max_size": 20.0},
        # Another chapter
        {"text": "Capítulo 2", "size": 20.0, "body_size": 11.0, "max_size": 20.0},
        {"text": "El Desarrollo", "size": 14.0, "body_size": 11.0, "max_size": 20.0},
        {"text": "Más texto.", "size": 11.0, "body_size": 11.0, "max_size": 20.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 2
    assert chapters[0].title == "Capítulo 1 — La Consejería y la Teología"
    assert chapters[1].title == "Capítulo 2 — El Desarrollo"
    # Subtitle should NOT appear in the body text
    assert "La Consejería y la Teología" not in chapters[0].text


def test_detect_chapters_fallback_single():
    blocks = [
        {"text": "Solo hay texto aquí.", "size": 11.0, "body_size": 11.0, "max_size": 11.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 1
    assert chapters[0].title == "full_book"
