"""Grok extraction through the OpenAI-compatible xAI chat completions API.

The live client reads XAI_API_KEY from the environment. The fixture extractor
replays bundled labels so `--dry-run` never opens a socket.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Protocol

import httpx

from x_job_radar import __version__
from x_job_radar.errors import ExtractorError, RetryableError, redact
from x_job_radar.models import EXTRACTION_JSON_SCHEMA, JobExtraction, RawPost, TokenUsage

MAX_POST_CHARS = 4000
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
Sleeper = Callable[[float], None]

SYSTEM_PROMPT = """You extract structured hiring data from one X post.
A genuine opening is a current request for applicants from an employer,
recruiter, or hiring manager for a specific role.
These are not openings: offer announcements, "I joined" posts, memes,
giveaways, news with no role, or a vague invitation to DM with no role.
Use null when the post does not state a fact. Do not invent a company,
link, location, or years number.
is_us is true only for the United States or remote work limited to the US,
false when the role is clearly elsewhere, and null when unstated.
remote is true for remote or remote-US, false for onsite or hybrid, null if unstated.
required_years is the minimum years required, as a number, not a preferred number.
visa_sponsorship is one of: sponsors, no_sponsorship, us_citizen_only, unclear, not_mentioned.
contact_handle is the X handle to contact, without @.
apply_link is an http or https application URL, or null.
seniority is one of: intern, junior, mid, senior, staff, principal, lead,
manager, director, unknown.
confidence is your probability from 0 to 1 that is_genuine_opening is correct.
rejection_reason explains a false is_genuine_opening, otherwise null."""


class Extractor(Protocol):
    model_name: str
    usage: TokenUsage

    def extract(self, post: RawPost) -> JobExtraction: ...

    def close(self) -> None: ...

    def __enter__(self) -> Extractor: ...

    def __exit__(self, *exc: object) -> None: ...


def build_user_message(post: RawPost, *, feedback: str | None = None) -> str:
    text = post.text.strip()
    clipped = ""
    if len(text) > MAX_POST_CHARS:
        text = text[:MAX_POST_CHARS]
        clipped = "\n(The post was truncated before this request.)"
    urls = ", ".join(post.urls) if post.urls else "(none)"
    handle = f"@{post.author_handle}" if post.author_handle else "(unknown)"
    name = post.author_name or "(unknown)"
    lines = [
        f"Author: {handle} ({name})",
        f"Posted: {post.created_at.isoformat()}",
        f"URLs: {urls}",
        "Post:",
        text + clipped,
    ]
    if feedback:
        lines.append("")
        lines.append(f"The previous response failed validation: {feedback}")
        lines.append("Return one JSON object that matches the schema.")
    return "\n".join(lines)


def parse_model_json(content: str) -> dict[str, object]:
    text = content.strip()
    if text.startswith("```"):
        text = _FENCE.sub("", text).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RetryableError(
            "Grok response was not valid JSON",
            feedback="response was not valid JSON",
        ) from exc
    if not isinstance(value, dict):
        raise RetryableError(
            "Grok returned JSON that is not an object",
            feedback="expected a JSON object",
        )
    return value


def message_text(payload: dict[str, object]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RetryableError("Grok response had no choices", feedback="no choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise RetryableError("Grok response choice was not an object", feedback="bad choice")
    message = first.get("message")
    if not isinstance(message, dict):
        raise RetryableError("Grok response had no message", feedback="no message")
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif isinstance(part, str):
                parts.append(part)
        if parts:
            return "".join(parts)
    raise RetryableError("Grok response content was empty", feedback="empty content")


class FixtureExtractor:
    """Replays labels shipped with the fixture corpus. Makes no network calls."""

    model_name = "fixture-labels"

    def __init__(self, labels: dict[str, JobExtraction] | None = None) -> None:
        if labels is None:
            from x_job_radar.sources.fixtures import FIXTURE_PATH, load_labels

            labels = load_labels(FIXTURE_PATH)
        self._labels = labels
        self.usage = TokenUsage()

    def __enter__(self) -> FixtureExtractor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        return None

    def extract(self, post: RawPost) -> JobExtraction:
        label = self._labels.get(post.id)
        if label is None:
            raise ExtractorError(
                f"No fixture label for post {post.id}. Dry-run only covers the bundled corpus."
            )
        return label


class GrokExtractor:
    """Chat completions client. Retries rate limits, 5xx, and schema failures."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        client: httpx.Client | None = None,
        base_url: str = "https://api.x.ai/v1",
        temperature: float | None = 0,
        retries: int = 3,
        sleeper: Sleeper = time.sleep,
    ) -> None:
        if not api_key.strip():
            raise ExtractorError("XAI_API_KEY is empty. Export it, or pass --dry-run to skip Grok.")
        self._api_key = api_key.strip()
        self.model_name = model
        self._base_url = base_url.rstrip("/")
        self._temperature = temperature
        self._retries = retries
        self._sleeper = sleeper
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=60.0)
        self.usage = TokenUsage()

    def __enter__(self) -> GrokExtractor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __repr__(self) -> str:
        return f"GrokExtractor(model={self.model_name!r})"

    def extract(self, post: RawPost) -> JobExtraction:
        feedback: str | None = None
        delay = 1.0
        last: Exception | None = None
        for attempt in range(1, self._retries + 1):
            try:
                return self._once(post, feedback)
            except RetryableError as exc:
                last = exc
                feedback = (exc.feedback or str(exc))[:300]
                if attempt == self._retries:
                    break
                wait = delay if exc.retry_after is None else exc.retry_after
                self._sleeper(max(0.0, min(float(wait), 60.0)))
                delay = min(delay * 2, 60.0)
        raise ExtractorError(
            f"Grok extraction failed after {self._retries} attempts: {last}"
        ) from None

    def _once(self, post: RawPost, feedback: str | None) -> JobExtraction:
        body = self._body(post, feedback, schema=True)
        response = self._send(body)
        if response.status_code == 429:
            wait = _retry_after(response)
            raise RetryableError("xAI API rate limit (HTTP 429)", retry_after=wait)
        if response.status_code in {500, 502, 503, 504}:
            raise RetryableError(f"xAI API temporary error (HTTP {response.status_code})")
        if response.status_code != 200:
            detail = redact(response.text, [self._api_key])
            raise ExtractorError(f"xAI API returned HTTP {response.status_code}: {detail}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise RetryableError("xAI API returned invalid JSON", feedback="invalid JSON") from exc
        if not isinstance(payload, dict):
            raise RetryableError("xAI API returned a non-object", feedback="non-object")
        self.usage.add_response_usage(payload)
        try:
            raw = parse_model_json(message_text(payload))
            return JobExtraction.model_validate(raw)
        except RetryableError:
            raise
        except Exception as exc:
            raise RetryableError(
                "Grok JSON did not match the job schema",
                feedback=str(exc)[:300],
            ) from None

    def _body(self, post: RawPost, feedback: str | None, *, schema: bool) -> dict[str, object]:
        body: dict[str, object] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_message(post, feedback=feedback)},
            ],
        }
        if self._temperature is not None:
            body["temperature"] = self._temperature
        if schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "job_opening",
                    "strict": True,
                    "schema": EXTRACTION_JSON_SCHEMA,
                },
            }
        else:
            body["response_format"] = {"type": "json_object"}
        return body

    def _send(self, body: dict[str, object]) -> httpx.Response:
        current = body
        response: httpx.Response | None = None
        for _ in range(3):
            try:
                response = self._client.post(
                    f"{self._base_url}/chat/completions",
                    json=current,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                        "User-Agent": f"x-job-radar/{__version__}",
                    },
                )
            except httpx.HTTPError as exc:
                raise RetryableError("xAI request failed before a response") from exc
            self.usage.requests += 1
            if response.status_code != 400:
                return response
            nxt = _fallback_body(current, response.text)
            if nxt is None:
                return response
            current = nxt
        assert response is not None
        return response


def _fallback_body(body: dict[str, object], error_text: str) -> dict[str, object] | None:
    """Some models reject temperature or json_schema. Drop the rejected knob once."""
    lowered = error_text.lower()
    updated = dict(body)
    changed = False
    format_value = updated.get("response_format")
    if (
        isinstance(format_value, dict)
        and format_value.get("type") == "json_schema"
        and "json_schema" in lowered
    ):
        updated["response_format"] = {"type": "json_object"}
        changed = True
    if "temperature" in updated and "temperature" in lowered:
        updated.pop("temperature")
        changed = True
    if not changed:
        return None
    return updated


def _retry_after(response: httpx.Response) -> float | None:
    header = response.headers.get("retry-after")
    if not header:
        return None
    try:
        return max(0.0, float(header))
    except ValueError:
        return None
