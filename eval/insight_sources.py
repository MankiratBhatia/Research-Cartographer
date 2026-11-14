"""The external datasets used to evaluate extraction, as declared in `insight_sources.yaml`.

The manifest is the single record of where each dataset comes from, under what licence,
how its labels were made and what it may be used to measure. Loading validates it, so a
source with no provenance, an unknown provenance level or no stated limits cannot be used.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import REPO_ROOT  # noqa: E402

EVAL_DIR = REPO_ROOT / "eval"
MANIFEST = EVAL_DIR / "insight_sources.yaml"
LOCK = EVAL_DIR / "insight_sources.lock.json"
EXTERNAL_DIR = REPO_ROOT / "data" / "eval_external"  # gitignored: data/* is not committed

# How a source's labels were made, from most to least directly human.
PROVENANCE_LEVELS = ("human-expert", "human-corrected", "human-crowd")
MEASURES = (
    "type_precision",
    "salient_precision",
    "salient_recall",
    "evidence_placement",
    # Phase 5, concept merging (docs/EVALUATION_PROTOCOL_PHASE_5.md)
    "merge_precision",
    "merge_recall",
    "hierarchy_false_merge_rate",
    "false_merge_rate",
)


class ManifestError(ValueError):
    """The manifest is missing something an honest evaluation depends on."""


@dataclass(frozen=True)
class SourceFile:
    url: str
    archive: bool = False

    @property
    def filename(self) -> str:
        return self.url.rstrip("/").rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Annotation:
    provenance: str
    method: str
    agreement: str
    evidence: str


@dataclass(frozen=True)
class Source:
    name: str
    title: str
    citation: str
    homepage: str
    files: tuple[SourceFile, ...]
    licence: str
    licence_evidence: str
    redistribute: bool
    unit: str
    annotation: Annotation
    labels: tuple[str, ...]
    measures: tuple[str, ...]
    limits: tuple[str, ...]
    used: bool = True  # an unused source is kept for the record but never downloaded or scored
    unused_reason: str | None = None

    @property
    def directory(self) -> Path:
        return EXTERNAL_DIR / self.name


def _text(entry: dict[str, Any], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}: '{key}' must be a non-empty string")
    return value


def _strings(entry: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = entry.get(key)
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(v, str) and v.strip() for v in value)
    ):
        raise ManifestError(f"{where}: '{key}' must be a non-empty list of strings")
    return tuple(value)


def _source(name: str, entry: Any) -> Source:
    where = f"source '{name}'"
    if not isinstance(entry, dict):
        raise ManifestError(f"{where}: must be a mapping")
    files_raw = entry.get("files")
    if not isinstance(files_raw, list) or not files_raw:
        raise ManifestError(f"{where}: 'files' must be a non-empty list")
    files: list[SourceFile] = []
    for item in files_raw:
        if not isinstance(item, dict):
            raise ManifestError(f"{where}: each file must be a mapping")
        url = _text(item, "url", where)
        if not url.startswith(("https://", "http://")):
            raise ManifestError(f"{where}: unsupported URL {url!r}")
        files.append(SourceFile(url=url, archive=bool(item.get("archive", False))))
    if len({f.filename for f in files}) != len(files):
        raise ManifestError(f"{where}: two files share a name")

    annotation_raw = entry.get("annotation")
    if not isinstance(annotation_raw, dict):
        raise ManifestError(f"{where}: 'annotation' must say how the labels were made")
    annotation = Annotation(
        provenance=_text(annotation_raw, "provenance", where),
        method=_text(annotation_raw, "method", where),
        agreement=_text(annotation_raw, "agreement", where),
        evidence=_text(annotation_raw, "evidence", where),
    )
    if annotation.provenance not in PROVENANCE_LEVELS:
        raise ManifestError(
            f"{where}: provenance {annotation.provenance!r} is not one of {PROVENANCE_LEVELS}"
        )
    measures = _strings(entry, "measures", where)
    unknown = set(measures) - set(MEASURES)
    if unknown:
        raise ManifestError(f"{where}: unknown measures {sorted(unknown)}")
    status = entry.get("status", "used")
    if status not in ("used", "unused"):
        raise ManifestError(f"{where}: 'status' must be 'used' or 'unused'")
    unused_reason = entry.get("unused_reason")
    if status == "unused" and not (isinstance(unused_reason, str) and unused_reason.strip()):
        raise ManifestError(f"{where}: an unused source needs an 'unused_reason'")
    redistribute = entry.get("redistribute")
    if not isinstance(redistribute, bool):
        raise ManifestError(f"{where}: 'redistribute' must be true or false")

    return Source(
        name=name,
        title=_text(entry, "title", where),
        citation=_text(entry, "citation", where),
        homepage=_text(entry, "homepage", where),
        files=tuple(files),
        licence=_text(entry, "licence", where),
        licence_evidence=_text(entry, "licence_evidence", where),
        redistribute=redistribute,
        unit=_text(entry, "unit", where),
        annotation=annotation,
        labels=_strings(entry, "labels", where),
        measures=measures,
        limits=_strings(entry, "limits", where),
        used=status == "used",
        unused_reason=unused_reason if status == "unused" else None,
    )


def load_sources(path: Path = MANIFEST) -> dict[str, Source]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("sources"), dict):
        raise ManifestError(f"{path}: expected a top-level 'sources' mapping")
    return {name: _source(name, entry) for name, entry in raw["sources"].items()}
