#!/usr/bin/env python3
"""PDF-to-Audiobook: extract chapters from PDF and synthesize each as MP3."""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import re
import statistics
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import List

import fitz  # PyMuPDF
import edge_tts

# Ensure Unicode output on Windows consoles (cp1252 chokes on → and accents)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class Chapter:
    title: str
    text: str = ""


# ---------------------------------------------------------------------------
# Text cleaning
# ---------------------------------------------------------------------------

_LIGATURES = str.maketrans(
    {
        "ﬁ": "fi",   # ﬁ
        "ﬂ": "fl",   # ﬂ
        "ﬃ": "ffi",  # ﬃ
        "ﬄ": "ffl",  # ﬄ
        "‘": "'",    # '
        "’": "'",    # '
        "“": '"',    # "
        "”": '"',    # "
        "–": "-",    # –
        "—": "-",    # —
        "…": "...",  # …
        # Drop Unicode superscript digits (typeset footnote markers).
        "⁰": "", "¹": "", "²": "", "³": "", "⁴": "",
        "⁵": "", "⁶": "", "⁷": "", "⁸": "", "⁹": "",
    }
)

_LONE_NUMBER = re.compile(r"^\s*\d{1,4}\s*$", re.MULTILINE)
# Hyphenated word broken across a line wrap. After joining lines with a space
# we see "pro- ceso" — patch back to "proceso".
_HYPHEN_BREAK = re.compile(r"(\w+)-\s+(\w+)")
# Trailing footnote reference: a sentence ends with ``.`` then a small number
# right against the punctuation (e.g. "...entre sí.1"). Strip the digit when
# followed by whitespace, newline, or end of text.
_TRAILING_FOOTNOTE_REF = re.compile(r"([.!?»\)])\d{1,3}(?=\s|$)")
_WHITESPACE = re.compile(r"[ \t]+")
_MULTI_NEWLINE = re.compile(r"\n{3,}")

# URLs and ISBN-style identifiers are TTS noise — strip them outright.
_URL_RE = re.compile(r"https?://\S+|www\.\S+")
_ISBN_RE = re.compile(r"\bISBN[-\s]*[\d\-Xx]{10,17}\b", re.IGNORECASE)

