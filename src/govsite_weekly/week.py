"""What changed in one Monday-to-Sunday week, from the snapshots the daily check commits.

The daily check (check.yml) writes a dated snapshot only on days something changed:
snapshots/dotgov/dotgov-<date>.csv.gz (listed in manifest.json) and snapshots/ct/ct-<date>.json.gz. So the
state on any day is the latest snapshot on or before it.

Domains (CISA's .gov registry): the set at the end of the week compared with the set just before it started.
New = in the end set, not the start set. Dropped = the other way. A domain added and removed again inside the week
(or dropped and back again) is kept as a "brief" change, so nothing that happened in the week is silently lost.

Hostnames (crt.sh): crt.sh doesn't return the same list for a domain every day, so a hostname drops out of one
day's answer and comes back the next (electionintel.eac.gov did this about ten times from Oct 22 to Dec 4, and the
daily issues listed it as new each time). A hostname is new in a week only when it is in a snapshot dated in the
week and in no snapshot dated before it, back to the first one. Hostnames dropping out are never reported, for the
same reason.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CT_NAME = re.compile(r"^ct-(\d{4}-\d{2}-\d{2})\.json\.gz$")


class NoBaseline(Exception):
    """The week starts on or before the first snapshot, so there is nothing to compare it with."""


@dataclass
class Domain:
    name: str
    org: str
    suborg: str
    first_copy: str = ""      # first snapshot date that has it
    last_copy: str = ""       # last snapshot date that has it (before it was dropped)
    readded: bool = False     # a new domain that an earlier snapshot already had
    brief_until: str = ""     # brief change: the snapshot date it was undone
    missing_from: str = ""    # brief drop: the first snapshot date it was missing from
    gone_by: str = ""         # dropped (or re-added): the first snapshot date without it after last_copy


@dataclass
class Host:
    name: str
    domain: str               # the watched domain it was found under
    org: str
    first_copy: str           # the snapshot date it first appeared


@dataclass
class Week:
    start: dt.date
    end: dt.date
    new_domains: list[Domain] = field(default_factory=list)
    dropped_domains: list[Domain] = field(default_factory=list)
    brief_added: list[Domain] = field(default_factory=list)     # added in the week, gone by its end
    brief_dropped: list[Domain] = field(default_factory=list)   # dropped in the week, back by its end
    new_hosts: list[Host] = field(default_factory=list)
    dotgov_copies: list[str] = field(default_factory=list)      # snapshot dates used (the one before + the week's)
    ct_copies: list[str] = field(default_factory=list)
    first_ct_copy: str = ""
    first_dotgov_copy: str = ""
    not_checked: dict[str, str] = field(default_factory=dict)   # watched domain -> last date crt.sh answered
    watched: int = 0   # how many domains were watched at the end of the week (the base for not_checked)

    @property
    def quiet(self) -> bool:
        return not (self.new_domains or self.dropped_domains or self.brief_added or self.brief_dropped
                    or self.new_hosts)


def _rows(path: Path) -> dict[str, dict]:
    text = gzip.decompress(path.read_bytes()).decode("utf-8")
    return {r["Domain name"].lower(): r for r in csv.DictReader(io.StringIO(text))}


def dotgov_copies(root: Path) -> list[tuple[str, Path]]:
    snaps = root / "snapshots" / "dotgov"
    manifest = json.loads((snaps / "manifest.json").read_text())
    return sorted((e["captured"], snaps / e["file"]) for e in manifest)


def ct_copies(root: Path) -> list[tuple[str, Path]]:
    out = []
    for p in (root / "snapshots" / "ct").iterdir():
        m = CT_NAME.match(p.name)
        if m:
            out.append((m.group(1), p))
    return sorted(out)


def _hosts(path: Path) -> dict[str, set[str]]:
    return {d: set(h) for d, h in json.loads(gzip.decompress(path.read_bytes())).items()}


def build(root: Path, start: dt.date, watch: dict) -> Week:
    """watch: config/watchlist.json (watched_orgs, extra_roots, extra_root_orgs)."""
    end = start + dt.timedelta(days=6)
    s, e = start.isoformat(), end.isoformat()
    w = Week(start, end)

    # ---- domains
    copies = dotgov_copies(root)
    before = [(d, p) for d, p in copies if d < s]
    during = [(d, p) for d, p in copies if s <= d <= e]
    if not before:
        raise NoBaseline(f"no registry snapshot before {s}; the first is {copies[0][0] if copies else 'missing'}")
    rows = {d: _rows(p) for d, p in before + during}
    w.dotgov_copies = [before[-1][0]] + [d for d, _ in during]
    w.first_dotgov_copy = copies[0][0]
    first, last, everything = {}, {}, {}
    for d, _ in before + during:
        for name, r in rows[d].items():
            first.setdefault(name, d)
            last[name] = d
            everything[name] = r
    start_set = set(rows[before[-1][0]])
    end_set = set(rows[during[-1][0]]) if during else start_set

    def dom(name: str) -> Domain:
        r = everything[name]
        return Domain(name, r["Organization name"], r["Suborganization name"], first.get(name, ""),
                      last.get(name, ""))

    earlier = {n for d, _ in before[:-1] for n in rows[d]}
    for name in sorted(end_set - start_set):
        x = dom(name)
        x.readded = name in earlier
        if x.readded:   # the gap: last listed, then the first copy without it
            x.last_copy = max(d for d, _ in before[:-1] if name in rows[d])
            x.gone_by = min(d for d, _ in before if d > x.last_copy)
        w.new_domains.append(x)
    for name in sorted(start_set - end_set):
        x = dom(name)
        x.gone_by = min(d for d, _ in during if d > x.last_copy)
        w.dropped_domains.append(x)
    # brief changes: present in some copy of the week but in neither end, or missing from one but in both
    for name in sorted({n for d, _ in during for n in rows[d]} - start_set - end_set):
        x = dom(name)
        x.readded = name in earlier or name in {n for d, _ in before for n in rows[d]}
        x.brief_until = next(d for d, _ in during if d > last[name])
        w.brief_added.append(x)
    for name in sorted(start_set & end_set):
        gone = [d for d, _ in during if name not in rows[d]]
        if gone:
            x = dom(name)
            x.brief_until = next(d for d, _ in during if d > gone[0] and name in rows[d])
            x.missing_from = gone[0]
            w.brief_dropped.append(x)

    # ---- hostnames
    org_of = {n: r["Organization name"] for n, r in everything.items()}   # every copy up to the week's end
    org_of.update(watch.get("extra_root_orgs", {}))
    cts = ct_copies(root)
    if not cts:
        raise NoBaseline("no certificate-log snapshots")
    w.first_ct_copy = cts[0][0]
    seen: set[str] = set()
    for d, p in cts:
        if d >= s:
            break
        seen |= {h for hs in _hosts(p).values() for h in hs}
    if not seen:
        raise NoBaseline(f"no certificate-log snapshot before {s}; the first is {cts[0][0]}")
    for d, p in cts:
        if not (s <= d <= e):
            continue
        w.ct_copies.append(d)
        for domain, hs in sorted(_hosts(p).items()):
            for h in sorted(hs - seen):
                w.new_hosts.append(Host(h, domain, org_of.get(domain, ""), d))
            seen |= hs

    # ---- watched domains crt.sh hasn't answered for since before the week started (state.json's last_checked:
    # the last day its query succeeded). Only domains watched at the end of the week.
    state_path = root / "state.json"
    if state_path.exists():
        state = json.loads(state_path.read_text())
        watched = end_set | set(watch.get("extra_roots", []))
        w.watched = len(watched)
        for domain in sorted(watched):
            last_ok = (state.get(domain) or {}).get("last_checked", "")
            if last_ok < s:
                w.not_checked[domain] = last_ok
    return w
