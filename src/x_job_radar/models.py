"""Pydantic models for posts, Grok's extraction schema, and scan reports."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Seniority(StrEnum):
    intern = "intern"
    junior = "junior"
    mid = "mid"
    senior = "senior"
    staff = "staff"
    principal = "principal"
    lead = "lead"
    manager = "manager"
    director = "director"
    unknown = "unknown"


class VisaSignal(StrEnum):
    sponsors = "sponsors"
    no_sponsorship = "no_sponsorship"
    us_citizen_only = "us_citizen_only"
    unclear = "unclear"
    not_mentioned = "not_mentioned"


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


class RawPost(BaseModel):
    """One post from a source, before classification."""

    model_config = ConfigDict(extra="forbid")

    id: str
    text: str
    created_at: datetime
    author_id: str | None = None
    author_handle: str | None = None
    author_name: str | None = None
    lang: str | None = None
    like_count: int = 0
    repost_count: int = 0
    reply_count: int = 0
    urls: list[str] = Field(default_factory=list)
    is_retweet: bool = False

    @property
    def engagement(self) -> int:
        return self.like_count + 2 * self.repost_count + self.reply_count

    @property
    def post_url(self) -> str:
        handle = self.author_handle or "i"
        return f"https://x.com/{handle}/status/{self.id}"


class JobExtraction(BaseModel):
    """Structured reading of one post. Validated on every Grok response."""

    model_config = ConfigDict(extra="forbid")

    is_genuine_opening: bool
    confidence: float = Field(ge=0, le=1)
    company: str | None
    role_title: str | None
    seniority: Seniority
    location: str | None
    remote: bool | None
    is_us: bool | None
    apply_link: str | None
    required_years: float | None = Field(default=None, ge=0, le=60)
    visa_sponsorship: VisaSignal
    contact_handle: str | None
    rejection_reason: str | None

    @field_validator("company", "role_title", "location", "rejection_reason", mode="before")
    @classmethod
    def blank_strings(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("contact_handle", mode="before")
    @classmethod
    def strip_handle(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip().lstrip("@")
            return stripped or None
        return value

    @field_validator("apply_link", mode="before")
    @classmethod
    def http_link_or_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith(("http://", "https://")):
                return stripped
            return None
        return value

    @field_validator("seniority", "visa_sponsorship", mode="before")
    @classmethod
    def normalize_enums(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower().replace("-", "_").replace(" ", "_")
        return value

    @field_validator("required_years", mode="before")
    @classmethod
    def empty_years(cls, value: object) -> object:
        if value == "":
            return None
        return value


def extraction_json_schema() -> dict[str, object]:
    """Strict JSON schema sent to the xAI structured-output API."""
    seniority = [item.value for item in Seniority]
    visa = [item.value for item in VisaSignal]
    string_or_null = {"type": ["string", "null"]}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "is_genuine_opening": {"type": "boolean"},
            "confidence": {"type": "number"},
            "company": string_or_null,
            "role_title": string_or_null,
            "seniority": {"type": "string", "enum": seniority},
            "location": string_or_null,
            "remote": {"type": ["boolean", "null"]},
            "is_us": {"type": ["boolean", "null"]},
            "apply_link": string_or_null,
            "required_years": {"type": ["number", "null"]},
            "visa_sponsorship": {"type": "string", "enum": visa},
            "contact_handle": string_or_null,
            "rejection_reason": string_or_null,
        },
        "required": [
            "is_genuine_opening",
            "confidence",
            "company",
            "role_title",
            "seniority",
            "location",
            "remote",
            "is_us",
            "apply_link",
            "required_years",
            "visa_sponsorship",
            "contact_handle",
            "rejection_reason",
        ],
    }


EXTRACTION_JSON_SCHEMA = extraction_json_schema()


class TokenUsage(BaseModel):
    """Token counters for one run. Dollar cost is computed from config rates."""

    model_config = ConfigDict(extra="forbid")

    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def add_response_usage(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return
        prompt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        completion = usage.get("completion_tokens") or usage.get("output_tokens") or 0
        try:
            self.prompt_tokens += int(prompt)
            self.completion_tokens += int(completion)
        except (TypeError, ValueError):
            return


class Stats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fetched: int
    prefilter_dropped: int
    extracted: int
    not_openings: int
    duplicates_removed: int
    matched: int
    shown: int
    drop_reasons: dict[str, int] = Field(default_factory=dict)


class RankedJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rank: int
    fit_score: float
    fit_reasons: list[str]
    company: str | None
    role_title: str | None
    seniority: str
    location: str | None
    remote: bool | None
    is_us: bool | None
    required_years: float | None
    visa_sponsorship: str
    apply_link: str | None
    contact_handle: str | None
    confidence: float
    engagement: int
    post_id: str
    post_url: str
    author_handle: str | None
    text: str
    created_at: datetime


class UsageReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    input_usd_per_million: float = 0.0
    output_usd_per_million: float = 0.0
    note: str = ""


class ScanReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    source: str
    dry_run: bool
    model: str
    queries: list[str]
    since: datetime
    profile_label: str
    stats: Stats
    usage: UsageReport
    jobs: list[RankedJob]
    disclaimer: str | None = None
