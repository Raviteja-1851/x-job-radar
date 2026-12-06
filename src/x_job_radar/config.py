"""YAML config: queries, target roles, exclusions, and the candidate profile."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from x_job_radar.errors import ConfigError
from x_job_radar.models import Seniority

_SINCE = re.compile(r"^(\d+)([hd])$")
COST_NOTE = (
    "Estimated from pricing.input_usd_per_million and pricing.output_usd_per_million "
    "in the config. Update those rates to the current xAI list price; the API does "
    "not return a dollar cost."
)


class CandidateProfile(BaseModel):
    """Fictional-or-local weights used only for the fit score. Not a résumé."""

    model_config = ConfigDict(extra="forbid")

    label: str = "example-profile"
    years_experience: float = Field(default=4, ge=0, le=60)
    skills: list[str] = Field(default_factory=list)
    prefer_us: bool = True
    prefer_remote: bool = True
    needs_sponsorship: bool = False
    acceptable_seniority: list[str] = Field(default_factory=lambda: ["junior", "mid", "senior"])
    blocked_seniority: list[str] = Field(
        default_factory=lambda: ["intern", "staff", "principal", "lead", "manager", "director"]
    )
    max_required_years: float = Field(default=5, ge=0, le=60)

    @field_validator("skills")
    @classmethod
    def clean_skills(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]

    @field_validator("acceptable_seniority", "blocked_seniority")
    @classmethod
    def known_seniority(cls, value: list[str]) -> list[str]:
        allowed = {item.value for item in Seniority}
        cleaned: list[str] = []
        for item in value:
            key = item.strip().lower()
            if key not in allowed:
                raise ValueError(f"unknown seniority {item!r}")
            cleaned.append(key)
        return cleaned


class GrokSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = "grok-4-fast"
    max_posts: int = Field(default=40, ge=1, le=500)
    temperature: float | None = 0
    min_confidence: float = Field(default=0.45, ge=0, le=1)
    retries: int = Field(default=3, ge=1, le=8)


class Pricing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_usd_per_million: float = Field(default=0.20, ge=0)
    output_usd_per_million: float = Field(default=0.50, ge=0)


class SearchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    since: str = "24h"
    max_results: int = Field(default=50, ge=1, le=500)
    lang: str | None = "en"


class RadarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    queries: list[str] = Field(default_factory=list)
    target_roles: list[str] = Field(default_factory=list)
    excluded_keywords: list[str] = Field(default_factory=list)
    candidate: CandidateProfile = Field(default_factory=CandidateProfile)
    grok: GrokSettings = Field(default_factory=GrokSettings)
    pricing: Pricing = Field(default_factory=Pricing)
    search: SearchSettings = Field(default_factory=SearchSettings)

    @field_validator("queries", "target_roles", "excluded_keywords")
    @classmethod
    def clean_strings(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def load_config(path: Path) -> RadarConfig:
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Could not parse {path.name}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must be a YAML mapping")
    try:
        return RadarConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"Invalid config {path.name}: {exc}") from exc


def default_config_path(cwd: Path | None = None) -> Path:
    root = cwd or Path.cwd()
    preferred = root / "config.yaml"
    if preferred.is_file():
        return preferred
    example = root / "config.example.yaml"
    if example.is_file():
        return example
    raise ConfigError(
        "No config.yaml in the working directory. Copy config.example.yaml to config.yaml."
    )


def parse_since(text: str, now: datetime) -> datetime:
    """Accept `24h`, `7d`, or an ISO-8601 timestamp. Always timezone-aware."""
    if now.tzinfo is None:
        raise ConfigError("now must be timezone-aware")
    raw = text.strip()
    match = _SINCE.fullmatch(raw.lower())
    if match:
        amount = int(match.group(1))
        if amount <= 0:
            raise ConfigError("since must be positive")
        unit = match.group(2)
        delta = timedelta(hours=amount) if unit == "h" else timedelta(days=amount)
        return now - delta
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConfigError("since must look like 24h, 7d, or an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed
