"""
Scraper for the Stubai Glacier via its "Open facilities" page:

    https://www.stubaier-gletscher.com/en/stubai-live/open-facilities/

Server-rendered (TYPO3 + Feratel). The first table.contenttable--status is
the lifts: one <tr> per lift, the status as a Font Awesome icon in the first
cell, the lift-type icon (img.liftIcon) in the second, the name in the third.
The page's legend gives the icon meanings:

    fa-check  open
    fa-tilde  in preparation
    fa-xmark  closed

25 lifts on 27 Nov 2026 (bergfex counted 26 in season 1). The page is stamped
"last update: 27.11.26 13:00"; a board older than STALE_AFTER_DAYS is reported
as an error so a frozen page is never stored as a live one.
"""

import re
from datetime import date

import requests
from bs4 import BeautifulSoup

from .base import LiftStatus, ResortSnapshot, normalise_status

URL = "https://www.stubaier-gletscher.com/en/stubai-live/open-facilities/"
STALE_AFTER_DAYS = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)",
    "Accept-Language": "en,de;q=0.8",
}

ICONS = {"fa-check": "open", "fa-tilde": "in preparation", "fa-xmark": "closed"}


def _board_date(text: str) -> date | None:
    m = re.search(r"last update:\s*(\d{1,2})\.(\d{1,2})\.(\d{2})", text, re.I)
    if not m:
        return None
    try:
        return date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def scrape(resort_id: str = "stubai") -> ResortSnapshot:
    snapshot = ResortSnapshot(resort_id=resort_id, source="stubaier-gletscher.com")
    try:
        resp = requests.get(URL, headers=HEADERS, timeout=25)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
    except Exception as e:
        snapshot.error = str(e)
        return snapshot

    updated = _board_date(soup.get_text(" ", strip=True))
    if updated is None:
        snapshot.error = "No update date on the Stubai board"
        return snapshot
    age = (date.today() - updated).days
    if age > STALE_AFTER_DAYS:
        snapshot.error = f"Stubai board is stale (last updated {updated}, {age} days ago)"
        return snapshot

    table = next((t for t in soup.select("table.contenttable--status")
                  if t.select_one("img.liftIcon")), None)
    if table is None:
        snapshot.error = "No Stubai lift table on the page - structure changed?"
        return snapshot

    for tr in table.select("tr"):
        cells = tr.find_all("td")
        if len(cells) < 3:
            continue
        name = cells[2].get_text(" ", strip=True)
        if not name:
            continue
        icon = cells[0].find("i")
        classes = icon.get("class", []) if icon else []
        raw = next((ICONS[c] for c in classes if c in ICONS), " ".join(classes))
        # Never drop a lift: an icon we don't know is recorded as unknown.
        snapshot.lifts.append(LiftStatus(
            name=name, status=normalise_status(raw), raw_status=raw,
            lift_type=name.split()[0] if name.startswith("3S ") else ""))

    if not snapshot.lifts:
        snapshot.error = "Stubai lift list was empty"
    return snapshot
