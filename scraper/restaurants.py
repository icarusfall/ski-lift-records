"""On-mountain restaurants for the lift map, from each resort's own list.

    python -m scraper.restaurants --fetch              # every configured resort
    python -m scraper.restaurants --fetch val-disere
    python -m scraper.restaurants --status

Sources are configured in config/restaurants.json. The resort's curated list
decides what counts as "on the mountain": OpenStreetMap has the places, but
neither altitude nor distance from a piste separates a mountain restaurant
from a village one (Tignes' villages are at 2,100 m; Val d'Isère's Le Fornet
restaurants sit beside a piste at the village edge). OSM also carries phone
numbers for few mountain restaurants and menu links for none, while the
tourist office's list has a phone for every one.

Altitude is sampled from the local DEM at ingest, as for the lifts: the
deployed app has no DEM and Mapbox cannot be asked for it.

A restaurant that drops off the resort's list is deleted rather than kept,
so the map never shows somewhere the resort no longer lists. The job is
light (a page or two per resort) and is meant to be run by hand a few times a
season, not on the collection cron.
"""
import json
from datetime import date
import re
import sys
import time
from pathlib import Path

import requests

from .db import cursor

CONFIG = Path(__file__).resolve().parent.parent / "config" / "restaurants.json"
HEADERS = {"User-Agent": "ski-lift-records/1.0 (hobby ski research; contact via github icarusfall)"}
PAUSE_S = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS mountain_restaurants (
    resort_id     VARCHAR(50) NOT NULL REFERENCES resorts(id),
    source        VARCHAR(100) NOT NULL,
    source_id     VARCHAR(50) NOT NULL,
    name          VARCHAR(200) NOT NULL,
    lat           DOUBLE PRECISION NOT NULL,
    lon           DOUBLE PRECISION NOT NULL,
    ele_m         INTEGER,
    phone         VARCHAR(50),
    website       TEXT,
    menu_url      TEXT,
    page_url      TEXT,
    address       TEXT,
    opens         DATE,
    closes        DATE,
    description   TEXT,
    fetched_at    TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (resort_id, source, source_id)
);
"""


def load_config() -> dict:
    with open(CONFIG, encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def _tel(number: str | None) -> str | None:
    """A dialable form: '04 79 06 07 17' -> '+33479060717' (French numbers)."""
    if not number:
        return None
    digits = re.sub(r"[^\d+]", "", number)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("0"):
        digits = "+33" + digits[1:]
    return digits or None


def _season(item: dict) -> tuple[str | None, str | None]:
    """The opening period under way, or else the next to start.

    A restaurant can list a winter and a summer period; the latest-ending one
    is the summer, which is the wrong answer for a skier in November.
    """
    today = date.today().isoformat()
    spans = [((p.get("startDate") or "")[:10], (p.get("endDate") or "")[:10])
             for p in (item.get("openingPeriods") or {}).get("periods") or []]
    spans = [(a, b) for a, b in spans if a and b and b >= today]
    if not spans:
        return None, None
    return min(spans)


def woody_playlist(cfg: dict) -> list[dict]:
    """Every page of a Woody/Apidae playlist feed."""
    out, page = [], 1
    while True:
        url = cfg["url"] + (f"?page={page}" if page > 1 else "")
        resp = requests.get(url, headers={**HEADERS, "Referer": cfg.get("page", "")}, timeout=30)
        resp.raise_for_status()
        d = resp.json()
        for it in d.get("items", []):
            gps = it.get("gps") or {}
            try:
                lat, lon = float(gps["latitude"]), float(gps["longitude"])
            except (KeyError, TypeError, ValueError):
                continue        # nothing to put on a map
            opens, closes = _season(it)
            out.append({
                "source_id": str(it["sheetId"]),
                "name": (it.get("title") or "").strip(),
                "lat": lat, "lon": lon,
                "phone": (it.get("phone") or {}).get("number"),
                "website": it.get("website"),
                "page_url": it.get("link"),
                "address": re.sub(r"\s+", " ", it.get("address") or "").strip() or None,
                "opens": opens, "closes": closes,
                "description": (it.get("slogan") or it.get("description") or "").strip() or None,
            })
        if not d.get("hasNextPage"):
            return out
        page += 1
        time.sleep(PAUSE_S)


PARSERS = {"woody_playlist": woody_playlist}


def fetch_resort(resort_id: str, cfg: dict) -> int:
    from .elevation import elevation     # local DEM; data/dem must exist
    rows = PARSERS[cfg["parser"]](cfg)
    source = cfg["url"].split("/")[2]
    menus = cfg.get("menus") or {}
    for r in rows:
        ele = elevation(r["lat"], r["lon"])
        r["ele_m"] = round(ele) if ele is not None else None
        r["menu_url"] = menus.get(r["source_id"])
    with cursor() as cur:
        cur.execute(SCHEMA)
        cur.execute("DELETE FROM mountain_restaurants WHERE resort_id = %s AND source = %s",
                    (resort_id, source))
        for r in rows:
            cur.execute("""
                INSERT INTO mountain_restaurants
                    (resort_id, source, source_id, name, lat, lon, ele_m, phone, website,
                     menu_url, page_url, address, opens, closes, description)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (resort_id, source, r["source_id"], r["name"], r["lat"], r["lon"], r["ele_m"],
                  r["phone"], r["website"], r["menu_url"], r["page_url"], r["address"],
                  r["opens"], r["closes"], r["description"]))
    return len(rows)


def fetch(resort_filter: str | None = None) -> int:
    cfg = load_config()
    todo = {k: v for k, v in cfg.items() if resort_filter in (None, k)}
    if not todo:
        print(f"No restaurant source configured for '{resort_filter}'")
        return 1
    for i, (rid, c) in enumerate(todo.items()):
        if i:
            time.sleep(PAUSE_S)
        try:
            print(f"  {rid:<18} {fetch_resort(rid, c):>3} restaurants from {c.get('list', c['url'])}")
        except Exception as e:
            print(f"  {rid:<18} FAILED: {e}")
    return 0


def status() -> int:
    with cursor() as cur:
        cur.execute(SCHEMA)
        cur.execute("""
            SELECT resort_id, COUNT(*) n, COUNT(phone) phones, COUNT(website) sites,
                   COUNT(menu_url) menus, MIN(ele_m) lo, MAX(ele_m) hi, MAX(fetched_at) at
            FROM mountain_restaurants GROUP BY 1 ORDER BY 1
        """)
        for r in cur.fetchall():
            print(f"  {r['resort_id']:<18} {r['n']:>3} restaurants  {r['phones']} phones  "
                  f"{r['sites']} websites  {r['menus']} menus  {r['lo']}-{r['hi']} m  ({r['at']:%d %b %Y})")
    return 0


def main():
    args = sys.argv[1:]
    if args[:1] == ["--fetch"]:
        return fetch(args[1] if len(args) > 1 else None)
    if args[:1] == ["--status"]:
        return status()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
