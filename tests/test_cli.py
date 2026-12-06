import csv
import json
import os
from importlib.metadata import entry_points
from pathlib import Path

import httpx
import pytest

from x_job_radar.cli import main
from x_job_radar.envfile import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
SECRET_KEY = "xai-secret-key-do-not-leak"
SECRET_TOKEN = "super-secret-token-xyz"


def test_help_and_version() -> None:
    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    with pytest.raises(SystemExit) as version_exit:
        main(["--version"])
    assert version_exit.value.code == 0


def test_missing_bearer_token_is_a_clean_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    code = main(
        [
            "scan",
            "--source",
            "x",
            "--config",
            str(ROOT / "config.example.yaml"),
            "--query",
            "hiring",
        ]
    )
    assert code == 2
    captured = capsys.readouterr()
    assert "X_BEARER_TOKEN" in captured.err
    assert SECRET_TOKEN not in captured.err


def test_dry_run_writes_json_csv_markdown_and_jev_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("HTTP client should not be constructed during a fixture dry-run")

    monkeypatch.setattr(httpx, "Client", boom)
    monkeypatch.setenv("XAI_API_KEY", SECRET_KEY)
    monkeypatch.setenv("X_BEARER_TOKEN", SECRET_TOKEN)
    out = tmp_path / "results.json"
    csv_path = tmp_path / "results.csv"
    markdown = tmp_path / "digest.md"
    jev = tmp_path / "jev.json"
    code = main(
        [
            "scan",
            "--source",
            "fixtures",
            "--dry-run",
            "--since",
            "24h",
            "--top",
            "20",
            "--config",
            str(ROOT / "config.example.yaml"),
            "--query",
            "we're hiring an AI engineer",
            "--out",
            str(out),
            "--csv",
            str(csv_path),
            "--markdown",
            str(markdown),
            "--jev",
            str(jev),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    assert "X Job Radar" in captured.out
    assert "showing 6 of" in captured.out
    assert "fixture-labels" in captured.out
    assert "$0.0000" in captured.out
    assert SECRET_KEY not in captured.out
    assert SECRET_TOKEN not in captured.out

    report = json.loads(out.read_text(encoding="utf-8"))
    blob = out.read_text(encoding="utf-8") + jev.read_text(encoding="utf-8")
    assert SECRET_KEY not in blob
    assert SECRET_TOKEN not in blob
    assert [job["company"] for job in report["jobs"]][0] == "Lumenforge Labs"
    assert report["usage"]["requests"] == 0
    assert report["disclaimer"]

    with csv_path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["company"] == "Lumenforge Labs"
    assert "fit_score" in rows[0]

    digest = markdown.read_text(encoding="utf-8")
    assert "Fictional" in digest
    assert "Lumenforge Labs" in digest

    feed = json.loads(jev.read_text(encoding="utf-8"))
    first = feed["postings"][0]
    assert first["id"].startswith("x-")
    assert first["title"] == "AI Engineer"
    assert first["company"] == "Lumenforge Labs"
    assert first["yearsOfExperienceMin"] == 3
    assert first["description"].startswith("We're hiring an AI Engineer")
    assert first["url"].startswith("https://example.com/")


def test_dotenv_does_not_override_existing_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "already")
    monkeypatch.delenv("XJR_TEST_NEW", raising=False)
    monkeypatch.delenv("XJR_TEST_OTHER", raising=False)
    path = tmp_path / ".env"
    path.write_text(
        'XAI_API_KEY="from-file"\nXJR_TEST_NEW=hello\n# comment\nexport XJR_TEST_OTHER=1\n\nnope\n',
        encoding="utf-8",
    )
    load_dotenv(path)
    assert os.environ["XAI_API_KEY"] == "already"
    assert os.environ["XJR_TEST_NEW"] == "hello"
    assert os.environ["XJR_TEST_OTHER"] == "1"


def test_console_script_is_registered() -> None:
    names = {item.name for item in entry_points(group="console_scripts")}
    assert "xjr" in names
