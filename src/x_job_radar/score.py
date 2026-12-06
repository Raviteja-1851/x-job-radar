"""Deterministic fit score. Grok extracts; this module ranks.

The weights are local and auditable. They are not a second model call, and
they are not the Jev gate. A low score still leaves the row in the feed so
the router can apply its own hard skips.
"""

from __future__ import annotations

import re

from x_job_radar.config import CandidateProfile
from x_job_radar.models import JobExtraction, RawPost

TITLE_MATCH = 28.0
TEXT_MATCH = 14.0
SENIORITY_OK = 12.0
SENIORITY_BLOCKED = -28.0
SENIORITY_OTHER = -6.0
US_YES = 14.0
US_NO = -30.0
US_UNKNOWN = -4.0
REMOTE_YES = 6.0
YEARS_OK = 8.0
YEARS_UNKNOWN = 2.0
YEARS_HIGH = -22.0
VISA_SPONSORS_NEEDED = 10.0
VISA_BLOCKED_NEEDED = -18.0
VISA_UNCLEAR_NEEDED = -3.0
VISA_SPONSORS_OPTIONAL = 2.0
VISA_CITIZEN_OPTIONAL = -8.0
SKILL_EACH = 2.0
SKILL_CAP = 8.0
CONFIDENCE_WEIGHT = 4.0

_STOP = {
    "engineer",
    "engineering",
    "developer",
    "scientist",
    "researcher",
    "senior",
    "junior",
    "staff",
    "lead",
    "principal",
    "applied",
    "the",
    "and",
    "for",
}
_ALIASES = {
    "ml": ("machine", "learning"),
    "mle": ("machine", "learning"),
    "ai": ("ai",),
    "llm": ("llm",),
    "llms": ("llm",),
    "genai": ("genai", "generative"),
}


def score_opening(
    extraction: JobExtraction,
    post: RawPost,
    *,
    target_roles: list[str],
    profile: CandidateProfile,
) -> tuple[float, list[str]]:
    points = 0.0
    reasons: list[str] = []

    matched = _role_match(extraction.role_title, post.text, target_roles)
    if matched == "title":
        points += TITLE_MATCH
        label = extraction.role_title or "untitled"
        reasons.append(f"title matches a target role ({label})")
    elif matched == "text":
        points += TEXT_MATCH
        reasons.append("post text matches a target role")
    else:
        reasons.append("role is outside the target list")

    seniority = extraction.seniority.value
    if seniority in profile.blocked_seniority:
        points += SENIORITY_BLOCKED
        reasons.append(f"seniority {seniority} is blocked")
    elif seniority in profile.acceptable_seniority:
        points += SENIORITY_OK
        reasons.append(f"seniority {seniority} is in range")
    elif seniority == "unknown":
        reasons.append("seniority not stated")
    else:
        points += SENIORITY_OTHER
        reasons.append(f"seniority {seniority} is a weak fit")

    if profile.prefer_us:
        if extraction.is_us is True:
            points += US_YES
            reasons.append("located in the US")
        elif extraction.is_us is False:
            points += US_NO
            reasons.append("not a US role")
        else:
            points += US_UNKNOWN
            reasons.append("US location unclear")

    if profile.prefer_remote and extraction.remote is True:
        points += REMOTE_YES
        reasons.append("remote")
    elif profile.prefer_remote and extraction.remote is False:
        reasons.append("not remote")

    years = extraction.required_years
    if years is None:
        points += YEARS_UNKNOWN
        reasons.append("required years not stated")
    elif years <= profile.max_required_years:
        points += YEARS_OK
        reasons.append(f"requires {years:g} years, within the profile max")
    else:
        points += YEARS_HIGH
        reasons.append(f"requires {years:g} years, above the profile max")

    points += _visa_points(extraction.visa_sponsorship.value, profile, reasons)
    points += _skill_points(post.text, profile.skills, reasons)
    points += max(0.0, min(extraction.confidence, 1.0)) * CONFIDENCE_WEIGHT

    bounded = max(0.0, min(100.0, points))
    return round(bounded, 1), reasons


def _visa_points(visa: str, profile: CandidateProfile, reasons: list[str]) -> float:
    if profile.needs_sponsorship:
        if visa == "sponsors":
            reasons.append("visa sponsorship mentioned")
            return VISA_SPONSORS_NEEDED
        if visa in {"no_sponsorship", "us_citizen_only"}:
            reasons.append(f"sponsorship signal: {visa}")
            return VISA_BLOCKED_NEEDED
        if visa == "unclear":
            reasons.append("sponsorship unclear")
            return VISA_UNCLEAR_NEEDED
        reasons.append("sponsorship not mentioned")
        return 0.0
    if visa == "sponsors":
        reasons.append("sponsorship available")
        return VISA_SPONSORS_OPTIONAL
    if visa == "us_citizen_only":
        reasons.append("sponsorship signal: us_citizen_only")
        return VISA_CITIZEN_OPTIONAL
    return 0.0


def _skill_points(text: str, skills: list[str], reasons: list[str]) -> float:
    haystack = text.lower()
    hits = [skill for skill in skills if skill.lower() in haystack]
    if not hits:
        return 0.0
    reasons.append("skills mentioned: " + ", ".join(hits[:6]))
    return min(SKILL_CAP, SKILL_EACH * len(hits))


def _role_match(title: str | None, text: str, targets: list[str]) -> str:
    title_tokens = _distinctive(title or "")
    text_tokens = _distinctive(text)
    title_hit = False
    text_hit = False
    for target in targets:
        tokens = _distinctive(target)
        if not tokens:
            continue
        if title and tokens <= title_tokens:
            title_hit = True
        if tokens <= text_tokens:
            text_hit = True
    if title_hit:
        return "title"
    if text_hit:
        return "text"
    return "none"


def _distinctive(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in re.findall(r"[a-z0-9+#]+", text.lower()):
        if raw in _ALIASES:
            tokens.update(_ALIASES[raw])
        elif raw not in _STOP:
            tokens.add(raw)
    return tokens
