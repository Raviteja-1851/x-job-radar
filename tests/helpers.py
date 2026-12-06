"""Small builders shared by the unit tests."""

from __future__ import annotations

from datetime import UTC, datetime

from x_job_radar.models import JobExtraction, RawPost

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def post(text: str, **overrides: object) -> RawPost:
    data: dict[str, object] = {
        "id": "t1",
        "text": text,
        "created_at": NOW,
        "author_handle": "demo_user",
        "lang": "en",
    }
    data.update(overrides)
    return RawPost.model_validate(data)


def extraction(**overrides: object) -> JobExtraction:
    data: dict[str, object] = {
        "is_genuine_opening": True,
        "confidence": 0.9,
        "company": "Lumenforge Labs",
        "role_title": "AI Engineer",
        "seniority": "mid",
        "location": "Remote (US)",
        "remote": True,
        "is_us": True,
        "apply_link": "https://example.com/jobs/lumenforge-ai-engineer",
        "required_years": 3,
        "visa_sponsorship": "sponsors",
        "contact_handle": "lumenforge_demo",
        "rejection_reason": None,
    }
    data.update(overrides)
    return JobExtraction.model_validate(data)
