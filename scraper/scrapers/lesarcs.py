"""
Scraper for Les Arcs' own live board, after the lesarcs.com redesign:

    https://www.lesarcs.com/en/practical-guide-les-arcs/ski-resorts-and-ski-lifts

The old TYPO3 page (en.lesarcs.com/lifts-slopes-status, scrapers/kgpistes.py)
now redirects here and the kg-pistes markup is gone, so every run from at
least 20 Nov 2026 recorded "No lift data found". The new page is server
rendered:

    [data-live-ski-lifts-component="sector"]   one per sector ("ARC 1600")
      li.LiveSkiLiftItem[data-item-type="lift"]   (trails are "trail")
        .LiveSkiLiftItem-name        "Aiguille Rouge"
        svg use[href$="#gondola-fill"]   the lift type
        .LiveSkiLiftItem-status[data-status]   "closed" on 30 Nov 2026 (pre-season)
        .LiveSkiLiftItem-message     e.g. "Every 30 min"

and the page header carries "Updated on 30/11/26 à 15h36".

Names: the new site writes "Aiguille Rouge" where the old board (and so the
lift history, geometry matches and lift_kinds.json) had "AIGUILLE ROUGE".
Lifts are stored by exact name, so names are put back into capitals, and the
two old names that were not all capitals are mapped explicitly. On 30 Nov
2026 that joined 51 of the 52 lifts to their history; "Televillage" is new
and LONZAGNE (last seen 25 Apr 2026) is gone. Renames are never merged
automatically, so Televillage is simply recorded as a new lift.
"""

import re
from datetime import date

import requests
from bs4 import BeautifulSoup

from .base import LiftStatus, ResortSnapshot, normalise_status

URL = "https://www.lesarcs.com/en/practical-guide-les-arcs/ski-resorts-and-ski-lifts"
STALE_AFTER_DAYS = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)",
    "Accept-Language": "en-GB,en;q=0.9",
}

# Names the old board did not write in capitals, so .upper() alone would split
# them from their history.
OLD_NAMES = {
    "1ERE GLISSE 1800": "1ere GLISSE 1800",
    "1ERS VIRAGES 1800": "1ers VIRAGES 1800",
}

STATUS = {"open": "open", "closed": "closed"}


def _name(text: str) -> str:
    up = re.sub(r"\s+", " ", text).strip().upper()
    return OLD_NAMES.get(up, up)


def _updated(text: str) -> date | None:
    m = re.search(r"Updated on (\d{1,2})/(\d{1,2})/(\d{2,4})", text)
    if not m:
        return None
    d, mo, y = (int(g) for g in m.groups())
    try:
        return date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None


def scrape(resort_id: str = "les-arcs", url: str = URL) -> ResortSnapshot:
    snapshot = ResortSnapshot(resort_id=resort_id, source="lesarcs.com")
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
    except Exception as e:
        snapshot.error = str(e)
        return snapshot

    for li in soup.select('li.LiveSkiLiftItem[data-item-type="lift"]'):
        name_el = li.select_one(".LiveSkiLiftItem-name")
        name = _name(name_el.get_text(" ", strip=True)) if name_el else ""
        if not name:
            continue
        st = li.select_one(".LiveSkiLiftItem-status")
        raw = (st.get("data-status") if st else "") or ""
        msg = li.select_one(".LiveSkiLiftItem-message")
        msg = msg.get_text(" ", strip=True) if msg else ""
        icon = li.select_one("use")
        kind = (icon.get("href", "") if icon else "").rsplit("#", 1)[-1].replace("-fill", "")
        # Never drop a lift: an unexpected status word is recorded as unknown.
        snapshot.lifts.append(LiftStatus(
            name=name,
            status=STATUS.get(raw) or normalise_status(raw),
            raw_status=(f"{raw} - {msg}" if msg else raw)[:100],
            lift_type=kind))

    updated = _updated(soup.get_text(" ", strip=True))
    if not snapshot.lifts:
        snapshot.error = "lesarcs.com listed no lifts - page structure may have changed"
    elif updated is None:
        snapshot.lifts = []
        snapshot.error = "No 'Updated on' date on lesarcs.com - treated as stale"
    elif (date.today() - updated).days > STALE_AFTER_DAYS:
        snapshot.lifts = []
        snapshot.error = f"lesarcs.com board is stale (updated {updated})"
    return snapshot
