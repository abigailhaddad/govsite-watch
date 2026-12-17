"""Where a domain that left the watched organizations is now: CISA's current federal registry file, read when the
email is built.

The snapshots keep only the watched organizations' rows, so a domain moved to another organization looks the same
as one removed from the registry. Of the seven "dropped" domains from Sep 26 to Dec 4, six were still in the
registry under another organization (HHS, OPM, Treasury, .gov Administration) when checked on Dec 5; only one was
gone. This tells them apart. The answer is as of the build, not as of the week's end.
"""
from __future__ import annotations

import csv
import io
from typing import Callable
from urllib.request import Request, urlopen

SOURCE_URL = "https://raw.githubusercontent.com/cisagov/dotgov-data/main/current-federal.csv"
UA = {"User-Agent": "govsite-watch (https://github.com/abigailhaddad/govsite-watch)"}


def _get(url: str) -> bytes:
    with urlopen(Request(url, headers=UA), timeout=60) as r:
        return r.read()


def current(get: Callable[[str], bytes] = _get) -> dict[str, dict] | None:
    """Domain name (lower case) -> row of the current federal registry, or None if it couldn't be read."""
    try:
        text = get(SOURCE_URL).decode("utf-8-sig")
        rows = {r["Domain name"].lower(): r for r in csv.DictReader(io.StringIO(text))}
    except Exception:   # unread is reported as unknown in the email, never as "removed"
        return None
    return rows or None
