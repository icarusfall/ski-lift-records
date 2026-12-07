"""
Scraper for Tignes via the tourist office's own Lumiplan proxy on tignes.net,
which feeds https://www.tignes.net/ski/domaine-skiable/ouvertures-temps-reel.

seetignes.com (scrapers/lumiplan.py) kept serving April 2026's closing board
all autumn, so Tignes moved here on 27 Nov 2026. The page loads its board with

    POST https://www.tignes.net/wp-admin/admin-ajax.php
         action=get_lumiplan_data_pistes, saison=hiver, station=653,
         type=details, lang=fr_FR

and the JSON's data.details is HTML: one .secteur-pistes__row per sector
(GRANDE MOTTE, TOVIERE, PALET, AIGUILLE PERCEE). In each, the first
.datas__details holds the lifts, followed by a stamp
"Mise à jour le 23 novembre 2026 - 13h44"; the second holds the pistes.

    .datas__detail-name     "TSD DU BOLLIN - Télésiège débrayable"
    .datas__detail-status   "Ouvert" | "Fermé" (class ouvert | ferme)
    .datas__detail-message  the reason, e.g. "Vent fort en altitude."

The part before " - " matches the names seetignes used, double spaces and all
("TSD  DES MERLES"), so lift history and geometry carry over; whitespace is
deliberately left alone. The closure reason is kept in raw_status
("Fermé - Vent fort en altitude.") because wind closures are what the model
is for.

Station 664 is Val d'Isère on the same proxy (empty before its 28 Nov opening).

Early in the season the board lists only the lifts due to run (14 on 27 Nov,
against 44 on seetignes's full board), so the total grows as sectors open.
A board whose newest lift stamp is not from today (Alpine time) is an error.
It used to be allowed two days, and on 7 Dec 2026 that was found to have let
Tignes's board, frozen at 08:16 on 4 Dec, through as four fresh readings on
5-6 Dec (every lift and message identical). The boards are stamped by about
08:00 local, ahead of the 09:15 morning run, so a live board always has
today's stamp; Val d'Isere's carried stamps through the afternoon.
"""

import re
from datetime import date, datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

from .base import LiftStatus, ResortSnapshot, normalise_status

URL = "https://www.tignes.net/wp-admin/admin-ajax.php"
PAGE = "https://www.tignes.net/ski/domaine-skiable/ouvertures-temps-reel"
# Alpine date. A fixed UTC+1 rather than zoneinfo, whose database the Railway
# image may lack; summer time only moves the date between 22:00 and 23:00 UTC,
# when nothing runs.
ALPS = timezone(timedelta(hours=1))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Referer": PAGE,
}

MONTHS = {m: i for i, m in enumerate(
    ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
     "septembre", "octobre", "novembre", "decembre"], start=1)}


def _stamp(text: str) -> date | None:
    t = text.lower().replace("é", "e").replace("û", "u")
    m = re.search(r"(\d{1,2})\s+([a-z]+)\s+(\d{4})", t)
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
    except ValueError:
        return None


# Val d'Isère's board (station 664) adds two sectors that are not lifts,
# "PIETONS" (walking routes) and "PISTE DE FOND" (cross-country loops), whose
# only block the "first block is the lifts" rule would otherwise read as lifts.
# They are told apart by icon. An unrecognised icon is kept: never drop a lift.
NOT_LIFTS = {"icon-pieton-hiver", "icon-ski1"}


def _name(text: str) -> str:
    """'TSD DU BOLLIN - Télésiège débrayable' -> 'TSD DU BOLLIN'.

    Only a mixed-case ending is a type description. The Val-Tignes link is
    'VAL D'ISERE - TIGNES', all capitals, and that whole string is its name
    (as seevaldisere listed it), so it is kept intact.
    """
    head, sep, tail = text.rpartition(" - ")
    if sep and tail != tail.upper():
        return head.strip()
    return text.strip()


def scrape(resort_id: str = "tignes", station: str = "653") -> ResortSnapshot:
    snapshot = ResortSnapshot(resort_id=resort_id, source="tignes.net")
    try:
        resp = requests.post(URL, headers=HEADERS, timeout=25, data={
            "action": "get_lumiplan_data_pistes", "saison": "hiver",
            "station": station, "type": "details", "lang": "fr_FR"})
        resp.raise_for_status()
        soup = BeautifulSoup((resp.json().get("data") or {}).get("details") or "", "lxml")
    except Exception as e:
        snapshot.error = str(e)
        return snapshot

    stamps = []
    for row in soup.select(".secteur-pistes__row"):
        lifts = row.select_one(".datas__details")  # the first block is the lifts
        if lifts is None:
            continue
        stamp = lifts.find_next_sibling(class_="datas__maj")
        if stamp is not None:
            stamps.append(_stamp(stamp.get_text(" ", strip=True)))
        for d in lifts.select(".datas__detail"):
            name_el = d.select_one(".datas__detail-name")
            if name_el is None:
                continue
            icon = d.find("i")
            if icon is not None and NOT_LIFTS & set(icon.get("class") or []):
                continue
            name = _name(name_el.get_text(strip=True))
            if not name:
                continue
            st = d.select_one(".datas__detail-status")
            word = st.get_text(strip=True) if st else ""
            msg = d.select_one(".datas__detail-message")
            msg = msg.get_text(" ", strip=True) if msg else ""
            raw = f"{word} - {msg}" if msg else word
            # Never drop a lift: unrecognised wording is recorded as unknown.
            snapshot.lifts.append(LiftStatus(
                name=name, status=normalise_status(word), raw_status=raw[:100],
                lift_type=name.split()[0] if name.split()[0].isupper() else ""))

    newest = max((s for s in stamps if s), default=None)
    if not snapshot.lifts:
        snapshot.error = "tignes.net listed no lifts"
    elif newest is None:
        snapshot.lifts = []
        snapshot.error = "No update stamp on the tignes.net board - treated as stale"
    elif newest != datetime.now(ALPS).date():
        snapshot.lifts = []
        snapshot.error = f"tignes.net board is stale (last updated {newest})"
    return snapshot
