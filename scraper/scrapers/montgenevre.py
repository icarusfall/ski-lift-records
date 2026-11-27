"""
Scraper for Montgenèvre via montgenevre.com's "Infos Neige" page.

The page is server-rendered by the WordPress "ws-digisnow" plugin and covers
the whole Voie Lactée. Each area is a <details class="sector-details"> whose
<summary> names it (MONTGENEVRE, CLAVIERE, SAUZE D'OULX, SESTRIERE,
SANSICARIO). Only the MONTGENEVRE sector is this resort: bergfex counted 24
lifts here in season 1, against 22 in that sector and 69 across the domain.

Lifts sit in .sector-section.lifts as <li> rows:
    .lift-name   "TSD4 GONDRANS" - the type code (TK, TSF4, TSD4, TC10, TP,
                 TMX) comes first
    .status      "ouvert" | "fermé" | "hors période" | "devrait ouvrir"

The page is dated "Dernière mise à jour : 27/11/26 11h00"; a board older than
STALE_AFTER_DAYS is reported as an error, as for the Lumiplan boards, so a
frozen page is never stored as a live one.
"""

import re
from datetime import date

import requests
from bs4 import BeautifulSoup

from .base import LiftStatus, ResortSnapshot, normalise_status

URL = "https://montgenevre.com/hiver/en-direct/infos-neige"
SECTOR = "MONTGENEVRE"
STALE_AFTER_DAYS = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}


def _board_date(soup) -> date | None:
    m = re.search(r"mise à jour\s*:\s*(\d{1,2})/(\d{1,2})/(\d{2})",
                  soup.get_text(" ", strip=True), re.I)
    if not m:
        return None
    try:
        return date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def scrape(resort_id: str = "montgenevre") -> ResortSnapshot:
    snapshot = ResortSnapshot(resort_id=resort_id, source="montgenevre.com")
    try:
        resp = requests.get(URL, headers=HEADERS, timeout=25)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
    except Exception as e:
        snapshot.error = str(e)
        return snapshot

    updated = _board_date(soup)
    if updated is None:
        snapshot.error = "No update date on the Montgenèvre board"
        return snapshot
    age = (date.today() - updated).days
    if age > STALE_AFTER_DAYS:
        snapshot.error = f"Montgenèvre board is stale (last updated {updated}, {age} days ago)"
        return snapshot

    # The first sector with a lift list named MONTGENEVRE; the name recurs
    # further down for activities and luge, which have no lifts section.
    section = None
    for det in soup.select("details.sector-details"):
        name = det.summary.get_text(" ", strip=True).upper() if det.summary else ""
        if name == SECTOR and det.select_one(".sector-section.lifts"):
            section = det.select_one(".sector-section.lifts")
            break
    if section is None:
        snapshot.error = "No Montgenèvre lift list on the page - structure changed?"
        return snapshot

    for li in section.select("li"):
        name_el, status_el = li.select_one(".lift-name"), li.select_one(".status")
        name = name_el.get_text(" ", strip=True) if name_el else ""
        if not name:
            continue
        raw = status_el.get_text(" ", strip=True) if status_el else ""
        # Never drop a lift: unrecognised wording is recorded as unknown.
        snapshot.lifts.append(LiftStatus(
            name=name, status=normalise_status(raw), raw_status=raw,
            lift_type=name.split()[0] if " " in name else ""))

    if not snapshot.lifts:
        snapshot.error = "Montgenèvre lift list was empty"
    return snapshot
