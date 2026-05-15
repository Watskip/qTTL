import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tts_book import _split_into_chunks


def test_split_short_text_stays_whole():
    text = "Hola mundo. Este es un texto corto."
    chunks = _split_into_chunks(text, max_chars=4500)
    assert chunks == [text]


def test_split_long_text_respects_sentence_boundaries():
    sentence = "Esta es una oración bastante larga que se repite. "
    text = sentence * 100  # ~5000 chars
    chunks = _split_into_chunks(text, max_chars=4500)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= 4500
    # Reassembled text should contain all the content
    reassembled = " ".join(c.strip() for c in chunks)
    assert len(reassembled) >= len(text) - 10


def test_split_no_sentence_boundary_falls_back_to_word():
    # A single run-on with no punctuation
    text = "palabra " * 700  # ~4900 chars, no sentence boundary
    chunks = _split_into_chunks(text, max_chars=4500)
    assert all(len(c) <= 4500 for c in chunks)
