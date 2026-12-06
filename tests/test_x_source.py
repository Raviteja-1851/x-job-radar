import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from x_job_radar.errors import SourceError
from x_job_radar.sources.x_api import XRecentSearchSource, clamp_start, parse_search_payload

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TOKEN = "super-secret-token-xyz"


def _tweet(post_id: str, text: str) -> dict[str, object]:
    return {
        "id": post_id,
        "text": text,
        "created_at": "2026-12-06T10:00:00.000Z",
        "author_id": "42",
        "lang": "en",
        "public_metrics": {"like_count": 3, "retweet_count": 1, "reply_count": 0},
        "entities": {
            "urls": [
                {
                    "url": "https://t.co/abc",
                    "expanded_url": "https://example.com/jobs/role",
                }
            ]
        },
    }


def _page(tweets: list[dict[str, object]], token: str | None = None) -> dict[str, object]:
    meta: dict[str, object] = {"result_count": len(tweets)}
    if token:
        meta["next_token"] = token
    return {
        "data": tweets,
        "includes": {"users": [{"id": "42", "username": "demo_user", "name": "Demo User"}]},
        "meta": meta,
    }


def test_parse_search_payload_maps_author_and_expanded_url() -> None:
    posts = parse_search_payload(_page([_tweet("1", "We're hiring an AI engineer")]))
    assert len(posts) == 1
    assert posts[0].author_handle == "demo_user"
    assert posts[0].urls == ["https://example.com/jobs/role"]
    assert posts[0].like_count == 3
    assert posts[0].engagement == 5
    assert posts[0].post_url == "https://x.com/demo_user/status/1"
    assert posts[0].is_retweet is False


def test_parse_marks_retweets_and_skips_rows_without_text() -> None:
    retweet = _tweet("2", "We're hiring")
    retweet["referenced_tweets"] = [{"type": "retweeted", "id": "9"}]
    payload = _page([retweet, {"id": "3"}])
    posts = parse_search_payload(payload)
    assert len(posts) == 1
    assert posts[0].is_retweet is True


def test_clamp_start_limits_recent_search_window() -> None:
    clamped = clamp_start(NOW - timedelta(days=30), NOW)
    assert clamped > NOW - timedelta(days=7)
    assert clamped < NOW
    with pytest.raises(SourceError):
        clamp_start(NOW + timedelta(hours=1), NOW)


def test_pagination_backoff_and_secret_redaction() -> None:
    calls: list[httpx.Request] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                429,
                headers={"x-rate-limit-reset": "1002"},
                json={"title": "Too Many Requests"},
            )
        if len(calls) == 2:
            return httpx.Response(200, json=_page([_tweet("1", "first")], token="next-page"))
        if len(calls) == 3:
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(200, json=_page([_tweet("2", "second")]))

    source = XRecentSearchSource(
        TOKEN,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleeper=sleeps.append,
        clock=lambda: 1000.0,
        retries=4,
    )
    posts = source.search(
        ["hiring engineer"],
        since=NOW - timedelta(hours=24),
        limit=20,
        now=NOW,
    )
    source.close()

    assert [post.id for post in posts] == ["1", "2"]
    assert sleeps[0] == 2.0
    assert calls[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert calls[2].url.params["next_token"] == "next-page"
    assert TOKEN not in json.dumps([str(item) for item in sleeps])


def test_http_error_redacts_the_bearer_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"bad credentials {TOKEN}")

    source = XRecentSearchSource(
        TOKEN,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleeper=lambda _seconds: None,
        retries=2,
    )
    with pytest.raises(SourceError) as caught:
        source.search(["q"], since=NOW - timedelta(hours=1), limit=10, now=NOW)
    message = str(caught.value)
    assert "401" in message
    assert TOKEN not in message
    source.close()
