# PDF-to-Audiobook TTS Script — Design Spec

**Date:** 2026-05-14  
**Topic:** PDF book → per-chapter MP3 audio files  
**Voice:** Male, deep, neutral Latin American Spanish

---

## Overview

A single Python CLI script (`tts_book.py`) that:
1. Parses a PDF to extract text grouped by chapter
2. Feeds each chapter's text to a neural TTS engine
3. Saves one MP3 per chapter in an output directory

---

## Architecture

```
tts_book.py
├── parse_pdf(path)         → List[Chapter(title, text)]
│   ├── extract_blocks()    → raw font-annotated text blocks via PyMuPDF
│   ├── detect_chapters()   → identify chapter boundaries by heading font size + regex
│   └── clean_text()        → dehyphenate, normalize whitespace, strip page nums
├── synthesize(chapters)    → write MP3 files
│   ├── build_ssml()        → optional pause/pitch markup per chunk
│   └── run_edge_tts()      → async edge-tts call, stream to file
└── cli()                   → argparse entry point
```

No external web service accounts required. All synthesis is done via `edge-tts` (Microsoft Edge's neural TTS accessed locally).

---

## PDF Chapter Detection

**Primary method — font-size clustering:**
- Collect all text spans with their font sizes
- Body text = median font size (most frequent)
- Heading candidates = spans with font size ≥ body × 1.2 that appear near the top of a block
- Chapter headings = heading candidates that match at least one of:
  - Start of a new page block
  - Match chapter regex (see below)

**Chapter regex patterns (case-insensitive):**
```
^(capítulo|capitulo|chapter|parte|part|sección|seccion|section)\s+[\dIVXLCivxlc]+
^\d+\.\s+\w+
^[IVXLCivxlc]+\.\s+\w+
```

**Fallback:** If fewer than 2 chapters detected, warn the user and produce a single `full_book.mp3`.

---

## Text Cleaning Pipeline

Per chapter, in order:
1. **Dehyphenate**: `(\w+)-\n(\w+)` → `\1\2` (PDF line-break hyphens)
2. **Normalize whitespace**: collapse runs of spaces/newlines
3. **Strip page numbers**: remove isolated numbers on their own line (common in PDFs)
4. **Encode fix**: handle common ligature artifacts (`ﬁ` → `fi`, `ﬂ` → `fl`)
5. **Truncate to edge-tts limit**: edge-tts has a ~5000 char limit per call; chunk long chapters into sequential segments and concatenate the resulting audio

---

## TTS Engine

**Library:** `edge-tts` (pip package, no API key)  
**Voice:** `es-MX-JorgeNeural`  
- Language: Spanish (Mexico) — universally understood neutral Latin American accent  
- Gender: Male  
- Style: Neutral/professional, clear diction, naturally deep timbre

**Voice parameters:**
```python
VOICE = "es-MX-JorgeNeural"
RATE  = "-5%"      # slightly slower for audiobook comfort
PITCH = "-3Hz"     # marginally deeper without distorting clarity
VOLUME = "+0%"     # default
```

**Chunking:** chapters longer than 4 500 chars are split at sentence boundaries (`.`, `!`, `?`, `…` followed by space/newline) before being sent, then the resulting audio bytes are concatenated in order using `pydub` → single MP3 per chapter.

---

## Output

```
audio/
├── chapter_01_Introduccion.mp3
├── chapter_02_El_Inicio.mp3
└── ...
```

- Directory defaults to `./audio/` relative to the PDF's location
- File names: `chapter_{N:02d}_{sanitized_title}.mp3`
- Title sanitization: keep alphanumeric + underscore, max 40 chars, replace spaces with `_`

---

## CLI Interface

```
python tts_book.py <pdf_path> [options]

Arguments:
  pdf_path              Path to input PDF file

Options:
  --output-dir DIR      Output directory (default: ./audio beside PDF)
  --voice VOICE         edge-tts voice name (default: es-MX-JorgeNeural)
  --rate RATE           Speaking rate adjustment (default: -5%)
  --pitch PITCH         Pitch adjustment (default: -3Hz)
  --list-voices         List available Spanish voices and exit
  --dry-run             Extract and print chapter list without synthesizing
```

---

## Dependencies

```
PyMuPDF>=1.24.0       # PDF parsing with font metadata
edge-tts>=6.1.9       # Neural TTS, no API key
pydub>=0.25.1         # MP3 chunk concatenation
```

System requirement: `ffmpeg` must be on PATH (required by pydub for MP3 encoding).

---

## Error Handling

| Scenario | Behavior |
|---|---|
| PDF is password-protected | Exit with clear message |
| No chapters found | Warn, produce `full_book.mp3` |
| Chapter text is empty | Skip with warning |
| edge-tts network error | Retry 3× with exponential backoff, then fail chapter |
| Output dir not writable | Exit before processing |

---

## Spec Self-Review

- No TBDs or placeholders
- Architecture, file naming, chunking logic, and error handling are all consistent
- Scope is a single script + requirements.txt — focused and deliverable
- Chunking strategy (sentence-boundary split + pydub concat) resolves the edge-tts character limit without complexity
