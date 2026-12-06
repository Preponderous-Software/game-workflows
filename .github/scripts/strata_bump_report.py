#!/usr/bin/env python3
"""Report on the Strata bump pull requests across the games that call strata-bump.yml.

For each game: the `strata-bump/*` pull requests that are open, or were merged or closed in the
last few days, their head commit's check runs and commit statuses (a bump PR is opened with
GITHUB_TOKEN, so its checks come from workflow_dispatch runs and show only on the head commit:
the PR's own status rollup is empty), and the conclusion of the game's latest Strata bump run.
The result is one Markdown table, written to stdout and appended to $GITHUB_STEP_SUMMARY.

The pure part (selecting PRs, summing checks, rendering) takes plain dicts; `gh api` is the only
I/O. A PR is stuck when it has been open for more than six hours with nothing failing or pending
and no auto-merge set (it waits on a person). Exit status 1 when a listed PR has a failing check or
is stuck, or a game's latest bump run failed (with
--fail-on-red), so a scheduled run shows red and GitHub's failed-run e-mail goes out.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, List, Optional

BRANCH_PREFIX = "strata-bump/"
FAILED = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}
QUIET = {"success", "skipped", "neutral"}
STUCK_HOURS = 6


def parse_time(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def is_stuck(pr: dict, checks: dict, now: datetime, hours: int = STUCK_HOURS) -> bool:
    """Open for more than `hours`, nothing failing or pending, and no auto-merge set: it waits on a person."""
    created = parse_time(pr.get("created_at"))
    return (pr.get("state") == "open" and not pr.get("merged_at") and created is not None
            and now - created > timedelta(hours=hours) and not checks["fail"] and not checks["pending"]
            and not pr.get("auto_merge"))


def pr_state(pr: dict) -> str:
    if pr.get("merged_at"):
        return "merged"
    return "open" if pr.get("state") == "open" else "closed"


def select_prs(pulls: Iterable[dict], now: datetime, days: int) -> List[dict]:
    """Bump PRs that are open, or were merged or closed within `days` of `now`; newest first."""
    since = now - timedelta(days=days)
    keep = []
    for pr in pulls:
        if not pr.get("head", {}).get("ref", "").startswith(BRANCH_PREFIX):
            continue
        ended = parse_time(pr.get("merged_at") or pr.get("closed_at"))
        if pr.get("state") == "open" or (ended and ended >= since):
            keep.append(pr)
    return sorted(keep, key=lambda p: p.get("created_at") or "", reverse=True)


def latest_per_name(runs: Iterable[dict]) -> List[dict]:
    """A re-run leaves the old check run on the commit: keep the newest run of each name."""
    newest = {}
    for run in runs:
        name = run["name"]
        if name not in newest or (run.get("id") or 0) > (newest[name].get("id") or 0):
            newest[name] = run
    return list(newest.values())


def summarize_checks(runs: Iterable[dict], statuses: Iterable[dict]) -> dict:
    """Counts of passed / failed / pending checks and the first one (by finish time) to fail."""
    rows = []  # (finished, name, outcome)
    for run in latest_per_name(runs):
        if run.get("status") != "completed":
            outcome = "pending"
        elif run.get("conclusion") in QUIET:
            outcome = "pass"
        else:
            outcome = "fail"
        rows.append((run.get("completed_at") or "", run["name"], outcome))
    for status in statuses:
        state = status.get("state")
        outcome = {"success": "pass", "pending": "pending"}.get(state, "fail")
        rows.append((status.get("updated_at") or "", status["context"], outcome))
    failed = sorted((r for r in rows if r[2] == "fail"), key=lambda r: (r[0], r[1]))
    return {
        "pass": sum(r[2] == "pass" for r in rows),
        "fail": len(failed),
        "pending": sum(r[2] == "pending" for r in rows),
        "first_fail": failed[0][1] if failed else "",
    }


def checks_cell(summary: dict) -> str:
    if not (summary["pass"] or summary["fail"] or summary["pending"]):
        return "none"
    parts = [f"{summary['pass']} pass"]
    if summary["fail"]:
        parts.append(f"**{summary['fail']} fail**")
    if summary["pending"]:
        parts.append(f"{summary['pending']} pending")
    return ", ".join(parts)


def run_cell(run: Optional[dict]) -> str:
    if not run:
        return "no run"
    result = run.get("conclusion") or run.get("status") or "?"
    if result in FAILED:
        result = f"**{result}**"
    return f"[{result}]({run.get('html_url', '')})"


def render(rows: List[dict], days: int) -> str:
    out = [
        f"## Strata bump PRs (open, or merged or closed in the last {days} days)",
        "",
        "| Game | Bump run | PR | State | Checks | First failing check |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        pr = row.get("pr")
        if pr is None:
            out.append(f"| {row['game']} | {run_cell(row.get('run'))} | none | | | |")
            continue
        summary = row["checks"]
        first = f"`{summary['first_fail']}`" if summary["first_fail"] else ""
        title = pr.get("title", "").replace("|", "\\|")
        state = pr_state(pr) + (f" (**stuck**: no auto-merge after {STUCK_HOURS} h)" if row.get("stuck") else "")
        out.append(f"| {row['game']} | {run_cell(row.get('run'))} | [#{pr['number']} {title}]({pr['html_url']}) "
                   f"| {state} | {checks_cell(summary)} | {first} |")
    return "\n".join(out) + "\n"


def is_red(rows: List[dict]) -> bool:
    for row in rows:
        if (row.get("run") or {}).get("conclusion") in FAILED:
            return True
        if row.get("pr") is not None and (row["checks"]["fail"] or row.get("stuck")):
            return True
    return False


def build_rows(owner: str, games: List[str], now: datetime, days: int,
               api: Callable[[str], object]) -> List[dict]:
    rows = []
    for game in games:
        repo = f"{owner}/{game}"
        # None (404) until the game's strata-bump.yml caller is on its default branch.
        runs = (api(f"repos/{repo}/actions/workflows/strata-bump.yml/runs?per_page=1") or {}).get("workflow_runs", [])
        last_run = runs[0] if runs else None
        pulls = api(f"repos/{repo}/pulls?state=all&sort=created&direction=desc&per_page=30") or []
        prs = select_prs(pulls, now, days)
        if not prs:
            rows.append({"game": game, "run": last_run, "pr": None})
        for pr in prs:
            sha = pr["head"]["sha"]
            check_runs = api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100").get("check_runs", [])
            statuses = api(f"repos/{repo}/commits/{sha}/status").get("statuses", [])
            checks = summarize_checks(check_runs, statuses)
            rows.append({"game": game, "run": last_run, "pr": pr, "checks": checks,
                         "stuck": is_stuck(pr, checks, now)})
    return rows


def gh_api(path: str) -> object:
    """GET a GitHub API path; None when it is not found (404)."""
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if done.returncode != 0:
        if "HTTP 404" in done.stderr:
            return None
        raise RuntimeError(f"gh api {path}: {done.stderr.strip()}")
    return json.loads(done.stdout)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--owner", default="Preponderous-Software")
    parser.add_argument("--games", required=True, help="space-separated repository names")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--fail-on-red", action="store_true")
    args = parser.parse_args(argv)
    rows = build_rows(args.owner, args.games.split(), datetime.now(timezone.utc), args.days, gh_api)
    table = render(rows, args.days)
    print(table)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(table)
    for row in rows:
        if row.get("pr") is not None and row["checks"]["fail"]:
            print(f"::warning::{row['game']} #{row['pr']['number']}: "
                  f"{row['checks']['fail']} failing check(s), first: {row['checks']['first_fail']}")
        if row.get("stuck"):
            print(f"::warning::{row['game']} #{row['pr']['number']}: open with green checks and no auto-merge")
        if (row.get("run") or {}).get("conclusion") in FAILED:
            print(f"::warning::{row['game']}: the latest Strata bump run ended {row['run']['conclusion']}")
    return 1 if args.fail_on_red and is_red(rows) else 0


if __name__ == "__main__":
    sys.exit(main())
