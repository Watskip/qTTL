import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tts_book import clean_text, detect_chapters, Chapter, _expand_bible_refs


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


def test_clean_text_strips_urls_and_isbns():
    raw = "Visita https://example.com para más. ISBN 978-3-16-148410-0 es el código."
    out = clean_text(raw)
    assert "https://" not in out
    assert "ISBN" not in out


def test_expand_bible_refs_simple():
    assert _expand_bible_refs("Mt 5:3") == "Mateo 5, 3"
    assert _expand_bible_refs("Jn 3:16") == "Juan 3, 16"
    assert _expand_bible_refs("Ro 8:28") == "Romanos 8, 28"


def test_expand_bible_refs_ranges():
    assert _expand_bible_refs("Ro 8:28-30") == "Romanos 8, 28 al 30"
    assert _expand_bible_refs("Mt 5:3–12") == "Mateo 5, 3 al 12"


def test_expand_bible_refs_numbered_books():
    assert _expand_bible_refs("1 Co 13:4-7") == "Primera de Corintios 13, 4 al 7"
    assert _expand_bible_refs("2 Ti 3:16") == "Segunda de Timoteo 3, 16"
    assert _expand_bible_refs("1Jn 4:8") == "Primera de Juan 4, 8"


def test_expand_bible_refs_lists():
    assert _expand_bible_refs("Sal 23:1, 4") == "Salmos 23, 1, 4"


def test_expand_bible_refs_in_sentence():
    src = "Como dice Pablo en Ro 8:28, todas las cosas ayudan a bien."
    out = _expand_bible_refs(src)
    assert "Romanos 8, 28" in out
    assert "Ro 8:28" not in out


def test_expand_bible_refs_handles_period_without_space():
    """References like 'Sal.33:10' and '1 Ti.6:16' (period, no space) expand cleanly."""
    assert _expand_bible_refs("Sal.33:10-11") == "Salmos 33, 10 al 11"
    assert _expand_bible_refs("1 Ti.6:16") == "Primera de Timoteo 6, 16"
    assert _expand_bible_refs("Mt. 5:3") == "Mateo 5, 3"


def test_expand_bible_refs_does_not_match_mid_word():
    # "Pretérito" shouldn't be touched even though it contains "Pr"
    src = "El pretérito 5:3 no es una referencia bíblica."
    out = _expand_bible_refs(src)
    assert "pretérito" in out  # untouched
    # But standalone "Pr 3:5" still expands
    assert _expand_bible_refs("Pr 3:5") == "Proverbios 3, 5"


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


def test_detect_chapters_skips_footnote_blocks():
    """Footnote-sized blocks should be dropped from chapter text."""
    blocks = [
        {"text": "Capítulo 1", "size": 20.0, "body_size": 11.0, "max_size": 20.0, "is_footnote": False},
        {"text": "Texto del cuerpo del capítulo.", "size": 11.0, "body_size": 11.0, "max_size": 20.0, "is_footnote": False},
        # Footnote block at the bottom of the page — should be skipped
        {"text": "1. Lambert, Heath. Counseling, p. 42.", "size": 8.0, "body_size": 11.0, "max_size": 20.0, "is_footnote": True},
        {"text": "Más texto del capítulo.", "size": 11.0, "body_size": 11.0, "max_size": 20.0, "is_footnote": False},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 1
    assert "Lambert" not in chapters[0].text
    assert "Counseling" not in chapters[0].text
    assert "Texto del cuerpo del capítulo" in chapters[0].text
    assert "Más texto del capítulo" in chapters[0].text


def test_detect_chapters_drop_cap_before_chapter_heading():
    """Real PDFs often place the decorative drop cap as the FIRST block,
    BEFORE the 'Capítulo N' heading. It should still attach to the body
    of the chapter being started, not be discarded."""
    blocks = [
        # Drop cap "L" comes FIRST, even before the chapter heading
        {"text": "L", "size": 43.0, "body_size": 15.0, "max_size": 43.0, "is_footnote": False},
        # Then the chapter heading
        {"text": "Capítulo 1", "size": 25.0, "body_size": 15.0, "max_size": 43.0, "is_footnote": False},
        # Subtitle
        {"text": "La Consejería y la Teología", "size": 25.0, "body_size": 15.0, "max_size": 43.0, "is_footnote": False},
        # Body — missing its first letter "L"
        {"text": "a consejería es una disciplina.", "size": 15.0, "body_size": 15.0, "max_size": 43.0, "is_footnote": False},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 1
    assert chapters[0].title.startswith("Capítulo 1")
    # The drop cap should have crossed the heading and attached to body
    assert "La consejería es una disciplina" in chapters[0].text


def test_detect_chapters_absorbs_drop_cap_into_body():
    """A 1-character oversized block (drop cap) should be prepended to the next body block."""
    blocks = [
        {"text": "Capítulo 1", "size": 20.0, "body_size": 11.0, "max_size": 30.0, "is_footnote": False},
        # Drop cap "L" — much bigger than body, single letter
        {"text": "L", "size": 30.0, "body_size": 11.0, "max_size": 30.0, "is_footnote": False},
        # Body block that's missing its first letter
        {"text": "a consejería es una disciplina.", "size": 11.0, "body_size": 11.0, "max_size": 30.0, "is_footnote": False},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 1
    # The drop cap should be reattached so the body reads naturally
    assert "La consejería es una disciplina" in chapters[0].text


def test_detect_chapters_fallback_single():
    blocks = [
        {"text": "Solo hay texto aquí.", "size": 11.0, "body_size": 11.0, "max_size": 11.0},
    ]
    chapters = detect_chapters(blocks)
    assert len(chapters) == 1
    assert chapters[0].title == "full_book"
