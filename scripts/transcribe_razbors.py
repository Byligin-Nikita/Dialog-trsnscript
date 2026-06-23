"""
Razbor (analysis monologue) transcriber.

Each input/Razbor_*/result.json contains two forwarded messages from a
single analyst:
    1. A text header like "Разбор Денис:"  -> identifies the subject
    2. A single voice message            -> the actual analysis

Output: one docx per razbor in ../output/, named "Разбор_<Имя>.docx".
Inside: a bold header "Разбор: <Имя>" and the transcript below it. The
analyst's name itself is intentionally not shown (user's preference).

Reuses the WhisperTranscriber and on-disk transcript cache from the main
transcribe_dialogs module.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Reuse helpers from the main script.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from transcribe_dialogs import (  # noqa: E402
    CACHE_DIR,
    INPUT_DIR,
    OUTPUT_DIR,
    WhisperTranscriber,
    _flatten_text,
    iter_messages,
    msg_voice_path,
    safe_filename,
    transcribe_cached,
)

_RAZBOR_HEADER_RE = re.compile(
    r"^\s*разбор\b[\s:\-—–]*([^\n:]+?)[\s:.\-—–]*$",
    re.IGNORECASE | re.UNICODE,
)


def parse_razbor_subject(text: str) -> str | None:
    """Return the subject name from a "Разбор <Имя>:" header, or None."""
    if not text:
        return None
    m = _RAZBOR_HEADER_RE.match(text.strip())
    if not m:
        return None
    name = m.group(1).strip(" :.-—–")
    return name or None


def process_razbor(export_dir: Path, transcriber: WhisperTranscriber) -> Path:
    data = json.loads((export_dir / "result.json").read_text(encoding="utf-8"))
    messages = list(iter_messages(data))
    if not messages:
        raise RuntimeError(f"No messages in {export_dir}")

    # First message with text -> header.
    subject: str | None = None
    for m in messages:
        t = _flatten_text(m.get("text")).strip()
        if t:
            subject = parse_razbor_subject(t)
            if subject:
                break
    if subject is None:
        # Fallback: use export folder name.
        subject = export_dir.name

    # Collect and transcribe all voice messages in order; concatenate.
    parts: list[str] = []
    for m in messages:
        voice = msg_voice_path(m, export_dir)
        if voice is None:
            continue
        parts.append(transcribe_cached(voice, transcriber))
    body = "\n\n".join(p for p in parts if p).strip()
    if not body:
        raise RuntimeError(f"No transcribable audio in {export_dir}")

    return write_razbor_docx(subject, body)


def write_razbor_docx(subject: str, body: str) -> Path:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    style = doc.styles["Normal"]
    style.font.size = Pt(12)

    header = doc.add_paragraph()
    run = header.add_run(f"Разбор: {subject}")
    run.bold = True

    p = doc.add_paragraph(body)
    p.paragraph_format.space_after = Pt(10)

    out_name = f"Разбор_{safe_filename(subject)}.docx"
    out_path = OUTPUT_DIR / out_name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path


def find_razbor_exports() -> list[Path]:
    if not INPUT_DIR.exists():
        return []
    return sorted(
        p for p in INPUT_DIR.iterdir()
        if p.is_dir()
        and p.name.lower().startswith("razbor_")
        and (p / "result.json").exists()
    )


def main() -> int:
    exports = find_razbor_exports()
    if not exports:
        print("No Razbor_* exports found.", file=sys.stderr)
        return 1
    transcriber = WhisperTranscriber()
    for export_dir in exports:
        print(f"\n=== {export_dir.name} ===", file=sys.stderr)
        out = process_razbor(export_dir, transcriber)
        print(f"-> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
