"""Prompt versions and their text (plan section 10.2).

The prompt version is part of the insight cache key, so a prompt's text must never change
under an existing version: cached insights would then claim to come from text that was
never sent. Each version is pinned to the sha256 of its file, and loading refuses a file
that does not match. To change a prompt, add a new file and version (`extract_v2`), and
leave the old one alone.

Dependency rule: may import only `app.llm.*` and `app.config`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.llm.types import LLMConfigError

PROMPTS_DIR = Path(__file__).resolve().parent

EXTRACT_V1 = "extract_v1"
EXTRACTION_PROMPT_VERSION = EXTRACT_V1  # the version new extractions use

# Version -> sha256 of the file's text (newlines normalised to "\n").
PINNED_DIGESTS: dict[str, str] = {
    EXTRACT_V1: "59b1c2b8abf0d27907c5d2940dad93ea2e54f0bec0daf1cc3d8f5a1397dddc40",
}


class PromptError(LLMConfigError):
    """A prompt version is unknown, missing, or its text does not match its pin."""


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str
    sha256: str


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_prompt(version: str, *, directory: Path = PROMPTS_DIR) -> Prompt:
    """The prompt for `version`, verified against its pinned digest."""
    if version not in PINNED_DIGESTS:
        raise PromptError(f"unknown prompt version {version!r}")
    path = directory / f"{version}.txt"
    try:
        # Text mode turns any "\r\n" into "\n", so a Windows checkout hashes the same.
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PromptError(f"cannot read prompt {path}: {exc}") from exc
    actual = digest(text)
    if actual != PINNED_DIGESTS[version]:
        raise PromptError(
            f"prompt {version} changed (sha256 {actual}); prompts are immutable once "
            "versioned, so add a new version instead of editing this one"
        )
    return Prompt(version, text, actual)


@lru_cache
def extraction_prompt() -> Prompt:
    """The current extraction prompt, loaded and verified once per process."""
    return load_prompt(EXTRACTION_PROMPT_VERSION)
