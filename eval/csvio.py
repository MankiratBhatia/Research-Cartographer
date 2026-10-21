"""CSV helpers for the review sheets: standard quoting, optional columns, UTF-8 with BOM.

Quoting rules are never guessed (`csv.Sniffer` mis-detects them on abstracts that contain quote
characters and silently corrupts rows); only the delimiter is detected, from the header line,
because spreadsheets in some locales save with `;` or tabs.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from pathlib import Path

from eval.pools import EvalDataError


def read_csv(path: Path, columns: Sequence[str], required: Sequence[str]) -> list[dict[str, str]]:
    """Rows as dicts over `columns`; `required` columns must exist, others default to ''."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            text = handle.read()
    except OSError as exc:
        raise EvalDataError(f"cannot read sheet {path}: {exc}") from exc
    delimiter = max(",;\t", key=text.split("\n", 1)[0].count)
    records = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    if not records:
        raise EvalDataError(f"{path}: the sheet is empty")
    header, body = records[0], records[1:]
    missing = set(required) - set(header)
    if missing:
        raise EvalDataError(f"{path}: missing columns {sorted(missing)}")
    too_long = [n for n, record in enumerate(body, start=2) if len(record) > len(header)]
    if too_long:
        raise EvalDataError(
            f"{path}: rows {too_long[:5]} have extra fields; the sheet is malformed"
        )
    rows = []
    for record in body:
        cells = dict(zip(header, record + [""] * (len(header) - len(record)), strict=True))
        rows.append({c: cells.get(c, "") for c in columns})
    return rows


def write_csv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(rows)