# ---------------------------------------------------------------------------
# Spanish Bible book abbreviation expansion
# ---------------------------------------------------------------------------
# Spoken-Spanish form of biblical book references. Numbered books expand to
# "Primera de…", "Segunda de…" because that reads naturally in audiobook form.
_BIBLE_BOOKS: dict[str, str] = {
    # Old Testament
    "Gn": "Génesis", "Gén": "Génesis", "Gen": "Génesis",
    "Ex": "Éxodo", "Éx": "Éxodo", "Éxo": "Éxodo",
    "Lv": "Levítico", "Lev": "Levítico",
    "Nm": "Números", "Núm": "Números", "Num": "Números",
    "Dt": "Deuteronomio", "Deut": "Deuteronomio", "Deu": "Deuteronomio",
    "Jos": "Josué",
    "Jue": "Jueces", "Jc": "Jueces",
    "Rt": "Rut",
    "1 S": "Primera de Samuel", "1S": "Primera de Samuel", "1 Sa": "Primera de Samuel", "1Sa": "Primera de Samuel",
    "2 S": "Segunda de Samuel", "2S": "Segunda de Samuel", "2 Sa": "Segunda de Samuel", "2Sa": "Segunda de Samuel",
    "1 R": "Primera de Reyes", "1R": "Primera de Reyes", "1 Re": "Primera de Reyes",
    "2 R": "Segunda de Reyes", "2R": "Segunda de Reyes", "2 Re": "Segunda de Reyes",
    "1 Cr": "Primera de Crónicas", "1Cr": "Primera de Crónicas",
    "2 Cr": "Segunda de Crónicas", "2Cr": "Segunda de Crónicas",
    "Esd": "Esdras",
    "Neh": "Nehemías",
    "Est": "Ester",
    "Job": "Job",
    "Sal": "Salmos", "Sl": "Salmos", "Sal": "Salmos",
    "Pr": "Proverbios", "Prov": "Proverbios", "Pro": "Proverbios",
    "Ec": "Eclesiastés", "Ecl": "Eclesiastés",
    "Cnt": "Cantares", "Cant": "Cantares",
    "Is": "Isaías", "Isa": "Isaías",
    "Jer": "Jeremías",
    "Lm": "Lamentaciones", "Lam": "Lamentaciones",
    "Ez": "Ezequiel", "Eze": "Ezequiel",
    "Dn": "Daniel", "Dan": "Daniel",
    "Os": "Oseas",
    "Jl": "Joel",
    "Am": "Amós",
    "Abd": "Abdías",
    "Jon": "Jonás",
    "Mi": "Miqueas", "Miq": "Miqueas",
    "Nah": "Nahúm",
    "Hab": "Habacuc",
    "Sof": "Sofonías",
    "Hag": "Hageo",
    "Zac": "Zacarías",
    "Mal": "Malaquías",
    # New Testament
    "Mt": "Mateo", "Mat": "Mateo",
    "Mr": "Marcos", "Mc": "Marcos", "Mar": "Marcos",
    "Lc": "Lucas", "Luc": "Lucas",
    "Jn": "Juan", "Jua": "Juan",
    "Hch": "Hechos", "Hch.": "Hechos",
    "Ro": "Romanos", "Rom": "Romanos", "Rm": "Romanos",
    "1 Co": "Primera de Corintios", "1Co": "Primera de Corintios", "1 Cor": "Primera de Corintios",
    "2 Co": "Segunda de Corintios", "2Co": "Segunda de Corintios", "2 Cor": "Segunda de Corintios",
    "Gá": "Gálatas", "Ga": "Gálatas", "Gal": "Gálatas",
    "Ef": "Efesios",
    "Fil": "Filipenses", "Flp": "Filipenses",
    "Col": "Colosenses",
    "1 Ts": "Primera de Tesalonicenses", "1Ts": "Primera de Tesalonicenses", "1 Tes": "Primera de Tesalonicenses",
    "2 Ts": "Segunda de Tesalonicenses", "2Ts": "Segunda de Tesalonicenses", "2 Tes": "Segunda de Tesalonicenses",
    "1 Ti": "Primera de Timoteo", "1Ti": "Primera de Timoteo", "1 Tim": "Primera de Timoteo",
    "2 Ti": "Segunda de Timoteo", "2Ti": "Segunda de Timoteo", "2 Tim": "Segunda de Timoteo",
    "Tit": "Tito", "Tt": "Tito",
    "Flm": "Filemón", "Filem": "Filemón",
    "Heb": "Hebreos", "He": "Hebreos",
    "Stg": "Santiago", "Sant": "Santiago",
    "1 P": "Primera de Pedro", "1P": "Primera de Pedro", "1 Pe": "Primera de Pedro", "1Pe": "Primera de Pedro",
    "2 P": "Segunda de Pedro", "2P": "Segunda de Pedro", "2 Pe": "Segunda de Pedro", "2Pe": "Segunda de Pedro",
    "1 Jn": "Primera de Juan", "1Jn": "Primera de Juan",
    "2 Jn": "Segunda de Juan", "2Jn": "Segunda de Juan",
    "3 Jn": "Tercera de Juan", "3Jn": "Tercera de Juan",
    "Jud": "Judas",
    "Ap": "Apocalipsis", "Apoc": "Apocalipsis",
}


def _build_bible_re() -> re.Pattern:
    """Compile a regex that matches any abbreviated Bible reference.

    Longest abbreviations first so "1 Co" wins over "1 C", "Gen" over "Gn", etc.
    Captures: book, chapter, verses (with optional ranges/lists).
    """
    abbrevs = sorted(_BIBLE_BOOKS.keys(), key=len, reverse=True)
    # Escape and join. Word boundaries (\b) don't play well with leading digits
    # like "1 Co", so we anchor with a lookbehind for non-alphanumeric.
    abbrev_alt = "|".join(re.escape(a) for a in abbrevs)
    pattern = (
        r"(?<![A-Za-zÁÉÍÓÚÑáéíóúñ0-9])"  # don't match mid-word
        rf"({abbrev_alt})"                # book abbrev
        r"(?:\.\s*|\s+)"                   # period+optional-space OR mandatory space
        r"(\d{1,3})"                       # chapter
        r":"                                # separator
        r"(\d{1,3}(?:\s*[\-–]\s*\d{1,3})?(?:\s*,\s*\d{1,3}(?:\s*[\-–]\s*\d{1,3})?)*)"
    )
    return re.compile(pattern)


