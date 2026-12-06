"""Command line: xjr scan --query ... --since 24h --top 20 --out results.json"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console

from x_job_radar import __version__
from x_job_radar.config import default_config_path, load_config, parse_since
from x_job_radar.envfile import load_dotenv
from x_job_radar.errors import RadarError
from x_job_radar.extract import FixtureExtractor, GrokExtractor
from x_job_radar.models import ScanReport
from x_job_radar.output import render_table, write_csv, write_jev, write_json, write_markdown
from x_job_radar.pipeline import run_scan
from x_job_radar.sources.fixtures import FixtureSource
from x_job_radar.sources.x_api import XRecentSearchSource


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "func", None)
    if handler is None:
        parser.print_help()
        return 2
    try:
        return int(handler(args))
    except RadarError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xjr",
        description="Find hiring posts on X, extract structured roles with Grok, and rank them.",
    )
    parser.add_argument("--version", action="version", version=f"xjr {__version__}")
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="Search, extract, score, and write a ranked feed.")
    scan.add_argument(
        "--query",
        action="append",
        dest="queries",
        help="X recent-search query. Repeat to run several. Defaults to queries in the config.",
    )
    scan.add_argument(
        "--since",
        help="Window: 24h, 7d, or an ISO-8601 timestamp. Defaults to search.since in the config.",
    )
    scan.add_argument("--top", type=int, default=20, help="Ranked openings to keep (default 20).")
    scan.add_argument("--out", help="Write the ranked JSON report to this path. Use - for stdout.")
    scan.add_argument("--csv", help="Write a CSV feed to this path.")
    scan.add_argument("--markdown", help="Write a markdown digest to this path.")
    scan.add_argument(
        "--jev",
        help="Write a postings document the Jev job router can read.",
    )
    scan.add_argument(
        "--source",
        choices=("x", "fixtures"),
        default="x",
        help="x calls the X API. fixtures is the offline fictional corpus (default x).",
    )
    scan.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not call Grok. With --source fixtures this is a fully offline demo.",
    )
    scan.add_argument(
        "--config",
        type=Path,
        help="YAML config. Defaults to config.yaml, then config.example.yaml.",
    )
    scan.add_argument("--model", help="Override the Grok model id.")
    scan.add_argument(
        "--max-posts",
        type=int,
        help="Cap how many prefiltered posts are sent to Grok (highest engagement first).",
    )
    scan.add_argument(
        "--max-results",
        type=int,
        help="Cap how many posts are fetched, across queries.",
    )
    scan.add_argument("--verbose", action="store_true", help="Log prefilter decisions.")
    scan.set_defaults(func=cmd_scan)
    return parser


def cmd_scan(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
        stream=sys.stderr,
    )
    load_dotenv(Path.cwd() / ".env")
    config_path = args.config or default_config_path()
    config = load_config(config_path)
    if args.max_results is not None:
        if args.max_results < 1:
            raise RadarError("--max-results must be at least 1")
        config = config.model_copy(
            update={"search": config.search.model_copy(update={"max_results": args.max_results})}
        )
    if args.top < 1:
        raise RadarError("--top must be at least 1")

    queries = args.queries or config.queries
    if not queries:
        raise RadarError("No queries. Pass --query or add queries to the config file.")

    now = datetime.now(UTC)
    since = parse_since(args.since or config.search.since, now)
    model = args.model or os.environ.get("XAI_MODEL") or config.grok.model
    max_posts = args.max_posts if args.max_posts is not None else config.grok.max_posts
    if max_posts < 1:
        raise RadarError("--max-posts must be at least 1")

    source = _build_source(args.source)
    extractor = _build_extractor(args.dry_run, model, config.grok.temperature, config.grok.retries)
    try:
        report = run_scan(
            config,
            source=source,
            extractor=extractor,
            queries=queries,
            since=since,
            top=args.top,
            max_posts=max_posts,
            min_confidence=config.grok.min_confidence,
            dry_run=args.dry_run,
            now=now,
        )
    finally:
        extractor.close()
        source.close()

    _emit(args, report)
    return 0


def _build_source(name: str) -> FixtureSource | XRecentSearchSource:
    if name == "fixtures":
        return FixtureSource()
    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not token:
        raise RadarError(
            "X_BEARER_TOKEN is not set. Export it, or pass --source fixtures for the offline demo."
        )
    return XRecentSearchSource(token)


def _build_extractor(
    dry_run: bool,
    model: str,
    temperature: float | None,
    retries: int,
) -> FixtureExtractor | GrokExtractor:
    if dry_run:
        return FixtureExtractor()
    key = os.environ.get("XAI_API_KEY", "").strip()
    if not key:
        raise RadarError("XAI_API_KEY is not set. Export it, or pass --dry-run to skip Grok.")
    return GrokExtractor(key, model=model, temperature=temperature, retries=retries)


def _emit(args: argparse.Namespace, report: ScanReport) -> None:
    if args.out == "-":
        render_table(report, console=Console(file=sys.stderr))
        sys.stdout.write(report.model_dump_json(indent=2) + "\n")
    else:
        render_table(report)
        if args.out:
            write_json(report, Path(args.out))
    if args.csv:
        write_csv(report, Path(args.csv))
    if args.markdown:
        write_markdown(report, Path(args.markdown))
    if args.jev:
        write_jev(report, Path(args.jev))
