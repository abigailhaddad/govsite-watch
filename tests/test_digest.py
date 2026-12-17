"""The email and the full list: sections, lines, caps, caveats, footer, and Buttondown's list rule."""
import datetime as dt
import re

from topic_mail import checks, how_url

from govsite_weekly import digest
from govsite_weekly.text import REPO_URL, TEXT
from govsite_weekly.week import Domain, Host, Week
from conftest import DHS, EOP, WATCH, gh_week

URL = digest.list_url("2026-11-23")


def wk(**kw):
    w = Week(dt.date(2026, 11, 23), dt.date(2026, 11, 29), first_ct_copy="2026-09-26",
             first_dotgov_copy="2026-09-25", dotgov_copies=["2026-11-19", "2026-11-25"], ct_copies=["2026-11-25"])
    for k, v in kw.items():
        setattr(w, k, v)
    return w


def sample():
    return wk(new_domains=[Domain("design.gov", EOP, "White House Office", "2026-11-25", "2026-11-25"),
                           Domain("back.gov", DHS, "", "2026-10-01", "2026-10-20", readded=True,
                                  gone_by="2026-11-07")],
              dropped_domains=[Domain("realfood.gov", EOP, "White House Office", "2026-09-25", "2026-11-19",
                                      gone_by="2026-11-24"),
                               Domain("nasaforce.gov", EOP, "White House Office", "2026-10-02", "2026-11-14",
                                      gone_by="2026-11-19")],
              new_hosts=[Host("fresh.dhs.gov", "dhs.gov", DHS, "2026-11-25"),
                         Host("old.dhs.gov", "dhs.gov", DHS, "2026-11-25"),
                         Host("cat.usps.com", "usps.com", "United States Postal Service", "2026-11-26")])


CERTS = {"design.gov": "", "back.gov": None, "fresh.dhs.gov": "2026-11-20", "old.dhs.gov": "2019-03-02",
         "cat.usps.com": None}
NOW = {"realfood.gov": {"Domain name": "realfood.gov", "Organization name": "Department of Health and Human Services",
                        "Suborganization name": "Office of Assistant Secretary of Public Affairs"}}


def render(w=None, certs=CERTS, now=NOW, gh="empty"):
    return digest.body(w or sample(), certs, now, WATCH, URL, gh_week() if gh == "empty" else gh)


def test_subject_has_no_counts():
    assert digest.subject(sample()) == "Federal web and code: week of Nov 23"


def test_sections_in_order_and_grouped_by_organization():
    b = render()
    heads = re.findall(r"^## .+$", b, re.M)
    assert heads == ["## Top item", "## New .gov domains", "## Moved to another organization",
                     "## No longer in the registry", "## New hostnames", "## New to this list, older certificates",
                     "## Agencies on GitHub", "## New public repositories", "## What these lists mean"]
    dropped = b.split("## No longer in the registry")[1].split("##")[0]
    assert "**Executive Office of the President**" in dropped
    hosts = b.split("## New hostnames")[1].split("##")[0]
    assert hosts.index("**Department of Homeland Security**") < hosts.index("**United States Postal Service**")


def test_top_item_leads_and_is_not_repeated():
    b = render()
    top = b.split("## Top item")[1].split("##")[0].strip()
    # a domain never in the registry before leads ahead of one that came back, though DHS comes first in the watchlist
    assert top == ("New .gov domain: [design.gov](https://crt.sh/?q=design.gov) · Executive Office of the President "
                   "(White House Office) · no certificate found on crt.sh or Cert Spotter")
    assert b.count("[design.gov]") == 1
    assert "[back.gov]" in b.split("## New .gov domains")[1].split("##")[0]
    full = digest.full_list(sample(), CERTS, NOW, WATCH, gh_week())
    assert "Top item" not in full and "[design.gov]" in full    # the full list has every item in its section


def test_top_item_order_of_kinds():
    host = Host("fresh.dhs.gov", "dhs.gov", DHS, "2026-11-25")
    old = Host("old.dhs.gov", "dhs.gov", DHS, "2026-11-25")
    gone = Domain("nasaforce.gov", EOP, "White House Office", "2026-10-02", "2026-11-14", gone_by="2026-11-19")
    moved = Domain("realfood.gov", EOP, "White House Office", "2026-09-25", "2026-11-19", gone_by="2026-11-24")
    lead = lambda w, certs=CERTS: digest.lead_item(w, certs, NOW, WATCH)   # noqa: E731
    assert lead(wk(dropped_domains=[gone, moved], new_hosts=[host]))[0] == "moved"
    assert lead(wk(dropped_domains=[gone], new_hosts=[host]))[0] == "dropped"
    assert lead(wk(new_hosts=[old, host])) == ("host", host)       # a hostname with older certificates never leads
    assert lead(wk(new_hosts=[old])) is None
    assert lead(wk(brief_added=[Domain("b.gov", DHS, "", "2026-11-24", "2026-11-24", brief_until="2026-11-26")])) is None
    b = render(wk(new_hosts=[old]), now={})
    assert "## Top item" not in b and b.startswith("Nov 23 to Nov 29: 1 hostname new to this list")


