from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from x_job_radar.config import default_config_path, load_config, parse_since
from x_job_radar.errors import ConfigError
from x_job_radar.models import EXTRACTION_JSON_SCHEMA, JobExtraction

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def test_example_config_loads() -> None:
    config = load_config(ROOT / "config.example.yaml")
    assert config.candidate.label == "example-profile"
    assert "AI Engineer" in config.target_roles
    assert "c2c" in config.excluded_keywords
    assert config.grok.model
    assert config.queries


def test_unknown_seniority_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "candidate:\n  acceptable_seniority: [wizard]\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(path)


def test_extra_key_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("not_a_real_key: 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_default_config_prefers_local_file(tmp_path: Path) -> None:
    (tmp_path / "config.example.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("search:\n  since: 7d\n", encoding="utf-8")
    loaded = load_config(default_config_path(tmp_path))
    assert loaded.search.since == "7d"


def test_parse_since_relative_and_iso() -> None:
    assert parse_since("24h", NOW) == NOW - timedelta(hours=24)
    assert parse_since("7d", NOW) == NOW - timedelta(days=7)
    parsed = parse_since("2026-12-01T00:00:00Z", NOW)
    assert parsed == datetime(2026, 12, 1, tzinfo=UTC)
    with pytest.raises(ConfigError):
        parse_since("yesterday", NOW)


def test_extraction_schema_matches_model() -> None:
    assert set(EXTRACTION_JSON_SCHEMA["required"]) == set(JobExtraction.model_fields)
    assert EXTRACTION_JSON_SCHEMA["additionalProperties"] is False
