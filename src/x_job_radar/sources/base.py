"""The post-source interface. Swap X API for fixtures without touching the pipeline."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from x_job_radar.models import RawPost


class PostSource(Protocol):
    name: str

    def search(
        self,
        queries: list[str],
        *,
        since: datetime,
        limit: int,
        now: datetime,
    ) -> list[RawPost]:
        """Return posts at or after `since`, newest first, at most `limit`."""

    def close(self) -> None:
        """Release sockets. Fixture sources do nothing."""

    def __enter__(self) -> PostSource: ...

    def __exit__(self, *exc: object) -> None: ...
