# X Job Radar

[![CI](https://github.com/Raviteja-1851/x-job-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/Raviteja-1851/x-job-radar/actions/workflows/ci.yml)

Hiring posts show up on X before they show up on job boards. A founder writes "we're hiring an AI engineer." A manager writes "my team is hiring ML engineers." Those posts are leads, and they are messy: celebrations, giveaways, reposts, and real openings all use the same words.

X Job Radar searches recent posts, drops the obvious noise with a cheap heuristic, asks Grok to classify what remains, and writes a ranked feed. The feed maps onto the posting shape already read by the [Jev job router](https://github.com/Raviteja-1851/jev-job-router), which is the gate in the [agentic apply orchestrator](https://github.com/Raviteja-1851/agentic-apply-orchestrator).

Designed and built by [Raviteja Bejawada](https://github.com/Raviteja-1851).

## What a scan does

1. Pull posts from the X API v2 recent search endpoint, or from a bundled corpus of fictional posts.
2. Drop retweets, celebrations ("I joined"), giveaways, excluded keywords, and posts that are not hiring for a target role. This step does not call a model.
3. Send the kept posts, highest engagement first, to Grok. The request asks for a strict JSON object. Pydantic validates it. A bad response is retried.
4. Drop posts that are not genuine openings, then collapse duplicates that share an apply link or the same company and title.
5. Score what remains against the candidate profile in the config. The score is local and deterministic. Grok extracts; it does not rank.
6. Print a table and write JSON, CSV, Markdown, and an optional Jev document.

## Architecture

```mermaid
flowchart TD
  cfg["config.yaml<br/>queries, roles, profile"]
  src{"Post source"}
  xapi["X API v2 recent search<br/>bearer token, backoff on 429"]
  fix["Fixture corpus<br/>fictional posts, no network"]
  pre["Heuristic prefilter"]
  cap["Cap by engagement"]
  grok["Grok chat completions<br/>api.x.ai/v1, JSON schema"]
  val["Pydantic validation and retries"]
  open["Drop non-openings"]
  dedupe["Dedupe by apply URL<br/>or company + title"]
  score["Deterministic fit score"]
  out["Table, JSON, CSV, Markdown"]
  jev["Jev posting adapter"]
  gate["jev-job-router<br/>job_gate.py"]

  cfg --> src
  src -->|X_BEARER_TOKEN| xapi
  src -->|--source fixtures| fix
  xapi --> pre
  fix --> pre
  pre --> cap
  cap --> grok
  grok --> val
  val --> open
  open --> dedupe
  dedupe --> score
  score --> out
  out --> jev
  jev --> gate
```

`--dry-run` swaps the Grok box for labels shipped next to the fixture posts. The rest of the pipeline stays the same, so the offline demo and the tests exercise dedupe, scoring, and the Jev mapping.

## Design decisions

**Prefilter, then the model.** Most posts that match a broad hiring query are not openings. A regex pass removes them before any token is spent. The posts that survive are ordered by engagement, and `grok.max_posts` caps how many are sent.

**Schema-validated extraction.** Grok is asked for one JSON object with a fixed schema (`response_format: json_schema`, falling back to `json_object` if a model rejects the strict form). Pydantic rejects extra keys, blank strings, and apply links that are not `http(s)`. A validation failure is sent back as feedback and retried. The run log records request count, prompt tokens, completion tokens, and a cost estimated from rates you set in the config. The API does not return a dollar amount, and the sample rates are placeholders.

**Dedupe before ranking.** The same role is reposted. The key is the apply URL when one exists, otherwise the normalized company and title. The copy with the higher extraction confidence is kept.

**The fit score is a rank, not a gate.** Staff roles, non-US roles, and "no sponsorship" posts stay in the list with a low score. Hard skips live in the Jev router, so there is one policy for "should this be applied to" and this project only decides "is this worth handing to that gate, and in what order."

**The Jev adapter is a field mapping, not a second model.** `job_gate.normalize_job` already accepts `id`, `url`, `title`, `company`, `location`, `description`, `yearsOfExperienceMin`, `seniorityLevel`, and `workplaceType`. The adapter fills those from the extraction and puts the original post text in `description`. A short post often comes back `UNSURE` from the gate (`thin_desc`). That is the gate treating a tweet as a lead rather than a full requisition.

**Fixtures are fictional.** Companies, handles, and links in `src/x_job_radar/data/fixtures.json` are made up. Apply links use `example.com`. Nothing in the repo is a real opening, a bearer token, or a résumé. The sample candidate profile is a set of weights labeled `example-profile`.

## Demo

The demo does not call X or xAI. Every row below is fake.

```bash
xjr scan --source fixtures --dry-run --since 24h --top 20 \
  --out results.json --csv results.csv --markdown digest.md --jev jev-postings.json
```

Twelve posts fall inside 24 hours. The prefilter drops four: an "I joined" announcement, a GPU giveaway, a C2C contract (`excluded_keywords`), and a cafe hiring baristas. Grok's stand-in rejects one vague "DM me" post. One Lumenforge repost shares an apply link with the original and is collapsed. Six openings remain.

```
 #   Score   Company               Role                               Sen      Location                US    Yrs   Visa         Link
 1    89.8   Lumenforge Labs       AI Engineer                        mid      Remote (US)             yes     3   sponsors     lumenforge-ai-engineer
 2    87.4   Sableloom             Applied AI Engineer                mid      Remote, United States   yes     2   sponsors     sableloom-applied-ai
 3    49.6   Northwind Circuits    ML Engineer                        mid      New York, NY            yes     2   no sponsor   northwind-ml
 4    49.5   Paperlane Analytics   Senior Machine Learning Engineer   senior   Seattle, WA             yes     4   US persons   paperlane-senior-ml
 5     3.4   Vellumark Health      ML Engineer                        mid      Berlin, Germany         no      3   no sponsor   vellumark-berlin
 6     0.0   Apex Orbit            Staff AI Engineer                  staff    Austin, TX              yes     8   no sponsor   apex-staff

Fictional posts for the offline demo. Not real people, companies, or openings.
Fetched 12 · dropped 4 · extracted 8 · not openings 1 · deduped 1 · showing 6 of 6
Grok fixture-labels: 0 requests, 0 prompt tokens, 0 completion tokens, est. $0.0000
```

Lumenforge leads because the title matches, the role is remote in the US, the minimum is 3 years, and the post says they sponsor visas. Northwind is a real-shaped opening in New York and still ranks lower: the sample profile has `needs_sponsorship: true`, and that post says no. Vellumark is in Berlin. Apex is staff and asks for 8 years, so the score floors at 0 and the row is still available for the gate to skip on its own rules. A seventh fictional opening, Datafield Robotics, is three days old and appears when you pass `--since 7d`.

The top of `results.json`:

```json
{
  "rank": 1,
  "fit_score": 89.8,
  "company": "Lumenforge Labs",
  "role_title": "AI Engineer",
  "seniority": "mid",
  "location": "Remote (US)",
  "remote": true,
  "is_us": true,
  "required_years": 3.0,
  "visa_sponsorship": "sponsors",
  "apply_link": "https://example.com/jobs/lumenforge-ai-engineer",
  "contact_handle": "lumenforge_demo",
  "post_url": "https://x.com/lumenforge_demo/status/fixture-1001"
}
```

The same row in `jev-postings.json`, which `job_gate.py` loads from the `postings` array:

```json
{
  "id": "x-fixture-1001",
  "url": "https://example.com/jobs/lumenforge-ai-engineer",
  "title": "AI Engineer",
  "company": "Lumenforge Labs",
  "location": "Remote (US)",
  "description": "We're hiring an AI Engineer at Lumenforge Labs to build agents, RAG, and automation in Python. Remote (US). 3+ years. We sponsor visas. Apply: https://example.com/jobs/lumenforge-ai-engineer",
  "yearsOfExperienceMin": 3,
  "seniorityLevel": "mid",
  "workplaceType": "remote",
  "source": "x",
  "postUrl": "https://x.com/lumenforge_demo/status/fixture-1001",
  "visaSponsorship": "sponsors",
  "fitScore": 89.8
}
```

Hand that file to the router from a checkout of jev-job-router:

```bash
python job_gate.py /path/to/jev-postings.json --top 10
```

## Quickstart

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp config.example.yaml config.yaml
cp .env.example .env
```

Offline demo, no keys:

```bash
xjr scan --source fixtures --dry-run --since 24h --top 20 --out results.json
```

Live scan. Recent search needs a bearer token from the X developer portal. The basic tier covers about the last 7 days, and this client clamps older `--since` values to that window. Grok uses an xAI key and the OpenAI-compatible chat completions API at `https://api.x.ai/v1`.

```bash
export X_BEARER_TOKEN=...
export XAI_API_KEY=...
xjr scan \
  --query '("we'\''re hiring" OR "my team is hiring") ("AI engineer" OR "ML engineer") -is:retweet lang:en' \
  --since 24h \
  --top 20 \
  --out results.json \
  --csv results.csv \
  --markdown digest.md \
  --jev jev-postings.json
```

`--out -` writes JSON to stdout and the table to stderr, so the report can be piped. Repeat `--query` to run several searches; the posts are merged by id. Omit `--query` to use the queries in the config file.

| Flag | Meaning |
| --- | --- |
| `--since 24h` | `24h`, `7d`, or an ISO-8601 timestamp |
| `--top 20` | How many ranked openings to keep |
| `--source x\|fixtures` | Live recent search, or the fictional corpus |
| `--dry-run` | Skip Grok and use bundled labels. Pair with `--source fixtures` for a fully offline run |
| `--model` | Override `grok.model` (or set `XAI_MODEL`) |
| `--max-posts` | Cap posts sent to Grok, highest engagement first |
| `--max-results` | Cap posts fetched across queries |
| `--config` | YAML file. Defaults to `config.yaml`, then `config.example.yaml` |

Keys are read from the environment or a local `.env`. The process does not override variables you already exported, and it does not print them. `config.yaml` and `.env` are gitignored.

## Config

`config.example.yaml` holds the search queries, target roles, excluded keywords, Grok model, token-price estimates, and the sample profile. Copy it and edit the copy. A typo in a field name is an error, on purpose.

The profile knobs that move the score are `target_roles` (top level), `skills`, `prefer_us`, `prefer_remote`, `needs_sponsorship`, `acceptable_seniority`, `blocked_seniority`, and `max_required_years`. Reasons for each score are stored on the row, so a 49.6 is explainable without rerunning the model.

Set `pricing.input_usd_per_million` and `pricing.output_usd_per_million` to the current xAI list price for the model you use. The log line at the end of a scan is computed from those rates.

## Layout

```
src/x_job_radar/
  cli.py            xjr scan
  config.py         YAML profile, queries, since parsing
  pipeline.py       fetch, prefilter, extract, dedupe, score
  prefilter.py      hiring-intent heuristic
  extract.py        Grok client and fixture labels
  dedupe.py         apply-link and company/title keys
  score.py          local fit score
  jev.py            posting document for job_gate.py
  output.py         table, JSON, CSV, Markdown
  sources/x_api.py  X API v2 recent search
  sources/fixtures.py
  data/fixtures.json
tests/              both APIs are mocked; sockets are blocked
.github/workflows/ci.yml
```

## Development

CI runs ruff and pytest on Python 3.12. Tests mock the X recent-search API and the xAI chat-completions API, including 429 backoff, 5xx retries, schema fallback, and validation retries. No test opens a socket.

```bash
ruff check .
ruff format --check .
pytest
```

## Roadmap

- **Grok Live Search** as a second source, so a scan can run on an xAI key when an X bearer token is unavailable.
- **Scheduling.** A seen-id store and a cron or GitHub Action entry that scans on an interval and writes only new rows.
- **Alerts.** Email or Slack when a new post clears a score threshold, with the same reasons the table already prints.
- Author-graph expansion: start from accounts that posted a real opening and watch their next posts.
- A feedback file of Jev verdicts that can retune the local weights without another extraction pass.

## License

MIT. Copyright (c) 2026 Raviteja Bejawada.
