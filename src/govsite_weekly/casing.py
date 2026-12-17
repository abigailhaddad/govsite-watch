"""All-caps text from a source, in sentence case, keeping acronyms (the congress emails' rule, congress-ai-weekly
render.nice_case, cut down to what this email shows).

Only GitHub repository descriptions go through it: an organization writes its own, and some are in capitals
("SAMPLE CODE FOR THE NASA API"). Registry names are never changed. CISA's file has four names in capitals on Dec 5,
2026, and all four are acronyms ("ASCD-CIO", "USCPAHA", "USGS-NWRC", "GSA, CIO.GOV"), which sentence case would break.

Text counts as all caps when at least 80% of its letters are capitals and it has at least three words; anything
else is returned as it is. In all-caps text, a word in ACRONYMS keeps its capitals, as does a word with a digit or a
dot in it ("S3", "CIO.GOV"); every other word is lower case, the first capitalized.
"""
from __future__ import annotations

import re

SHOUTY = 0.8
MIN_WORDS = 3
ACRONYMS = {a.upper(): a for a in (
    "AI", "API", "APIs", "AWS", "CDC", "CFPB", "CISA", "CLI", "CMS", "CSS", "CSV", "CUI", "DHS", "DOD", "DOE", "DOJ",
    "EPA", "FAA", "FBI", "FCC", "FDA", "FEMA", "FHIR", "GIS", "GPU", "GSA", "GUI", "HHS", "HPC", "HTML", "HTTP",
    "ID", "IRS", "IT", "JSON", "LLM", "ML", "NASA", "NCBI", "NIH", "NIST", "NLP", "NOAA", "NPS", "NSA", "OMB", "OPM",
    "OS", "PDF", "REST", "SBA", "SDK", "SQL", "SSA", "TAK", "UI", "URL", "USA", "U.S.", "USDA", "USGS", "UX", "VA",
    "XML", "YAML")}


def _core(w: str) -> str:
    return w.strip("\"'(),.:;!?“”—[]")


def is_shouty(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return (len(text.split()) >= MIN_WORDS and bool(letters)
            and sum(c.isupper() for c in letters) / len(letters) >= SHOUTY)


def calm(text: str) -> str:
    """'SAMPLE CODE FOR THE NASA API' -> 'Sample code for the NASA API'; anything not all caps unchanged."""
    text = " ".join(str(text or "").split())
    if not is_shouty(text):
        return text
    out = []
    for i, w in enumerate(text.split(" ")):
        core = _core(w)
        if core.upper() in ACRONYMS:
            w = w.replace(core, ACRONYMS[core.upper()])
        elif re.search(r"[\d.]", core.strip(".")):
            pass
        else:
            w = w.lower()
            if i == 0:
                w = w[:1].upper() + w[1:]
        out.append(w)
    return " ".join(out)
