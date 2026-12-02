#!/usr/bin/env python3
"""Generate a privacy-safe, festive TODO digest from repository text files.

The scanner never executes repository code. It reads only allow-listed text
files, excludes generated/local content, redacts credential-shaped values,
and emits Markdown plus machine-readable JSON.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TEXT_SUFFIXES = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".rb",
    ".php",
    ".cs",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".swift",
    ".sh",
    ".bash",
    ".ps1",
    ".sql",
    ".html",
    ".css",
    ".scss",
    ".md",
    ".mdx",
    ".txt",
    ".rst",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".json",
    ".xml",
    ".graphql",
    ".proto",
}
EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "target",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".agent-memory",
    ".factory",
    "coverage",
    "htmlcov",
    "reports",
}
TODO_RE = re.compile(
    r"\b(?P<kind>TODO|FIXME|HACK|XXX)\b(?:\s*\((?P<owner>[^)]{1,40})\))?"
    r"\s*:?\s*(?P<text>[^\r\n]+)",
    re.IGNORECASE,
)
SECRET_PATTERNS = [
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:sk|rk)-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:password|passwd|api[_-]?key|secret|access[_-]?token)\b"
        r"\s*[:=]\s*[\"']?[A-Za-z0-9_./+\-=]{12,}[\"']?"
    ),
]
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 5_000
MAX_ITEMS = 200
MAX_TEXT_CHARS = 240


@dataclass(frozen=True)
class Todo:
    path: str
    line: int
    kind: str
    owner: str | None
    text: str


def redact(value: str) -> str:
    """Remove credential-shaped values before anything reaches a report."""
    cleaned = value
    for pattern in SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


def safe_text(value: str) -> str:
    """Collapse a source line into short, single-line, redacted report text."""
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"(?i)\b(api[_-]?key|secret|password|token)\b", "[REDACTED-KEY]", value)
    value = re.sub(r"(?<=\[REDACTED-KEY\]=)[^\s|`]+", "[REDACTED]", value)
    value = redact(value)
    value = value.replace("|", "\\|").replace("`", "'")
    if len(value) > MAX_TEXT_CHARS:
        value = value[: MAX_TEXT_CHARS - 3].rstrip() + "..."
    return value


def run_git(root: Path, *args: str) -> str:
    """Run a read-only Git query without a shell."""
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    return result.stdout.strip()


def git_event(root: Path, event_path: str | None) -> dict[str, object]:
    """Extract only allow-listed PR metadata from GitHub's event payload."""
    if not event_path:
        return {}
    try:
        payload = json.loads(Path(event_path).read_text(encoding="utf-8"))
        pr = payload.get("pull_request", {})
        repo = payload.get("repository", {})
        number = payload.get("number")
        if not number and isinstance(payload.get("pull_request"), dict):
            number = payload.get("pull_request", {}).get("number")
        if not isinstance(pr, dict):
            return {}
        result: dict[str, object] = {}
        if isinstance(number, int):
            result["number"] = number
        title = pr.get("title")
        if isinstance(title, str):
            result["title"] = safe_text(title)
        url = pr.get("html_url")
        if isinstance(url, str) and url.startswith("https://github.com/"):
            result["url"] = url
        full_name = repo.get("full_name")
        if isinstance(full_name, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", full_name):
            result["repository"] = full_name
        return result
    except (OSError, ValueError, TypeError):
        return {}


def scan(root: Path, extra_excludes: list[str]) -> tuple[list[Todo], list[str]]:
    """Scan tracked text files, staying inside the repository and size limits."""
    todos: list[Todo] = []
    warnings: list[str] = []
    try:
        files = run_git(root, "ls-files", "-z").split("\0")
    except (OSError, subprocess.SubprocessError) as exc:
        return [], [f"Could not list tracked files: {type(exc).__name__}"]
    root_resolved = root.resolve()
    scanned = 0
    for rel in files:
        if not rel or scanned >= MAX_FILES:
            continue
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            warnings.append(f"Skipped unsafe tracked path: {safe_text(rel)}")
            continue
        if any(part in EXCLUDED_DIRS for part in rel_path.parts):
            continue
        if any(fnmatch.fnmatch(rel, pattern) for pattern in extra_excludes):
            continue
        if rel_path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        path = root / rel_path
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(root_resolved):
                warnings.append(f"Skipped path outside repository: {safe_text(rel)}")
                continue
            if path.is_symlink():
                warnings.append(f"Skipped symlink: {safe_text(rel)}")
                continue
            if resolved.stat().st_size > MAX_FILE_BYTES:
                warnings.append(f"Skipped large file: {safe_text(rel)}")
                continue
            text = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            warnings.append(f"Skipped unreadable/non-UTF-8 file: {safe_text(rel)}")
            continue
        scanned += 1
        for line_number, line in enumerate(text.splitlines(), start=1):
            match = TODO_RE.search(line)
            if match:
                todos.append(
                    Todo(
                        path=rel.replace("\\", "/"),
                        line=line_number,
                        kind=match.group("kind").upper(),
                        owner=safe_text(match.group("owner")) if match.group("owner") else None,
                        text=safe_text(match.group("text")),
                    )
                )
                if len(todos) >= MAX_ITEMS:
                    warnings.append(f"Item cap reached ({MAX_ITEMS}); report is a sample.")
                    return todos, warnings
    return todos, warnings


def classify(todo: Todo) -> tuple[str, str]:
    """Return a playful list and a practical priority, without judging people."""
    text = f"{todo.text} {todo.owner or ''}".lower()
    if any(
        word in text for word in ("security", "secret", "credential", "cve", "auth", "redacted")
    ):
        return "Naughty", "High"
    if any(word in text for word in ("bug", "broken", "crash", "fail", "leak")):
        return "Naughty", "High"
    if todo.owner:
        return "Nice", "Medium"
    return "Nice", "Low"


def is_git_repository(root: Path) -> bool:
    """Check Git metadata without letting command failures escape."""
    try:
        return run_git(root, "rev-parse", "--is-inside-work-tree") == "true"
    except (OSError, subprocess.SubprocessError):
        return False


def atomic_write(path: Path, content: str) -> None:
    """Write through a temporary file so readers never see a partial report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def render(todos: list[Todo], event: dict[str, object], warnings: list[str]) -> tuple[str, str]:
    """Render public Markdown and JSON reports from the same safe model."""
    rows = []
    for todo in todos:
        list_name, priority = classify(todo)
        rows.append(
            {
                "list": list_name,
                "priority": priority,
                "path": todo.path,
                "line": todo.line,
                "kind": todo.kind,
                "owner": todo.owner,
                "text": todo.text,
            }
        )
    rows.sort(
        key=lambda row: (
            row["list"],
            -{"High": 3, "Medium": 2, "Low": 1}[row["priority"]],
            row["path"],
            row["line"],
        )
    )
    nice = sum(row["list"] == "Nice" for row in rows)
    naughty = len(rows) - nice
    generated = datetime.now(UTC).isoformat(timespec="seconds")
    report = {
        "schema_version": 1,
        "event": "Guildmas Holiday TODO Sweep",
        "generated_at": generated,
        "trigger": event,
        "summary": {"total": len(rows), "nice": nice, "naughty": naughty},
        "items": rows,
        "warnings": warnings,
        "privacy": {
            "source_contents_published": False,
            "redaction": "credential-shaped values replaced with [REDACTED]",
            "scan_limit": MAX_ITEMS,
        },
    }
    title = str(event.get("title") or "Repository-wide sweep")
    lines = [
        "# Guildmas Holiday TODO Sweep",
        "",
        f"Generated: `{generated}`",
        "",
        "A festive, privacy-safe inventory of tracked TODO, FIXME, HACK, and XXX comments.",
        "Only short redacted excerpts and file/line links are published; full source lines are never included.",
        "",
        "## Trigger",
        "",
    ]
    if event.get("url"):
        lines.append(f"- Pull request: [{title}]({event['url']})")
    elif event:
        lines.append(f"- Event: {title}")
    else:
        lines.append("- Manual/local run (no GitHub event payload)")
    if event.get("repository"):
        lines.append(f"- Repository: `{event['repository']}`")
    lines.extend(
        [
            "",
            "## Gift count",
            "",
            f"- Nice: **{nice}**",
            f"- Naughty: **{naughty}**",
            f"- Total sampled: **{len(rows)}**",
            "",
            "## Naughty list",
            "",
        ]
    )
    naughty_rows = [row for row in rows if row["list"] == "Naughty"]
    lines.extend(
        _table(naughty_rows)
        if naughty_rows
        else ["Nothing naughty found. The repositories behave like well-wrapped gifts."]
    )
    lines.extend(["", "## Nice list", ""])
    lines.extend(
        _table([row for row in rows if row["list"] == "Nice"])
        or ["No owner-tagged or routine TODOs found."]
    )
    if warnings:
        lines.extend(["", "## Scan notes", ""])
        lines.extend(f"- {warning}" for warning in warnings)
    lines.extend(
        [
            "",
            "## Rules",
            "",
            "- Naughty: security, credential, authentication, or failure-risk TODOs.",
            "- Nice: owner-tagged work and routine maintenance TODOs.",
            "- Generated files, virtual environments, local memory, and dependencies are excluded.",
            "- This report is a playful inventory, not a judgment of contributors.",
            "",
        ]
    )
    return "\n".join(lines), json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def _table(rows: list[dict[str, object]]) -> list[str]:
    if not rows:
        return []
    result = [
        "| Priority | Kind | Location | Owner | Gift note |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        location = f"{row['path']}:{row['line']}"
        result.append(
            f"| {row['priority']} | {row['kind']} | `{location}` | "
            f"{row['owner'] or 'Unassigned'} | {row['text']} |"
        )
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Repository root")
    parser.add_argument("--output-dir", type=Path, default=Path("reports"), help="Report directory")
    parser.add_argument(
        "--event-path", default=os.environ.get("GITHUB_EVENT_PATH"), help="GitHub event JSON"
    )
    parser.add_argument("--exclude", action="append", default=[], help="Additional glob to exclude")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = args.root.resolve()
    if not is_git_repository(root):
        print("error: --root must be a Git repository", file=sys.stderr)
        return 2
    todos, warnings = scan(root, args.exclude)
    event = git_event(root, args.event_path)
    markdown, json_report = render(todos, event, warnings)
    atomic_write(args.output_dir / "guildmas-todo-digest.md", markdown)
    atomic_write(args.output_dir / "guildmas-todo-digest.json", json_report)
    print(f"Scanned tracked text files; wrote {len(todos)} items to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
