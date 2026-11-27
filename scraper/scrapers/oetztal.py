"""
Scraper for the Ötztal resorts (Sölden, Obergurgl-Hochgurgl) via their
"live information" status pages, e.g.

    https://www.soelden.com/en/live-information/status?card=lifts
    https://www.gurgl.com/en/live-information/status?card=lifts

Both sites run the same platform. The page is server-rendered and carries the
whole status board as HTML-escaped JSON in a data-data attribute:

    items[]                       one card each: lifts, tracks, gastronomy, ...
      .detail.type == "lifts"
      .detail.data.open / .total  the headline count ("25 / 31")
      .detail.data.groups{}       one per ski area (Gaislachkogl, Giggijoch,
                                  Glacier; Hochgurgl, Obergurgl)
        .headline                 "Giggijoch 11/12"
        .items[]                  .title "8EUB Gaislachkogl I", .state "open"

Titles start with the lift-type code (8EUB, 4SK, 6SB, SL) where there is one.
Measured 27 Nov 2026 against bergfex's season-1 counts: Sölden 31 lifts (bergfex
31), Gurgl 25 (bergfex 27).

The board carries no update timestamp (the page only says it is "updated daily
from 8.00 am"), so unlike the Lumiplan and Montgenèvre boards a frozen board
cannot be detected here.
"""

import html
import json
import re

import requests

from .base import LiftStatus, ResortSnapshot, normalise_status

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)",
    "Accept-Language": "en,de;q=0.8",
}

_TYPE_CODE = re.compile(r"^\d*[A-Z]{2,4}$")


def _lift_card(page: str) -> dict | None:
    for raw in re.findall(r'data-data="(\{&quot;[^"]*)"', page):
        if "&quot;state&quot;" not in raw:
            continue
        try:
            data = json.loads(html.unescape(raw))
        except ValueError:
            continue
        for item in data.get("items", []):
            detail = item.get("detail") or {}
            if detail.get("type") == "lifts":
                return detail.get("data") or {}
    return None


def scrape(resort_id: str, url: str) -> ResortSnapshot:
    host = re.sub(r"^https?://(www\.)?|/.*$", "", url)
    snapshot = ResortSnapshot(resort_id=resort_id, source=host)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        resp.raise_for_status()
    except Exception as e:
        snapshot.error = str(e)
        return snapshot

    card = _lift_card(resp.text)
    if card is None:
        snapshot.error = f"No lift status card on {host} - structure changed?"
        return snapshot

    for group in (card.get("groups") or {}).values():
        for item in group.get("items", []):
            name = (item.get("title") or "").strip()
            if not name:
                continue
            raw = item.get("state") or ""
            first = name.split()[0]
            # Never drop a lift: unrecognised wording is recorded as unknown.
            snapshot.lifts.append(LiftStatus(
                name=name, status=normalise_status(raw), raw_status=raw,
                lift_type=first if _TYPE_CODE.match(first) else (item.get("icon") or "")))

    if not snapshot.lifts:
        snapshot.error = f"{host} lift list was empty"
    elif card.get("total") and len(snapshot.lifts) != card["total"]:
        # The page's own headline disagrees with the lifts listed: say so
        # rather than store a count that may be missing a group.
        snapshot.error = (f"{host} lists {len(snapshot.lifts)} lifts but its headline "
                          f"says {card.get('open')}/{card['total']}")
    return snapshot
