"""The weekly email (Markdown for Buttondown) and the full list, from a week.Week.

Order: new .gov domains, domains moved to an organization that isn't watched (still in CISA's registry when the
email is built), domains no longer in the registry, changes undone within the week, new hostnames, hostnames new to this list
whose certificates are older, then what the lists mean (every week). Within a section, items are grouped by the
registry's organization, in config/watchlist.json's order. A section with nothing in it is left out. Each section
shows at most CAP lines; the rest are in the full list, which the email links. Every line is built from the
snapshots and crt.sh; nothing is written by a model.
"""
from __future__ import annotations

import datetime as dt
from urllib.parse import quote

from topic_mail import footer, how_url

from .text import REPO_URL, TEXT, TOPIC, count, t
from .week import Week

SLUG = "govsite"
CAP = 25            # lines per section in the email
RECENT_DAYS = 60    # a new hostname whose first certificate is older than this (before the week's end) is "older"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def crtsh_url(name: str) -> str:
    return f"https://crt.sh/?q={quote(name)}"


def short(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return t("date_short", mon=MONTHS[d.month - 1], day=d.day)


def long(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return t("date_long", mon=MONTHS[d.month - 1], day=d.day, year=d.year)


def join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return t("comma").join(items[:-1]) + t("and") + items[-1]


def split_hosts(w: Week, certs: dict | None) -> tuple[list, list]:
    """(new, older): older = crt.sh's first certificate is more than RECENT_DAYS before the week's end. Unknown
    dates (and a skipped lookup, certs None) stay with the new ones."""
    certs = certs or {}
    cutoff = (w.end - dt.timedelta(days=RECENT_DAYS)).isoformat()
    new, older = [], []
    for h in w.new_hosts:
        first = certs.get(h.name)
        (older if first and first < cutoff else new).append(h)
    return new, older


def split_dropped(w: Week, now: dict | None, orgs: list[str]) -> tuple[list, list, list]:
    """(moved, gone, unchecked) from the domains no longer under a watched organization, using `now`, the current
    registry (registry.current; None when it couldn't be read). moved: (domain, its current row)."""
    if now is None:
        return [], [], list(w.dropped_domains)
    moved, gone = [], []
    for x in w.dropped_domains:
        row = now.get(x.name)
        (moved.append((x, row)) if row else gone.append(x))
    return moved, gone, []


def _domain_line(x, certs: dict | None, kind: str, first_copy: str, row: dict | None = None) -> str:
    parts = [t("link", name=x.name, url=crtsh_url(x.name))]
    if x.suborg:
        parts.append(t("suborg", suborg=x.suborg))
    if kind == "new":
        if x.readded:
            parts.append(t("readded", gone=short(x.gone_by)))
        if certs is not None:   # None: the lookup was skipped, so say nothing about certificates
            c = certs.get(x.name)   # a date, "" (crt.sh had nothing) or None (crt.sh didn't answer)
            parts.append(t("cert_first", date=long(c)) if c else t("cert_none_domain") if c == ""
                         else t("cert_unknown"))
    elif kind == "moved":
        org = row["Organization name"]
        if row.get("Suborganization name"):
            org = t("moved_org_sub", org=org, suborg=row["Suborganization name"])
        parts.append(t("moved", gone=short(x.gone_by), org=org))
    elif kind in ("dropped", "unchecked"):
        key = "dropped_since_start" if x.first_copy == first_copy else "dropped_since"
        parts.append(t(key, first=short(x.first_copy), gone=short(x.gone_by)))
    elif kind == "brief_added":
        parts.append(t("brief_added", first=short(x.first_copy), until=short(x.brief_until)))
    elif kind == "brief_dropped":
        parts.append(t("brief_dropped", missing=short(x.missing_from), until=short(x.brief_until)))
    return t("line", parts=t("comma").join(parts))


def _host_line(h, certs: dict | None) -> str:
    parts = [t("link", name=h.name, url=crtsh_url(h.name)), t("host_seen", date=short(h.first_copy))]
    if certs is not None:
        c = certs.get(h.name)
        parts.append(t("cert_first", date=long(c)) if c else t("cert_unknown"))
    return t("line", parts=t("comma").join(parts))


def _section(heading: str, items: list[tuple[str, str]], orgs: list[str], cap: int | None, list_url: str,
             intro: str = "") -> list[str]:
    """items: (org, line). Grouped by org in `orgs` order (others last), at most `cap` lines."""
    if not items:
        return []
    order = {o: i for i, o in enumerate(orgs)}
    items = sorted(items, key=lambda x: (order.get(x[0], len(order)), x[0]))
    out = [heading]
    if intro:
        out.append(intro)
    shown = 0
    group = None
    block: list[str] = []
    for org, line in items:
        if cap is not None and shown >= cap:
            break
        if org != group:
            if block:
                out.append("\n".join(block))
            group = org
            out.append(t("group", org=org or t("other_org")))
            block = []
        block.append(line)
        shown += 1
    if block:
        out.append("\n".join(block))
    if shown < len(items):
        out.append(t("more", n=len(items) - shown, url=list_url))
    return out


def _sections(w: Week, certs: dict | None, now: dict | None, watch: dict, cap: int | None,
              list_url: str) -> list[str]:
    orgs = list(watch["watched_orgs"])
    first = w.first_dotgov_copy
    new_h, old_h = split_hosts(w, certs)
    moved, gone, unchecked = split_dropped(w, now, orgs)
    blocks: list[str] = []
    blocks += _section(t("h_new_domains"), [(x.org, _domain_line(x, certs, "new", first))
                                            for x in w.new_domains], orgs, cap, list_url)
    blocks += _section(t("h_moved"), [(x.org, _domain_line(x, certs, "moved", first, row)) for x, row in moved],
                       orgs, cap, list_url)
    blocks += _section(t("h_dropped"), [(x.org, _domain_line(x, certs, "dropped", first)) for x in gone],
                       orgs, cap, list_url)
    blocks += _section(t("h_unchecked"), [(x.org, _domain_line(x, certs, "unchecked", first)) for x in unchecked],
                       orgs, cap, list_url, intro=t("unchecked_intro"))
    blocks += _section(t("h_brief"), [(x.org, _domain_line(x, certs, "brief_added", first))
                                      for x in w.brief_added]
                       + [(x.org, _domain_line(x, certs, "brief_dropped", first)) for x in w.brief_dropped],
                       orgs, cap, list_url)
    blocks += _section(t("h_new_hosts"), [(h.org, _host_line(h, certs)) for h in new_h], orgs, cap, list_url)
    blocks += _section(t("h_old_hosts"), [(h.org, _host_line(h, certs)) for h in old_h], orgs, cap, list_url,
                       intro=t("old_hosts_intro", days=RECENT_DAYS))
    return blocks


def intro(w: Week, certs: dict | None, now: dict | None, watch: dict) -> str:
    new_h, old_h = split_hosts(w, certs)
    moved, gone, unchecked = split_dropped(w, now, list(watch["watched_orgs"]))
    parts = []
    for key, n in (("count_new_domains", len(w.new_domains)), ("count_moved", len(moved)),
                   ("count_dropped", len(gone)), ("count_unchecked", len(unchecked)),
                   ("count_brief", len(w.brief_added) + len(w.brief_dropped)),
                   ("count_new_hosts", len(new_h)), ("count_old_hosts", len(old_h))):
        if n:
            parts.append(count(key, n))
    return t("intro", start=short(w.start.isoformat()), end=short(w.end.isoformat()), parts=join(parts))


def meaning(w: Week, watch: dict) -> list[str]:
    out = [t("h_meaning"), t("meaning_domains"), t("meaning_hosts", first=long(w.first_ct_copy)),
           t("meaning_links", orgs=join([TEXT["scope_names"].get(o, o) for o in watch["watched_orgs"]]),
             extras=join(list(watch["extra_roots"])))]
    if w.not_checked:
        items = [t("not_checked_item", domain=d, date=short(v)) if v else t("not_checked_never", domain=d)
                 for d, v in sorted(w.not_checked.items())]
        out.append(t("not_checked", items=join(items)))
    return out


def subject(w: Week) -> str:
    return t("subject", name=t("subject_name"), date=short(w.start.isoformat()))


def body(w: Week, certs: dict | None, now: dict | None, watch: dict, list_url: str) -> str:
    blocks = [intro(w, certs, now, watch)] + _sections(w, certs, now, watch, CAP, list_url) + meaning(w, watch)
    blocks.append(footer(how_url(SLUG), REPO_URL, claude=False))
    return "\n\n".join(blocks)


def full_list(w: Week, certs: dict | None, now: dict | None, watch: dict) -> str:
    blocks = [t("list_title", name=TOPIC, date=short(w.start.isoformat())), intro(w, certs, now, watch)]
    blocks += _sections(w, certs, now, watch, None, "")
    blocks.append(t("list_copies", dotgov=join([short(d) for d in w.dotgov_copies]) or t("list_none"),
                    ct=join([short(d) for d in w.ct_copies]) or t("list_none")))
    blocks += meaning(w, watch)[1:]
    return "\n\n".join(blocks) + "\n"


def list_url(week: str) -> str:
    return f"{REPO_URL}/blob/main/lists/{week}.md"
