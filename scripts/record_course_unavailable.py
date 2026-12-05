"""Record `GET /api/landscapes/{slug}/course` answering 410 `COURSE_UNAVAILABLE`.

    python -m scripts.record_course_unavailable data/app.db frontend/fixtures/api [slug]

Run from the repo root with the backend venv active. The API answers 410 when a stored course
document no longer has the shape of today's `CourseDTO` (a course stored by an older build).
No stored course is like that, so this makes one, never touching the source database:

1. the source is opened read-only (`mode=ro`) and copied with SQLite's backup API into a
   temporary folder that is deleted afterwards;
2. in the copy only, the current course of `slug` (default `rag`) loses its `primer` key, as a
   document from before that field existed would;
3. the real app is built on the copy and the course is requested in process, through FastAPI's
   TestClient: GET only, no socket, no network, no job and no model request.

The response is written as `course-unavailable.json` in the frontend's recording format.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.db import make_engine, make_session_factory
from app.storage.repositories import CourseRepository, TopicRepository

NAME = "course-unavailable"


def _copy_read_only(source: Path, target: Path) -> None:
    src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _age_course(url: str, slug: str) -> None:
    engine = make_engine(url)
    try:
        with make_session_factory(engine)() as session:
            topic = TopicRepository(session).get_by_slug(slug)
            row = None if topic is None else CourseRepository(session).current_for_topic(topic.id)
            if row is None:
                raise SystemExit(f"no current course for {slug!r} in the source database")
            document = dict(row.document)
            document.pop("primer", None)
            row.document = document
            session.commit()
    finally:
        engine.dispose()


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__)
        return 2
    source, out = Path(argv[0]), Path(argv[1])
    slug = argv[2] if len(argv) == 3 else "rag"
    if not source.is_file():
        print(f"no database at {source}")
        return 2
    if not out.is_dir():
        print(f"no folder at {out}")
        return 2
    path = f"/api/landscapes/{slug}/course"
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "app.db"
        _copy_read_only(source, copy)
        url = f"sqlite:///{copy}"
        _age_course(url, slug)
        # Development Mode whatever `.env` says: no in-process worker, no new job accepted.
        settings = Settings(
            database_url=url,
            api_run_worker=False,
            api_accept_new_jobs=False,
            landscape_global_limit_per_hour=0,
        )
        with TestClient(create_app(settings)) as client:
            response = client.get(path, headers={"Accept": "application/json"})
    if response.status_code != 410:
        print(f"expected 410, got {response.status_code}: nothing written")
        return 1
    doc = {
        "name": NAME,
        "recorded_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "request": {"method": "GET", "path": path},
        "status": response.status_code,
        "content_type": response.headers.get("content-type", "").split(";")[0],
        "headers": {},
        "body": response.json(),
    }
    (out / f"{NAME}.json").write_text(json.dumps(doc, indent=2) + "\n")
    print(NAME, response.status_code, response.json().get("code"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
