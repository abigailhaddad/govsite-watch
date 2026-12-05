"""A tiny repo root with registry and certificate-log snapshots, for building weeks without the network."""
from __future__ import annotations

import csv
import gzip
import io
import json
from pathlib import Path

import pytest

FIELDS = ["Domain name", "Domain type", "Organization name", "Suborganization name", "City", "State",
          "Security contact email"]
WATCH = {
    "watched_orgs": ["Department of Homeland Security", "Executive Office of the President",
                     "United States Postal Service"],
    "extra_roots": ["usps.com"],
    "extra_root_orgs": {"usps.com": "United States Postal Service"},
}
DHS, EOP = "Department of Homeland Security", "Executive Office of the President"


class Repo:
    def __init__(self, root: Path):
        self.root = root
        (root / "config").mkdir()
        (root / "config" / "watchlist.json").write_text(json.dumps(WATCH))
        (root / "snapshots" / "dotgov").mkdir(parents=True)
        (root / "snapshots" / "ct").mkdir(parents=True)
        self.manifest = []

    def dotgov(self, date: str, domains: dict[str, tuple[str, str]]):
        """domains: name -> (org, suborg)."""
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=FIELDS)
        w.writeheader()
        for name, (org, sub) in sorted(domains.items()):
            w.writerow({"Domain name": name, "Domain type": "Federal - Executive", "Organization name": org,
                        "Suborganization name": sub, "City": "Washington", "State": "DC",
                        "Security contact email": "(blank)"})
        f = f"dotgov-{date}.csv.gz"
        (self.root / "snapshots" / "dotgov" / f).write_bytes(gzip.compress(buf.getvalue().encode()))
        self.manifest.append({"captured": date, "sha256": "x", "domains": len(domains), "file": f})
        (self.root / "snapshots" / "dotgov" / "manifest.json").write_text(json.dumps(self.manifest))

    def ct(self, date: str, hosts: dict[str, list[str]]):
        (self.root / "snapshots" / "ct" / f"ct-{date}.json.gz").write_bytes(gzip.compress(json.dumps(hosts).encode()))

    def state(self, last_checked: dict[str, str]):
        (self.root / "state.json").write_text(json.dumps(
            {d: {"hostnames": [], "sha256": "x", "count": 0, "last_checked": v} for d, v in last_checked.items()}))


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)
