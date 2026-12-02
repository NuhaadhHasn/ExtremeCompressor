"""The Job record the queue table renders and the workers mutate."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from excmp.planner import Profile

from .suggest import AnalysisSummary

_ids = itertools.count(1)


class JobKind(StrEnum):
    COMPRESS = "compress"
    EXTRACT = "extract"
    # Restores the whole archive into temp, checks every ledger hash, and
    # deletes it again. Produces nothing - which is the point.
    VERIFY = "verify"


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in (JobState.DONE, JobState.FAILED, JobState.CANCELLED)

    @property
    def label(self) -> str:
        return {
            JobState.QUEUED: "Queued",
            JobState.RUNNING: "Running",
            JobState.PAUSED: "Paused",
            JobState.DONE: "Done",
            JobState.FAILED: "Failed",
            JobState.CANCELLED: "Cancelled",
        }[self]


@dataclass
class Job:
    """One unit of work in the queue. Owned by the GUI thread; workers only
    report *about* it via signals, they never mutate it from off-thread."""

    inputs: list[Path]
    out_path: Path
    profile: Profile = Profile.NORMAL
    kind: JobKind = JobKind.COMPRESS
    id: str = field(default_factory=lambda: f"job{next(_ids)}")

    state: JobState = JobState.QUEUED
    stage: str = ""
    percent: float = 0.0
    eta_s: float | None = None

    orig_bytes: int = 0
    final_bytes: int = 0
    elapsed_s: float = 0.0

    # G6: write <archive>.sha256 beside the output. Opt-in, carried on the
    # job so the preference at commit time is what runs, even if the user
    # changes it while the job waits in the queue.
    sidecar: bool = False
    #: F1/F3/G3/G4, all optional and all defaulting to "off" so the ordinary
    #: job is unchanged. Grouped rather than added as four more fields because
    #: they arrive together from one panel accessor.
    password: str | None = None
    recovery: int | None = None
    split: int | None = None
    archive_format: str = "excmp"
    # Level/dictionary/extra switches chosen in Advanced, resolved at commit
    # time so a later change cannot rewrite a job already queued.
    options: object | None = None

    #: I6: a throwaway job whose only product is its byte count. Its archive
    #: is deleted the moment the number is read, so writing it into the job
    #: history would leave a row pointing at a file that no longer exists.
    measurement: bool = False

    summary: AnalysisSummary | None = None
    # G2: a selective restore (empty = the whole archive), and the password
    # for an encrypted one. `password` is deliberately NOT persisted with the
    # rest of the job - it lives as long as the job does and no longer, and
    # nothing writes a Job to QSettings.
    selected: list = field(default_factory=list)
    password: str | None = None
    #: The Explorer entries that start with no destination shown: "here" (the archive's own folder,
    #: unless a name there is taken) or "folder" (a new folder named after the archive). The place is
    #: decided when the job RUNS (`engine.extract_beside`), so two archives selected together cannot
    #: both pick the same free name; `out_path` is the archive's folder until then, and the real
    #: place once the job is done. Empty: restore to `out_path`, as the Restore tab asks.
    dest_mode: str = ""
    #: The worker threads and the temporary folder this job was QUEUED with (`QueueManager.add_job`
    #: fills them in). They used to be the queue's own values, read when a job started, so whatever
    #: was queued last decided them for every job still waiting.
    threads: int | None = None
    temp_dir: Path | None = None
    #: A check of an archive that is not ours: 7-Zip's test, shown as "test" and never as "verify".
    foreign_test: bool = False
    #: Which Explorer entry queued this job after asking for a password ("extract-here",
    #: "extract-to-folder", "test"), and whether the archive then refused that password. Together
    #: they mean: ask again, for the same entry.
    explorer_action: str = ""
    password_refused: bool = False
    result: object | None = None      # CompressResult | ExtractResult
    error: str = ""
    log: list[str] = field(default_factory=list)

    LOG_LIMIT = 400

    @property
    def display_name(self) -> str:
        if not self.inputs:
            return self.id
        first = self.inputs[0].name or str(self.inputs[0])
        extra = len(self.inputs) - 1
        return f"{first} +{extra} more" if extra else first

    @property
    def saved_bytes(self) -> int:
        return max(0, self.orig_bytes - self.final_bytes)

    @property
    def saved_fraction(self) -> float:
        return self.saved_bytes / self.orig_bytes if self.orig_bytes else 0.0

    def append_log(self, line: str) -> None:
        """Keep a bounded tail - a long 7-Zip run emits thousands of lines
        and the expander only ever shows the end of it."""
        self.log.append(line)
        if len(self.log) > self.LOG_LIMIT:
            del self.log[: len(self.log) - self.LOG_LIMIT]
