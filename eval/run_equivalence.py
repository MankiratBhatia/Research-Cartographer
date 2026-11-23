"""Run-pair equivalence gate (Phase 7 step S3; `docs/PHASE_7_S2_BASELINE.md`).

Usage:
    python -m eval.run_equivalence REFERENCE CANDIDATE --out data/eval/<...>.json
        [--expected FILE.yaml] [--yes]

Compares two evaluation run directories (for the S3 gate: M, the Phase 6 development scoring of
the pre-refactor tree, against a zero-spend scoring of the refactored tree made the same way) and
exits 0 only if no unexplained difference exists. Offline: it opens no network connection,
imports nothing from `app`, opens every database read-only and writes one JSON report under
`data/eval/`. Without `--yes` it prints its plan and does nothing (exit 2). Exit 1 means at least
one unexplained difference (or a failed jobs condition); the report lists them.

Method (ported from the S2 verifier's `v4_compare.py`, sha256 a9d986ea...656, same semantics,
with the changes listed at the end):

- Every file under both directories is inventoried, whatever its extension; a file present on
  one side only is a difference. SQLite databases are recognised by their header, JSON files by
  the `.json` suffix; every other file is compared byte for byte.
- JSON is walked leaf by leaf on both sides; no key is ever dropped. A key present on one side
  only, or lists of different lengths, are differences.
- Every SQLite database: `sqlite_master` (type, name, tbl_name, sql) and `PRAGMA user_version`,
  then every table, every column, rows in rowid order (so a change of write order shows), cell
  by cell. A cell holding JSON is walked as JSON. Cells must be equal in value and type.
- A differing leaf is allowed (not a difference) only in these classes:
    uuid      equal once every UUID (dashed, or 32 hex digits on word boundaries) is replaced
              through ONE one-to-one mapping reference <-> candidate learned across the whole run
              pair. A UUID equal on both sides binds to itself, so a reference later moved to
              another existing id conflicts. A conflict is a difference.
    ts        both values are a single ISO timestamp and the key or column is one of the
              wall-clock keys in TIME_KEYS (the moment of this run's own writes). Deterministic
              dates (`published_at`, `graph.meta.as_of`, ...) are never masked.
    elapsed   numbers under an elapsed-time key (ELAPSED_KEYS), or the build wall-clock
              percentiles `latency_b0.p50` / `latency_b0.p95` (metric M10). Counts (`n`) are not.
    setorder  equal once the elements of every Python set literal are sorted (the order follows
              the per-process hash seed). Literals are parsed with `ast`, so nested parentheses,
              nested sets and quoted brackets are handled; dict literals keep their order.
  sha256 strings (64 hex digits) are never masked. Anything else is a difference.
- Extra gate condition: in the CANDIDATE run every `jobs` row of every database has
  `lease_owner` NULL, `attempts` 0, and `created_at <= started_at` when both are set. A missing
  `jobs` table or column fails the condition.
- Expected differences: an optional, explicit list (`--expected`, YAML) of location patterns,
  each with a reason. A difference whose location matches one is "explained"; every entry is
  printed and reported with its match count and every difference it explains. Empty by default.

Changes from v4_compare.py (decided before any S3 output exists):
- set literals are parsed with `ast` instead of a regex (v4 dropped the outer element text of a
  tuple holding a nested tuple, so a changed element could pass);
- timestamps are masked only when the whole value is a timestamp under a wall-clock key (v4 also
  masked timestamps inside any string whose set elements were reordered);
- no path masking: the run directory never appears in the outputs, so a path is compared as
  written (v4 masked run and repository roots);
- byte-identical JSON files and databases are walked too, so their UUIDs join the mapping;
- the `latency_b0` percentiles are elapsed-time numbers (v4 reported them as real);
- UUID conflicts are differences with a location, so they can be listed and, if ever needed,
  explained like any other.

Locations (what expected-difference patterns match; `*` matches any run of characters and
nothing else is special):
    <file>::<only-in-reference> | <only-in-candidate> | <bytes> | <unparseable-json>
    <file.json>::.key.sub[3].leaf                      JSON leaf (`#len` for a list length)
    <db>::sqlite_master:<type>:<name>                  schema object
    <db>::pragma:user_version
    <db>::<table>#rows | <table>#columns
    <db>::<table>.<column>[<row index>]                cell (JSON inside continues the path)
    <db>::jobs-condition:<what>[<row index>]           candidate jobs condition
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
EVAL_ROOT = REPO_ROOT / "data" / "eval"

UUID = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9a-f]{32}\b"
)
TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:?\d{2}|Z)?")
# Keys and columns holding the wall-clock moment of this run's own writes.
TIME_KEYS = frozenset(
    {
        "recorded_at",
        "created_at",
        "updated_at",
        "generated_at",
        "started_at",
        "finished_at",
        "lease_expires_at",
    }
)
ELAPSED_KEYS = frozenset({"seconds", "latency_ms", "elapsed", "wall_seconds"})
# (parent key, key) pairs that are elapsed time: M10's build wall-clock percentiles.
ELAPSED_LEAVES = frozenset({("latency_b0", "p50"), ("latency_b0", "p95")})
SQLITE_MAGIC = b"SQLite format 3\x00"
REAL = "REAL"
LISTED_LIMIT = 2000


# ------------------------------------------------------------------------- set literals
def _closing_brace(text: str, start: int) -> int:
    """Index of the `}` matching `text[start] == "{"`, quote-aware; -1 if unbalanced."""
    depth = 0
    quote: str | None = None
    i = start
    while i < len(text):
        ch = text[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
            if depth == 0:
                return i if ch == "}" else -1
            if depth < 0:
                return -1
        i += 1
    return -1


def _canonical_literal(segment: str) -> str:
    try:
        node = ast.parse(segment, mode="eval").body
    except SyntaxError:
        return "{" + canonical_sets(segment[1:-1]) + "}"
    if isinstance(node, ast.Set):
        parts = []
        for element in node.elts:
            source = ast.get_source_segment(segment, element)
            if source is None:  # pragma: no cover - ast always has positions here
                return segment
            parts.append(canonical_sets(source))
        return "{" + ", ".join(sorted(parts)) + "}"
    return "{" + canonical_sets(segment[1:-1]) + "}"


def canonical_sets(text: str) -> str:
    """`text` with the elements of every Python set literal in sorted order.

    Only `ast.Set` literals are reordered (recursively, so a set inside a tuple inside a set is
    handled); dict literals and anything that does not parse keep their order."""
    if "{" not in text:
        return text
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "{":
            end = _closing_brace(text, i)
            if end > 0:
                out.append(_canonical_literal(text[i : end + 1]))
                i = end + 1
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


# ------------------------------------------------------------------- expected differences
@dataclass
class Expected:
    pattern: str
    reason: str
    matched: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._regex = re.compile(".*".join(re.escape(p) for p in self.pattern.split("*")))

    def matches(self, location: str) -> bool:
        return self._regex.fullmatch(location) is not None


class EquivalenceRefused(Exception):
    """A precondition failed; nothing was compared or written."""


def load_expected(path: Path | None) -> list[Expected]:
    """Read `expected: [{pattern, reason}, ...]`; every entry needs both, nothing else."""
    if path is None:
        return []
    doc = yaml.safe_load(path.read_text("utf-8")) or {}
    if not isinstance(doc, dict) or set(doc) - {"expected", "note"}:
        raise EquivalenceRefused(f"{path}: top level must be a mapping with 'expected' (+ 'note')")
    entries = doc.get("expected") or []
    if not isinstance(entries, list):
        raise EquivalenceRefused(f"{path}: 'expected' must be a list")
    out = []
    for n, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != {"pattern", "reason"}:
            raise EquivalenceRefused(f"{path}: entry {n} must have exactly 'pattern' and 'reason'")
        pattern, reason = entry["pattern"], entry["reason"]
        if not (isinstance(pattern, str) and pattern.strip()):
            raise EquivalenceRefused(f"{path}: entry {n} has an empty pattern")
        if not (isinstance(reason, str) and reason.strip()):
            raise EquivalenceRefused(f"{path}: entry {n} has no reason")
        out.append(Expected(pattern, reason.strip()))
    return out


# ----------------------------------------------------------------------------- comparison
class Bijection:
    """One-to-one UUID mapping reference <-> candidate, learned across the run pair."""

    def __init__(self) -> None:
        self.ab: dict[str, str] = {}
        self.ba: dict[str, str] = {}

    @staticmethod
    def canon(value: str) -> str:
        return value.replace("-", "").lower()

    def bind(self, a: str, b: str) -> str | None:
        """None if consistent (and recorded), else a description of the conflict."""
        a, b = self.canon(a), self.canon(b)
        if self.ab.get(a, b) != b or self.ba.get(b, a) != a:
            return (
                f"uuid conflict: {a} -> {b} (had {a} -> {self.ab.get(a)}, {self.ba.get(b)} -> {b})"
            )
        self.ab[a], self.ba[b] = b, a
        return None


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 200 else text[:200] + "..."


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


class Comparer:
    def __init__(self) -> None:
        self.bijection = Bijection()
        self.allowed: Counter[tuple[str, str, str]] = Counter()
        self.differences: list[dict[str, str]] = []
        self.leaves = 0

    # ------------------------------------------------------------------ recording
    def difference(self, location: str, a: Any, b: Any, detail: str = "") -> None:
        entry = {"location": location, "reference": _short(a), "candidate": _short(b)}
        if detail:
            entry["detail"] = detail
        self.differences.append(entry)

    def allow(self, location: str, cls: str) -> None:
        scope, _, path = location.partition("::")
        self.allowed[(scope, re.sub(r"\[\d+\]", "[]", path), cls)] += 1

    def bind_equal(self, value: Any, location: str) -> None:
        if isinstance(value, str) and UUID.search(value):
            for u in UUID.findall(value):
                conflict = self.bijection.bind(u, u)
                if conflict:
                    self.difference(location, value, value, conflict)

    # --------------------------------------------------------------------- leaves
    def leaf(self, a: Any, b: Any, key: str, parent: str, location: str) -> None:
        self.leaves += 1
        if type(a) is type(b) and a == b:
            self.bind_equal(a, location)
            return
        if _is_number(a) and _is_number(b):
            if key in ELAPSED_KEYS or (parent, key) in ELAPSED_LEAVES:
                self.allow(location, "elapsed")
            else:
                self.difference(location, a, b)
            return
        if not (isinstance(a, str) and isinstance(b, str)):
            self.difference(location, a, b)
            return
        if key in TIME_KEYS and TS.fullmatch(a) and TS.fullmatch(b):
            self.allow(location, "ts")
            return
        ua, ub = UUID.findall(a), UUID.findall(b)
        ma, mb = UUID.sub("<uuid>", a), UUID.sub("<uuid>", b)
        if ua and ma == mb:  # same skeleton, so the same number of UUIDs in the same places
            conflicts = [c for x, y in zip(ua, ub, strict=True) if (c := self.bijection.bind(x, y))]
            if conflicts:
                self.difference(location, a, b, "; ".join(conflicts))
            else:
                self.allow(location, "uuid")
            return
        if ma != mb and canonical_sets(ma) == canonical_sets(mb):
            if ua or ub:
                self.difference(location, a, b, "set reordered around UUIDs: binding ambiguous")
            else:
                self.allow(location, "setorder")
            return
        self.difference(location, a, b)

    # ----------------------------------------------------------------------- json
    def walk(self, a: Any, b: Any, scope: str, path: str, key: str, parent: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                where = f"{scope}::{path}.{k}"
                if k not in a:
                    self.difference(where, "<missing>", b[k], "key only in candidate")
                elif k not in b:
                    self.difference(where, a[k], "<missing>", "key only in reference")
                else:
                    self.walk(a[k], b[k], scope, f"{path}.{k}", k, key)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                self.difference(f"{scope}::{path}#len", len(a), len(b))
            for i, (x, y) in enumerate(zip(a, b, strict=False)):
                self.walk(x, y, scope, f"{path}[{i}]", key, parent)
        else:
            self.leaf(a, b, key, parent, f"{scope}::{path}")

    # ------------------------------------------------------------------------- db
    def database(self, pa: Path, pb: Path, scope: str) -> dict[str, Any]:
        info: dict[str, Any] = {}
        with _open_ro(pa) as ca, _open_ro(pb) as cb:
            ua = ca.execute("pragma user_version").fetchone()[0]
            ub = cb.execute("pragma user_version").fetchone()[0]
            self.leaf(ua, ub, "user_version", "", f"{scope}::pragma:user_version")
            q = "select type, name, tbl_name, sql from sqlite_master"
            sa = {(t, n): (tn, s) for t, n, tn, s in ca.execute(q)}
            sb = {(t, n): (tn, s) for t, n, tn, s in cb.execute(q)}
            for k in sorted(set(sa) | set(sb)):
                self.leaves += 1
                if sa.get(k) != sb.get(k):
                    self.difference(
                        f"{scope}::sqlite_master:{k[0]}:{k[1]}",
                        sa.get(k, "<missing>"),
                        sb.get(k, "<missing>"),
                    )
            tables = sorted(n for t, n in sa if t == "table" and ("table", n) in sb)
            for table in tables:
                info[table] = self._table(ca, cb, table, scope)
        return info

    def _table(
        self, ca: sqlite3.Connection, cb: sqlite3.Connection, table: str, scope: str
    ) -> dict[str, Any]:
        cols_a = [r[1] for r in ca.execute(f'pragma table_info("{table}")')]
        cols_b = [r[1] for r in cb.execute(f'pragma table_info("{table}")')]
        if cols_a != cols_b:
            self.difference(f"{scope}::{table}#columns", cols_a, cols_b)
        shared = [c for c in cols_a if c in cols_b]
        select = ", ".join(f'"{c}"' for c in shared)
        try:
            rows_a = list(ca.execute(f'select {select} from "{table}" order by rowid'))
            rows_b = list(cb.execute(f'select {select} from "{table}" order by rowid'))
        except sqlite3.OperationalError:  # WITHOUT ROWID: primary-key order is the storage order
            rows_a = list(ca.execute(f'select {select} from "{table}" order by {select}'))
            rows_b = list(cb.execute(f'select {select} from "{table}" order by {select}'))
        if len(rows_a) != len(rows_b):
            self.difference(f"{scope}::{table}#rows", len(rows_a), len(rows_b))
        for i, (ra, rb) in enumerate(zip(rows_a, rows_b, strict=False)):
            for column, va, vb in zip(shared, ra, rb, strict=True):
                where = f"{table}.{column}[{i}]"
                parsed = _json_pair(va, vb) if va != vb or type(va) is not type(vb) else None
                if parsed is not None:
                    self.walk(parsed[0], parsed[1], scope, where, column, table)
                else:
                    self.leaf(va, vb, column, table, f"{scope}::{where}")
        return {"rows_reference": len(rows_a), "rows_candidate": len(rows_b), "columns": shared}


def _json_pair(a: Any, b: Any) -> tuple[Any, Any] | None:
    if not (isinstance(a, str) and isinstance(b, str) and a[:1] in "[{" and b[:1] in "[{"):
        return None
    try:
        return json.loads(a), json.loads(b)
    except ValueError:
        return None


class _ReadOnly:
    def __init__(self, path: Path) -> None:
        self.connection = sqlite3.connect(
            path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
        )

    def __enter__(self) -> sqlite3.Connection:
        return self.connection

    def __exit__(self, *exc: object) -> None:
        self.connection.close()


def _open_ro(path: Path) -> _ReadOnly:
    return _ReadOnly(path)


def _is_sqlite(path: Path) -> bool:
    with path.open("rb") as handle:
        return handle.read(len(SQLITE_MAGIC)) == SQLITE_MAGIC


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------------------------ jobs condition
def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def jobs_condition(path: Path, scope: str) -> tuple[int, list[dict[str, str]]]:
    """(rows checked, failures) for the candidate database at `path`."""
    failures: list[dict[str, str]] = []

    def fail(what: str, value: Any, detail: str) -> None:
        failures.append(
            {
                "location": f"{scope}::jobs-condition:{what}",
                "reference": "",
                "candidate": _short(value),
                "detail": detail,
            }
        )

    with _open_ro(path) as con:
        columns = {r[1] for r in con.execute('pragma table_info("jobs")')}
        if not columns:
            fail("no-jobs-table", None, "the candidate database has no jobs table")
            return 0, failures
        missing = sorted({"lease_owner", "attempts", "created_at", "started_at"} - columns)
        if missing:
            fail("missing-columns", missing, "jobs lacks the columns of migration 0005")
            return 0, failures
        rows = list(
            con.execute(
                "select lease_owner, attempts, created_at, started_at from jobs order by rowid"
            )
        )
    for i, (owner, attempts, created, started) in enumerate(rows):
        if owner is not None:
            fail(f"lease_owner[{i}]", owner, "lease_owner must be NULL")
        if type(attempts) is not int or attempts != 0:
            fail(f"attempts[{i}]", attempts, "attempts must be 0")
        if created is not None and started is not None:
            tc, ts = _timestamp(created), _timestamp(started)
            try:
                ok = tc is not None and ts is not None and tc <= ts
            except TypeError:  # naive vs aware
                ok = False
            if not ok:
                fail(f"created_at[{i}]", (created, started), "created_at must be <= started_at")
    return len(rows), failures


# ---------------------------------------------------------------------------- the gate
def compare_runs(
    reference: Path, candidate: Path, expected: Sequence[Expected] = ()
) -> dict[str, Any]:
    """Compare two run directories; the report's `passed` is the gate's verdict."""
    reference, candidate = reference.resolve(), candidate.resolve()
    for d in (reference, candidate):
        if not d.is_dir():
            raise EquivalenceRefused(f"{d} is not a directory")
    cmp = Comparer()
    fa, fb = _files(reference), _files(candidate)
    for rel in sorted(fa - fb):
        cmp.difference(f"{rel}::<only-in-reference>", rel, "<missing>")
    for rel in sorted(fb - fa):
        cmp.difference(f"{rel}::<only-in-candidate>", "<missing>", rel)
    kinds: Counter[str] = Counter()
    byte_identical: Counter[str] = Counter()
    databases: dict[str, Any] = {}
    for rel in sorted(fa & fb):
        pa, pb = reference / rel, candidate / rel
        same = _sha256(pa) == _sha256(pb)
        if _is_sqlite(pa) and _is_sqlite(pb):
            kind = "sqlite"
            databases[rel] = cmp.database(pa, pb, rel)
        elif rel.endswith(".json"):
            kind = "json"
            try:
                ja = json.loads(pa.read_text("utf-8"))
                jb = json.loads(pb.read_text("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                if not same:
                    cmp.difference(f"{rel}::<unparseable-json>", "", "", str(exc))
            else:
                cmp.walk(ja, jb, rel, "", "", "")
        else:
            kind = "bytes"
            cmp.leaves += 1
            if not same:
                cmp.difference(f"{rel}::<bytes>", _sha256(pa), _sha256(pb))
        kinds[kind] += 1
        byte_identical[kind] += same

    jobs_checked = 0
    for rel in sorted(fb):
        if _is_sqlite(candidate / rel):
            n, failures = jobs_condition(candidate / rel, rel)
            jobs_checked += n
            cmp.differences.extend(failures)

    entries = [Expected(e.pattern, e.reason) for e in expected]
    unexplained: list[dict[str, str]] = []
    for diff in cmp.differences:
        entry = next((e for e in entries if e.matches(diff["location"])), None)
        if entry is None:
            unexplained.append(diff)
        else:
            entry.matched.append(diff["location"])
    by_class: Counter[str] = Counter()
    for (_, _, cls), n in cmp.allowed.items():
        by_class[cls] += n
    jobs_failures = [d for d in cmp.differences if "::jobs-condition:" in d["location"]]
    return {
        "passed": not unexplained,
        "reference": str(reference),
        "candidate": str(candidate),
        "files_reference": len(fa),
        "files_candidate": len(fb),
        "files_by_kind": dict(kinds),
        "byte_identical_by_kind": dict(byte_identical),
        "leaves_compared": cmp.leaves,
        "allowed_by_class": dict(by_class),
        "allowed_detail": [
            {"scope": s, "path": p, "class": c, "n": n}
            for (s, p, c), n in sorted(cmp.allowed.items())
        ],
        "uuid_pairs": len(cmp.bijection.ab),
        "uuids_remapped": sum(1 for a, b in cmp.bijection.ab.items() if a != b),
        "jobs_condition": {
            "rows_checked": jobs_checked,
            "failures": len(jobs_failures),
            "passed": not jobs_failures,
        },
        "differences_total": len(cmp.differences),
        "expected": [
            {
                "pattern": e.pattern,
                "reason": e.reason,
                "matches": len(e.matched),
                "matched": e.matched[:LISTED_LIMIT],
            }
            for e in entries
        ],
        "unexplained_count": len(unexplained),
        "unexplained": unexplained[:LISTED_LIMIT],
        "databases": databases,
    }


# ---------------------------------------------------------------------------------- CLI
def _plan(args: argparse.Namespace, expected: Sequence[Expected], out: Path) -> Iterator[str]:
    yield f"reference: {args.reference.resolve()}"
    yield f"candidate: {args.candidate.resolve()}"
    yield f"expected differences: {len(expected)}" + ("" if expected else " (none)")
    for e in expected:
        yield f"  - {e.pattern}  ({e.reason})"
    yield f"report: {out}"


def main(argv: Sequence[str] | None = None, *, eval_root: Path = EVAL_ROOT) -> int:
    parser = argparse.ArgumentParser(
        description="Compare two evaluation run directories (the S3 equivalence gate). Offline."
    )
    parser.add_argument("reference", type=Path, help="the reference run directory (e.g. M)")
    parser.add_argument("candidate", type=Path, help="the run under test")
    parser.add_argument("--out", type=Path, required=True, help="report path under data/eval/")
    parser.add_argument("--expected", type=Path, help="YAML list of explained differences")
    parser.add_argument("--yes", action="store_true", help="actually compare and write")
    args = parser.parse_args(argv)
    try:
        out = args.out.resolve()
        if not out.is_relative_to(eval_root.resolve()):
            raise EquivalenceRefused(f"{out} is not under {eval_root}")
        if out.exists():
            raise EquivalenceRefused(f"{out} exists; reports are never overwritten")
        for d in (args.reference, args.candidate):
            if not d.is_dir():
                raise EquivalenceRefused(f"{d} is not a directory")
        expected = load_expected(args.expected)
    except EquivalenceRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for line in _plan(args, expected, out):
        print(line)
    if not args.yes:
        print("nothing compared or written: re-run with --yes", file=sys.stderr)
        return 2

    report = compare_runs(args.reference, args.candidate, expected)
    report["system"] = {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "tool_sha256": _sha256(Path(__file__)),
        "expected_file": str(args.expected.resolve()) if args.expected else None,
        "expected_file_sha256": _sha256(args.expected) if args.expected else None,
        "python": sys.version.split()[0],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str) + "\n", "utf-8")

    print(
        f"files: {report['files_reference']} / {report['files_candidate']} "
        f"{report['files_by_kind']}; leaves compared: {report['leaves_compared']}"
    )
    print(
        f"allowed: {report['allowed_by_class']}; uuid pairs {report['uuid_pairs']} "
        f"({report['uuids_remapped']} remapped)"
    )
    jc = report["jobs_condition"]
    print(f"jobs condition: {jc['rows_checked']} rows, {jc['failures']} failures")
    for e in report["expected"]:
        print(f"expected [{e['matches']} matched] {e['pattern']}: {e['reason']}")
    print(f"differences: {report['differences_total']}, unexplained: {report['unexplained_count']}")
    for d in report["unexplained"][:40]:
        print(f"  UNEXPLAINED {d['location']}: {d['reference']} != {d['candidate']}")
    print(f"verdict: {'PASS' if report['passed'] else 'FAIL'}; report {out}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
