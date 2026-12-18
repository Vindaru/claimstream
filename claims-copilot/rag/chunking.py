"""Chunking: cut documents into pieces small enough to retrieve and put in a prompt.

Why it matters: the model only sees the chunks retrieval returns. Too big, and each answer drags in thousands of
tokens of unrelated text (cost, latency, and the right sentence gets lost in the middle). Too small, and a fact is
split from its context ("$250" without "emergency room"), so retrieval finds half an answer.

Two strategies, so they can be compared on the same eval set (rag_eval.py --sweep):
  * fixed:   every N tokens with an overlap, ignoring the document's structure (the simple default many tools use);
  * heading: one chunk per markdown section, prefixed with the document title and section heading, and split
             further only if a section is longer than N tokens. Tables stay whole.
"""
import math
import re
from dataclasses import dataclass
from pathlib import Path

DOCS = Path(__file__).parent / "docs"


def count_tokens(text: str) -> int:
    """Approximate tokens: about 4 characters per token for English. Good enough to compare strategies offline;
    live runs report the model's real token usage."""
    return max(1, math.ceil(len(text) / 4))


@dataclass(frozen=True)
class Chunk:
    id: str        # doc#section-or-window
    doc: str       # file name, e.g. appeals_and_grievances.md
    heading: str   # section heading ("" for fixed windows)
    text: str      # what gets embedded or indexed and shown to the model

    @property
    def tokens(self) -> int:
        return count_tokens(self.text)


def load_docs(folder: Path = DOCS) -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted(folder.glob("*.md"))}


def fixed_chunks(name: str, text: str, size: int = 200, overlap: int = 40) -> list[Chunk]:
    """Windows of about `size` tokens, each starting `size - overlap` tokens after the last. Splits on word
    boundaries, but happily cuts a table or a sentence about deadlines in half."""
    words = text.split()
    per_word = len(text) / max(1, len(words)) / 4  # tokens per word, for this text
    step_words = max(1, int((size - overlap) / per_word))
    size_words = max(1, int(size / per_word))
    chunks = []
    for i, start in enumerate(range(0, len(words), step_words)):
        piece = " ".join(words[start:start + size_words])
        chunks.append(Chunk(id=f"{name}#w{i}", doc=name, heading="", text=piece))
        if start + size_words >= len(words):
            break
    return chunks


def heading_chunks(name: str, text: str, size: int = 400) -> list[Chunk]:
    """One chunk per '## ' section, each starting with 'Title > Heading' so a chunk about '72 hours' still says
    whether it is about appeals or prior authorization. Sections longer than `size` tokens are split on blank
    lines (paragraphs), never inside a table."""
    title = text.splitlines()[0].lstrip("# ").strip()
    parts = re.split(r"(?m)^## ", text)
    chunks = []
    for part in parts[1:]:
        heading, _, body = part.partition("\n")
        prefix = f"{title} > {heading.strip()}\n"
        pieces, current = [], ""
        for para in [p for p in body.strip().split("\n\n") if p.strip()]:
            if current and count_tokens(prefix + current + para) > size:
                pieces.append(current)
                current = ""
            current += para + "\n\n"
        if current:
            pieces.append(current)
        slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
        for j, piece in enumerate(pieces):
            suffix = f"-{j}" if len(pieces) > 1 else ""
            chunks.append(Chunk(id=f"{name}#{slug}{suffix}", doc=name, heading=heading.strip(),
                                text=prefix + piece.strip()))
    return chunks


def chunk_all(strategy: str = "heading", size: int = 400, overlap: int = 40, docs: dict | None = None) -> list[Chunk]:
    docs = docs if docs is not None else load_docs()
    out = []
    for name, text in docs.items():
        out += heading_chunks(name, text, size) if strategy == "heading" else fixed_chunks(name, text, size, overlap)
    return out
