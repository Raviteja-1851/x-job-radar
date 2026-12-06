"""Offline corpus of obviously fictional hiring posts.

Every company, handle, and link is made up. example.com is the reserved
documentation domain. Nothing here is a real opening or a real person.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from x_job_radar.errors import ConfigError
from x_job_radar.models import JobExtraction, RawPost

FIXTURE_PATH = Path(__file__).resolve().parent.parent / "data" / "fixtures.json"
DISCLAIMER = "Fictional posts for the offline demo. Not real people, companies, or openings."
_AGE = re.compile(r"^(\d+)([hd])$")


@lru_cache(maxsize=4)
def _load_document(path: str) -> dict[str, object]:
    file = Path(path)
    if not file.is_file():
        raise ConfigError(f"Fixture file not found: {file}")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError("Fixture file is not valid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("posts"), list):
        raise ConfigError("Fixture file must contain a posts list")
    return data


def resolve_age(age: str, now: datetime) -> datetime:
    match = _AGE.fullmatch(age.strip())
    if not match:
        raise ConfigError(f"Fixture age must look like 2h or 3d, got {age!r}")
    amount = int(match.group(1))
    delta = timedelta(hours=amount) if match.group(2) == "h" else timedelta(days=amount)
    return now - delta


def load_posts(path: Path, now: datetime) -> list[RawPost]:
    document = _load_document(str(path))
    posts: list[RawPost] = []
    for row in document["posts"]:  # type: ignore[index]
        if not isinstance(row, dict):
            continue
        posts.append(
            RawPost(
                id=str(row["id"]),
                text=str(row["text"]),
                created_at=resolve_age(str(row["age"]), now),
                author_handle=row.get("author_handle"),
                author_name=row.get("author_name"),
                lang=row.get("lang") or "en",
                like_count=int(row.get("like_count") or 0),
                repost_count=int(row.get("repost_count") or 0),
                reply_count=int(row.get("reply_count") or 0),
                urls=list(row.get("urls") or []),
                is_retweet=bool(row.get("is_retweet") or False),
            )
        )
    return posts


def load_labels(path: Path) -> dict[str, JobExtraction]:
    """Canned extractions keyed by post id. Used only for --dry-run."""
    document = _load_document(str(path))
    labels: dict[str, JobExtraction] = {}
    for row in document["posts"]:  # type: ignore[index]
        if not isinstance(row, dict) or "extraction" not in row:
            continue
        labels[str(row["id"])] = JobExtraction.model_validate(row["extraction"])
    return labels


class FixtureSource:
    """Returns the bundled corpus. Ignores X query syntax on purpose."""

    name = "fixtures"

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or FIXTURE_PATH

    def __enter__(self) -> FixtureSource:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        return None

    def search(
        self,
        queries: list[str],
        *,
        since: datetime,
        limit: int,
        now: datetime,
    ) -> list[RawPost]:
        del queries  # The demo corpus is not an X index.
        posts = [post for post in load_posts(self.path, now) if post.created_at >= since]
        posts.sort(key=lambda post: post.created_at, reverse=True)
        if limit >= 0:
            return posts[:limit]
        return posts
