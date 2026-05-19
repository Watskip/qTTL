#!/usr/bin/env python3
"""TTS from a folder of .txt files.

Reads every ``chapter_NN_*.txt`` file in the given directory and synthesizes
an MP3 next to it using the same voice/rate/pitch defaults as ``tts_book.py``.

Workflow:
    1. Run ``tts_book.py <pdf> --text-only`` to extract chapter .txt files
    2. Review/edit the .txt files however you like
    3. Run ``tts_from_text.py <dir>`` to synthesize MP3s from the edited text
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import List

from tts_book import (
    Chapter,
    DEFAULT_VOICE,
    DEFAULT_RATE,
    DEFAULT_PITCH,
    synthesize_chapter,
)
import edge_tts


# ---------------------------------------------------------------------------
# Text loading
# ---------------------------------------------------------------------------


def _strip_header(content: str) -> tuple[str, str]:
    """Split a chapter .txt file into (title, body).

    Files written by ``tts_book.py`` start with ``# Title`` followed by a
    blank line. If no header is found, the title falls back to the filename
    (handled by the caller).
    """
    lines = content.splitlines()
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        # Skip the title line and any immediately-following blank lines
        body_start = 1
        while body_start < len(lines) and not lines[body_start].strip():
            body_start += 1
        body = "\n".join(lines[body_start:]).strip()
        return title, body
    return "", content.strip()


def load_chapters_from_dir(dir_path: Path) -> List[tuple[Path, Chapter]]:
    """Return a list of (output_mp3_path, Chapter) tuples for every chapter .txt file.

    Sorted alphabetically, which matches the ``chapter_NN_*`` naming convention.
    The reserved ``chapters.txt`` table-of-contents file is skipped.
    """
    if not dir_path.is_dir():
        raise NotADirectoryError(f"Not a directory: {dir_path}")

    items: List[tuple[Path, Chapter]] = []
    for txt_path in sorted(dir_path.glob("*.txt")):
        if txt_path.name == "chapters.txt":
            continue
        content = txt_path.read_text(encoding="utf-8")
        title, body = _strip_header(content)
        if not title:
            title = txt_path.stem  # fall back to filename without extension
        if not body.strip():
            continue  # skip empty files
        mp3_path = txt_path.with_suffix(".mp3")
        items.append((mp3_path, Chapter(title=title, text=body)))

    return items


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def cli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Synthesize MP3 audio from a directory of chapter .txt files."
    )
    parser.add_argument(
        "text_dir",
        help="Directory containing chapter_NN_*.txt files (from --text-only)",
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
        "--overwrite",
        action="store_true",
        help="Re-synthesize chapters even if the .mp3 already exists",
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

    text_dir = Path(args.text_dir)
    if not text_dir.is_dir():
        print(f"Error: not a directory: {text_dir}", file=sys.stderr)
        sys.exit(1)

    if not os.access(str(text_dir), os.W_OK):
        print(f"Error: directory not writable: {text_dir}", file=sys.stderr)
        sys.exit(1)

    items = load_chapters_from_dir(text_dir)
    if not items:
        print(f"No chapter .txt files found in {text_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"Text directory: {text_dir}")
    print(f"Chapter files: {len(items)}")
    print(f"Voice: {args.voice}  rate={args.rate}  pitch={args.pitch}\n")

    total = len(items)
    for i, (mp3_path, chapter) in enumerate(items, 1):
        if mp3_path.exists() and not args.overwrite:
            print(
                f"[{i}/{total}] {chapter.title!r} — skipping, "
                f"{mp3_path.name} already exists (use --overwrite to re-synth)"
            )
            continue

        char_count = len(chapter.text)
        print(
            f"[{i}/{total}] {chapter.title!r} ({char_count} chars) → {mp3_path.name}"
        )
        await synthesize_chapter(
            chapter,
            mp3_path,
            voice=args.voice,
            rate=args.rate,
            pitch=args.pitch,
        )
        print(f"  Saved: {mp3_path}")

    print(f"\nDone. Audio files in {text_dir}")


def main() -> None:
    args = cli()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
