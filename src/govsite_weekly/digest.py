"""The weekly email (Markdown for Buttondown) and the full list, from a week.Week and a github.GitHubWeek.

Layout follows the congress emails: a "Top item" (lead_item) that the sections below don't repeat, then one line per
item with its facts separated by " · ", organization names in bold over their items.

Order: the top item, new .gov domains, domains moved to an organization that isn't watched (still in CISA's registry when the
email is built), domains no longer in the registry, changes undone within the week, new hostnames, hostnames new to this list
whose certificates are older, activity in federal GitHub organizations and the public repositories they created
(github.py), then what the lists mean (every week). Within a section, items are grouped by the
registry's organization, in config/watchlist.json's order. A section with nothing in it is left out. Each section
shows at most CAP lines; the rest are in the full list, which the email links. Every line is built from the
snapshots and crt.sh; nothing is written by a model.
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import quote

from topic_mail import footer, how_url

from . import github
from .casing import calm
from .text import REPO_URL, TEXT, TOPIC, count, t
from .week import Week

SLUG = "govsite"
CAP = 25            # lines per section in the email
ORG_CAP = 10        # GitHub organizations shown in the email, busiest first
REPOS_SHOWN = 3     # most active repositories named under each organization in the email (all in the full list)
NEW_REPO_CAP = 15   # new public repositories shown in the email
DESC_MAX = 140      # characters of a repository's description, cut at a word
GITHUB_SITE = "https://federal-github-activity.abigailhaddad.com"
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


def esc(s: str) -> str:
    """Text from a source (a repository's name or description) that Markdown would read as formatting."""
    return re.sub(r"([\\`*_\[\]<>])", r"\\\1", s)


def cut(s: str, n: int = DESC_MAX) -> str:
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(" ,;:.") + t("ellipsis")


def _domain_parts(x, certs: dict | None, kind: str, first_copy: str, row: dict | None = None,
                  org: bool = False) -> list[str]:
    """The facts on a domain's line, in order. org: name the organization too (the top item has no group heading)."""
    parts = [t("link", name=x.name, url=crtsh_url(x.name))]
    if org and x.org:
        parts.append(t("org_sub", org=x.org, suborg=x.suborg) if x.suborg else x.org)
    elif x.suborg:
        parts.append(t("suborg", suborg=x.suborg))
    if kind == "new":
        if x.readded:
            parts.append(t("readded", gone=short(x.gone_by)))
        if certs is not None:   # None: the lookup was skipped, so say nothing about certificates
            c = certs.get(x.name)   # a date, "" (crt.sh had nothing) or None (crt.sh didn't answer)
            parts.append(t("cert_first", date=long(c)) if c else t("cert_none_domain") if c == ""
                         else t("cert_unknown"))
    elif kind == "moved":
        now_org = row["Organization name"]
        if row.get("Suborganization name"):
            now_org = t("org_sub", org=now_org, suborg=row["Suborganization name"])
        parts.append(t("moved", gone=short(x.gone_by), org=now_org))
    elif kind in ("dropped", "unchecked"):
        key = "dropped_since_start" if x.first_copy == first_copy else "dropped_since"
        parts.append(t(key, first=short(x.first_copy), gone=short(x.gone_by)))
    elif kind == "brief_added":
        parts.append(t("brief_added", first=short(x.first_copy), until=short(x.brief_until)))
    elif kind == "brief_dropped":
        parts.append(t("brief_dropped", missing=short(x.missing_from), until=short(x.brief_until)))
    return parts


def _host_parts(h, certs: dict | None, org: bool = False) -> list[str]:
    parts = [t("link", name=h.name, url=crtsh_url(h.name))]
    if org and h.org:
        parts.append(h.org)
    parts.append(t("host_seen", date=short(h.first_copy)))
    if certs is not None:
        c = certs.get(h.name)
        parts.append(t("cert_first", date=long(c)) if c else t("cert_unknown"))
    return parts


def _line(parts: list[str]) -> str:
    return t("line", parts=t("sep").join(parts))


SITE_DESC_MAX = 160   # characters of a page's description, cut at a word


def _q(s: str, n: int = DESC_MAX) -> str:
    return t("quote", text=esc(cut(calm(s), n)))


def site_text(name: str, sites: dict | None) -> str:
    """What https://<name>/ showed (sites.py), in a few words and the page's own; "" when not checked."""
    v = (sites or {}).get(name)
    if not v:
        return ""
    st = v["status"]
    quoted = t("dash").join(_q(x, n) for x, n in ((v.get("title"), DESC_MAX), (v.get("description"), SITE_DESC_MAX))
                            if x and (x != v.get("title") or n == DESC_MAX))
    asked = f"https://{name}/"
    if st == "page":   # linked to the page the words were read from
        url = v.get("url") or asked
        return t("site_page", url=url, quoted=quoted) if quoted else t("site_page_empty", url=url)
    if st == "elsewhere":   # linked to the address itself: the page it lands on (a sign-in URL) changes per visit
        return t("site_elsewhere", url=asked, host=esc(v.get("host") or ""),
                 quoted=(t("colon") + quoted) if quoted else "")
    if st == "http_error":
        return t("site_http_error", code=v.get("code"))
    if st == "no_dns":
        return t("site_no_dns")
    return t("site_no_answer")


def _with_site(line: str, name: str, sites: dict | None) -> str:
    s = site_text(name, sites)
    return line + (t("detail", text=s) if s else "")


def _domain_line(x, certs, kind, first_copy, row=None, sites=None) -> str:
    return _with_site(_line(_domain_parts(x, certs, kind, first_copy, row)), x.name, sites)


def _host_line(h, certs, sites=None) -> str:
    return _with_site(_line(_host_parts(h, certs)), h.name, sites)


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


def lead_item(w: Week, certs: dict | None, now: dict | None, watch: dict) -> tuple[str, object] | None:
    """(kind, item) for the top item, or None. The first that exists of: a new .gov domain (one never in the
    registry before ahead of one that came back), a domain moved to another organization, a domain no longer in the
    registry, a new hostname whose certificate isn't older; within each, in config/watchlist.json's organization
    order. Changes undone within the week, unchecked domains and hostnames with older certificates never lead."""
    order = {o: i for i, o in enumerate(watch["watched_orgs"])}
    rank = lambda o: order.get(o, len(order))   # noqa: E731
    new_h, _ = split_hosts(w, certs)
    moved, gone, _ = split_dropped(w, now, list(watch["watched_orgs"]))
    for kind, items, key in (("new", w.new_domains, lambda x: (x.readded, rank(x.org))),
                             ("moved", moved, lambda m: rank(m[0].org)),
                             ("dropped", gone, lambda x: rank(x.org)),
                             ("host", new_h, lambda h: rank(h.org))):
        if items:
            return kind, sorted(items, key=key)[0]
    return None


def lead(w: Week, certs: dict | None, now: dict | None, watch: dict, sites: dict | None = None) -> list[str]:
    li = lead_item(w, certs, now, watch)
    if li is None:
        return []
    kind, x = li
    if kind == "host":
        parts = _host_parts(x, certs, org=True)
    elif kind == "moved":
        parts = _domain_parts(x[0], certs, kind, w.first_dotgov_copy, x[1], org=True)
    else:
        parts = _domain_parts(x, certs, kind, w.first_dotgov_copy, org=True)
    key = {"new": "lead_new", "moved": "lead_moved", "dropped": "lead_dropped", "host": "lead_host"}[kind]
    name = x[0].name if kind == "moved" else x.name
    return [t("h_top"), _with_site(t(key, parts=t("sep").join(parts)), name, sites)]


def _lead_name(w: Week, certs, now, watch) -> str | None:
    li = lead_item(w, certs, now, watch)
    if li is None:
        return None
    return li[1][0].name if li[0] == "moved" else li[1].name


def _sections(w: Week, certs: dict | None, now: dict | None, watch: dict, cap: int | None,
              list_url: str, skip: str | None = None, sites: dict | None = None) -> list[str]:
    """skip: the top item's name, left out of its section (the email; the full list has every item)."""
    orgs = list(watch["watched_orgs"])
    first = w.first_dotgov_copy
    new_h, old_h = split_hosts(w, certs)
    moved, gone, unchecked = split_dropped(w, now, orgs)
    keep = lambda name: name != skip   # noqa: E731
    blocks: list[str] = []
    blocks += _section(t("h_new_domains"), [(x.org, _domain_line(x, certs, "new", first, sites=sites))
                                            for x in w.new_domains if keep(x.name)], orgs, cap, list_url)
    blocks += _section(t("h_moved"), [(x.org, _domain_line(x, certs, "moved", first, row, sites)) for x, row in moved
                                      if keep(x.name)], orgs, cap, list_url)
    blocks += _section(t("h_dropped"), [(x.org, _domain_line(x, certs, "dropped", first, sites=sites)) for x in gone
                                        if keep(x.name)], orgs, cap, list_url)
    blocks += _section(t("h_unchecked"), [(x.org, _domain_line(x, certs, "unchecked", first)) for x in unchecked],
                       orgs, cap, list_url, intro=t("unchecked_intro"))
    blocks += _section(t("h_brief"), [(x.org, _domain_line(x, certs, "brief_added", first))
                                      for x in w.brief_added]
                       + [(x.org, _domain_line(x, certs, "brief_dropped", first)) for x in w.brief_dropped],
                       orgs, cap, list_url)
    blocks += _section(t("h_new_hosts"), [(h.org, _host_line(h, certs, sites)) for h in new_h if keep(h.name)],
                       orgs, cap, list_url)
    blocks += _section(t("h_old_hosts"), [(h.org, _host_line(h, certs, sites)) for h in old_h], orgs, cap, list_url,
                       intro=t("old_hosts_intro", days=RECENT_DAYS))
    return blocks


# ---------------------------------------------------------------- GitHub

def summary_text(sentences: list[dict], o: github.OrgWeek) -> str:
    """Claude's checked sentences (summaries.py), each repository it names linked to the repository."""
    urls = {n: u for n, u, _ in o.repos}
    text = " ".join(x["text"] for x in sentences)
    return re.sub(r"`([^`]+)`", lambda m: t("link", name=esc(m.group(1)), url=urls[m.group(1)])
                  if m.group(1) in urls else esc(m.group(1)), text)


def _org_line(o: github.OrgWeek, repos_shown: int | None, descriptions: dict, g: github.GitHubWeek | None = None) -> str:
    """The organization, its counts (and how many items an AI coding agent signed), Claude's checked summary, then
    one line per most active repository: link, activity, GitHub's description."""
    parts = [t("gh_org", agency=o.agency), t("link", name=esc(o.org), url=f"https://github.com/{o.org}")]
    parts += [count(k, n) for k, n in (("count_commits", o.commits), ("count_prs", o.prs)) if n]
    signed = ((g.agents or {}).get("by_org") or {}).get(o.org, [0, 0])[0] if g else 0
    if signed:
        parts.append(count("gh_org_agents", signed))
    out = _line(parts)
    if g is not None and g.summaries.get(o.org):
        out += t("detail", text=summary_text(g.summaries[o.org], o))
    repos = o.repos if repos_shown is None else o.repos[:repos_shown]
    for n, u, k in repos:
        d = descriptions.get(u)
        out += t("detail", text=count("gh_repo", k, name=esc(n), url=u) + (t("colon") + esc(cut(calm(d))) if d else ""))
    rest = len(o.repos) - len(repos)
    if rest:
        out += t("detail", text=count("gh_repos_more", rest))
    return out


def _repo_line(r: dict) -> str:
    parts = [t("link", name=esc(r["name"]), url=r["url"]), r["agency"], t("created", date=short(r["created"]))]
    if r["fork"]:
        parts.append(t("fork"))
    line = _line(parts)
    d = calm(r["description"])
    return line + (t("detail", text=esc(cut(d))) if d else "")


def github_blocks(g: github.GitHubWeek | None, w: Week, list_url: str, email: bool = True) -> list[str]:
    """The GitHub sections. email False: the full list, uncapped."""
    out = [t("h_github")]
    if g is None:
        return out + [t("gh_unavailable")]
    period = dict(start=short(w.start.isoformat()), end=short(w.end.isoformat()))
    if not g.complete:
        out.append(t("gh_partial", when=g.generated_at[:16].replace("T", " ")))
    if not g.orgs:
        out.append(t("gh_none", n=g.tracked, url=GITHUB_SITE, **period))
    else:
        bots = g.bot_commits + g.bot_prs
        out.append(t("gh_intro", n=g.tracked, url=GITHUB_SITE, **period, commits=count("count_commits", g.commits),
                     prs=count("count_prs", g.prs), orgs=count("count_orgs", len(g.orgs)))
                   + (" " + t("gh_bots", n=f"{bots:,}") if bots else ""))
        shown = g.orgs[:ORG_CAP] if email else g.orgs
        out.append("\n".join(_org_line(o, REPOS_SHOWN if email else None, g.descriptions, g) for o in shown))
        if len(shown) < len(g.orgs):
            out.append(t("gh_more_orgs", n=len(g.orgs) - len(shown), url=list_url))
    out += agent_blocks(g, email)
    if g.new_repos is not None:
        out.append(t("h_new_repos"))
        if g.new_repos:
            shown = g.new_repos[:NEW_REPO_CAP] if email else g.new_repos
            out.append("\n".join(_repo_line(r) for r in shown))
            if len(shown) < len(g.new_repos):
                out.append(t("more", n=len(g.new_repos) - len(shown), url=list_url))
        elif g.repos_failed:
            out.append(t("gh_no_new_repos_listed", n=g.orgs_listed - len(g.repos_failed)))
        else:
            out.append(t("gh_no_new_repos"))
        if g.repos_failed:
            out.append(t("gh_repos_failed", orgs=join(sorted(g.repos_failed))))
    return out


AGENT_CAP = 8   # items signed by an AI coding agent listed in the email (all in the full list)


def spread(items: list[dict], n: int) -> list[dict]:
    """At most n items, taking one from each repository in turn (busiest repositories first), so a run of
    near-identical commits in one repository doesn't fill the list."""
    by_repo: dict[tuple, list] = {}
    for x in items:
        by_repo.setdefault((x["org"], x["repo"]), []).append(x)
    queues = sorted(by_repo.values(), key=lambda q: -len(q))
    out = []
    while len(out) < n and any(queues):
        for q in queues:
            if q and len(out) < n:
                out.append(q.pop(0))
    return out


def agency_blocks(g: github.GitHubWeek) -> list[str]:
    """One line per agency with any signed work: signed of checked, the share, and which agents; most signed first.
    Then the agencies whose checked work had no signature, in one line."""
    a = g.agents
    agency = {o.org: o.agency for o in g.orgs}
    rows, none = [], []
    for org, (signed, checked) in a["by_org"].items():
        if not checked:
            continue
        if not signed:
            none.append(agency.get(org, org))
            continue
        who = join([t("agent_count", agent=k, n=v) for k, v in (a.get("by_org_agent") or {}).get(org, {}).items()])
        rows.append((-signed, agency.get(org, org), _line([
            t("gh_org", agency=agency.get(org, org)), t("link", name=esc(org), url=f"https://github.com/{org}"),
            t("agents_share", signed=f"{signed:,}", checked=f"{checked:,}", pct=round(100 * signed / checked)), who])))
    out = []
    if rows:
        out.append("\n".join(r for *_, r in sorted(rows)))
    if none:
        out.append(t("agents_no_signature", agencies=join(sorted(none))))
    return out


def agent_blocks(g: github.GitHubWeek, email: bool = True) -> list[str]:
    """How much of the week's work an AI coding agent signed (agents.py), and the signed items."""
    a = g.agents
    if not a or not (a["commits"] or a["prs"]):
        return []
    n = a["agent_commits"] + a["agent_prs"]
    checked = a["commits"] + a["prs"]
    out = [t("h_agents")]
    if not n:
        out.append(t("agents_none", checked=f"{checked:,}"))
    else:
        ag = a["by_agent"]
        names = (t("agents_one", agent=next(iter(ag))) if len(ag) == 1 else
                 t("agents_several", names=join([t("agent_count", agent=k, n=v) for k, v in ag.items()])))
        out.append(t("agents_intro", n=f"{n:,}", checked=f"{checked:,}", pct=round(100 * n / checked), names=names))
        out += agency_blocks(g)
        ex = a["examples"] if not email else spread(a["examples"], AGENT_CAP)
        out.append(t("agents_examples"))
        out.append("\n".join(_line([t("link", name=esc(cut(calm(x["title"]), 100)), url=x["url"]),
                                     f"{esc(x['org'])}/{esc(x['repo'])}", x["agent"]]) for x in ex))
        if len(ex) < len(a["examples"]):
            out.append(t("agents_more", n=len(a["examples"]) - len(ex)))
    if a["unchecked"]:
        out.append(t("agents_unchecked", repos=join([esc(r) for r in a["unchecked"]])))
    if a.get("gone"):
        out.append(t("agents_gone", repos=join([esc(r) for r in a["gone"]])))
    return out


# ---------------------------------------------------------------- the rest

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
    period = dict(start=short(w.start.isoformat()), end=short(w.end.isoformat()))
    return t("intro", **period, parts=join(parts)) if parts else t("intro_none", **period)


def meaning_short(w: Week, github_shown: bool, checked: str) -> list[str]:
    """The email's notes: a few sentences, and the link to the methods page; the full list has the long version."""
    text = t("short_names") + (" " + t("short_sites", when=checked) if checked else "")
    if github_shown:
        text += " " + t("short_github")
    out = [t("h_meaning"), text + " " + t("short_more", url=how_url(SLUG))]
    if w.not_checked:
        items = [t("not_checked_item", domain=d, date=short(v)) if v else t("not_checked_never", domain=d)
                 for d, v in sorted(w.not_checked.items())]
        out.append(t("not_checked", items=join(items)))
    return out


def meaning(w: Week, watch: dict, github_shown: bool = True) -> list[str]:
    out = [t("h_meaning"), t("meaning_domains"), t("meaning_hosts", first=long(w.first_ct_copy)),
           t("meaning_links", orgs=join([TEXT["scope_names"].get(o, o) for o in watch["watched_orgs"]]),
             extras=join(list(watch["extra_roots"])))]
    if github_shown:
        out.append(t("meaning_github", url=GITHUB_SITE))
    if w.not_checked:
        items = [t("not_checked_item", domain=d, date=short(v)) if v else t("not_checked_never", domain=d)
                 for d, v in sorted(w.not_checked.items())]
        out.append(t("not_checked", items=join(items)))
    return out


def subject(w: Week) -> str:
    return t("subject", name=t("subject_name"), date=short(w.start.isoformat()))


def body(w: Week, certs: dict | None, now: dict | None, watch: dict, list_url: str,
         gh: github.GitHubWeek | None = None, github_on: bool = True, sites: dict | None = None,
         checked: str = "") -> str:
    """github_on False: no GitHub section at all (tests of the web-address part alone). sites: what each address
    showed (sites.py), checked: when (UTC); None and "" when not checked."""
    blocks = [intro(w, certs, now, watch)] + lead(w, certs, now, watch, sites)
    blocks += _sections(w, certs, now, watch, CAP, list_url, skip=_lead_name(w, certs, now, watch), sites=sites)
    if github_on:
        blocks += github_blocks(gh, w, list_url)
    blocks += meaning_short(w, github_on, checked if sites is not None else "")
    blocks.append(footer(how_url(SLUG), REPO_URL, claude=bool(github_on and gh is not None and gh.summaries)))
    return "\n\n".join(blocks)


def full_list(w: Week, certs: dict | None, now: dict | None, watch: dict, gh: github.GitHubWeek | None = None,
              github_on: bool = True, sites: dict | None = None, checked: str = "") -> str:
    blocks = [t("list_title", name=TOPIC, date=short(w.start.isoformat())), intro(w, certs, now, watch)]
    blocks += _sections(w, certs, now, watch, None, "", sites=sites)
    if github_on:
        blocks += github_blocks(gh, w, "", email=False)
    copies = t("list_copies", dotgov=join([short(d) for d in w.dotgov_copies]) or t("list_none"),
               ct=join([short(d) for d in w.ct_copies]) or t("list_none"))
    if github_on and gh is not None:
        copies += " " + t("list_github", day=gh.file_day, when=gh.generated_at[:16].replace("T", " "))
    if sites is not None and checked:
        copies += " " + t("list_sites", when=checked)
    blocks.append(copies)
    blocks += meaning(w, watch, github_on)[1:]
    return "\n\n".join(blocks) + "\n"


def list_url(week: str) -> str:
    return f"{REPO_URL}/blob/main/lists/{week}.md"
