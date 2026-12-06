from datetime import timedelta
from pathlib import Path

from tests.helpers import NOW

from x_job_radar.config import load_config
from x_job_radar.extract import FixtureExtractor
from x_job_radar.pipeline import run_scan
from x_job_radar.sources.fixtures import FixtureSource

ROOT = Path(__file__).resolve().parents[1]


def _scan(**overrides: object):
    config = load_config(ROOT / "config.example.yaml")
    source = FixtureSource()
    extractor = FixtureExtractor()
    kwargs = {
        "queries": ["demo query"],
        "since": NOW - timedelta(hours=24),
        "top": 20,
        "max_posts": 40,
        "min_confidence": config.grok.min_confidence,
        "dry_run": True,
        "now": NOW,
    }
    kwargs.update(overrides)
    try:
        return run_scan(config, source=source, extractor=extractor, **kwargs)  # type: ignore[arg-type]
    finally:
        source.close()
        extractor.close()


def test_fixture_scan_ranks_fake_openings_and_skips_noise() -> None:
    report = _scan()
    assert report.dry_run is True
    assert report.model == "fixture-labels"
    assert report.usage.requests == 0
    assert report.usage.estimated_cost_usd == 0
    assert report.stats.fetched == 12
    assert report.stats.prefilter_dropped == 4
    assert report.stats.extracted == 8
    assert report.stats.not_openings == 1
    assert report.stats.duplicates_removed == 1
    assert report.stats.matched == 6
    assert report.stats.drop_reasons["excluded_keyword:c2c"] == 1
    assert report.stats.drop_reasons["no_target_role"] == 1
    assert report.stats.drop_reasons["not_an_opening_pattern"] == 2
    companies = [job.company for job in report.jobs]
    assert companies == [
        "Lumenforge Labs",
        "Sableloom",
        "Northwind Circuits",
        "Paperlane Analytics",
        "Vellumark Health",
        "Apex Orbit",
    ]
    assert report.jobs[0].fit_score == 89.8
    assert report.jobs[1].fit_score == 87.4
    assert report.jobs[2].fit_score == 49.6
    assert report.jobs[3].fit_score == 49.5
    assert report.jobs[4].fit_score == 3.4
    assert report.jobs[5].fit_score == 0.0
    assert report.jobs[0].post_id == "fixture-1001"
    assert report.jobs[0].apply_link == "https://example.com/jobs/lumenforge-ai-engineer"
    assert "Datafield" not in " ".join(companies)


def test_longer_window_includes_the_older_fixture() -> None:
    report = _scan(since=NOW - timedelta(days=7))
    assert report.stats.fetched == 13
    assert report.stats.matched == 7
    assert report.jobs[2].company == "Datafield Robotics"
    assert report.jobs[2].fit_score == 67.4


def test_max_posts_spends_the_slot_on_the_most_engaged_post() -> None:
    report = _scan(max_posts=1)
    assert report.stats.extracted == 1
    assert [job.company for job in report.jobs] == ["Lumenforge Labs"]
