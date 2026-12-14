"""The check types' instructions, read from text files in this package (`model_router/instructions/<type>.txt`).

The files are the one place each instruction is written, so a run on another model can be given the identical words
(`mr.py instruction <type>` prints them). A file is read only for a name on the closed list, and refused if it is
empty, too long, not plain text, or holds the lines that frame the text in a prompt.
"""
from __future__ import annotations

import unicodedata
from pathlib import Path

from model_router.domain.routing import CHECK_TYPES, TEXT_BEGIN, TEXT_END, UseCase

INSTRUCTIONS_DIR = Path(__file__).resolve().parent.parent / "instructions"
MAX_INSTRUCTION_CHARS = 4_000


def load_check_type(name: str, folder: Path = INSTRUCTIONS_DIR) -> UseCase:
    """The check type's use case, with its file's text (trailing blank space removed) as the instruction, or ValueError."""
    if name not in CHECK_TYPES:
        raise ValueError(f"not a check type; the check types are {', '.join(CHECK_TYPES)}")
    try:
        text = (folder / f"{name}.txt").read_text(encoding="utf-8").rstrip()
    except FileNotFoundError:
        raise ValueError(f"the instruction file for {name} is missing") from None
    except (OSError, UnicodeError):
        raise ValueError(f"the instruction file for {name} cannot be read as text") from None
    if not text.strip():
        raise ValueError(f"the instruction file for {name} is empty")
    if len(text) > MAX_INSTRUCTION_CHARS:
        raise ValueError(f"the instruction file for {name} is over {MAX_INSTRUCTION_CHARS} characters")
    if TEXT_BEGIN in text or TEXT_END in text:
        raise ValueError(f"the instruction file for {name} holds a line that frames the text")
    if any(ch != "\n" and unicodedata.category(ch) in ("Cc", "Cf") for ch in text):
        raise ValueError(f"the instruction file for {name} holds control characters")
    return UseCase(name=name, instruction=text)
