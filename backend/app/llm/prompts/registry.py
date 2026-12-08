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
# v2 changes only rule 8: it gives claims a word budget (at most 15 words) and states the
# 120-character limit, because v1 replies broke that limit on 73% of pilot papers.
EXTRACT_V2 = "extract_v2"
# v3 changes only rule 2 of v2: quotes of at most 20 words, and over 25 is rejected, because
# 55 of 80 claims v2 lost in the pilot had verbatim quotes just over the 25-word limit.
EXTRACT_V3 = "extract_v3"
EXTRACTION_PROMPT_VERSION = EXTRACT_V3  # the version new extractions use
# Phase 6: theme labels over a cluster fact sheet (plan section 12.2).
LABEL_V1 = "label_v1"
LABEL_PROMPT_VERSION = LABEL_V1
# Phase 6: the cited overview over the overview fact sheet (plan section 12.3).
OVERVIEW_V1 = "overview_v1"
OVERVIEW_PROMPT_VERSION = OVERVIEW_V1
# Learning step A4.5 (docs/PHASE_8_LEARNING_A4_PLAN.md section 7): deep extraction over a
# paper's passages, the course planner, the lesson writer and the support checker. The
# deep extraction version is part of the deep insight cache key; the other three are part of
# the course's and each lesson's re-run key.
DEEP_EXTRACT_V1 = "deep_extract_v1"
DEEP_EXTRACT_PROMPT_VERSION = DEEP_EXTRACT_V1
PLAN_V1 = "plan_v1"
PLAN_PROMPT_VERSION = PLAN_V1
LESSON_V1 = "lesson_v1"
LESSON_PROMPT_VERSION = LESSON_V1
CHECK_V1 = "check_v1"
CHECK_PROMPT_VERSION = CHECK_V1

# Version -> sha256 of the file's text (newlines normalised to "\n").
PINNED_DIGESTS: dict[str, str] = {
    EXTRACT_V1: "59b1c2b8abf0d27907c5d2940dad93ea2e54f0bec0daf1cc3d8f5a1397dddc40",
    EXTRACT_V2: "9b3c86186d3d4b9e1dc81cb8eeaf9088380ef22c5aeb4e72d2ca1ec6e78b206a",
    EXTRACT_V3: "2495a5e13db57539eb2abbf9aaa268339a7324b14c13add24fa76d11539b8a24",
    LABEL_V1: "655a41f625050829ac1fa96116946df72bbd775bfa260b521cd6fde7ea7470cf",
    OVERVIEW_V1: "c5235920b898a9844acd4b8a3a20996c6f768b99de836476d96c92d8a8384071",
    DEEP_EXTRACT_V1: "e54cc9c07e276a1a8f5eae67e6fe2bf26a4817922df233765b8315778b3d1020",
    PLAN_V1: "fd8e3a287028913821bc3d10b2c83d22762e010cd969416699054d94768ffedf",
    LESSON_V1: "e4f183d0c42de7f6116d5d119af504cbecf82757652acf01e26dfa7ec2428a03",
    CHECK_V1: "c1964f869b5bd477077b81ee89593eaff0f493d80a32d2d4b119d710e32eb2fa",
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


@lru_cache
def label_prompt() -> Prompt:
    """The current theme-label prompt, loaded and verified once per process."""
    return load_prompt(LABEL_PROMPT_VERSION)


@lru_cache
def overview_prompt() -> Prompt:
    """The current overview prompt, loaded and verified once per process."""
    return load_prompt(OVERVIEW_PROMPT_VERSION)


@lru_cache
def deep_extract_prompt() -> Prompt:
    """The current deep extraction prompt, loaded and verified once per process."""
    return load_prompt(DEEP_EXTRACT_PROMPT_VERSION)


@lru_cache
def plan_prompt() -> Prompt:
    """The current course planner prompt, loaded and verified once per process."""
    return load_prompt(PLAN_PROMPT_VERSION)


@lru_cache
def lesson_prompt() -> Prompt:
    """The current lesson writer prompt, loaded and verified once per process."""
    return load_prompt(LESSON_PROMPT_VERSION)


@lru_cache
def check_prompt() -> Prompt:
    """The current support checker prompt, loaded and verified once per process."""
    return load_prompt(CHECK_PROMPT_VERSION)
