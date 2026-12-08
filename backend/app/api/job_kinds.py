"""Which stored jobs belong to the landscape pipeline (learning step A4.6, job handovers).

The API serves and joins only landscape-pipeline jobs: the orchestrator's (search, rank,
extract, graph, map) and the CLI stages that write the same checkpoints. Migration 0008 added
two other kinds that share the one-active-job-per-topic index and the `jobs` table:

- a **course** job (`app.pipeline.course_build`, stage `course`; on completion its checkpoint
  holds a `course` record);
- a **deep-extraction** job (`app.pipeline.deep_extract`, stage `deep_extract`; it completes
  with no landscape checkpoint).

Neither is ever created by the API. `GET`/`DELETE /api/jobs/{id}` answer 404 for them, and
`POST /api/landscapes` refuses to join one (409 `TOPIC_BUSY`): its status would not describe a
landscape, and polling it would stop answering once it reached its own stage.

The rule reads the row only (no schema change):

1. a job whose checkpoint names its kind (`JOB_KIND_KEY`, written by the course and
   deep-extraction stages when they create the job, so from its first commit): another kind;
2. at stage `course` or `deep_extract`, or with a `course` checkpoint record: another kind
   (rows written before the marker existed);
3. at stage `done`: a landscape job only when it carries a landscape checkpoint (every
   landscape-pipeline stage that completes a job writes `search` or copies it forward);
4. otherwise (queued, or running or ended at a landscape stage): the landscape pipeline.

Layering: api; storage models and the job-kind key only.
"""

from __future__ import annotations

from app.storage.models import Job, JobStage
from app.storage.repositories import JOB_KIND_KEY

OTHER_KIND_STAGES = frozenset({JobStage.DEEP_EXTRACT, JobStage.COURSE})
# `app.pipeline.course_build` records its completed course under this checkpoint key.
COURSE_CHECKPOINT = "course"
# The checkpoints of the landscape pipeline's stages (`app.pipeline.orchestrator`).
LANDSCAPE_CHECKPOINTS = ("search", "rank", "extract", "graph", "map")


def is_landscape_job(job: Job) -> bool:
    """Whether `job` belongs to the landscape pipeline (module docstring)."""
    checkpoint = job.checkpoint or {}
    if JOB_KIND_KEY in checkpoint:
        return False
    if job.stage in OTHER_KIND_STAGES or COURSE_CHECKPOINT in checkpoint:
        return False
    if job.stage is JobStage.DONE:
        return any(key in checkpoint for key in LANDSCAPE_CHECKPOINTS)
    return True
