"""
Telegram dialog transcriber.

Reads Telegram Desktop JSON exports from ../input/<dialog>/result.json,
transcribes voice messages with faster-whisper, and writes one .docx per
dialog into ../output/.

Naming & labelling
------------------
The output file is named after the export FOLDER (e.g. ``dialog_9`` ->
``dialog_9.docx``). Because folder names are unique, two dialogs never
collide on disk -- even when they were forwarded from the same author.

Each reply is labelled with its AUTHOR, read from the ``forwarded_from``
field (the user re-forwarded the conversations into their own chats, so
every message keeps its original author there; the plain ``from`` field is
the fallback). The only special-cased label is the psychologist: any
author whose name matches PSY_NAME ("Maria") exactly is shown as
"Психолог". Everyone else keeps their own name (e.g. "Zoya Arutyunova",
"PS.mebel Maria", "Марьяна Туганова").

Consecutive messages from the same author are merged into one labelled
block for readability.

Voice transcriptions are cached on disk so re-running the script does not
re-transcribe audio that was already processed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

# -- paths ---------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = ROOT / "input"
OUTPUT_DIR = ROOT / "output"
CACHE_DIR = ROOT / ".cache" / "transcripts"
FFMPEG_DIR = ROOT / "scripts" / "bin"

# Make bundled ffmpeg discoverable by faster-whisper / av / etc.
if FFMPEG_DIR.exists():
    os.environ["PATH"] = str(FFMPEG_DIR) + os.pathsep + os.environ.get("PATH", "")

# -- config --------------------------------------------------------------

PSY_NAME = "Maria"  # `forwarded_from` value that always plays the psychologist role
PSY_LABEL = "Психолог"
UNKNOWN_LABEL = "Неизвестный"

# Whisper model. "large-v3" gives best Russian quality but is heavy.
# Override at runtime with --model or env WHISPER_MODEL.
WHISPER_MODEL_NAME = os.environ.get("WHISPER_MODEL", "large-v3")
WHISPER_LANG = "ru"

# -- data classes --------------------------------------------------------


@dataclass
class Turn:
    speaker_label: str  # author of the reply ("Психолог" for the psychologist)
    text: str


# -- helpers -------------------------------------------------------------


def _flatten_text(value) -> str:
    """Telegram JSON "text" field can be a string or a list of fragments."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(item.get("text", ""))
        return "".join(parts)
    return str(value)


def iter_messages(result_json: dict) -> Iterable[dict]:
    """Yield only "message"-type entries (skip service events)."""
    for msg in result_json.get("messages", []):
        if msg.get("type") != "message":
            continue
        yield msg


def speaker_name(msg: dict) -> str:
    """Original author of the message. Uses forwarded_from when present."""
    return (msg.get("forwarded_from") or msg.get("from") or "").strip()


def is_psychologist(msg: dict) -> bool:
    return speaker_name(msg).casefold() == PSY_NAME.casefold()


def speaker_label(msg: dict) -> str:
    """Per-reply author label: "Психолог" for Maria, else the raw author."""
    if is_psychologist(msg):
        return PSY_LABEL
    return speaker_name(msg) or UNKNOWN_LABEL


def msg_voice_path(msg: dict, base: Path) -> Path | None:
    mt = msg.get("media_type")
    if mt not in {"voice_message", "audio_file"}:
        return None
    rel = msg.get("file")
    if not rel or not isinstance(rel, str) or rel.startswith("("):
        # "(File not included. Change data exporting settings to download.)"
        return None
    p = (base / rel).resolve()
    return p if p.exists() else None


def msg_text(msg: dict) -> str:
    return _flatten_text(msg.get("text")).strip()


# -- transcription -------------------------------------------------------


