"""Build (and optionally send) the weekly email (topic name and wording: text.yaml).

    govsite-weekly --mode dry-run --out out
    govsite-weekly --week 2026-11-23 --mode draft --example --preview-to you@example.com

The week is Monday to Sunday by snapshot date (default: the last full week before today, UTC). Run from the repo
root: it reads snapshots/, state.json and config/watchlist.json.

--mode dry-run (default) writes out/<week>.md (subject line, then the body), out/<week>.json and
out/<week>-list.md, and touches nothing else. draft saves a checked Buttondown draft; send sends, then writes
posts/govsite/<week>.md and lists/<week>.md for the workflow to commit. A week with nothing new sends nothing.

A send goes ahead only if the daily check (check.yml) succeeded at least once during the week, counted from the
GitHub API with GITHUB_TOKEN. Otherwise a draft is saved (if there's anything to draft) and the run exits 3
(topic_mail.HELD_EXIT), so the run goes red and the notify job opens an issue: an empty week is only "nothing new"
if someone looked.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from urllib.request import Request, urlopen

from topic_mail import HELD_EXIT, posts

from . import certs, digest, registry, week
from .text import TOPIC, t

CHECK_WORKFLOW = "check.yml"


def default_week(today: dt.date) -> dt.date:
    """The Monday of the last full Monday-to-Sunday week before `today`."""
    return today - dt.timedelta(days=today.weekday() + 7)


def daily_runs(start: dt.date, end: dt.date) -> int | None:
    """Successful check.yml runs created in the week (UTC dates), or None when there's no token or repo to ask."""
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return None
    url = (f"https://api.github.com/repos/{repo}/actions/workflows/{CHECK_WORKFLOW}/runs"
           f"?status=success&per_page=1&created={start.isoformat()}..{end.isoformat()}")
    req = Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "govsite-watch"})
    try:
        with urlopen(req, timeout=30) as r:
            return json.loads(r.read())["total_count"]
    except Exception as exc:   # an unanswered question is reported as unknown, which holds a send
        print(f"could not count daily runs: {exc!r}", file=sys.stderr)
        return None


def build(root: Path, start: dt.date, lookup=True, get=None, get_registry=None) -> dict:
    watch = json.loads((root / "config" / "watchlist.json").read_text())
    w = week.build(root, start, watch)
    names = [x.name for x in w.new_domains] + [h.name for h in w.new_hosts]
    found, sources = None, {}   # found None: lookup skipped, so the email says nothing about certificates
    if lookup:
        found, sources = certs.first_certs(names, **({"get": get} if get else {})) if names else ({}, {})
    now = None   # the current registry, only needed when something left the watched organizations
    if lookup and w.dropped_domains:
        now = registry.current(**({"get": get_registry} if get_registry else {}))
    ed = start.isoformat()
    meta = {"topic": TOPIC, "edition": ed, "start": ed, "end": w.end.isoformat(), "quiet": w.quiet,
            "week": asdict(w) | {"start": ed, "end": w.end.isoformat()}, "first_certs": found, "cert_sources": sources,
            "cert_lookup": bool(lookup),
            "now_listed": {x.name: (now or {}).get(x.name) for x in w.dropped_domains} if now is not None else None}
    if w.quiet:
        return {"meta": meta, "week": w, "subject": None, "body": None, "list": None}
    return {"meta": meta, "week": w, "subject": digest.subject(w),
            "body": digest.body(w, found, now, watch, digest.list_url(ed)),
            "list": digest.full_list(w, found, now, watch)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="govsite-weekly")
    ap.add_argument("--week", help="Monday the week starts (default: the last full week)")
    ap.add_argument("--mode", choices=["dry-run", "draft", "send"], default="dry-run")
    ap.add_argument("--out", type=Path, default=Path("out"))
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--offline", action="store_true", help="skip crt.sh and the live registry file (dry runs and drafts)")
    ap.add_argument("--preview-to", action="append", default=[],
                    help="with --mode draft: also email a test copy of the draft to this address (repeatable)")
    ap.add_argument("--example", action="store_true",
                    help="label the draft an example (subject and edition), so it never counts as that week's edition")
    a = ap.parse_args(argv)
    if a.preview_to and a.mode != "draft":
        ap.error("--preview-to needs --mode draft (a test copy of a draft, never a send)")
    today = dt.datetime.now(dt.timezone.utc).date()
    start = dt.date.fromisoformat(a.week) if a.week else default_week(today)
    if start.weekday() != 0:
        ap.error(f"--week {start} is not a Monday")
    end = start + dt.timedelta(days=6)
    if end >= today:
        if a.mode != "dry-run":
            ap.error(f"the week {start} to {end} isn't over yet; only a dry run can preview it")
        print(f"WARNING: the week {start} to {end} isn't over; this preview has only the snapshots so far",
              file=sys.stderr)
    if a.offline and a.mode == "send":
        ap.error("--offline is for dry runs and drafts")

    e = build(a.root, start, lookup=not a.offline)
    runs = daily_runs(start, end)
    e["meta"]["daily_runs_succeeded"] = runs
    a.out.mkdir(parents=True, exist_ok=True)
    stem = a.out / start.isoformat()
    stem.with_suffix(".json").write_text(json.dumps(e["meta"], indent=2, default=str))
    w = e["week"]
    summary = {"edition": start.isoformat(), "quiet": w.quiet, "new_domains": len(w.new_domains),
               "dropped": len(w.dropped_domains), "brief": len(w.brief_added) + len(w.brief_dropped),
               "new_hosts": len(w.new_hosts), "not_checked": len(w.not_checked), "daily_runs_succeeded": runs}
    held = a.mode == "send" and not runs
    if not w.quiet:
        stem.with_suffix(".md").write_text(e["subject"] + "\n\n" + e["body"] + "\n")
        (a.out / f"{start.isoformat()}-list.md").write_text(e["list"])
        summary["file"] = str(stem.with_suffix(".md"))
    print(json.dumps(summary))
    if held:
        print(f"NOT SENDING: no successful daily check counted for {start} to {end} (got {runs!r})", file=sys.stderr)
        a.mode = "draft"
    if not w.quiet and a.mode != "dry-run":
        from topic_mail import send
        subj = (t("example_prefix") if a.example else "") + e["subject"]
        ed = start.isoformat() + ("-example" if a.example else "")
        r = send(TOPIC, subj[:250], e["body"], edition=ed, mode=a.mode, preview_to=a.preview_to or None)
        print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
        if a.mode == "send" and not a.example and posts.was_sent(r):
            p = posts.write_post(a.root, TOPIC, digest.SLUG, start.isoformat(), e["subject"], e["body"])
            lst = a.root / "lists" / f"{start.isoformat()}.md"
            lst.parent.mkdir(parents=True, exist_ok=True)
            if not lst.exists():   # a rerun leaves what readers were sent
                lst.write_text(e["list"])
            print(json.dumps({"post": str(p), "list": str(lst)}))
    if held:
        print("HELD: failing the run so someone looks at the daily check", file=sys.stderr)
        return HELD_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main())
