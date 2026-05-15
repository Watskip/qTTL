# PDF-to-Audiobook TTS Script Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a CLI Python script that parses a PDF book into chapters and synthesizes each chapter as an MP3 using a neutral male Latin American Spanish neural voice.

**Architecture:** PyMuPDF extracts text with font-size metadata; chapter boundaries are found by detecting heading-sized fonts and Spanish/English chapter regex patterns; each chapter's text is chunked at sentence boundaries, synthesized sequentially via `edge-tts` (`es-MX-JorgeNeural`), and the audio chunks are concatenated into one MP3 per chapter using `pydub`.

**Tech Stack:** Python 3.9+, PyMuPDF (`fitz`), `edge-tts`, `pydub`, `ffmpeg` (system), `argparse`, `asyncio`

---

## File Map

| File | Role |
|---|---|
| `tts_book.py` | Single entry point — PDF parsing, TTS synthesis, CLI |
| `requirements.txt` | Pinned runtime dependencies |

---

### Task 1: Create `requirements.txt`

**Files:**
- Create: `requirements.txt`

- [ ] **Step 1: Write requirements.txt**

```
PyMuPDF>=1.24.0
edge-tts>=6.1.9
pydub>=0.25.1
```

- [ ] **Step 2: Verify the file exists**

```
cat requirements.txt
```

Expected: the three lines above.

- [ ] **Step 3: Commit**

```bash
git add requirements.txt
git commit -m "chore: add requirements.txt for pdf-tts-book"
```

---

### Task 2: PDF Parsing — extract text blocks with font metadata

**Files:**
- Create: `tts_book.py` (initial skeleton + `parse_pdf`)
- Test: `tests/test_parse.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_parse.py`:

```python
import sys, os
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
```

- [ ] **Step 2: Run tests to verify they fail**

```
python -m pytest tests/test_parse.py -v
```

Expected: `ImportError` or `ModuleNotFoundError` — `tts_book` does not exist yet.

- [ ] **Step 3: Create `tts_book.py` with `Chapter`, `clean_text`, `detect_chapters`, and `parse_pdf`**

```python
#!/usr/bin/env python3
"""PDF-to-Audiobook: extract chapters from PDF and synthesize each as MP3."""

from __future__ import annotations

import asyncio
import io
import os
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import fitz  # PyMuPDF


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

_LIGATURES = str.maketrans({
    "ﬁ": "fi",  # ﬁ
    "ﬂ": "fl",  # ﬂ
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "’": "'",
    "‘": "'",
    "“": '"',
    "”": '"',
    "–": "-",
    "—": "-",
    "…": "...",
})

_LONE_NUMBER = re.compile(r"^\s*\d{1,4}\s*$", re.MULTILINE)
_HYPHEN_BREAK = re.compile(r"(\w+)-\n(\w+)")
_WHITESPACE = re.compile(r"[ \t]+")
_MULTI_NEWLINE = re.compile(r"\n{3,}")


def clean_text(raw: str) -> str:
    text = raw.translate(_LIGATURES)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = _LONE_NUMBER.sub("", text)
    text = _WHITESPACE.sub(" ", text)
    text = _MULTI_NEWLINE.sub("\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# Chapter detection
# ---------------------------------------------------------------------------

_CHAPTER_RE = re.compile(
    r"^(cap[íi]tulo|chapter|parte|part|secci[oó]n|section)\s+[\dIVXLCivxlc]+",
    re.IGNORECASE | re.MULTILINE,
)
_NUMBERED_HEADING = re.compile(r"^\d{1,3}\.\s+\w", re.MULTILINE)
_ROMAN_HEADING = re.compile(r"^[IVXLCivxlc]{1,6}\.\s+\w", re.MULTILINE)


def _is_heading(block: dict) -> bool:
    size = block["size"]
    body = block["body_size"]
    text = block["text"].strip()
    if not text:
        return False
    size_threshold = body * 1.2
    if size >= size_threshold:
        return True
    first_line = text.split("\n")[0]
    if _CHAPTER_RE.match(first_line):
        return True
    if _NUMBERED_HEADING.match(first_line):
        return True
    if _ROMAN_HEADING.match(first_line):
        return True
    return False


def detect_chapters(blocks: List[dict]) -> List[Chapter]:
    chapters: List[Chapter] = []
    current: Chapter | None = None

    for block in blocks:
        if _is_heading(block):
            if current is not None:
                chapters.append(current)
            title = block["text"].split("\n")[0].strip()
            current = Chapter(title=title)
        else:
            if current is None:
                current = Chapter(title="full_book")
            current.text += block["text"] + "\n"

    if current is not None:
        chapters.append(current)

    if len(chapters) < 2 and chapters:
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

def _extract_blocks(doc: fitz.Document) -> List[dict]:
    all_sizes: List[float] = []
    raw_blocks: List[dict] = []

    for page in doc:
        blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
        for block in blocks:
            if block.get("type") != 0:
                continue
            text_parts = []
            sizes = []
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text_parts.append(span.get("text", ""))
                    if span.get("size"):
                        sizes.append(span["size"])
            if not text_parts:
                continue
            avg_size = statistics.mean(sizes) if sizes else 12.0
            all_sizes.extend(sizes)
            raw_blocks.append({"text": "".join(text_parts), "size": avg_size})

    body_size = statistics.median(all_sizes) if all_sizes else 12.0
    for b in raw_blocks:
        b["body_size"] = body_size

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
```

