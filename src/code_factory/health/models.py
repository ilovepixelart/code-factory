"""Answers of the liveness and readiness probes and the error body."""

from typing import Literal

from pydantic import BaseModel

from code_factory.platform.background import WorkerStatus


class Health(BaseModel):
    """The process is up."""

    status: Literal["ok"]


class Ready(BaseModel):
    """The process can reach its database."""

    status: Literal["ready"]


class Workers(BaseModel):
    """The scheduled worker diagnostics for the current process."""

    workers: list[WorkerStatus]
