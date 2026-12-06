"""What a parser returns: a document's canonical text and its passages with offsets.

The canonical text is the normalised passages joined by `PASSAGE_SEPARATOR`, so for every
passage `document.text[p.char_start:p.char_end] == p.text`, and each passage text is a fixed
point of `normalise_text`. Headings are not part of the text: they are the passages'
`section_path`.

Dependency rule: may import only `app.sources.*`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.sources.dom import DocumentTooLarge
from app.sources.text import normalise_text

# Pinned equal to `app.storage.models.PassageKind` by a test (storage is out of reach here).
PassageKindName = Literal["paragraph", "caption", "list_item"]
PASSAGE_KINDS: tuple[PassageKindName, ...] = ("paragraph", "caption", "list_item")
PASSAGE_SEPARATOR = "\n\n"
SECTION_SEPARATOR = " > "
MAX_PASSAGES = 5_000  # a document with more passages is rejected (`DocumentTooLarge`)


@dataclass(frozen=True)
class ParsedPassage:
    idx: int
    section_path: str
    kind: PassageKindName
    text: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class BibEntry:
    """One bibliography item of a paper (best effort; not stored as passages)."""

    key: str  # the item's HTML id, e.g. "bib.bib12"
    label: str  # its visible tag, e.g. "[12]"
    text: str  # the whole entry, normalised
    title: str | None
    year: int | None
    arxiv_id: str | None


@dataclass(frozen=True)
class ParsedDocument:
    title: str | None
    text: str
    passages: tuple[ParsedPassage, ...]
    parser_version: str
    bibliography: tuple[BibEntry, ...] = ()
    sections_skipped: int = 0  # sections that could not be parsed (skipped, never guessed)
    sections_empty: int = 0  # sections with no passage in them (nested ones included)


@dataclass(frozen=True)
class RawPassage:
    section_path: str
    kind: PassageKindName
    text: str  # already normalised and non-empty


def assemble(
    title: str | None,
    raw: Sequence[RawPassage],
    *,
    parser_version: str,
    bibliography: Sequence[BibEntry] = (),
    sections_skipped: int = 0,
    sections_empty: int = 0,
) -> ParsedDocument:
    """Join the passages into the canonical text and record each one's offsets."""
    pieces: list[str] = []
    passages: list[ParsedPassage] = []
    position = 0
    for item in raw:
        if pieces:
            position += len(PASSAGE_SEPARATOR)
        start, end = position, position + len(item.text)
        passages.append(
            ParsedPassage(len(passages), item.section_path, item.kind, item.text, start, end)
        )
        pieces.append(item.text)
        position = end
    return ParsedDocument(
        title=title,
        text=PASSAGE_SEPARATOR.join(pieces),
        passages=tuple(passages),
        parser_version=parser_version,
        bibliography=tuple(bibliography),
        sections_skipped=sections_skipped,
        sections_empty=sections_empty,
    )


@dataclass
class PassageCollector:
    """Buffers text inside open passage containers and emits normalised passages.

    `open(kind)` first emits what the enclosing container has buffered so far (a list or a
    figure inside a paragraph splits it in two), then starts a new container; `close()` emits
    the container's text. Text outside every container is dropped.
    """

    passages: list[RawPassage] = field(default_factory=list)
    path: list[str] = field(default_factory=list)
    _kinds: list[PassageKindName] = field(default_factory=list)
    _buffer: list[str] = field(default_factory=list)

    @property
    def inside(self) -> bool:
        return bool(self._kinds)

    def add(self, text: str) -> None:
        if self._kinds:
            self._buffer.append(text)

    def open(self, kind: PassageKindName) -> None:
        self.flush()
        self._kinds.append(kind)

    def close(self) -> None:
        self.flush()
        self._kinds.pop()

    def flush(self) -> None:
        if self._kinds and self._buffer:
            text = normalise_text("".join(self._buffer))
            if text:
                if len(self.passages) >= MAX_PASSAGES:
                    raise DocumentTooLarge(f"more than {MAX_PASSAGES} passages")
                section = SECTION_SEPARATOR.join(p for p in self.path if p)
                self.passages.append(RawPassage(section, self._kinds[-1], text))
        self._buffer.clear()

    def state(self) -> tuple[int, int, int]:
        return len(self.passages), len(self.path), len(self._kinds)

    def restore(self, state: tuple[int, int, int]) -> None:
        """Undo everything since `state` (a section that failed to parse)."""
        passages, path, kinds = state
        del self.passages[passages:]
        del self.path[path:]
        del self._kinds[kinds:]
        self._buffer.clear()