- [ ] **Step 4: Install dependencies and run tests**

```
pip install -r requirements.txt
python -m pytest tests/test_parse.py -v
```

Expected: all 5 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add tts_book.py tests/test_parse.py
git commit -m "feat: add PDF parser with font-based chapter detection"
```

---

### Task 3: TTS Synthesis — edge-tts + pydub chunk concatenation

**Files:**
- Modify: `tts_book.py` — add `synthesize_chapter`, `_split_into_chunks`, `_concat_audio`
- Test: `tests/test_synthesis.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_synthesis.py`:

```python
import sys, os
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
    # Reassembled text equals original (minus trailing space variations)
    reassembled = " ".join(c.strip() for c in chunks)
    assert len(reassembled) >= len(text) - 10  # allow minor strip differences

def test_split_no_sentence_boundary_falls_back_to_word():
    # A single run-on with no punctuation
    text = "palabra " * 700  # ~4900 chars, no sentence boundary
    chunks = _split_into_chunks(text, max_chars=4500)
    assert all(len(c) <= 4500 for c in chunks)
```

- [ ] **Step 2: Run tests to verify they fail**

```
python -m pytest tests/test_synthesis.py -v
```

Expected: `ImportError` for `_split_into_chunks`.

- [ ] **Step 3: Add `_split_into_chunks`, `_concat_audio`, and `synthesize_chapter` to `tts_book.py`**

Append to `tts_book.py` after the `parse_pdf` function:

```python
# ---------------------------------------------------------------------------
# TTS synthesis
# ---------------------------------------------------------------------------

import edge_tts
from pydub import AudioSegment

DEFAULT_VOICE = "es-MX-JorgeNeural"
DEFAULT_RATE  = "-5%"
DEFAULT_PITCH = "-3Hz"
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_MAX_CHARS = 4500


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
            # If a single sentence exceeds max, split at word boundary
            if len(sentence) > max_chars:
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
    if len(mp3_buffers) == 1:
        return mp3_buffers[0]
    combined = AudioSegment.empty()
    for buf in mp3_buffers:
        segment = AudioSegment.from_file(io.BytesIO(buf), format="mp3")
        combined += segment
    out = io.BytesIO()
    combined.export(out, format="mp3")
    return out.getvalue()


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
                    print(f"  WARNING: chunk {i+1} failed after {retries} attempts: {exc}")
                else:
                    await asyncio.sleep(delay)
                    delay *= 2

    if not mp3_parts:
        print(f"  WARNING: no audio produced for chapter '{chapter.title}', skipping.")
        return

    audio_bytes = _concat_audio(mp3_parts)
    output_path.write_bytes(audio_bytes)
```

- [ ] **Step 4: Run tests**

```
python -m pytest tests/test_synthesis.py -v
```

Expected: all 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add tts_book.py tests/test_synthesis.py
git commit -m "feat: add TTS synthesis with edge-tts and pydub chunk concat"
```

---

### Task 4: CLI and output naming

**Files:**
- Modify: `tts_book.py` — add `_sanitize_title`, `_output_filename`, `cli`, `main`
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_cli.py`:

```python
import sys, os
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
```

- [ ] **Step 2: Run tests to verify they fail**

```
python -m pytest tests/test_cli.py -v
```

Expected: `ImportError` for `_sanitize_title`, `_output_filename`.

- [ ] **Step 3: Add `_sanitize_title`, `_output_filename`, `cli`, and `main` to `tts_book.py`**

Append to `tts_book.py`:

```python
# ---------------------------------------------------------------------------
# Output naming
# ---------------------------------------------------------------------------

import unicodedata
import argparse


