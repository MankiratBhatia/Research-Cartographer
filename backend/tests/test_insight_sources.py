"""The external-dataset manifest and the opt-in downloader. No test reaches the network:
every request is answered by an in-process mock transport."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import eval.insight_sources as sources_module
import httpx
import pytest
import yaml
from eval.download_insight_data import DownloadError, main, read_lock, run
from eval.insight_sources import (
    MANIFEST,
    PROVENANCE_LEVELS,
    ManifestError,
    load_sources,
)

# ---------------------------------------------------------------- the real manifest


def test_the_real_manifest_declares_provenance_licence_and_limits_for_every_source():
    sources = load_sources(MANIFEST)
    assert set(sources) == {"scierc", "scirex", "csabstruct", "scico"}
    for source in sources.values():
        assert source.annotation.provenance in PROVENANCE_LEVELS
        assert source.annotation.agreement and source.annotation.evidence
        assert source.licence and source.licence_evidence and source.limits


def test_each_source_says_honestly_how_its_labels_were_made():
    sources = load_sources(MANIFEST)
    assert sources["scierc"].annotation.provenance == "human-expert"
    assert sources["scirex"].annotation.provenance == "human-corrected"  # pre-labelled
    assert sources["csabstruct"].annotation.provenance == "human-crowd"
    assert sources["scico"].annotation.provenance == "human-expert"
    assert "0.769" in sources["scierc"].annotation.agreement
    assert "82.7" in sources["scico"].annotation.agreement


def test_a_source_with_no_stated_licence_is_never_redistributed():
    sources = load_sources(MANIFEST)
    assert sources["scierc"].licence == "none stated" and not sources["scierc"].redistribute
    for source in sources.values():
        if source.licence == "none stated":
            assert not source.redistribute


def test_recall_is_not_claimed_where_the_scheme_cannot_support_it():
    sources = load_sources(MANIFEST)
    assert sources["scierc"].measures == ("type_precision",)  # every mention is tagged
    assert "salient_recall" in sources["scirex"].measures


def test_scirex_gives_phase_5_negatives_only_and_scico_gives_the_merge_measures():
    sources = load_sources(MANIFEST)
    assert "false_merge_rate" in sources["scirex"].measures
    assert "merge_precision" not in sources["scirex"].measures  # its clusters are not positives
    assert set(sources["scico"].measures) == {
        "merge_precision",
        "merge_recall",
        "hierarchy_false_merge_rate",
    }
    assert sources["scico"].licence == "Apache-2.0"


def test_external_data_lives_under_the_gitignored_data_folder():
    assert sources_module.EXTERNAL_DIR.parts[-2:] == ("data", "eval_external")
    gitignore = (sources_module.REPO_ROOT / ".gitignore").read_text()
    assert "data/*" in gitignore


# ------------------------------------------------------------- manifest validation


def manifest(tmp_path: Path, **overrides: Any) -> Path:
    entry: dict[str, Any] = {
        "title": "Toy",
        "citation": "Someone 2020",
        "homepage": "https://example.test/",
        "files": [{"url": "https://example.test/a.jsonl"}],
        "licence": "Apache-2.0",
        "licence_evidence": "repository licence",
        "redistribute": True,
        "unit": "abstract",
        "annotation": {
            "provenance": "human-expert",
            "method": "one expert",
            "agreement": "kappa 0.8",
            "evidence": "the paper",
        },
        "labels": ["Task"],
        "measures": ["type_precision"],
        "limits": ["toy data"],
    }
    entry.update(overrides)
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump({"sources": {"toy": entry}}))
    return path


def test_a_complete_entry_loads(tmp_path: Path):
    (toy,) = load_sources(manifest(tmp_path)).values()
    assert toy.files[0].filename == "a.jsonl"


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"annotation": None}, "how the labels were made"),
        (
            {
                "annotation": {
                    "provenance": "ai-generated",
                    "method": "m",
                    "agreement": "a",
                    "evidence": "e",
                }
            },
            "not one of",
        ),
        (
            {"annotation": {"provenance": "human-expert", "method": "m", "agreement": ""}},
            "agreement",
        ),
        ({"measures": ["vibes"]}, "unknown measures"),
        ({"limits": []}, "limits"),
        ({"redistribute": "yes"}, "redistribute"),
        ({"files": []}, "files"),
        ({"files": [{"url": "ftp://example.test/a"}]}, "unsupported URL"),
        (
            {"files": [{"url": "https://a.test/x.json"}, {"url": "https://b.test/x.json"}]},
            "share a name",
        ),
    ],
)
def test_an_incomplete_or_dishonest_entry_is_refused(
    tmp_path: Path, override: dict[str, Any], message: str
):
    with pytest.raises(ManifestError, match=message):
        load_sources(manifest(tmp_path, **override))


# ---------------------------------------------------------------------- downloading


def client(routes: dict[str, bytes | int]) -> tuple[httpx.Client, list[str]]:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        answer = routes.get(str(request.url), 404)
        if isinstance(answer, int):
            return httpx.Response(answer)
        return httpx.Response(200, content=answer)

    return httpx.Client(transport=httpx.MockTransport(handle)), seen


def tarball(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


@pytest.fixture
def external(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "external"
    monkeypatch.setattr(sources_module, "EXTERNAL_DIR", folder)
    return folder


Setup = Callable[..., tuple[Path, Path]]


@pytest.fixture
def setup(tmp_path: Path, external: Path) -> Setup:
    def make(files: list[dict[str, Any]]) -> tuple[Path, Path]:
        return manifest(tmp_path, files=files), tmp_path / "lock.json"

    return make


def test_the_first_download_pins_its_checksum_and_later_ones_must_match(
    setup: Setup, external: Path
):
    path, lock = setup([{"url": "https://example.test/a.jsonl"}])
    body = b'{"x": 1}\n'
    http, _ = client({"https://example.test/a.jsonl": body})

    assert run(None, client=http, manifest=path, lock_path=lock) == {
        "https://example.test/a.jsonl": "pinned"
    }
    assert (external / "toy" / "a.jsonl").read_bytes() == body
    pin = read_lock(lock)["toy"]["https://example.test/a.jsonl"]
    assert pin["sha256"] == hashlib.sha256(body).hexdigest() and pin["bytes"] == len(body)

    again, _ = client({"https://example.test/a.jsonl": body})
    assert run(None, client=again, manifest=path, lock_path=lock) == {
        "https://example.test/a.jsonl": "verified"
    }


def test_a_file_that_changed_upstream_is_refused_and_nothing_is_kept(setup: Setup, external: Path):
    path, lock = setup([{"url": "https://example.test/a.jsonl"}])
    http, _ = client({"https://example.test/a.jsonl": b"original"})
    run(None, client=http, manifest=path, lock_path=lock)
    pinned = json.loads(lock.read_text())

    tampered, _ = client({"https://example.test/a.jsonl": b"tampered"})
    with pytest.raises(DownloadError, match="does not match the pinned"):
        run(None, client=tampered, manifest=path, lock_path=lock)
    assert (external / "toy" / "a.jsonl").read_bytes() == b"original"
    assert json.loads(lock.read_text()) == pinned
    assert [p.name for p in (external / "toy").iterdir()] == ["a.jsonl"]  # no scratch left


def test_an_archive_is_unpacked_into_the_source_folder(setup: Setup, external: Path):
    path, lock = setup([{"url": "https://example.test/data.tar.gz", "archive": True}])
    archive = tarball({"release/train.jsonl": b"{}\n", "release/test.jsonl": b"{}\n"})
    http, _ = client({"https://example.test/data.tar.gz": archive})

    run(None, client=http, manifest=path, lock_path=lock)
    assert sorted(p.name for p in (external / "toy" / "release").iterdir()) == [
        "test.jsonl",
        "train.jsonl",
    ]


def test_an_archive_member_escaping_the_folder_is_refused(
    setup: Setup, external: Path, tmp_path: Path
):
    path, lock = setup([{"url": "https://example.test/evil.tar.gz", "archive": True}])
    http, _ = client({"https://example.test/evil.tar.gz": tarball({"../../escape.txt": b"x"})})

    with pytest.raises(DownloadError, match="unsafe"):
        run(None, client=http, manifest=path, lock_path=lock)
    assert not list(tmp_path.rglob("escape.txt"))
    assert read_lock(lock) == {}  # a refused file is never pinned


def test_http_errors_and_oversized_files_are_refused(setup: Setup, monkeypatch: pytest.MonkeyPatch):
    path, lock = setup([{"url": "https://example.test/a.jsonl"}])
    missing, _ = client({})
    with pytest.raises(DownloadError, match="HTTP 404"):
        run(None, client=missing, manifest=path, lock_path=lock)

    monkeypatch.setattr("eval.download_insight_data.MAX_BYTES", 4)
    big, _ = client({"https://example.test/a.jsonl": b"0123456789"})
    with pytest.raises(DownloadError, match="larger than"):
        run(None, client=big, manifest=path, lock_path=lock)


def test_pins_of_files_that_succeeded_are_kept_when_a_later_one_fails(setup: Setup):
    path, lock = setup(
        [{"url": "https://example.test/a.jsonl"}, {"url": "https://example.test/b.jsonl"}]
    )
    http, _ = client({"https://example.test/a.jsonl": b"a"})  # b is a 404
    with pytest.raises(DownloadError):
        run(None, client=http, manifest=path, lock_path=lock)
    assert list(read_lock(lock)["toy"]) == ["https://example.test/a.jsonl"]


def test_an_unknown_source_name_is_refused(setup: Setup):
    path, lock = setup([{"url": "https://example.test/a.jsonl"}])
    http, seen = client({})
    with pytest.raises(DownloadError, match="unknown sources"):
        run(["nope"], client=http, manifest=path, lock_path=lock)
    assert seen == []


def test_without_yes_nothing_is_downloaded(capsys: pytest.CaptureFixture[str]):
    assert main([]) == 2
    out, err = capsys.readouterr()
    assert "nothing downloaded" in err
    assert "release_data.tar.gz" in out  # SciREX, the only source in use
    assert "sciERC" not in out and "CSAbstruct" not in out


def test_only_scirex_and_scico_are_in_use_and_unused_sources_say_why():
    sources = load_sources(MANIFEST)
    assert {n for n, s in sources.items() if s.used} == {"scirex", "scico"}
    for name in ("scierc", "csabstruct"):
        assert not sources[name].used and sources[name].unused_reason


def test_an_unused_source_is_never_downloaded(setup: Setup, tmp_path: Path):
    path = manifest(tmp_path, status="unused", unused_reason="not needed")
    http, seen = client({})
    with pytest.raises(DownloadError, match="marked unused"):
        run(["toy"], client=http, manifest=path, lock_path=tmp_path / "lock.json")
    assert run(None, client=http, manifest=path, lock_path=tmp_path / "lock.json") == {}
    assert seen == []


@pytest.mark.parametrize(
    ("override", "message"),
    [({"status": "maybe"}, "'status'"), ({"status": "unused"}, "unused_reason")],
)
def test_status_must_be_explicit_and_justified(
    tmp_path: Path, override: dict[str, Any], message: str
):
    with pytest.raises(ManifestError, match=message):
        load_sources(manifest(tmp_path, **override))
