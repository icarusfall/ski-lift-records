"""
Scraper for resorts publishing a Skiplan export, starting with Alpe d'Huez:

    https://s3.alpilink.cloud/surf-public/internet/import/meteos/200/meteo_200.json

The same file feeds the snow step (snow.py's skiplan parser). Lifts are in

    SKIPLAN.STATION[0].ETATS.SECTEUR[]      .Nom "Alpe d'Huez<br />Pic Blanc"
        .REMONTEE[]                         .Nom "Herpie", .Etat "O" | "F"

and the file is stamped SKIPLAN.DATEINFO "27/11/2026 11:22".

Two traps, both measured on Alpe d'Huez on 27 Nov 2026 (89 rows):
- Some sectors are overlays, not places: "Première Glisse" and "Débutants"
  re-list the beginner lifts of the other sectors, and a lift on a sector
  boundary (Pic Blanc 1 et 2, Poutran) appears under both. A name already seen
  in an earlier sector is the same lift, so it is kept once.
- Within one sector a name can genuinely repeat (Oz-Vaujany has two Alpette,
  two Olmet, two Montfrais: a gondola and a chair or drag of the same name).
  The export gives no type to tell them apart, so the second is kept as
  "Alpette (2)" rather than collapsed through UNIQUE (resort_id, name).
"exclude_sectors" in the resort's config drops sectors that are not skiing
(Alpe d'Huez's "Espaces ludiques" is the rail luge).

That leaves 64 lifts; Skiplan's own headline (METEO.INDICES REMONTEES.total)
says 68, and bergfex counted 68-83 in season 1.
"""

import re
from collections import Counter
from datetime import date

import requests

from .base import LiftStatus, ResortSnapshot, normalise_status

STALE_AFTER_DAYS = 2

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)"}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", " / ", text or "")).strip()


def _file_date(text: str) -> date | None:
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", text or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def scrape(resort_id: str, url: str, exclude_sectors: list[str] | None = None) -> ResortSnapshot:
    snapshot = ResortSnapshot(resort_id=resort_id, source=url.split("/")[2])
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.raise_for_status()
        root = resp.json()["SKIPLAN"]
        sectors = root["STATION"][0]["ETATS"]["SECTEUR"]
    except Exception as e:
        snapshot.error = f"{type(e).__name__}: {e}"
        return snapshot

    updated = _file_date(root.get("DATEINFO", ""))
    if updated is None:
        snapshot.error = "No DATEINFO in the Skiplan export"
        return snapshot
    age = (date.today() - updated).days
    if age > STALE_AFTER_DAYS:
        snapshot.error = f"Skiplan export is stale (last updated {updated}, {age} days ago)"
        return snapshot

    excluded = {_clean(s).lower() for s in (exclude_sectors or [])}
    seen: set[str] = set()
    for sector in sectors:
        if _clean(sector.get("Nom", "")).lower() in excluded:
            continue
        in_sector: Counter = Counter()
        for lift in sector.get("REMONTEE") or []:
            base = _clean(lift.get("Nom", ""))
            if not base:
                continue
            in_sector[base] += 1
            name = base if in_sector[base] == 1 else f"{base} ({in_sector[base]})"
            if name in seen:
                continue  # an overlay sector re-listing a lift already counted
            seen.add(name)
            raw = (lift.get("Etat") or "").strip()
            # Never drop a lift: an unknown code is recorded as unknown.
            snapshot.lifts.append(LiftStatus(
                name=name, status=normalise_status(raw), raw_status=raw))

    if not snapshot.lifts:
        snapshot.error = "Skiplan export listed no lifts"
    return snapshot
