"""crt.sh first-certificate dates and the current registry file, without the network."""
from urllib.error import HTTPError

from govsite_weekly import certs, registry


NO_SLEEP = {"sleep": lambda s: None}


def fail(u):
    raise HTTPError(u, 502, "Bad Gateway", {}, None)


def test_first_cert_is_the_earliest_not_before():
    data = [{"not_before": "2026-10-07T00:00:00"}, {"not_before": "2025-01-02T12:00:00"}]
    assert certs.first_cert("x.gov", get=lambda u: data, **NO_SLEEP) == ("2025-01-02", "crt.sh")


def test_cert_spotter_when_crtsh_has_nothing():
    """design.gov on Dec 5: crt.sh empty, Cert Spotter two certificates issued Nov 24."""
    def get(u):
        return [] if "crt.sh" in u else [{"not_before": "2026-11-24T19:00:00Z"}]
    assert certs.first_cert("design.gov", get=get, **NO_SLEEP) == ("2026-11-24", "certspotter")


def test_empty_answer_and_no_answer_are_different():
    assert certs.first_cert("x.gov", get=lambda u: [], **NO_SLEEP) == ("", "")
    calls = []
    assert certs.first_cert("x.gov", get=lambda u: calls.append(u) or fail(u), **NO_SLEEP) == (None, "")
    assert len(calls) == 2 * certs.TRIES
    # crt.sh down, Cert Spotter empty: unknown, not "none"
    assert certs.first_cert("x.gov", get=lambda u: fail(u) if "crt.sh" in u else [], **NO_SLEEP) == (None, "")


def test_an_error_object_is_no_answer():
    def get(u):
        return [] if "crt.sh" in u else {"code": "rate_limited", "message": "slow down"}
    assert certs.first_cert("x.gov", get=get, **NO_SLEEP) == (None, "")


def test_a_502_page_that_isnt_json_is_no_answer():
    def html(u):
        raise ValueError("Expecting value")
    assert certs.first_cert("x.gov", get=html, **NO_SLEEP) == (None, "")


def test_first_certs_asks_exact_names():
    seen = []
    dates, sources = certs.first_certs(["a.gov", "b.x.gov"], get=lambda u: seen.append(u) or [], **NO_SLEEP)
    assert seen == ["https://crt.sh/?q=a.gov&output=json",
                    "https://api.certspotter.com/v1/issuances?domain=a.gov&include_subdomains=false",
                    "https://crt.sh/?q=b.x.gov&output=json",
                    "https://api.certspotter.com/v1/issuances?domain=b.x.gov&include_subdomains=false"]
    assert dates == {"a.gov": "", "b.x.gov": ""}


def test_registry_current():
    csv_bytes = ("﻿Domain name,Domain type,Organization name,Suborganization name\n"
                 "RealFood.gov,Federal - Executive,Department of Health and Human Services,X\n").encode()
    now = registry.current(get=lambda u: csv_bytes)
    assert now["realfood.gov"]["Organization name"] == "Department of Health and Human Services"


def test_registry_unread_is_none():
    def fail(u):
        raise OSError("down")
    assert registry.current(get=fail) is None
    assert registry.current(get=lambda u: b"") is None