def test_week_with_nothing_on_the_web():
    b = render(wk(), certs={}, now={})
    assert b.startswith("Nov 23 to Nov 29: no new or changed web addresses.")


def test_lines():
    b = render()
    assert ("- [back.gov](https://crt.sh/?q=back.gov) · back in the registry after being dropped by Nov 7 · "
            "certificate date not available") in b
    assert ("- [realfood.gov](https://crt.sh/?q=realfood.gov) · White House Office · moved by Nov 24, now listed "
            "under Department of Health and Human Services (Office of Assistant Secretary of Public Affairs)") in b
    assert ("- [nasaforce.gov](https://crt.sh/?q=nasaforce.gov) · White House Office · listed from Oct 2, "
            "gone by Nov 19") in b
    assert "- [fresh.dhs.gov](https://crt.sh/?q=fresh.dhs.gov) · seen Nov 25 · first certificate logged Nov 20, 2026" in b
    # a hostname crt.sh didn't date stays with the new ones, marked unknown
    assert "- [cat.usps.com](https://crt.sh/?q=cat.usps.com) · seen Nov 26 · certificate date not available" in b
    older = b.split("## New to this list, older certificates")[1].split("##")[0]
    assert "old.dhs.gov" in older and "first certificate logged Mar 2, 2019" in older
    assert "old.dhs.gov" not in b.split("## New hostnames")[1].split("## New to this list")[0]


def test_intro_counts():
    assert render().startswith("Nov 23 to Nov 29: 2 new .gov domains, 1 moved to another organization, "
                               "1 no longer in the registry, 2 new hostnames and 1 hostname new to this list "
                               "with older certificates.")


def test_registry_unread_means_unchecked_not_removed():
    b = render(now=None)
    assert "## No longer under a watched organization" in b and "## No longer in the registry" not in b
    assert TEXT["unchecked_intro"] in b and "moved by" not in b


def test_offline_says_nothing_about_certificates():
    b = render(certs=None, now=None)
    assert "certificate date" not in b and "first certificate" not in b and "no certificate found" not in b
    assert "## New to this list, older certificates" not in b


def test_short_notes_in_the_email_long_ones_in_the_full_list():
    b = render()
    notes = b.split("## What these lists mean")[1]
    assert len(notes.split()) < 90
    assert TEXT["short_names"] in notes and "[how this is made](https://data-stories.abigailhaddad.com/govsite/#how)" in notes
    assert TEXT["meaning_domains"] not in b
    assert "showed at" not in notes                      # sites weren't checked
    b = digest.body(sample(), CERTS, NOW, WATCH, URL, gh_week(), sites={}, checked="2026-11-30 15:02")
    assert "The line under each name is what that address showed at 2026-11-30 15:02 UTC." in b


def test_site_lines():
    sites = {"design.gov": {"status": "no_dns"},
             "back.gov": {"status": "page", "url": "https://www.back.gov/", "title": "BACK & FORTH", "description": "A *new* site [for] you"},
             "realfood.gov": {"status": "elsewhere", "host": "login.microsoftonline.com",
                              "title": "Sign in to your account", "description": ""},
             "nasaforce.gov": {"status": "http_error", "code": 404},
             "fresh.dhs.gov": {"status": "no_answer"},
             "old.dhs.gov": {"status": "page", "title": "", "description": ""}}
    b = digest.body(sample(), CERTS, NOW, WATCH, URL, gh_week(), sites=sites, checked="2026-11-30 15:02")
    top = b.split("## Top item")[1].split("##")[0]
    assert top.strip().endswith("Cert Spotter  \n  No site: the name has no DNS address")
    assert "back in the registry after being dropped by Nov 7 · certificate date not available  \n  " \
           "[The site](https://www.back.gov/): “Back & forth” — “A \\*new\\* site \\[for\\] you”" in b
    assert "  \n  [The address](https://realfood.gov/) goes to login.microsoftonline.com: “Sign in to your account”" in b
    assert "  \n  The site answers with an error (HTTP 404)" in b
    assert "  \n  No site answered" in b and "  \n  [The site](https://old.dhs.gov/) answers, with no title or description" in b
    assert "[cat.usps.com](https://crt.sh/?q=cat.usps.com) · seen Nov 26 · certificate date not available\n" in b + "\n"
    assert not checks.list_problems(b)


