#!/usr/bin/env python3
"""Publish a scanned digest as a static HTML showcase using only the stdlib."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ALLOWED_EVENTS = {"pull_request", "workflow_dispatch"}
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.DOTALL)


def load_json(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected an object in {path}")
    return value


def render_page(report: dict[str, object], run: dict[str, object]) -> str:
    summary = report.get("summary", {})
    if not isinstance(summary, dict):
        summary = {}
    total = int(summary.get("total", 0))
    nice = int(summary.get("nice", 0))
    naughty = int(summary.get("naughty", 0))
    generated = html.escape(str(report.get("generated_at", datetime.now(UTC).isoformat())))
    trigger = report.get("trigger", {})
    if not isinstance(trigger, dict):
        trigger = {}
    event_url = trigger.get("url")
    event_title = html.escape(str(trigger.get("title", "Repository TODO sweep")))
    run_url = run.get("html_url")
    run_id = html.escape(str(run.get("id", "")))
    run_link = (
        f'<a href="{html.escape(str(run_url), quote=True)}">GitHub Actions run {run_id}</a>'
        if isinstance(run_url, str) and run_url.startswith("https://github.com/")
        else "GitHub Actions run"
    )
    event_link = (
        f'<a href="{html.escape(str(event_url), quote=True)}">{event_title}</a>'
        if isinstance(event_url, str) and event_url.startswith("https://github.com/")
        else event_title
    )
    items = report.get("items", [])
    if not isinstance(items, list):
        items = []
    cards: list[str] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        list_name = "Naughty" if raw.get("list") == "Naughty" else "Nice"
        location = html.escape(f"{raw.get('path', '')}:{raw.get('line', '')}")
        note = html.escape(str(raw.get("text", "")))
        owner = html.escape(str(raw.get("owner") or "Unassigned"))
        priority = html.escape(str(raw.get("priority", "Low")))
        kind = html.escape(str(raw.get("kind", "TODO")))
        cards.append(
            f'<article class="gift {list_name.lower()}">'
            f'<span class="label">{list_name}</span>'
            f"<h3>{note}</h3>"
            f'<p class="meta">{kind} · {priority} priority · {owner}</p>'
            f"<code>{location}</code>"
            f"</article>"
        )
    warnings = report.get("warnings", [])
    if not isinstance(warnings, list):
        warnings = []
    warning_html = "".join(f"<li>{html.escape(str(item))}</li>" for item in warnings)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Guildmas TODO Digest</title>
<style>
:root {{ color-scheme: dark; font-family: Inter, ui-sans-serif, system-ui, sans-serif; }}
body {{ margin: 0; background: #101b19; color: #edf7f1; }}
main {{ width: min(1000px, 92vw); margin: 0 auto; padding: 64px 0; }}
header {{ display: grid; gap: 12px; }}
h1 {{ font-size: clamp(2.2rem, 6vw, 4.5rem); margin: 0; }}
h2 {{ margin-top: 48px; }}
a {{ color: #8ce6bd; }}
.eyebrow {{ color: #e8ba72; text-transform: uppercase; letter-spacing: .15em; font-weight: 700; }}
.stats {{ display: flex; flex-wrap: wrap; gap: 12px; margin: 24px 0; }}
.stat {{ border: 1px solid #35544a; border-radius: 16px; padding: 16px 24px; }}
.stat strong {{ display: block; font-size: 2rem; }}
.gifts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 16px; }}
.gift {{ background: #182a25; border: 1px solid #35544a; border-radius: 18px; padding: 20px; }}
.gift.naughty {{ border-color: #a95f53; }}
.label {{ display: inline-block; border-radius: 999px; padding: 4px 10px; font-size: .8rem; font-weight: 700; }}
.naughty .label {{ background: #68362f; }}
.nice .label {{ background: #245740; }}
h3 {{ line-height: 1.35; overflow-wrap: anywhere; }}
.meta, code {{ color: #b7cdc2; }}
code {{ overflow-wrap: anywhere; }}
footer {{ margin-top: 48px; color: #b7cdc2; }}
</style>
</head>
<body>
<main>
<header>
<span class="eyebrow">Guildmas · automated repository gift wrap</span>
<h1>Holiday TODO Digest</h1>
<p>{event_link} · {run_link}</p>
<p>Generated {generated}. Only short, redacted excerpts appear here.</p>
<div class="stats">
<div class="stat"><strong>{nice}</strong>Nice</div>
<div class="stat"><strong>{naughty}</strong>Naughty</div>
<div class="stat"><strong>{total}</strong>Total sampled</div>
</div>
</header>
<section><h2>This year's gifts</h2><div class="gifts">{"".join(cards) or "<p>No TODOs found. A very tidy workshop.</p>"}</div></section>
{f"<section><h2>Scan notes</h2><ul>{warning_html}</ul></section>" if warning_html else ""}
<footer>Generated by the Guildmas Holiday TODO Sweep. Full source lines and credentials are never published.</footer>
</main>
</body>
</html>
"""


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--workflow-run-json", type=Path, required=True)
    args = parser.parse_args()
    report = load_json(args.artifact_dir / "guildmas-todo-digest.json")
    run = load_json(args.workflow_run_json)
    if report.get("schema_version") != 1:
        raise ValueError("Unsupported report schema")
    event_name = run.get("event")
    if event_name not in ALLOWED_EVENTS:
        raise ValueError(f"Unsupported workflow event: {event_name}")
    conclusion = run.get("conclusion")
    if conclusion != "success":
        raise ValueError("Only successful runs may publish")
    html_page = render_page(report, run)
    atomic_write(args.output_dir / "index.html", html_page)
    atomic_write(args.output_dir.parent / "index.html", html_page)
    index_lines = [
        "# Guildmas TODO Digests",
        "",
        f"- [Latest showcase](index.html) · generated `{report.get('generated_at', '')}`",
        "",
    ]
    atomic_write(args.output_dir / "README.md", "\n".join(index_lines))
    print(f"Published {len(report.get('items', []))} gifts to {args.output_dir / 'index.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