def _sanitize_title(title: str, max_len: int = 40) -> str:
    # Normalize accented characters to ASCII equivalents
    normalized = unicodedata.normalize("NFKD", title)
    ascii_str = normalized.encode("ascii", "ignore").decode("ascii")
    # Replace non-alphanumeric runs with underscore
    sanitized = re.sub(r"[^A-Za-z0-9]+", "_", ascii_str).strip("_")
    return sanitized[:max_len]


def _output_filename(index: int, title: str) -> str:
    safe = _sanitize_title(title)
    return f"chapter_{index:02d}_{safe}.mp3"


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
        help=f"Speaking rate adjustment (default: {DEFAULT_RATE})",
    )
    parser.add_argument(
        "--pitch",
        default=DEFAULT_PITCH,
        help=f"Pitch adjustment (default: {DEFAULT_PITCH})",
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

    pdf_path = args.pdf_path
    chapters = parse_pdf(pdf_path)

    if not chapters:
        print("No text extracted from PDF.", file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        print(f"Found {len(chapters)} chapter(s):")
        for i, ch in enumerate(chapters, 1):
            preview = ch.text[:80].replace("\n", " ")
            print(f"  {i:02d}. {ch.title!r} — {len(ch.text)} chars — {preview!r}…")
        return

    # Resolve output directory
    if args.output_dir:
        out_dir = Path(args.output_dir)
    else:
        out_dir = Path(pdf_path).parent / "audio"

    out_dir.mkdir(parents=True, exist_ok=True)

    if not os.access(str(out_dir), os.W_OK):
        print(f"Error: output directory not writable: {out_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"PDF: {pdf_path}")
    print(f"Chapters detected: {len(chapters)}")
    print(f"Voice: {args.voice}  rate={args.rate}  pitch={args.pitch}")
    print(f"Output: {out_dir}\n")

    for i, chapter in enumerate(chapters, 1):
        filename = _output_filename(i, chapter.title)
        output_path = out_dir / filename
        char_count = len(chapter.text)
        print(f"[{i}/{len(chapters)}] {chapter.title!r} ({char_count} chars) → {filename}")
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
```

- [ ] **Step 4: Run tests**

```
python -m pytest tests/test_cli.py -v
```

Expected: all 5 tests PASS.

- [ ] **Step 5: Run full test suite**

```
python -m pytest tests/ -v
```

Expected: all 13 tests PASS.

- [ ] **Step 6: Smoke test dry-run with a real PDF (optional but recommended)**

```
python tts_book.py some_book.pdf --dry-run
```

Expected: chapter list printed, no audio files written.

- [ ] **Step 7: Commit**

```bash
git add tts_book.py tests/test_cli.py
git commit -m "feat: add CLI, output naming, and main entry point"
```

---

## Self-Review

**Spec coverage:**

| Spec requirement | Covered in |
|---|---|
| PDF parsing with PyMuPDF | Task 2 — `parse_pdf`, `_extract_blocks` |
| Font-size chapter detection | Task 2 — `_is_heading`, `detect_chapters` |
| Regex chapter patterns (`capítulo`, etc.) | Task 2 — `_CHAPTER_RE`, `_NUMBERED_HEADING`, `_ROMAN_HEADING` |
| Text cleaning (dehyphenate, page nums, ligatures) | Task 2 — `clean_text` |
| edge-tts synthesis with `es-MX-JorgeNeural` | Task 3 — `synthesize_chapter` |
| Chunking at sentence boundaries + word fallback | Task 3 — `_split_into_chunks` |
| pydub MP3 concatenation | Task 3 — `_concat_audio` |
| Retry with exponential backoff | Task 3 — retry loop in `synthesize_chapter` |
| Output filename format `chapter_NN_Title.mp3` | Task 4 — `_output_filename` |
| `--output-dir`, `--voice`, `--rate`, `--pitch` flags | Task 4 — `cli()` |
| `--list-voices` and `--dry-run` flags | Task 4 — `_run()` |
| Password-protected PDF error | Task 2 — `parse_pdf` encrypted check |
| No chapters fallback → `full_book` | Task 2 — `detect_chapters` fallback |
| Empty chapter skip | Task 3 — `synthesize_chapter` guard |
| Output dir not writable | Task 4 — `_run()` writable check |

**Placeholder scan:** None found.

**Type consistency:** `Chapter` dataclass defined in Task 2, used identically in Tasks 3 and 4. `_split_into_chunks`, `_concat_audio`, `synthesize_chapter` defined in Task 3, called in Task 4's `_run`. All method names consistent across tasks.
