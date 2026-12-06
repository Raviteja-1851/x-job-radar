"""Fetch, prefilter, extract, dedupe, score, and cut to the top N."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime

from x_job_radar.config import COST_NOTE, RadarConfig
from x_job_radar.dedupe import ExtractedPost, dedupe_posts
from x_job_radar.extract import Extractor
from x_job_radar.models import RankedJob, ScanReport, Stats, UsageReport
from x_job_radar.prefilter import prefilter_post
from x_job_radar.score import score_opening
from x_job_radar.sources.base import PostSource

logger = logging.getLogger("x_job_radar")


def run_scan(
    config: RadarConfig,
    *,
    source: PostSource,
    extractor: Extractor,
    queries: list[str],
    since: datetime,
    top: int,
    max_posts: int,
    min_confidence: float,
    dry_run: bool,
    now: datetime | None = None,
) -> ScanReport:
    moment = now or datetime.now(UTC)
    posts = source.search(
        queries,
        since=since,
        limit=config.search.max_results,
        now=moment,
    )
    drop_reasons: Counter[str] = Counter()
    kept = []
    for post in posts:
        decision = prefilter_post(
            post,
            target_roles=config.target_roles,
            excluded_keywords=config.excluded_keywords,
            lang=config.search.lang,
        )
        if decision.keep:
            kept.append(post)
        else:
            drop_reasons[decision.reason] += 1
            logger.debug("prefilter drop %s: %s", post.id, decision.reason)

    kept.sort(key=lambda post: post.engagement, reverse=True)
    to_extract = kept[:max_posts]
    logger.info(
        "Extracting %s of %s posts kept by the prefilter with %s",
        len(to_extract),
        len(kept),
        extractor.model_name,
    )

    extracted: list[ExtractedPost] = []
    not_openings = 0
    for post in to_extract:
        extraction = extractor.extract(post)
        genuine = extraction.is_genuine_opening and extraction.confidence >= min_confidence
        if not genuine:
            not_openings += 1
            logger.debug(
                "not an opening %s genuine=%s confidence=%s",
                post.id,
                extraction.is_genuine_opening,
                extraction.confidence,
            )
            continue
        extracted.append(ExtractedPost(post=post, extraction=extraction))

    unique, removed = dedupe_posts(extracted)
    ranked_jobs: list[RankedJob] = []
    for item in unique:
        score, reasons = score_opening(
            item.extraction,
            item.post,
            target_roles=config.target_roles,
            profile=config.candidate,
        )
        extraction = item.extraction
        ranked_jobs.append(
            RankedJob(
                rank=0,
                fit_score=score,
                fit_reasons=reasons,
                company=extraction.company,
                role_title=extraction.role_title,
                seniority=extraction.seniority.value,
                location=extraction.location,
                remote=extraction.remote,
                is_us=extraction.is_us,
                required_years=extraction.required_years,
                visa_sponsorship=extraction.visa_sponsorship.value,
                apply_link=extraction.apply_link,
                contact_handle=extraction.contact_handle,
                confidence=extraction.confidence,
                engagement=item.post.engagement,
                post_id=item.post.id,
                post_url=item.post.post_url,
                author_handle=item.post.author_handle,
                text=item.post.text,
                created_at=item.post.created_at,
            )
        )
    ranked_jobs.sort(
        key=lambda job: (-job.fit_score, -job.confidence, -job.engagement, job.company or "")
    )
    matched = len(ranked_jobs)
    shown = ranked_jobs[:top]
    for index, job in enumerate(shown, start=1):
        job.rank = index

    pricing = config.pricing
    estimated = (
        extractor.usage.prompt_tokens / 1_000_000 * pricing.input_usd_per_million
        + extractor.usage.completion_tokens / 1_000_000 * pricing.output_usd_per_million
    )
    note = COST_NOTE
    if dry_run:
        note = "Dry-run used bundled fixture labels. Grok was not called. " + note
    usage = UsageReport(
        requests=extractor.usage.requests,
        prompt_tokens=extractor.usage.prompt_tokens,
        completion_tokens=extractor.usage.completion_tokens,
        estimated_cost_usd=round(estimated, 6),
        input_usd_per_million=pricing.input_usd_per_million,
        output_usd_per_million=pricing.output_usd_per_million,
        note=note,
    )
    logger.info(
        "Grok usage: %s requests, %s prompt tokens, %s completion tokens, est. $%.4f",
        usage.requests,
        usage.prompt_tokens,
        usage.completion_tokens,
        usage.estimated_cost_usd,
    )
    disclaimer = None
    if source.name == "fixtures":
        from x_job_radar.sources.fixtures import DISCLAIMER

        disclaimer = DISCLAIMER
    return ScanReport(
        generated_at=moment,
        source=source.name,
        dry_run=dry_run,
        model=extractor.model_name,
        queries=queries,
        since=since,
        profile_label=config.candidate.label,
        stats=Stats(
            fetched=len(posts),
            prefilter_dropped=sum(drop_reasons.values()),
            extracted=len(to_extract),
            not_openings=not_openings,
            duplicates_removed=removed,
            matched=matched,
            shown=len(shown),
            drop_reasons=dict(drop_reasons),
        ),
        usage=usage,
        jobs=shown,
        disclaimer=disclaimer,
    )