class WhisperTranscriber:
    def __init__(self, model_name: str = WHISPER_MODEL_NAME):
        from faster_whisper import WhisperModel

        # Try GPU first, fall back to CPU.
        try:
            self.model = WhisperModel(model_name, device="cuda", compute_type="float16")
            self.device = "cuda"
        except Exception as exc:  # noqa: BLE001
            print(f"[whisper] CUDA unavailable ({exc}); falling back to CPU int8", file=sys.stderr)
            self.model = WhisperModel(model_name, device="cpu", compute_type="int8")
            self.device = "cpu"
        print(f"[whisper] model={model_name} device={self.device}", file=sys.stderr)

    def transcribe(self, audio_path: Path) -> str:
        segments, _info = self.model.transcribe(
            str(audio_path),
            language=WHISPER_LANG,
            vad_filter=True,
            beam_size=5,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()


def cache_path_for(audio_path: Path) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        rel = audio_path.relative_to(INPUT_DIR)
        key = str(rel).replace(os.sep, "__")
    except ValueError:
        key = audio_path.name
    return CACHE_DIR / f"{key}.txt"


def transcribe_cached(audio_path: Path, transcriber: WhisperTranscriber) -> str:
    cache = cache_path_for(audio_path)
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    print(f"  [whisper] {audio_path.name}", file=sys.stderr)
    text = transcriber.transcribe(audio_path)
    cache.write_text(text, encoding="utf-8")
    return text


# -- dialog assembly -----------------------------------------------------


def build_turns(export_dir: Path, transcriber: WhisperTranscriber) -> list[Turn]:
    result_path = export_dir / "result.json"
    data = json.loads(result_path.read_text(encoding="utf-8"))

    messages = list(iter_messages(data))
    if not messages:
        raise RuntimeError(f"No messages found in {result_path}")

    turns: list[Turn] = []
    for msg in messages:
        label = speaker_label(msg)

        # Resolve text: prefer typed text; transcribe voice if present.
        text = msg_text(msg)
        voice = msg_voice_path(msg, export_dir)
        if voice is not None:
            voice_text = transcribe_cached(voice, transcriber)
            text = f"{text}\n{voice_text}".strip() if text else voice_text

        if not text:
            # Voice not included in export, or empty service message.
            continue

        # Merge consecutive same-author turns for readability.
        if turns and turns[-1].speaker_label == label:
            turns[-1].text = f"{turns[-1].text}\n{text}".strip()
        else:
            turns.append(Turn(speaker_label=label, text=text))

    return turns


# -- docx writer ---------------------------------------------------------


def write_docx(out_path: Path, turns: list[Turn]) -> None:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    style = doc.styles["Normal"]
    style.font.size = Pt(12)

    for turn in turns:
        header_p = doc.add_paragraph()
        header_run = header_p.add_run(turn.speaker_label)
        header_run.bold = True

        body = doc.add_paragraph(turn.text)
        body.paragraph_format.space_after = Pt(10)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


# -- main ----------------------------------------------------------------


def find_exports() -> list[Path]:
    if not INPUT_DIR.exists():
        return []
    return sorted(
        p for p in INPUT_DIR.iterdir() if p.is_dir() and (p / "result.json").exists()
    )


def safe_filename(name: str) -> str:
    name = re.sub(r"[^\w\- .]+", "_", name, flags=re.UNICODE)
    return name.strip().strip("_") or "dialog"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Transcribe Telegram dialogs to docx.")
    parser.add_argument(
        "--only",
        help="Process only export directories whose name contains this substring.",
    )
    parser.add_argument(
        "--model",
        default=WHISPER_MODEL_NAME,
        help=f"faster-whisper model name (default: {WHISPER_MODEL_NAME}).",
    )
    args = parser.parse_args(argv)

    exports = find_exports()
    if args.only:
        exports = [p for p in exports if args.only in p.name]
    if not exports:
        print(f"No exports found in {INPUT_DIR}", file=sys.stderr)
        return 1

    transcriber = WhisperTranscriber(model_name=args.model)

    for export_dir in exports:
        print(f"\n=== {export_dir.name} ===", file=sys.stderr)
        turns = build_turns(export_dir, transcriber)
        out_name = safe_filename(export_dir.name) + ".docx"
        out_path = OUTPUT_DIR / out_name
        write_docx(out_path, turns)
        print(f"-> {out_path}  ({len(turns)} turns)", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
