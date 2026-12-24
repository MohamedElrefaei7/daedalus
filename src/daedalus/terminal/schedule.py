"""Which of a plan's tasks runs when (commit 18c). It knows nothing of git, agents or money: only names and states.

★ A task starts when everything it waits for is finished, its agent is free (an agent does one task at a time), and
fewer than ``limit`` tasks are running. A task that waits for Mohamed keeps its agent but isn't running, so others go on.
One that fails stops only what waits for it. Stop starts nothing more; what's running ends itself.

With ``threads`` each task runs in its own thread, which gets a copy of the caller's context (who is acting, Stop).
Without, they run one after another here, so Ctrl-C reaches them.
"""

from __future__ import annotations

import contextvars
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

PENDING, RUNNING, WAITING, DONE, STOPPED, FAILED = "pending", "running", "waiting", "done", "stopped", "failed"


@dataclass
class Job:
    id: str
    agent: str
    after: tuple[str, ...] = ()
    status: str = PENDING
    data: Any = None
    error: BaseException | None = field(default=None, repr=False)


class Schedule:
    def __init__(self, jobs: list[Job], limit: int, work: Callable[[Job], str], *, threads: bool = False,
                 stop_asked: Callable[[], bool] = lambda: False, refusals: tuple[type[Exception], ...] = ()) -> None:
        """``work(job)`` does one task and returns DONE, STOPPED or FAILED; a ``refusals`` error stops only its
        task. ``jobs`` come in the order they should start, where there's a choice."""
        self.jobs, self.limit, self.work, self.threads, self.stop_asked = jobs, limit, work, threads, stop_asked
        self.refusals = refusals
        self.changed = threading.Condition()
        self.stopping = False

    def _count(self, *states: str) -> int:
        return sum(j.status in states for j in self.jobs)

    def working(self) -> bool:
        return self.threads and self._count(RUNNING) > 0

    def ready(self) -> list[Job]:
        """What may start now, in order."""
        if self.stopping or self.stop_asked():
            return []
        done = {j.id for j in self.jobs if j.status == DONE}
        busy = {j.agent for j in self.jobs if j.status in (RUNNING, WAITING)}
        out: list[Job] = []
        for j in self.jobs:
            if j.status == PENDING and set(j.after) <= done and j.agent not in busy \
                    and self._count(RUNNING) + len(out) < self.limit:
                out.append(j)
                busy.add(j.agent)
        return out

    def never(self) -> list[Job]:
        """Tasks that can't start any more: something they wait for, directly or not, failed."""
        gone = {j.id for j in self.jobs if j.status == FAILED}
        while more := {j.id for j in self.jobs if j.status == PENDING and set(j.after) & gone} - gone:
            gone |= more
        return [j for j in self.jobs if j.status == PENDING and j.id in gone]

    @contextmanager
    def waiting(self, job: Job) -> Iterator[None]:
        """Around a question to Mohamed: the task gives up its place, and takes one again before it goes on."""
        with self.changed:
            job.status = WAITING
            self.changed.notify_all()
        try:
            yield
        finally:
            with self.changed:
                while self._count(RUNNING) >= self.limit and not (self.stopping or self.stop_asked()):
                    self.changed.wait(0.1)
                job.status = RUNNING

    def stop(self) -> None:
        with self.changed:
            self.stopping = True
            self.changed.notify_all()

    def _one(self, job: Job) -> None:
        status = STOPPED
        try:
            status = self.work(job)
        except BaseException as e:  # noqa: BLE001 - the others go on; the caller decides what it means
            job.error = e
        with self.changed:
            job.status = status
            self.changed.notify_all()

    def run(self) -> None:
        """Until nothing runs and nothing can start."""
        if not self.threads:
            while ready := self.ready():
                job = ready[0]
                job.status = RUNNING
                self._one(job)
                if job.error is not None and not isinstance(job.error, self.refusals):
                    raise job.error
            return
        started: list[threading.Thread] = []
        with self.changed:
            while True:
                for job in self.ready():
                    job.status = RUNNING
                    t = threading.Thread(target=contextvars.copy_context().run, args=(self._one, job),
                                         name=f"daedalus-{job.id}", daemon=True)
                    started.append(t)
                    t.start()
                if not self._count(RUNNING, WAITING):
                    break
                self.changed.wait(0.2)
        for t in started:
            t.join()
