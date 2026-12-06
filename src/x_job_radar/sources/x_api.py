"""X API v2 recent search. Bearer token comes from the environment, never from disk."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx

from x_job_radar import __version__
from x_job_radar.errors import RetryableError, SourceError, redact
from x_job_radar.http_retry import with_retries
from x_job_radar.models import RawPost

RECENT_SEARCH_PATH = "/2/tweets/search/recent"
RECENT_SEARCH_WINDOW = timedelta(days=7)
TWEET_FIELDS = "id,text,created_at,author_id,lang,public_metrics,entities,referenced_tweets"
USER_FIELDS = "id,name,username,description,location"
QUERY_WARN_CHARS = 512

Clock = Callable[[], float]
Sleeper = Callable[[float], None]
logger = logging.getLogger("x_job_radar")


def clamp_start(since: datetime, now: datetime) -> datetime:
    """Recent search only covers about seven days, and start_time must be past."""
    if since.tzinfo is None or now.tzinfo is None:
        raise SourceError("since and now must be timezone-aware")
    if since >= now:
        raise SourceError("since must be in the past")
    earliest = now - RECENT_SEARCH_WINDOW + timedelta(seconds=30)
    if since < earliest:
        return earliest
    return since


def to_start_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def retry_after_seconds(response: httpx.Response, *, now: float) -> float | None:
    header = response.headers.get("retry-after")
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            return None
    reset = response.headers.get("x-rate-limit-reset")
    if reset:
        try:
            return max(0.0, float(reset) - now)
        except ValueError:
            return None
    return None


def parse_search_payload(payload: dict[str, object]) -> list[RawPost]:
    """Turn one recent-search page into posts. Skips rows that have no text."""
    users: dict[str, dict[str, object]] = {}
    includes = payload.get("includes")
    if isinstance(includes, dict):
        raw_users = includes.get("users")
        if isinstance(raw_users, list):
            for user in raw_users:
                if isinstance(user, dict) and user.get("id") is not None:
                    users[str(user["id"])] = user

    data = payload.get("data")
    if not isinstance(data, list):
        return []

    posts: list[RawPost] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        text = row.get("text")
        post_id = row.get("id")
        created = row.get("created_at")
        if (
            not isinstance(text, str)
            or not isinstance(post_id, str)
            or not isinstance(created, str)
        ):
            continue
        try:
            created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
        except ValueError:
            continue
        author_id = str(row["author_id"]) if row.get("author_id") is not None else None
        author = users.get(author_id or "")
        handle = None
        name = None
        if isinstance(author, dict):
            if isinstance(author.get("username"), str):
                handle = author["username"]
            if isinstance(author.get("name"), str):
                name = author["name"]
        metrics = row.get("public_metrics") if isinstance(row.get("public_metrics"), dict) else {}
        posts.append(
            RawPost(
                id=post_id,
                text=text,
                created_at=created_at,
                author_id=author_id,
                author_handle=handle,
                author_name=name,
                lang=row.get("lang") if isinstance(row.get("lang"), str) else None,
                like_count=_metric(metrics, "like_count"),
                repost_count=_metric(metrics, "retweet_count"),
                reply_count=_metric(metrics, "reply_count"),
                urls=_expanded_urls(row.get("entities")),
                is_retweet=_is_retweet(row, text),
            )
        )
    return posts


def _metric(metrics: object, key: str) -> int:
    if not isinstance(metrics, dict):
        return 0
    value = metrics.get(key)
    try:
        return int(value) if value is not None else 0
    except (TypeError, ValueError):
        return 0


def _expanded_urls(entities: object) -> list[str]:
    if not isinstance(entities, dict):
        return []
    raw = entities.get("urls")
    if not isinstance(raw, list):
        return []
    found: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        expanded = item.get("expanded_url") or item.get("unwound_url") or item.get("url")
        if not isinstance(expanded, str) or not expanded.startswith(("http://", "https://")):
            continue
        if "twitter.com" in expanded or "x.com" in expanded:
            continue
        if expanded not in found:
            found.append(expanded)
    return found


def _is_retweet(row: dict[str, object], text: str) -> bool:
    if text.startswith("RT @"):
        return True
    referenced = row.get("referenced_tweets")
    if isinstance(referenced, list):
        for item in referenced:
            if isinstance(item, dict) and item.get("type") == "retweeted":
                return True
    return False


class XRecentSearchSource:
    """Official recent-search client. Backs off on 429 using the reset header."""

    name = "x"

    def __init__(
        self,
        token: str,
        *,
        client: httpx.Client | None = None,
        base_url: str = "https://api.x.com",
        sleeper: Sleeper = time.sleep,
        clock: Clock = time.time,
        retries: int = 4,
    ) -> None:
        if not token.strip():
            raise SourceError("X_BEARER_TOKEN is empty. Export it, or use --source fixtures.")
        self._token = token.strip()
        self._base_url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=30.0)
        self._sleeper = sleeper
        self._clock = clock
        self._retries = retries

    def __enter__(self) -> XRecentSearchSource:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __repr__(self) -> str:
        return "XRecentSearchSource()"

    def search(
        self,
        queries: list[str],
        *,
        since: datetime,
        limit: int,
        now: datetime,
    ) -> list[RawPost]:
        if limit < 1:
            raise SourceError("limit must be at least 1")
        start = clamp_start(since, now)
        collected: list[RawPost] = []
        seen: set[str] = set()
        for query in queries:
            if len(collected) >= limit:
                break
            if len(query) > QUERY_WARN_CHARS:
                logger.warning(
                    "Query is %s characters. Basic-tier recent search allows 512; "
                    "longer queries need a higher X API tier.",
                    len(query),
                )
            remaining = limit - len(collected)
            for post in self._search_one(query, start=start, limit=remaining):
                if post.id in seen:
                    continue
                seen.add(post.id)
                collected.append(post)
                if len(collected) >= limit:
                    break
        collected.sort(key=lambda post: post.created_at, reverse=True)
        return collected

    def _search_one(self, query: str, *, start: datetime, limit: int) -> list[RawPost]:
        found: list[RawPost] = []
        token: str | None = None
        while len(found) < limit:
            page_size = min(100, max(10, limit - len(found)))
            params: dict[str, str | int] = {
                "query": query,
                "max_results": page_size,
                "start_time": to_start_time(start),
                "tweet.fields": TWEET_FIELDS,
                "expansions": "author_id",
                "user.fields": USER_FIELDS,
            }
            if token:
                params["next_token"] = token
            payload = self._get(params)
            found.extend(parse_search_payload(payload))
            meta = payload.get("meta")
            next_token = meta.get("next_token") if isinstance(meta, dict) else None
            if not isinstance(next_token, str) or not next_token:
                break
            token = next_token
        return found[:limit]

    def _get(self, params: dict[str, str | int]) -> dict[str, object]:
        def once() -> dict[str, object]:
            try:
                response = self._client.get(
                    f"{self._base_url}{RECENT_SEARCH_PATH}",
                    params=params,
                    headers={
                        "Authorization": f"Bearer {self._token}",
                        "Accept": "application/json",
                        "User-Agent": f"x-job-radar/{__version__}",
                    },
                )
            except httpx.HTTPError as exc:
                raise RetryableError("X API request failed before a response") from exc
            return self._interpret(response)

        try:
            return with_retries(once, retries=self._retries, sleeper=self._sleeper)
        except RetryableError as exc:
            raise SourceError(str(exc)) from None

    def _interpret(self, response: httpx.Response) -> dict[str, object]:
        if response.status_code == 429:
            wait = retry_after_seconds(response, now=self._clock())
            raise RetryableError("X API rate limit (HTTP 429)", retry_after=wait)
        if response.status_code in {500, 502, 503, 504}:
            raise RetryableError(f"X API temporary error (HTTP {response.status_code})")
        if response.status_code != 200:
            detail = redact(response.text, [self._token])
            raise SourceError(f"X API returned HTTP {response.status_code}: {detail}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError("X API returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise SourceError("X API returned a JSON value that is not an object")
        return payload
