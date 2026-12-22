# Guildmas Holiday TODO Sweep

A Factory Automation that turns every non-draft pull request into a festive, privacy-safe **naughty-or-nice TODO digest**.

## What it does

- Runs when a pull request is opened, reopened, updated, or marked ready for review.
- Scans tracked text files without executing repository code.
- Finds `TODO`, `FIXME`, `HACK`, and `XXX` comments.
- Classifies security and failure-risk items as **Naughty**, and routine or owner-tagged work as **Nice**.
- Redacts credential-shaped values and publishes only short excerpts with file/line locations.
- Uploads Markdown and JSON artifacts and writes the digest to the GitHub Actions job summary.

## Run locally

```bash
python scripts/guildmas_sweep.py --root . --output-dir reports
python -m pytest
```

Outputs:

- `reports/guildmas-todo-digest.md`
- `reports/guildmas-todo-digest.json`

## Public-release safeguards

This project lives in a separate public repository. It does not import, copy, or publish the `agent-memory` source or its local memory data. Generated reports intentionally exclude full source lines, generated directories, virtual environments, dependencies, local agent memory, and untracked files. Reports replace credential-shaped strings with `[REDACTED]`.

The workflow has read-only repository permissions, does not persist checkout credentials, does not run code from pull request branches, and does not upload debug logs or session transcripts.

## Guildmas submission

**One sentence:** On every pull request, this Factory Automation scans tracked repository TODOs and produces a redacted holiday naughty-or-nice digest with downloadable Markdown and JSON reports.

Proof of a successful run: see the latest successful **Guildmas Holiday TODO Sweep** run in GitHub Actions, or open the repository's **Guildmas TODO Digests** page after the first report is published.

Share with `#Guildmas`, `@FactoryDevs`, and `@factory`.

## GitHub Actions is disabled

As of 2026-12-22, these workflows are disabled to stay within the free Actions tier, with no paid usage:

- `.github/workflows/guildmas-sweep.yml`
- `.github/workflows/publish-digest.yml`

No checks, scheduled jobs, deployments or releases run from them. Run tests and builds locally, and don't wait for CI.
The workflow files are unchanged. To turn them back on:

```sh
gh workflow enable guildmas-sweep.yml -R escaleraalcielo/guildmas-holiday-sweep
gh workflow enable publish-digest.yml -R escaleraalcielo/guildmas-holiday-sweep
```
