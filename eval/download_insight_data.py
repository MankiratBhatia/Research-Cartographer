"""Download the external evaluation datasets: `python -m eval.download_insight_data --yes`.

Network, and opt-in: without `--yes` it only prints what it would fetch. Files land in
data/eval_external/<source>/ (gitignored). Each file's sha256 is pinned in
eval/insight_sources.lock.json the first time it is downloaded (commit that file after
reviewing the data), and every later download must match it exactly, or nothing is kept.
Archives are unpacked with tarfile's "data" filter, which refuses absolute paths, links
out of the target and other unsafe members.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.insight_sources import LOCK, MANIFEST, Source, SourceFile, load_sources  # noqa: E402

MAX_BYTES = 200 * 1024 * 1024  # far above any of the declared files
TIMEOUT_SECONDS = 120.0
USER_AGENT = "research-cartographer-eval/0.1"


class DownloadError(RuntimeError):
    """A file could not be fetched, was too large, or did not match its pinned checksum."""


def read_lock(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    data: dict[str, dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def write_lock(path: Path, lock: dict[str, dict[str, Any]]) -> None:
    path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _fetch(client: httpx.Client, url: str, target: Path) -> tuple[str, int]:
    """Stream `url` into `target`; return its sha256 and size."""
    digest, size = hashlib.sha256(), 0
    try:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise DownloadError(f"{url}: HTTP {response.status_code}")
            with target.open("wb") as out:
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise DownloadError(f"{url}: larger than {MAX_BYTES} bytes")
                    digest.update(chunk)
                    out.write(chunk)
    except httpx.HTTPError as exc:
        raise DownloadError(f"{url}: {type(exc).__name__}: {exc}") from exc
    return digest.hexdigest(), size


def _unpack(archive: Path, into: Path) -> None:
    try:
        with tarfile.open(archive, "r:*") as tar:
            tar.extractall(into, filter="data")
    except tarfile.TarError as exc:  # includes the filter's refusals of unsafe members
        raise DownloadError(f"{archive.name}: unsafe or unreadable archive: {exc}") from exc


def download_file(
    client: httpx.Client,
    source: Source,
    file: SourceFile,
    lock: dict[str, dict[str, Any]],
    *,
    now: datetime | None = None,
) -> str:
    """Fetch one file into the source's directory. Returns "pinned" (first download,
    checksum recorded) or "verified" (matched the existing pin). Leaves nothing behind
    if the checksum does not match."""
    destination = source.directory
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as scratch:
        temporary = Path(scratch) / file.filename
        sha256, size = _fetch(client, file.url, temporary)
        pinned = lock.get(source.name, {}).get(file.url)
        if pinned is not None and pinned["sha256"] != sha256:
            raise DownloadError(
                f"{file.url}: sha256 {sha256} does not match the pinned {pinned['sha256']}; "
                "the file changed upstream. Nothing was kept."
            )
        if file.archive:
            unpacked = Path(scratch) / "unpacked"
            _unpack(temporary, unpacked)
            for item in unpacked.iterdir():
                final = destination / item.name
                if final.is_dir():
                    shutil.rmtree(final)
                elif final.exists():
                    final.unlink()
                shutil.move(str(item), final)
        else:
            shutil.move(str(temporary), destination / file.filename)
    if pinned is not None:
        return "verified"
    stamp = (now or datetime.now(UTC)).isoformat(timespec="seconds")
    lock.setdefault(source.name, {})[file.url] = {
        "sha256": sha256,
        "bytes": size,
        "pinned_at": stamp,
    }
    return "pinned"


def run(
    names: Sequence[str] | None,
    *,
    client: httpx.Client,
    manifest: Path = MANIFEST,
    lock_path: Path = LOCK,
) -> dict[str, str]:
    sources = load_sources(manifest)
    unknown = set(names or ()) - set(sources)
    if unknown:
        raise DownloadError(f"unknown sources: {sorted(unknown)}")
    unused = sorted(n for n in names or () if not sources[n].used)
    if unused:
        raise DownloadError(f"sources marked unused in the manifest: {unused}")
    lock = read_lock(lock_path)
    results: dict[str, str] = {}
    try:
        for name in names or sorted(n for n, s in sources.items() if s.used):
            source = sources[name]
            for file in source.files:
                results[file.url] = download_file(client, source, file, lock)
    finally:
        write_lock(lock_path, lock)  # keep the pins of every file that did succeed
    return results


def describe(names: Sequence[str] | None, manifest: Path = MANIFEST) -> str:
    sources = load_sources(manifest)
    lines = []
    for name in names or sorted(n for n, s in sources.items() if s.used):
        source = sources[name]
        lines.append(f"{name}: {source.title}  licence: {source.licence}")
        lines.append(f"  labels: {source.annotation.provenance} - {source.annotation.method}")
        for file in source.files:
            lines.append(f"  {file.url}")
        lines.append(f"  -> {source.directory}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the external evaluation datasets.")
    parser.add_argument("sources", nargs="*", help="sources to fetch (default: all)")
    parser.add_argument("--yes", action="store_true", help="actually download (network)")
    args = parser.parse_args(argv)
    names = args.sources or None
    print(describe(names))
    if not args.yes:
        print("\nnothing downloaded: re-run with --yes to fetch these files", file=sys.stderr)
        return 2
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(follow_redirects=True, timeout=TIMEOUT_SECONDS, headers=headers) as client:
        try:
            results = run(names, client=client)
        except DownloadError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    for url, outcome in results.items():
        print(f"{outcome:>8}  {url}")
    if "pinned" in results.values():
        print(f"\nnew checksums were pinned in {LOCK}; review the data, then commit that file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