def full_list_caveats():
    b = digest.full_list(sample(), CERTS, NOW, WATCH, gh_week())
    for key in ("meaning_domains",):
        assert TEXT[key] in b
    assert "a hostname counts as new only if it isn't in any copy this list has kept since Sep 26, 2026" in b
    assert ("registered to the Department of Homeland Security, the Executive Office of the President and the "
            "Postal Service, plus usps.com") in b
    assert "not to the site" in b and "not a finding" in b


def test_full_list_keeps_the_caveats():
    full_list_caveats()


def test_every_watched_org_has_a_scope_name():
    import json
    from pathlib import Path
    cfg = json.loads((Path(__file__).resolve().parents[1] / "config" / "watchlist.json").read_text())
    assert set(cfg["watched_orgs"]) <= set(TEXT["scope_names"])
    assert set(cfg["extra_roots"]) <= set(cfg["extra_root_orgs"])


def test_not_checked_note():
    w = sample()
    w.not_checked = {"b.gov": "2026-11-20", "usps.com": ""}
    b = render(w)
    assert ("crt.sh didn't answer for these watched domains this week, so new hostnames under them would be "
            "missed: b.gov (last answered Nov 20) and usps.com (never answered).") in b


def test_cap_and_full_list():
    hosts = [Host(f"h{i:02d}.dhs.gov", "dhs.gov", DHS, "2026-11-25") for i in range(digest.CAP + 5)]
    w = wk(new_hosts=hosts)
    b = render(w, certs={}, now={})
    section = b.split("## New hostnames")[1].split("##")[0]
    assert section.count("\n- ") == digest.CAP     # the top item is h00; h01 to h25 are shown
    assert "[h00.dhs.gov]" not in section and "[h25.dhs.gov]" in section and "[h26.dhs.gov]" not in section
    assert f"Plus 4 more in the [full list]({URL})." in section
    full = digest.full_list(w, {}, {}, WATCH, gh_week())
    assert full.count("\n- ") == digest.CAP + 5 and "Plus" not in full
    assert "Registry copies used: Nov 19 and Nov 25. Certificate-log copies used: Nov 25." in full
    assert URL == f"{REPO_URL}/blob/main/lists/2026-11-23.md"


def test_empty_sections_dropped():
    b = render(wk(new_hosts=[Host("x.dhs.gov", "dhs.gov", DHS, "2026-11-25"),
                             Host("y.dhs.gov", "dhs.gov", DHS, "2026-11-25")]), certs={}, now={}, gh=None)
    assert re.findall(r"^## .+$", b, re.M) == ["## Top item", "## New hostnames", "## Agencies on GitHub",
                                               "## What these lists mean"]
    b = digest.body(wk(new_hosts=[Host("x.dhs.gov", "dhs.gov", DHS, "2026-11-25")]), {}, {}, WATCH, URL,
                    github_on=False)
    assert re.findall(r"^## .+$", b, re.M) == ["## Top item", "## What these lists mean"]   # its only item leads


def test_brief_section():
    w = wk(brief_added=[Domain("brief.gov", DHS, "", "2026-11-24", "2026-11-24", brief_until="2026-11-26")],
           brief_dropped=[Domain("a.gov", DHS, "", missing_from="2026-11-26", brief_until="2026-11-27")])
    b = render(w, certs={}, now={})
    assert "- [brief.gov](https://crt.sh/?q=brief.gov) · added Nov 24, gone again Nov 26" in b
    assert "- [a.gov](https://crt.sh/?q=a.gov) · missing from the registry Nov 26, back Nov 27" in b


def test_buttondown_list_rule_and_footer():
    for b in (render(), render(certs=None, now=None), render(gh=None),
              render(wk(new_hosts=[Host(f"h{i}.x.gov", "x.gov", "", "2026-11-25") for i in range(40)]), {}, {})):
        assert not checks.list_problems(b)
        assert not checks.footer_problems(b, how_url(digest.SLUG), REPO_URL, claude=False)
        assert not b.startswith("---")


def test_no_hype_words_in_the_wording():
    """Checked on text.yaml, not on a rendered email: data (an office called "Assistant Secretary") isn't ours."""
    words = " ".join(str(v) for _, v in checks.text_leaves(TEXT)).lower()
    for word in ("secret", "hidden", "quietly", "mysterious", "revealed", "breaking", "exclusive", "!",
                 "genuinely new", "brand new", "launch"):
        assert word not in words, word
