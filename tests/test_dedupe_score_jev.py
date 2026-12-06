from pathlib import Path

from tests.helpers import NOW, extraction, post

from x_job_radar.config import load_config
from x_job_radar.dedupe import ExtractedPost, dedupe_posts
from x_job_radar.jev import jev_document, to_jev_posting
from x_job_radar.models import RankedJob, ScanReport, Stats, UsageReport
from x_job_radar.score import score_opening

ROOT = Path(__file__).resolve().parents[1]


def test_dedupe_keeps_the_higher_confidence_copy() -> None:
    original = ExtractedPost(
        post=post(
            "We're hiring an AI Engineer at Lumenforge. Remote US. Apply at the link.",
            id="a",
        ),
        extraction=extraction(confidence=0.96),
    )
    duplicate = ExtractedPost(
        post=post(
            "We're hiring an AI Engineer at Lumenforge Labs again. Same link as before today.",
            id="b",
            like_count=99,
        ),
        extraction=extraction(confidence=0.4),
    )
    other = ExtractedPost(
        post=post(
            "My team is hiring ML engineers in New York. Python. No sponsorship at all.",
            id="c",
        ),
        extraction=extraction(
            company="Northwind Circuits",
            role_title="ML Engineer",
            apply_link="https://example.com/jobs/northwind-ml",
        ),
    )
    kept, removed = dedupe_posts([duplicate, original, other])
    assert removed == 1
    ids = {item.post.id for item in kept}
    assert ids == {"a", "c"}


def test_score_prefers_sponsored_us_remote_over_blocked_roles() -> None:
    config = load_config(ROOT / "config.example.yaml")
    profile = config.candidate
    roles = config.target_roles
    strong_post = post(
        "We're hiring an AI Engineer at Lumenforge Labs to build agents, RAG, "
        "and automation in Python."
    )
    strong, strong_reasons = score_opening(
        extraction(), strong_post, target_roles=roles, profile=profile
    )
    weak, weak_reasons = score_opening(
        extraction(
            company="Vellumark Health",
            role_title="ML Engineer",
            location="Berlin, Germany",
            remote=False,
            is_us=False,
            visa_sponsorship="no_sponsorship",
            apply_link="https://example.com/jobs/vellumark-berlin",
        ),
        post("We're hiring an ML Engineer at Vellumark Health, onsite in Berlin."),
        target_roles=roles,
        profile=profile,
    )
    staff, staff_reasons = score_opening(
        extraction(
            company="Apex Orbit",
            role_title="Staff AI Engineer",
            seniority="staff",
            remote=False,
            required_years=8,
            visa_sponsorship="no_sponsorship",
            location="Austin, TX",
            apply_link="https://example.com/jobs/apex-staff",
            confidence=0.8,
        ),
        post("Now hiring a Staff AI Engineer at Apex Orbit. 8+ years. Onsite, Austin."),
        target_roles=roles,
        profile=profile,
    )
    assert strong > weak
    assert staff == 0.0
    assert any("visa sponsorship" in reason for reason in strong_reasons)
    assert any("not a US role" in reason for reason in weak_reasons)
    assert any("blocked" in reason for reason in staff_reasons)


def test_jev_posting_uses_the_router_field_names() -> None:
    job = RankedJob(
        rank=1,
        fit_score=89.8,
        fit_reasons=["located in the US"],
        company="Lumenforge Labs",
        role_title="AI Engineer",
        seniority="mid",
        location="Remote (US)",
        remote=True,
        is_us=True,
        required_years=3,
        visa_sponsorship="sponsors",
        apply_link="https://example.com/jobs/lumenforge-ai-engineer",
        contact_handle="lumenforge_demo",
        confidence=0.96,
        engagement=10,
        post_id="fixture-1001",
        post_url="https://x.com/lumenforge_demo/status/fixture-1001",
        author_handle="lumenforge_demo",
        text="We're hiring an AI Engineer at Lumenforge Labs.",
        created_at=NOW,
    )
    posting = to_jev_posting(job)
    assert posting["id"] == "x-fixture-1001"
    assert posting["title"] == "AI Engineer"
    assert posting["company"] == "Lumenforge Labs"
    assert posting["description"] == job.text
    assert posting["url"] == job.apply_link
    assert posting["yearsOfExperienceMin"] == 3
    assert posting["seniorityLevel"] == "mid"
    assert posting["workplaceType"] == "remote"
    assert posting["postUrl"] == job.post_url
    report = ScanReport(
        generated_at=NOW,
        source="fixtures",
        dry_run=True,
        model="fixture-labels",
        queries=["demo"],
        since=NOW,
        profile_label="example-profile",
        stats=Stats(
            fetched=1,
            prefilter_dropped=0,
            extracted=1,
            not_openings=0,
            duplicates_removed=0,
            matched=1,
            shown=1,
        ),
        usage=UsageReport(note="test"),
        jobs=[job],
    )
    document = jev_document(report)
    assert isinstance(document["postings"], list)
    assert document["postings"][0]["title"]
