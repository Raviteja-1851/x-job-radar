"""Terminal table, JSON, CSV, and a short markdown digest."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from urllib.parse import urlparse

from rich import box
from rich.console import Console
from rich.table import Table

from x_job_radar.jev import jev_document
from x_job_radar.models import ScanReport

_VISA = {
    "sponsors": "sponsors",
    "no_sponsorship": "no sponsor",
    "us_citizen_only": "US persons",
    "unclear": "unclear",
    "not_mentioned": "—",
}


def render_table(report: ScanReport, *, console: Console | None = None) -> None:
    console = console or Console()
    table = Table(title="X Job Radar", box=box.SIMPLE_HEAD, pad_edge=False)
    table.add_column("#", justify="right", style="bold", no_wrap=True)
    table.add_column("Score", justify="right", no_wrap=True)
    table.add_column("Company", max_width=22, no_wrap=True, overflow="ellipsis")
    table.add_column("Role", max_width=34, no_wrap=True, overflow="ellipsis")
    table.add_column("Sen", no_wrap=True)
    table.add_column("Location", max_width=22, no_wrap=True, overflow="ellipsis")
    table.add_column("US", justify="center", no_wrap=True)
    table.add_column("Yrs", justify="right", no_wrap=True)
    table.add_column("Visa", max_width=12, no_wrap=True, overflow="ellipsis")
    table.add_column("Link", max_width=24, no_wrap=True, overflow="ellipsis")
    for job in report.jobs:
        table.add_row(
            str(job.rank),
            f"{job.fit_score:.1f}",
            job.company or "—",
            job.role_title or "—",
            job.seniority,
            job.location or "—",
            _us(job.is_us),
            _years(job.required_years),
            _VISA.get(job.visa_sponsorship, job.visa_sponsorship),
            _short_link(job.apply_link or job.post_url),
        )
    console.print(table)
    if report.disclaimer:
        console.print(report.disclaimer)
    console.print(_summary(report))
    usage = report.usage
    console.print(
        f"Grok {report.model}: {usage.requests} requests, "
        f"{usage.prompt_tokens} prompt tokens, {usage.completion_tokens} completion tokens, "
        f"est. ${usage.estimated_cost_usd:.4f}"
    )


def write_json(report: ScanReport, path: Path) -> None:
    _write(path, report.model_dump_json(indent=2) + "\n")


def write_csv(report: ScanReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "rank",
        "fit_score",
        "company",
        "role_title",
        "seniority",
        "location",
        "remote",
        "is_us",
        "required_years",
        "visa_sponsorship",
        "apply_link",
        "contact_handle",
        "confidence",
        "post_url",
        "author_handle",
        "fit_reasons",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for job in report.jobs:
            row = job.model_dump()
            row["fit_reasons"] = " | ".join(job.fit_reasons)
            writer.writerow({key: row.get(key) for key in fields})


def write_markdown(report: ScanReport, path: Path) -> None:
    _write(path, render_markdown(report))


def write_jev(report: ScanReport, path: Path) -> None:
    payload = jev_document(report)
    _write(path, json.dumps(payload, indent=2) + "\n")


def render_markdown(report: ScanReport) -> str:
    lines = [
        "# X Job Radar digest",
        "",
        f"- Generated: {report.generated_at.isoformat()}",
        f"- Source: {report.source}",
        "- Mode: "
        + ("dry-run (fixture labels, Grok was not called)" if report.dry_run else report.model),
        f"- Profile: {report.profile_label}",
        f"- Window start: {report.since.isoformat()}",
        "",
    ]
    if report.disclaimer:
        lines.extend([report.disclaimer, ""])
    lines.extend(
        [
            "## Ranked openings",
            "",
            "| Rank | Score | Company | Role | Seniority | Location | US | Years | Visa | Link |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    if not report.jobs:
        lines.append("| — | — | — | No openings matched | — | — | — | — | — | — |")
    for job in report.jobs:
        link = job.apply_link or job.post_url
        cells = [
            str(job.rank),
            f"{job.fit_score:.1f}",
            _cell(job.company),
            _cell(job.role_title),
            _cell(job.seniority),
            _cell(job.location),
            _us(job.is_us),
            _years(job.required_years),
            _cell(_VISA.get(job.visa_sponsorship, job.visa_sponsorship)),
            f"[open]({link})" if link else "—",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "## Why the top roles scored", ""])
    if not report.jobs:
        lines.append("No openings cleared the prefilter and the extractor.")
    for job in report.jobs[:5]:
        title = job.role_title or "Untitled"
        company = job.company or "Unknown company"
        lines.append(f"### {job.rank}. {company} — {title} ({job.fit_score:.1f})")
        lines.append("")
        for reason in job.fit_reasons:
            lines.append(f"- {reason}")
        lines.append("")
    stats = report.stats
    lines.extend(
        [
            "## Run",
            "",
            f"- Fetched: {stats.fetched}",
            f"- Prefilter dropped: {stats.prefilter_dropped}",
            f"- Sent to the extractor: {stats.extracted}",
            f"- Not openings: {stats.not_openings}",
            f"- Duplicates removed: {stats.duplicates_removed}",
            f"- Matched: {stats.matched}",
            f"- Shown: {stats.shown}",
            f"- Estimated Grok cost: ${report.usage.estimated_cost_usd:.4f}",
            "",
            report.usage.note,
            "",
        ]
    )
    return "\n".join(lines)


def _summary(report: ScanReport) -> str:
    stats = report.stats
    return (
        f"Fetched {stats.fetched} · dropped {stats.prefilter_dropped} · "
        f"extracted {stats.extracted} · not openings {stats.not_openings} · "
        f"deduped {stats.duplicates_removed} · showing {stats.shown} of {stats.matched}"
    )


def _us(value: bool | None) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return "?"


def _years(value: float | None) -> str:
    if value is None:
        return "—"
    if value == int(value):
        return str(int(value))
    return f"{value:g}"


def _short_link(url: str | None) -> str:
    if not url:
        return "—"
    parsed = urlparse(url)
    tail = parsed.path.rstrip("/").split("/")[-1]
    return tail or parsed.netloc or url


def _cell(value: object) -> str:
    if value is None or value == "":
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
