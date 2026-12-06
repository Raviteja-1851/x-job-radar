import json

import httpx
import pytest
from tests.helpers import post

from x_job_radar.errors import ExtractorError, RetryableError
from x_job_radar.extract import (
    GrokExtractor,
    build_user_message,
    message_text,
    parse_model_json,
)
from x_job_radar.models import EXTRACTION_JSON_SCHEMA

KEY = "xai-secret-key-do-not-leak"
VALID = {
    "is_genuine_opening": True,
    "confidence": 0.91,
    "company": "Lumenforge Labs",
    "role_title": "AI Engineer",
    "seniority": "mid",
    "location": "Remote (US)",
    "remote": True,
    "is_us": True,
    "apply_link": "https://example.com/jobs/lumenforge-ai-engineer",
    "required_years": 3,
    "visa_sponsorship": "sponsors",
    "contact_handle": "@lumenforge_demo",
    "rejection_reason": None,
}


def _completion(content: str, *, prompt: int = 100, completion: int = 40) -> dict[str, object]:
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
    }


def test_parse_strips_fences_and_rejects_arrays() -> None:
    parsed = parse_model_json("```json\n" + json.dumps(VALID) + "\n```")
    assert parsed["company"] == "Lumenforge Labs"
    with pytest.raises(RetryableError):
        parse_model_json("[1, 2]")


def test_message_text_joins_parts() -> None:
    payload = {"choices": [{"message": {"content": [{"text": "abc"}, {"text": "def"}]}}]}
    assert message_text(payload) == "abcdef"


def test_user_message_includes_urls_and_feedback() -> None:
    sample = post(
        "We're hiring an AI engineer at a fictional lab. Remote US. Apply via the link.",
        urls=["https://example.com/jobs/role"],
        author_handle="demo_user",
    )
    text = build_user_message(sample, feedback="confidence was a string")
    assert "https://example.com/jobs/role" in text
    assert "@demo_user" in text
    assert "failed validation" in text


def test_grok_retries_server_error_then_validates_and_logs_tokens() -> None:
    bodies: list[dict[str, object]] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode()))
        if len(bodies) == 1:
            return httpx.Response(500, json={"error": "unavailable"})
        return httpx.Response(200, json=_completion(json.dumps(VALID), prompt=120, completion=30))

    extractor = GrokExtractor(
        KEY,
        model="grok-4-fast",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleeper=sleeps.append,
        retries=3,
    )
    sample = post("We're hiring an AI Engineer. Remote US. 3+ years. We sponsor visas.")
    found = extractor.extract(sample)
    extractor.close()

    assert found.company == "Lumenforge Labs"
    assert found.contact_handle == "lumenforge_demo"
    assert extractor.usage.requests == 2
    assert extractor.usage.prompt_tokens == 120
    assert extractor.usage.completion_tokens == 30
    assert sleeps
    sent = bodies[1]
    assert sent["model"] == "grok-4-fast"
    response_format = sent["response_format"]
    assert isinstance(response_format, dict)
    assert response_format["type"] == "json_schema"
    schema = response_format["json_schema"]
    assert isinstance(schema, dict)
    assert schema["schema"] == EXTRACTION_JSON_SCHEMA
    assert request_auth_not_in_body(bodies)


def test_schema_fallback_and_validation_retry() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(400, text="json_schema is not supported for this model")
        if len(bodies) == 2:
            return httpx.Response(200, json=_completion('{"is_genuine_opening": "yes"}'))
        return httpx.Response(200, json=_completion(json.dumps(VALID)))

    extractor = GrokExtractor(
        KEY,
        model="grok-test",
        temperature=0,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleeper=lambda _seconds: None,
        retries=3,
    )
    sample = post("We're hiring an AI Engineer for a remote US team this quarter.")
    found = extractor.extract(sample)
    extractor.close()
    assert found.is_genuine_opening is True
    second_format = bodies[1]["response_format"]
    assert isinstance(second_format, dict)
    assert second_format["type"] == "json_object"
    user = bodies[2]["messages"]
    assert isinstance(user, list)
    assert "failed validation" in user[1]["content"]


def test_auth_error_redacts_the_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {KEY}"
        return httpx.Response(401, text=f"unauthorized {KEY}")

    extractor = GrokExtractor(
        KEY,
        model="grok-4-fast",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retries=2,
    )
    with pytest.raises(ExtractorError) as caught:
        extractor.extract(post("We're hiring an AI Engineer for a remote US team this quarter."))
    assert "401" in str(caught.value)
    assert KEY not in str(caught.value)
    extractor.close()


def request_auth_not_in_body(bodies: list[dict[str, object]]) -> bool:
    blob = json.dumps(bodies)
    return KEY not in blob
