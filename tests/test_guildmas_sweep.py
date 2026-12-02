from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts.guildmas_sweep import main, render, scan


def init_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)


def commit_file(path: Path, name: str, content: str) -> None:
    target = path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", name], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=path, check=True)


def test_scan_classifies_and_redacts(tmp_path: Path) -> None:
    init_repo(tmp_path)
    commit_file(
        tmp_path,
        "src/demo.py",
        "# TODO(owner): wrap gift\n# FIXME: rotate api_key=abcdefghijklmnopqrstuvwxyz\n",
    )
    todos, warnings = scan(tmp_path, [])
    assert warnings == []
    assert len(todos) == 2
    markdown, raw = render(todos, {}, warnings)
    report = json.loads(raw)
    assert report["summary"] == {"total": 2, "nice": 1, "naughty": 1}
    assert "[REDACTED" in markdown
    assert "abcdefghijklmnopqrstuvwxyz" not in markdown
    assert "abcdefghijklmnopqrstuvwxyz" not in raw


def test_generated_and_untracked_files_are_excluded(tmp_path: Path) -> None:
    init_repo(tmp_path)
    commit_file(tmp_path, "src/demo.py", "# TODO: tracked\n")
    commit_file(tmp_path, "reports/old.md", "# TODO: generated\n")
    (tmp_path / "scratch.py").write_text("# TODO: untracked\n", encoding="utf-8")
    todos, _ = scan(tmp_path, [])
    assert [todo.path for todo in todos] == ["src/demo.py"]


def test_extra_excludes(tmp_path: Path) -> None:
    init_repo(tmp_path)
    commit_file(tmp_path, "docs/private.md", "# TODO: excluded\n")
    commit_file(tmp_path, "docs/public.md", "# TODO: included\n")
    todos, _ = scan(tmp_path, ["docs/private.md"])
    assert [todo.path for todo in todos] == ["docs/public.md"]


def test_event_metadata_and_escaping(tmp_path: Path) -> None:
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "number": 7,
                "pull_request": {
                    "title": "Gift | wrapper",
                    "html_url": "https://github.com/example/repo/pull/7",
                },
                "repository": {"full_name": "example/repo"},
            }
        ),
        encoding="utf-8",
    )
    init_repo(tmp_path)
    commit_file(tmp_path, "README.md", "# TODO: document gift\n")
    output = tmp_path / "reports"
    assert (
        main(["--root", str(tmp_path), "--output-dir", str(output), "--event-path", str(event)])
        == 0
    )
    markdown = (output / "guildmas-todo-digest.md").read_text(encoding="utf-8")
    assert "https://github.com/example/repo/pull/7" in markdown
    assert "Gift \\| wrapper" in markdown


def test_report_generation_is_atomic(tmp_path: Path) -> None:
    init_repo(tmp_path)
    commit_file(tmp_path, "README.md", "# TODO: gift\n")
    output = tmp_path / "reports"
    main(["--root", str(tmp_path), "--output-dir", str(output)])
    first = (output / "guildmas-todo-digest.md").read_bytes()
    main(["--root", str(tmp_path), "--output-dir", str(output)])
    assert (output / "guildmas-todo-digest.md").read_bytes().startswith(b"# Guildmas")
    assert not list(output.glob("*.tmp"))
    assert len(first) > 0


def test_unsafe_or_non_text_tracked_path_is_skipped(tmp_path: Path) -> None:
    init_repo(tmp_path)
    commit_file(tmp_path, "asset.bin", "TODO: binary\n")
    todos, _ = scan(tmp_path, [])
    assert todos == []
