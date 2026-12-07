"""Shared text processing, regular expression and checkpoint utilities."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from config import CHECKPOINT_DIR, EVIDENCE_LENGTH, TOOLS_TO_SEARCH
from table import ABBREVIATIONS, TOOLS

ACTIVE_TOOLS = [tool for tool in TOOLS if tool.name in set(TOOLS_TO_SEARCH)]

# Source files included in the screening cache fingerprint.
SCREENING_FILES = (
    "config.py", "table.py", "helpers.py", "sections.py", "screening.py",
    "pubmed.py",
)

SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[\"'\u201c])")
ABBREVIATION_END_RE = re.compile(
    r"(?:^|[\s(])(?:"
    + "|".join(re.escape(word) for word in ABBREVIATIONS)
    + r")\.$",
    re.IGNORECASE,
)


# =============================================================================
# TEXT
# =============================================================================
def text(element: ET.Element | None) -> str:
    """Extract XML text with normalised whitespace."""
    if element is None:
        return ""
    return " ".join(" ".join(element.itertext()).split())


def clean_text(value) -> str:
    return " ".join(str(value or "").split())


def unique(values) -> list:
    """Remove duplicates while preserving order."""
    return list(dict.fromkeys(values))


def yes_no(value) -> str:
    return "Yes" if value else "No"


def shorten(value: str, limit: int = EVIDENCE_LENGTH) -> str:
    """Truncate text at a word boundary."""
    if len(value) <= limit:
        return value
    return value[:limit].rsplit(" ", 1)[0] + " ..."


def split_sentences(value: str) -> list[str]:
    """Split each text line independently, preserving common abbreviations such as
    e.g. and et al.
    """
    sentences = []
    for line in str(value or "").splitlines():
        pieces: list[str] = []
        for piece in SENTENCE_END_RE.split(clean_text(line)):
            if pieces and ABBREVIATION_END_RE.search(pieces[-1]):
                pieces[-1] = f"{pieces[-1]} {piece}"
            elif piece:
                pieces.append(piece)
        sentences.extend(pieces)
    return sentences


# =============================================================================
# REGULAR EXPRESSIONS
# =============================================================================
def compile_pattern(pattern: str, case_sensitive: bool = False):
    return re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)


def flagged(pattern: str, case_sensitive: bool) -> str:
    """Preserve a pattern's case setting within a combined expression."""
    return f"(?{'' if case_sensitive else 'i'}:{pattern})"


def combined_pattern(tools, include_relaxed: bool = False) -> re.Pattern:
    """Combine tool patterns for preliminary matching.

    An empty tool set produces a pattern that matches nothing.
    """
    parts = []
    for tool in tools:
        parts.append(flagged(tool.pattern, tool.case_sensitive))
        if include_relaxed and tool.relaxed:
            parts.append(flagged(tool.relaxed, tool.case_sensitive))
    return re.compile("|".join(parts) if parts else r"(?!)")


# =============================================================================
# CHECKPOINTS
# =============================================================================
def batches(values: list, size: int):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def batch_path(folder: Path, number: int) -> Path:
    return folder / f"batch_{number:05d}.pkl.gz"


def stable_signature(values) -> str:
    payload = "\n".join(str(value) for value in values)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def code_signature() -> str:
    """Compute a fingerprint of screening source files."""
    folder = Path(__file__).resolve().parent
    return stable_signature(
        hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in SCREENING_FILES
    )


def checkpoint_folder(stage: str, signature: str) -> Path:
    folder = CHECKPOINT_DIR / stage / signature
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save_pickle_atomic(value, path: Path) -> None:
    """Write the pickle to a temporary file before replacing the destination."""
    temporary = path.with_name(path.name + ".tmp")
    pd.to_pickle(value, temporary, compression="gzip")
    temporary.replace(path)