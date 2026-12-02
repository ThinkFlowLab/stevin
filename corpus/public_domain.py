"""Whether a work may be downloaded as out of copyright: decided by code from what the record and
the library say, never by a model. A work is taken as out of copyright when the Internet Archive says so of its scan
(`possible-copyright-status` NOT_IN_COPYRIGHT), or when it was published before 1931: in the United States a work
published before 1931 is in the public domain from 1 January 2026 (95 years after publication, 17 U.S.C. § 304; the
year rolls on each 1 January). Elsewhere the term runs from the author's death (70 years in the European Union), which
no record here gives, so the year is a rule of thumb that holds for the works it is meant for: Euler, Plateau, Riemann.

Nothing else is downloaded, and the page says why."""

from __future__ import annotations

import time


def us_cutoff(today: float | None = None) -> int:
    """The first year of publication still in copyright in the United States: 95 years before this one."""
    return time.localtime(today if today is not None else time.time()).tm_year - 95


def out_of_copyright(year: object, library_status: object = None, *, today: float | None = None) -> tuple[bool, str]:
    """(may be downloaded, why in plain words: the page's licence line or the reason it was not downloaded)."""
    if isinstance(library_status, str) and library_status.strip().upper() == "NOT_IN_COPYRIGHT":
        return True, "public domain: the Internet Archive marks the scan NOT_IN_COPYRIGHT"
    cutoff = us_cutoff(today)
    if isinstance(year, int) and not isinstance(year, bool) and 1450 <= year < cutoff:
        return True, f"public domain: published in {year}, before {cutoff}"
    if isinstance(year, int) and not isinstance(year, bool):
        return False, f"published in {year}: possibly still in copyright, so not downloaded"
    return False, "no year of publication: not known to be out of copyright, so not downloaded"
