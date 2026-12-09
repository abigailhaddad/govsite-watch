"""What each address in the email showed when the email was built: one HTTPS request to https://<name>/.

The line quotes the page's own <title> and description (<meta name="description">, or og:description), so it says
what is living there in the site's words, not ours. When the request ends on another host (a sign-in page, another
agency's site), the line names that host. A name with no DNS address, an HTTP error, or no answer within TIMEOUT
seconds says so. Nothing is inferred from the page beyond those two fields.

A check is one moment: a site that's down that minute reads as not answering, and a site can change the next day.
The email says when the check ran.
"""
from __future__ import annotations

import html
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

TIMEOUT = 15
MAX_BYTES = 300_000
WORKERS = 8
UA = "Mozilla/5.0 (compatible; govsite-watch; +https://github.com/abigailhaddad/govsite-watch)"
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
META = re.compile(r"<meta\b[^>]*>", re.I)
ATTR = re.compile(r"""([a-zA-Z:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def _context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _fetch(url: str) -> tuple[int, str, str]:
    """(status, final URL, body text)."""
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=TIMEOUT, context=_context()) as r:
        return r.status, r.geturl(), r.read(MAX_BYTES).decode("utf-8", "replace")


def _clean(s: str) -> str:
    return " ".join(html.unescape(s or "").split())


def page_fields(body: str) -> tuple[str, str]:
    """(title, description) from a page; "" when missing."""
    t = TITLE.search(body)
    desc = ""
    for tag in META.findall(body):
        attrs = {m.group(1).lower(): m.group(2) if m.group(2) is not None else m.group(3) for m in ATTR.finditer(tag)}
        key = (attrs.get("name") or attrs.get("property") or "").lower()
        if key in ("description", "og:description") and attrs.get("content"):
            desc = desc or attrs["content"]
            if key == "description":
                desc = attrs["content"]
                break
    return _clean(t.group(1)) if t else "", _clean(desc)


def _bare(host: str) -> str:
    host = (host or "").lower()
    return host[4:] if host.startswith("www.") else host


def peek(name: str, fetch: Callable = _fetch) -> dict:
    """{"status": "page" | "elsewhere" | "http_error" | "no_dns" | "no_answer", ...}."""
    try:
        code, final, body = fetch(f"https://{name}/")
    except HTTPError as e:
        return {"status": "http_error", "code": e.code}
    except URLError as e:
        if isinstance(e.reason, socket.gaierror):
            return {"status": "no_dns"}
        return {"status": "no_answer", "error": repr(e.reason)[:200]}
    except Exception as e:   # timeouts, TLS failures, resets: reported as not answering
        return {"status": "no_answer", "error": repr(e)[:200]}
    title, desc = page_fields(body)
    host = urlsplit(final).hostname or ""
    status = "page" if _bare(host) == _bare(name) else "elsewhere"
    return {"status": status, "code": code, "host": host, "url": final, "title": title, "description": desc}


def peek_all(names: list[str], fetch: Callable = _fetch) -> dict[str, dict]:
    names = list(dict.fromkeys(names))
    with ThreadPoolExecutor(WORKERS) as ex:
        return dict(zip(names, ex.map(lambda n: peek(n, fetch), names)))
