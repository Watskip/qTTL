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
    }
)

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
    r"^(cap[íi]tulo|chapter|parte|part)\s+[\dIVXLCivxlc]+",
    re.IGNORECASE | re.MULTILINE,
)


def _is_heading(block: dict) -> bool:
    """True if this block starts a new chapter."""
    size = block["size"]
    body = block["body_size"]
    max_size = block.get("max_size", size)
    text = block["text"].strip()
    if not text:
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
    """True if this block is a title-continuation (bigger than body but not a chapter)."""
    size = block["size"]
    body = block["body_size"]
    text = block["text"].strip()
    if not text:
        return False
    return size > body * 1.15 and not _is_heading(block)


def _heading_title(text: str, max_len: int = 100) -> str:
    # Join all whitespace runs (including internal newlines) into single spaces
    return " ".join(text.split())[:max_len].strip()


def detect_chapters(blocks: List[dict]) -> List[Chapter]:
    chapters: List[Chapter] = []
    current: Chapter | None = None
    in_title = False  # Are we still accumulating the current chapter's title?

    for block in blocks:
        if _is_heading(block):
            if current is not None:
                chapters.append(current)
            current = Chapter(title=_heading_title(block["text"]))
            in_title = True
        elif in_title and current is not None and _is_subheading(block):
            # Subtitle / descriptive title following a chapter heading.
            # First subtitle gets an em-dash separator; later fragments
            # are wrapped lines of the same subtitle and just get a space.
            extra = _heading_title(block["text"])
            sep = " — " if " — " not in current.title else " "
            current.title = _heading_title(current.title + sep + extra)
        else:
            in_title = False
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
            text_parts: List[str] = []
            sizes: List[float] = []
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text_parts.append(span.get("text", ""))
                    if span.get("size"):
                        sizes.append(float(span["size"]))
            if not text_parts:
                continue
            avg_size = statistics.mean(sizes) if sizes else 12.0
            all_sizes.extend(sizes)
            raw_blocks.append({"text": "".join(text_parts), "size": avg_size})

    body_size = statistics.median(all_sizes) if all_sizes else 12.0
    max_size = max(all_sizes) if all_sizes else body_size
    for b in raw_blocks:
        b["body_size"] = body_size
        b["max_size"] = max_size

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
