"""Cheap rejection pass that runs before any Grok call.

A post is kept only when it looks like someone hiring for an engineering-shaped
role and it does not match the celebration, spam, or excluded-keyword lists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from x_job_radar.models import RawPost

MIN_CHARS = 40

_HIRING = re.compile(
    r"\b("
    r"we(?:'re| are) hiring|"
    r"we(?:'re| are) looking (?:for|to hire)|"
    r"my team is hiring|"
    r"our team is hiring|"
    r"now hiring|"
    r"hiring (?:an?|our)|"
    r"open role|"
    r"job opening|"
    r"join our team|"
    r"looking to hire"
    r")\b",
    re.IGNORECASE,
)
_NOT_OPENING = re.compile(
    r"\b("
    r"i(?:'m| am) (?:thrilled|excited|happy|grateful|delighted) to (?:join|announce)|"
    r"i(?:'ve| have) joined|"
    r"i (?:just )?(?:got|accepted|landed|started) (?:the |a |an )?(?:job|offer|role)|"
    r"excited to (?:share|announce) that i|"
    r"giveaway|airdrop|follow and rt|not a job"
    r")\b",
    re.IGNORECASE,
)
_ROLE_PARTS = (
    "engineers?",
    "developers?",
    "scientists?",
    "researchers?",
    "ai",
    "ml",
    "llms?",
    "machine learning",
    "genai",
    "generative ai",
)


@dataclass(frozen=True)
class PrefilterDecision:
    keep: bool
    reason: str


def prefilter_post(
    post: RawPost,
    *,
    target_roles: list[str],
    excluded_keywords: list[str],
    lang: str | None,
) -> PrefilterDecision:
    text = post.text.strip()
    if len(text) < MIN_CHARS:
        return PrefilterDecision(False, "too_short")
    if post.is_retweet or text.startswith("RT @"):
        return PrefilterDecision(False, "retweet")
    if lang and post.lang and post.lang.lower() != lang.lower():
        return PrefilterDecision(False, "language")
    lowered = text.lower()
    for keyword in excluded_keywords:
        needle = keyword.strip().lower()
        if needle and needle in lowered:
            return PrefilterDecision(False, f"excluded_keyword:{needle}")
    if _NOT_OPENING.search(text):
        return PrefilterDecision(False, "not_an_opening_pattern")
    if not _HIRING.search(text):
        return PrefilterDecision(False, "no_hiring_intent")
    if not _role_pattern(target_roles).search(text):
        return PrefilterDecision(False, "no_target_role")
    return PrefilterDecision(True, "kept")


def _role_pattern(target_roles: list[str]) -> re.Pattern[str]:
    parts = list(_ROLE_PARTS)
    for role in target_roles:
        for token in re.findall(r"[A-Za-z][A-Za-z0-9+.#-]{2,}", role):
            parts.append(re.escape(token))
    body = "|".join(dict.fromkeys(parts))
    return re.compile(rf"\b(?:{body})\b", re.IGNORECASE)
