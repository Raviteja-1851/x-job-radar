"""Collapse reposts of the same opening.

Prefer an apply link, then company plus title. Keep the copy with the
higher extraction confidence, then the higher engagement.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse

from x_job_radar.models import JobExtraction, RawPost


@dataclass
class ExtractedPost:
    post: RawPost
    extraction: JobExtraction


def dedupe_key(item: ExtractedPost) -> str:
    link = normalize_url(item.extraction.apply_link)
    if link:
        return "url:" + link
    company = _norm(item.extraction.company)
    title = _norm(item.extraction.role_title)
    if company and title:
        return f"role:{company}|{title}"
    return f"post:{item.post.id}"


def dedupe_posts(items: list[ExtractedPost]) -> tuple[list[ExtractedPost], int]:
    best: dict[str, ExtractedPost] = {}
    order: list[str] = []
    removed = 0
    for item in items:
        key = dedupe_key(item)
        current = best.get(key)
        if current is None:
            best[key] = item
            order.append(key)
            continue
        removed += 1
        if _better(item, current):
            best[key] = item
    return [best[key] for key in order], removed


def normalize_url(url: str | None) -> str:
    if not url:
        return ""
    try:
        parts = urlparse(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return ""
    path = parts.path.rstrip("/")
    return urlunparse((parts.scheme.lower(), parts.netloc.lower(), path, "", "", ""))


def _norm(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.lower().split())


def _better(candidate: ExtractedPost, current: ExtractedPost) -> bool:
    if candidate.extraction.confidence != current.extraction.confidence:
        return candidate.extraction.confidence > current.extraction.confidence
    if candidate.post.engagement != current.post.engagement:
        return candidate.post.engagement > current.post.engagement
    return len(candidate.post.text) > len(current.post.text)
