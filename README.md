# govsite-watch

Daily check for new federal websites under the orgs listed in `config/watchlist.json` (see that file for the current list; nothing about who/what it covers is duplicated here), and a weekly email of what it found: "Federal web and code", a topic of the Federal Data Stories newsletter. The email also has a GitHub section: the week's commits and pull requests in federal agencies' public GitHub organizations, from the [federal GitHub activity tracker](https://github.com/abigailhaddad/government_github), and the public repositories they created.

## Links

- Newsletter topic and past editions: [data-stories.abigailhaddad.com/govsite/](https://data-stories.abigailhaddad.com/govsite/)
- How the email is made: [data-stories.abigailhaddad.com/govsite/#how](https://data-stories.abigailhaddad.com/govsite/#how)
- Sign up: [data-stories.abigailhaddad.com/#subscribe](https://data-stories.abigailhaddad.com/#subscribe)

## Daily check

- **`dotgov_snapshot.py`** reads CISA's registry of `.gov` domains ([cisagov/dotgov-data](https://github.com/cisagov/dotgov-data)) and records new or dropped domains for those organizations.
- **`ct_snapshot.py`** asks [crt.sh](https://crt.sh), which indexes Certificate Transparency logs, for every hostname with a TLS certificate under the watched domains, and records new ones. `usps.com` is added by hand because it isn't in the `.gov` registry.

`.github/workflows/check.yml` runs both daily and commits a snapshot when something changed. The first run only records a baseline. It used to open an issue for each change; the weekly email replaces that.

## Weekly email

[src/govsite_weekly/](src/govsite_weekly/) reads the snapshots for one Monday-to-Sunday week and builds the email; [.github/workflows/weekly.yml](.github/workflows/weekly.yml) sends it through [topic-mail](https://github.com/abigailhaddad/topic-mail). Wording is in [text.yaml](src/govsite_weekly/text.yaml). No model is called.

## What a row means

A new hostname means a certificate was issued for it. It doesn't tell you what's on the site. Sites that reuse a wildcard certificate or use a private CA won't show up.

crt.sh doesn't return the same hostnames for a domain every day, so the daily diff shows names dropping out and coming back. The weekly email counts a hostname as new only if no earlier snapshot has it. crt.sh also sometimes answers an exact-name query with nothing when it does have a certificate, so an empty answer isn't proof a name is new.

The registry snapshots keep only the watched organizations' rows, so a domain moved to another organization looks like a drop in the daily diff. The weekly email checks CISA's current file and says which domains moved and which left the registry.

## Run it

```
python dotgov_snapshot.py
python ct_snapshot.py   # slow: one crt.sh query per domain, paced to be polite

pip install -e ".[test]"
govsite-weekly --out out                       # dry run for the last full week, sends nothing
govsite-weekly --week 2026-11-23 --offline     # no crt.sh or registry lookups
pytest
```