_BIBLE_RE = _build_bible_re()


def _expand_bible_refs(text: str) -> str:
    """Expand abbreviated Bible references to their spoken Spanish form.

    Examples:
        "Mt 5:3"        → "Mateo 5, 3"
        "Ro 8:28-30"    → "Romanos 8, 28 al 30"
        "1 Co 13:4-7"   → "Primera de Corintios 13, 4 al 7"
    """
    def _replace(match: re.Match) -> str:
        book = _BIBLE_BOOKS[match.group(1)]
        chapter = match.group(2)
        verses = match.group(3)
        # Convert hyphens/en-dashes in ranges to " al " for natural Spanish reading
        verses = re.sub(r"\s*[\-–]\s*", " al ", verses)
        return f"{book} {chapter}, {verses}"

    return _BIBLE_RE.sub(_replace, text)


def clean_text(raw: str) -> str:
    text = raw.translate(_LIGATURES)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = _TRAILING_FOOTNOTE_REF.sub(r"\1", text)
    text = _URL_RE.sub("", text)
    text = _ISBN_RE.sub("", text)
    text = _expand_bible_refs(text)
    text = _LONE_NUMBER.sub("", text)
    text = _WHITESPACE.sub(" ", text)
    text = _MULTI_NEWLINE.sub("\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# Chapter detection
# ---------------------------------------------------------------------------

_CHAPTER_RE = re.compile(
    r"^(cap[íi]tulo|chapter|parte|part)\s+[\dIVXLCivxlc]+",
    re.IGNORECASE | re.MULTILINE,
)

# A block whose accumulated text ends in one of these characters is treated as
# having finished a sentence. A trailing closing-quote follows the punctuation
# in Spanish prose ("...así dijo Pablo."), so we include it as well.
_PARAGRAPH_TERMINATORS = (".", "!", "?", ":", '"', "»", "”", "…")

# A heading whose entire text is a bare chapter number ("1", "12.") is more
# useful to a listener if expanded to "Capítulo N".
_BARE_CHAPTER_NUMBER = re.compile(r"^\s*(\d{1,3})\.?\s*$")


def _normalize_heading(text: str) -> str:
    m = _BARE_CHAPTER_NUMBER.match(text)
    if m:
        return f"Capítulo {m.group(1)}"
    return text


def _is_drop_cap(block: dict) -> bool:
    """True if this block is a decorative drop-cap letter (1–3 chars, oversized)."""
    text = block["text"].strip()
    size = block["size"]
    body = block["body_size"]
    if len(text) > 3 or not text.isalpha():
        return False
    return size > body * 1.5


def _is_heading(block: dict) -> bool:
    """True if this block starts a new chapter."""
    size = block["size"]
    body = block["body_size"]
    max_size = block.get("max_size", size)
    text = block["text"].strip()
    if not text:
        return False
    # Drop caps look like top-tier headings size-wise but aren't real headings.
    if _is_drop_cap(block):
        return False
    # Top-tier heading: within 10% of the largest font in the document AND
    # comfortably above body text. This filters out section sub-headings.
    if size >= max_size * 0.9 and size >= body * 1.3:
        return True
    # Explicit chapter markers ("Capítulo N", "Chapter N", "Parte N")
    first_line = text.split("\n")[0].strip()
    if _CHAPTER_RE.match(first_line):
        return True
    return False


def _is_subheading(block: dict) -> bool:
    """Mid-tier sized block — used both as title-continuation and as section heading.

    Whether it's interpreted as a *subtitle* of the current chapter or as a
    *section heading* mid-chapter is decided by the caller, based on whether
    we're still accumulating the chapter title.
    """
    size = block["size"]
    body = block["body_size"]
    text = block["text"].strip()
    if not text or len(text) <= 3:
        return False  # Skip drop caps and stray punctuation
    # Keep section headings reasonably short; a long block at slightly-larger
    # font is more likely a stylistic paragraph than a heading.
    if len(text) > 200:
        return False
    return size > body * 1.15 and not _is_heading(block)


def _ensure_terminal_punctuation(text: str) -> str:
    """Add a period if the text doesn't already end with a sentence terminator.

    Section headings often have no trailing punctuation, which makes TTS run
    them straight into the next sentence. A trailing period gives the engine
    a natural pause.
    """
    stripped = text.rstrip()
    if stripped and stripped[-1] not in ".!?:":
        return stripped + "."
    return stripped


def _heading_title(text: str, max_len: int = 100) -> str:
    # Join all whitespace runs (including internal newlines) into single spaces
    return " ".join(text.split())[:max_len].strip()


def detect_chapters(blocks: List[dict]) -> List[Chapter]:
    chapters: List[Chapter] = []
    current: Chapter | None = None
    in_title = False  # Are we still accumulating the current chapter's title?
    pending_drop_cap = ""  # Decorative initial-letter waiting to be re-attached

    for block in blocks:
        # Footnote-sized blocks are noise for TTS; drop them entirely.
        if block.get("is_footnote"):
            continue

        if _is_drop_cap(block):
            # Stash the letter; it'll be prepended to the next body block.
            pending_drop_cap = block["text"].strip()
            in_title = False
            continue

        if _is_heading(block):
            heading_text = _heading_title(_normalize_heading(block["text"]))
            if current is not None and not current.text:
                # The current chapter has no body yet — this isn't a NEW
                # chapter, it's the continuation of the heading across
                # multiple top-tier blocks (e.g. "1" + "Comprendiendo la
                # Importancia de la Iglesia" + "Local"). Merge them.
                sep = " — " if " — " not in current.title else " "
                current.title = _heading_title(current.title + sep + heading_text)
            else:
                if current is not None:
                    chapters.append(current)
                current = Chapter(title=heading_text)
            in_title = True
            # NOTE: we deliberately do NOT clear pending_drop_cap here.
            # In real PDFs the decorative drop-cap letter often appears as
            # the FIRST block on the page, before the chapter heading. It
            # semantically belongs to the chapter we're now starting, so
            # we let it carry across to the first body block of the new chapter.
        elif in_title and current is not None and _is_subheading(block):
            # Subtitle / descriptive title following a chapter heading.
            # First subtitle gets an em-dash separator; later fragments
            # are wrapped lines of the same subtitle and just get a space.
            extra = _heading_title(block["text"])
            sep = " — " if " — " not in current.title else " "
            current.title = _heading_title(current.title + sep + extra)
        elif current is not None and _is_subheading(block):
            # Mid-chapter section heading. Surround with paragraph breaks and
            # make sure it ends with a terminator so the TTS pauses naturally.
            section = _ensure_terminal_punctuation(block["text"].strip())
            current.text += "\n\n" + section + "\n\n"
        else:
            in_title = False
            if current is None:
                current = Chapter(title="full_book")
            block_text = block["text"]
            if pending_drop_cap:
                block_text = pending_drop_cap + block_text
                pending_drop_cap = ""
            # Smart paragraph join: PyMuPDF splits text at *layout* boundaries
            # (column wraps, page breaks, places where a footnote interrupted),
            # which do NOT always coincide with paragraph boundaries. If the
            # previous content ended mid-sentence (no terminator), the next
            # block is the rest of that sentence — join with a single space.
            # Otherwise it's a real paragraph break.
            if not current.text:
                sep = ""
            elif current.text.rstrip().endswith(_PARAGRAPH_TERMINATORS):
                sep = "\n\n"
            else:
                sep = " "
            current.text += sep + block_text

    if current is not None:
        chapters.append(current)

    if len(chapters) < 2 and chapters:
        # Only call it "full_book" if the lone heading was a heuristic guess.
        # An explicit "Capítulo N" / "Chapter N" / "Parte N" should be respected.
        first_line = chapters[0].title.split("\n")[0].strip()
        if not _CHAPTER_RE.match(first_line):
            chapters[0].title = "full_book"

    cleaned = []
    for ch in chapters:
        ch.text = clean_text(ch.text)
        if ch.text:
            cleaned.append(ch)

    return cleaned if cleaned else [Chapter(title="full_book", text="")]


# ---------------------------------------------------------------------------
# PDF extraction
# ---------------------------------------------------------------------------


# A purely-numeric (with optional punctuation) span is the typical shape of a
# superscript footnote marker. We discard such spans when they appear at a
# smaller size than the surrounding text on the same line.
_SUPERSCRIPT_MARKER_RE = re.compile(r"^\s*\d{1,3}[\s\.,;:]*$")
# A standalone digit run that is plausibly a footnote reference number when it
# appears at the end of a line and follows sentence-ending punctuation.
_PURE_DIGITS_RE = re.compile(r"^\s*\d{1,3}\s*$")
# Footnote *text* blocks typically start with "1. ", "2. ", etc.
_FOOTNOTE_TEXT_RE = re.compile(r"^\s*\d{1,3}\.\s+[A-ZÁÉÍÓÚÑa-záéíóúñ]")


def _line_text_and_size(line: dict) -> tuple[str, float]:
    """Join a line's spans into one string, dropping inline superscript markers.

    Returns (text, primary_font_size). The primary size is the largest span
    size on the line — small numeric spans (footnote markers) are discarded
    when surrounded by larger text.
    """
    spans = line.get("spans", [])
    line_sizes = [float(s["size"]) for s in spans if s.get("size")]
    primary_size = max(line_sizes) if line_sizes else 12.0

    kept: List[str] = []
    prev_kept_text = ""
    for span in spans:
        text = span.get("text", "")
        size = float(span.get("size") or primary_size)
        # Drop smaller numeric superscripts (classic footnote markers).
        if size < primary_size * 0.85 and _SUPERSCRIPT_MARKER_RE.match(text):
            continue
        # Drop same-size pure-digit spans that follow sentence-ending punctuation
        # — e.g. ``"entre sí." + "1"`` where the marker shares the body font.
        if (
            _PURE_DIGITS_RE.match(text)
            and prev_kept_text
            and prev_kept_text.rstrip()[-1:] in '.!?»")'
        ):
            continue
        kept.append(text)
        prev_kept_text = text
    return "".join(kept), primary_size


def _split_block_by_size(block: dict) -> List[tuple[str, float]]:
    """Split a PDF block into groups of consecutive same-size lines.

    A single PDF block often mixes a section-heading line (larger font) with
    the body text below it. Treating the whole block as one unit causes the
    heading to be glued onto the body. We split by font size so that headings
    and body paragraphs become independent logical blocks.

    Within each group, lines are joined with a single space — this also fixes
    word-jamming (e.g. "primera" + "oración" → "primera oración") because PDF
    line wrapping doesn't preserve trailing whitespace.
    """
    groups: List[tuple[List[str], float]] = []  # (lines, group_size)
    for line in block.get("lines", []):
        line_text, line_size = _line_text_and_size(line)
        if not line_text.strip():
            continue
        # Start a new group when the size shifts meaningfully.
        if groups and abs(line_size - groups[-1][1]) < 0.5:
            groups[-1][0].append(line_text)
        else:
            groups.append(([line_text], line_size))

    return [
        (" ".join(s.strip() for s in lines).strip(), size)
        for lines, size in groups
        if any(s.strip() for s in lines)
    ]


def _extract_blocks(doc: fitz.Document) -> List[dict]:
    all_sizes: List[float] = []
    raw_blocks: List[dict] = []

    for page in doc:
        page_height = float(page.rect.height) or 792.0
        blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
        for block in blocks:
            if block.get("type") != 0:
                continue
            bbox = block.get("bbox", (0.0, 0.0, 0.0, 0.0))
            y_top = float(bbox[1])
            for text, size in _split_block_by_size(block):
                raw_blocks.append({
                    "text": text,
                    "size": size,
                    "y_top": y_top,
                    "page_height": page_height,
                })
                all_sizes.append(size)

    body_size = statistics.median(all_sizes) if all_sizes else 12.0
    max_size = max(all_sizes) if all_sizes else body_size
    for b in raw_blocks:
        b["body_size"] = body_size
        b["max_size"] = max_size
        # Position: True if block starts in the bottom quarter of the page.
        in_bottom = b["y_top"] > b["page_height"] * 0.75
        # Footnote: small text anywhere, OR bottom-of-page block that looks
        # like a numbered footnote entry ("1. Author, Title…").
        b["is_footnote"] = (
            b["size"] < body_size * 0.85
            or (
                in_bottom
                and b["size"] < body_size * 1.05
                and bool(_FOOTNOTE_TEXT_RE.match(b["text"]))
            )
        )

    return raw_blocks


def parse_pdf(pdf_path: str) -> List[Chapter]:
    path = Path(pdf_path)
    if not path.exists():
        print(f"Error: file not found: {pdf_path}", file=sys.stderr)
        sys.exit(1)

    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        print(f"Error opening PDF: {exc}", file=sys.stderr)
        sys.exit(1)

    if doc.is_encrypted:
        print("Error: PDF is password-protected.", file=sys.stderr)
        sys.exit(1)

    blocks = _extract_blocks(doc)
    doc.close()
    return detect_chapters(blocks)


# ---------------------------------------------------------------------------
# TTS synthesis
# ---------------------------------------------------------------------------

DEFAULT_VOICE = "es-MX-JorgeNeural"
DEFAULT_RATE = "-15%"
DEFAULT_PITCH = "-3Hz"
_MAX_CHARS = 4500

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def _split_into_chunks(text: str, max_chars: int = _MAX_CHARS) -> List[str]:
    if len(text) <= max_chars:
        return [text]

    chunks: List[str] = []
    sentences = _SENTENCE_END.split(text)
    current = ""

    for sentence in sentences:
        if len(current) + len(sentence) + 1 <= max_chars:
            current = (current + " " + sentence).strip()
        else:
            if current:
                chunks.append(current)
            if len(sentence) > max_chars:
                # Fall back to word-boundary split for run-on text
                words = sentence.split()
                current = ""
                for word in words:
                    if len(current) + len(word) + 1 <= max_chars:
                        current = (current + " " + word).strip()
                    else:
                        if current:
                            chunks.append(current)
                        current = word
            else:
                current = sentence

    if current:
        chunks.append(current)

    return chunks


def _concat_audio(mp3_buffers: List[bytes]) -> bytes:
    # MP3 is frame-based; direct byte concatenation is valid and plays correctly
    # in all modern players without needing ffmpeg or pydub.
    return b"".join(mp3_buffers)


async def _synth_chunk(text: str, voice: str, rate: str, pitch: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    buf.seek(0)
    return buf.read()


async def synthesize_chapter(
    chapter: Chapter,
    output_path: Path,
    voice: str = DEFAULT_VOICE,
    rate: str = DEFAULT_RATE,
    pitch: str = DEFAULT_PITCH,
    retries: int = 3,
) -> None:
    chunks = _split_into_chunks(chapter.text)
    mp3_parts: List[bytes] = []

    for i, chunk in enumerate(chunks):
        if not chunk.strip():
            continue
        attempt = 0
        delay = 2.0
        while attempt < retries:
            try:
                data = await _synth_chunk(chunk, voice, rate, pitch)
                mp3_parts.append(data)
                break
            except Exception as exc:
                attempt += 1
                if attempt >= retries:
                    print(
                        f"  WARNING: chunk {i + 1} failed after {retries} attempts: {exc}"
                    )
                else:
                    await asyncio.sleep(delay)
                    delay *= 2

    if not mp3_parts:
        print(f"  WARNING: no audio produced for '{chapter.title}', skipping.")
        return

    audio_bytes = _concat_audio(mp3_parts)
    output_path.write_bytes(audio_bytes)


# ---------------------------------------------------------------------------
# Output naming
# ---------------------------------------------------------------------------


def _sanitize_title(title: str, max_len: int = 40) -> str:
    normalized = unicodedata.normalize("NFKD", title)
    ascii_str = normalized.encode("ascii", "ignore").decode("ascii")
    sanitized = re.sub(r"[^A-Za-z0-9]+", "_", ascii_str).strip("_")
    return sanitized[:max_len]


def _output_filename(index: int, title: str) -> str:
    safe = _sanitize_title(title)
    return f"chapter_{index:02d}_{safe}.mp3"


def _text_filename(index: int, title: str) -> str:
    safe = _sanitize_title(title)
    return f"chapter_{index:02d}_{safe}.txt"


def _write_chapter_texts(chapters: List[Chapter], out_dir: Path) -> None:
    """Write each chapter's text as a .txt file and a chapters.txt index.

    Done BEFORE audio synthesis so the user can review what will be read.
    """
    # Per-chapter text files
    for i, ch in enumerate(chapters, 1):
        txt_path = out_dir / _text_filename(i, ch.title)
        # Use a header so the file is self-describing
        content = f"# {ch.title}\n\n{ch.text}\n"
        txt_path.write_text(content, encoding="utf-8")

    # Index / table of contents
    index_path = out_dir / "chapters.txt"
    lines = [f"Table of contents — {len(chapters)} chapter(s)\n"]
    for i, ch in enumerate(chapters, 1):
        char_count = len(ch.text)
        lines.append(f"{i:02d}. {ch.title}  ({char_count:,} chars)")
        lines.append(f"    text:  {_text_filename(i, ch.title)}")
        lines.append(f"    audio: {_output_filename(i, ch.title)}")
        lines.append("")
    index_path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def cli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a PDF book to per-chapter MP3 audio files."
    )
    parser.add_argument("pdf_path", help="Path to the input PDF file")
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Output directory (default: ./audio beside the PDF)",
    )
    parser.add_argument(
        "--voice",
        default=DEFAULT_VOICE,
        help=f"edge-tts voice name (default: {DEFAULT_VOICE})",
    )
    parser.add_argument(
        "--rate",
        default=DEFAULT_RATE,
        help="Speaking rate adjustment, e.g. -15%% or +10%% (default: -15%%)",
    )
    parser.add_argument(
        "--pitch",
        default=DEFAULT_PITCH,
        help="Pitch adjustment in Hz, e.g. -3Hz or +5Hz (default: -3Hz)",
    )
    parser.add_argument(
        "--list-voices",
        action="store_true",
        help="List available Spanish voices and exit",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Extract and print chapter list without synthesizing audio",
    )
    parser.add_argument(
        "--text-only",
        action="store_true",
        help="Write chapter .txt files and chapters.txt index, then exit "
        "(no audio synthesis)",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def _run(args: argparse.Namespace) -> None:
    if args.list_voices:
        voices = await edge_tts.list_voices()
        spanish = [v for v in voices if v["Locale"].startswith("es-")]
        for v in spanish:
            gender = v.get("Gender", "?")
            print(f"{v['ShortName']:<35} {gender:<8} {v['Locale']}")
        return

    chapters = parse_pdf(args.pdf_path)

    if not chapters:
        print("No text extracted from PDF.", file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        print(f"Found {len(chapters)} chapter(s):")
        for i, ch in enumerate(chapters, 1):
            preview = ch.text[:80].replace("\n", " ")
            print(f"  {i:02d}. {ch.title!r} — {len(ch.text)} chars — {preview!r}…")
        return

    if args.output_dir:
        out_dir = Path(args.output_dir)
    else:
        out_dir = Path(args.pdf_path).parent / "audio"

    out_dir.mkdir(parents=True, exist_ok=True)

    if not os.access(str(out_dir), os.W_OK):
        print(f"Error: output directory not writable: {out_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"PDF: {args.pdf_path}")
    print(f"Chapters detected: {len(chapters)}")
    print(f"Voice: {args.voice}  rate={args.rate}  pitch={args.pitch}")
    print(f"Output: {out_dir}\n")

    # Write per-chapter .txt files + chapters.txt index BEFORE audio synthesis
    # so the user can preview content immediately.
    _write_chapter_texts(chapters, out_dir)
    print(f"Wrote {len(chapters)} text file(s) and chapters.txt to {out_dir}\n")

    if args.text_only:
        print("--text-only: skipping audio synthesis.")
        return

    for i, chapter in enumerate(chapters, 1):
        filename = _output_filename(i, chapter.title)
        output_path = out_dir / filename
        char_count = len(chapter.text)
        print(
            f"[{i}/{len(chapters)}] {chapter.title!r} ({char_count} chars) → {filename}"
        )
        await synthesize_chapter(
            chapter,
            output_path,
            voice=args.voice,
            rate=args.rate,
            pitch=args.pitch,
        )
        print(f"  Saved: {output_path}")

    print(f"\nDone. {len(chapters)} audio file(s) in {out_dir}")


def main() -> None:
    args = cli()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
