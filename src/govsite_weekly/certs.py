"""The first certificate logged for one exact name: crt.sh, then Cert Spotter when crt.sh has nothing.

crt.sh's empty answer is NOT read as "never had a certificate". On Dec 3 it returned nothing for
electionintel.eac.gov (the daily issue called it "genuinely new"); on Dec 5 the same query returned a certificate
issued Oct 7. And on Dec 5 it had nothing at all for design.gov, while Cert Spotter (SSLMate's search of the same
public logs) had two certificates for it issued Nov 24. So when crt.sh gives no date, Cert Spotter is asked.

first_cert returns a date; "" when both answered with nothing; None when neither answered with a date and at least
one didn't answer (crt.sh returns 502s for minutes at a time).
"""
from __future__ import annotations

import json
import ssl
import time
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

CRTSH_URL = "https://crt.sh/?q={}&output=json"
CERTSPOTTER_URL = "https://api.certspotter.com/v1/issuances?domain={}&include_subdomains=false"
UA = {"User-Agent": "govsite-watch (https://github.com/abigailhaddad/govsite-watch)"}
PACE_SECONDS = 3
TRIES = 3


def _context() -> ssl.SSLContext:
    """certifi's CA bundle when it's installed (it comes with topic-mail's requests): some local Pythons can't verify
    Cert Spotter's chain with the system store."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _get(url: str) -> list:
    with urlopen(Request(url, headers=UA), timeout=90, context=_context()) as r:
        return json.loads(r.read())


def _earliest(url: str, get, sleep) -> str | None:
    """Earliest not_before date at `url`; "" for an empty answer; None for no answer."""
    for attempt in range(TRIES):
        try:
            data = get(url)
            if not isinstance(data, list):   # an error object (Cert Spotter's rate limit) is no answer
                raise ValueError(f"not a list: {str(data)[:100]}")
            dates = sorted(e["not_before"][:10] for e in data if e.get("not_before"))
            return dates[0] if dates else ""
        except (HTTPError, URLError, TimeoutError, ConnectionError, ValueError, OSError, TypeError, KeyError):
            sleep(5 * (attempt + 1))
    return None


def first_cert(name: str, get: Callable[[str], list] = _get, sleep=time.sleep) -> tuple[str | None, str]:
    """(date or "" or None, the source that gave the date: "crt.sh", "certspotter" or "")."""
    crt = _earliest(CRTSH_URL.format(quote(name)), get, sleep)
    if crt:
        return crt, "crt.sh"
    cs = _earliest(CERTSPOTTER_URL.format(quote(name)), get, sleep)
    if cs:
        return cs, "certspotter"
    return ("" if crt == "" and cs == "" else None), ""


def first_certs(names: list[str], get: Callable[[str], list] = _get,
                sleep=time.sleep) -> tuple[dict[str, str | None], dict[str, str]]:
    """({name: date, "" or None}, {name: source})."""
    dates, sources = {}, {}
    for i, n in enumerate(names):
        if i:
            sleep(PACE_SECONDS)
        dates[n], sources[n] = first_cert(n, get, sleep)
    return dates, sources
