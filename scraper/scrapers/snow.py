"""
Snow depth from each resort's own report, independent of its lift scraper.

Until 17 Nov 2026 every resort's depth came from bergfex. Bergfex then put a
Cloudflare bot check in front of its pages (every request gets a 403), and the
project does not work around bot checks. So depths now come from the resorts
themselves, configured per resort in resorts.json:

    "snow": {"parser": "snowflake", "url": "https://..."}

The resort's own report wins over bergfex whenever it gives a figure.

Which figure is which: resorts publish depth at two to four named points.
"mountain" is the highest point the resort reports and "valley" the lowest,
always the same points for a given resort, so a series never jumps between
stations. The points used are named in each parser and in resorts.json.

A report the resort has not updated for STALE_AFTER_DAYS is not used: out of
season several of these pages keep serving last spring's figures.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ski-lift-records/1.0; hobby research)",
    "Accept-Language": "en-GB,en;q=0.9",
}
TIMEOUT = 25
STALE_AFTER_DAYS = 7

_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}


@dataclass
class SnowReport:
    source: str
    mountain_cm: int | None = None
    valley_cm: int | None = None
    mountain_alt_m: int | None = None
    valley_alt_m: int | None = None
    updated: date | None = None
    error: str | None = None

    @property
    def usable(self) -> bool:
        return not self.error and (self.mountain_cm is not None or self.valley_cm is not None)


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers={**HEADERS, **kw.pop("headers", {})}, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


def _cm(text: str | None) -> int | None:
    m = re.search(r"(\d{1,4})", text or "")
    return int(m.group(1)) if m else None


def _pick(points: list[tuple[int, int | None]], rep: SnowReport) -> SnowReport:
    """Highest point to mountain, lowest to valley. points = [(altitude, cm)]."""
    points = sorted(points)
    if points:
        rep.valley_alt_m, rep.valley_cm = points[0]
        if len(points) > 1:
            rep.mountain_alt_m, rep.mountain_cm = points[-1]
    return rep


# ---------------------------------------------------------------- parsers

def snowflake(url: str) -> SnowReport:
    """Raccourci "Woody" resort sites (valdisere.com and others).

    Each measuring point is a "Total snow depth" block whose value span
    carries data-snowflake-live="snowdepth-summary-min-snow" and the altitude
    in w-tooltip-down ("1800m"). The block's footer has
    "Updated: 27 November 2026 - 08:57".
    """
    rep = SnowReport(source=url.split("/")[2])
    try:
        soup = BeautifulSoup(_get(url).text, "lxml")
    except Exception as e:
        rep.error = str(e)
        return rep
    points = []
    for span in soup.select('[data-snowflake-live="snowdepth-summary-min-snow"]'):
        alt = _cm(span.get("w-tooltip-down"))
        cm = _cm(span.get_text(" ", strip=True))
        if alt is not None and cm is not None and (alt, cm) not in points:
            points.append((alt, cm))
    for el in soup.select('[data-snowflake-live="last-modified"]'):
        m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", el.get_text(" ", strip=True))
        if m and m.group(2).lower() in _MONTHS:
            d = date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
            rep.updated = max(rep.updated or d, d)
    if not points:
        rep.error = "no snow depth on the page"
    return _pick(points, rep)


def lesmenuires(low_alt: str) -> SnowReport:
    """api.lesmenuires.com snow.json: depths at 1450, 1850 and 2900 m.

    Les Menuires' own site pairs 1850 (village) with 2900; Saint-Martin's
    pairs 1450 with 2900. Values are null before the season opens.
    """
    rep = SnowReport(source="api.lesmenuires.com")
    try:
        d = _get("https://api.lesmenuires.com/get/json/snow.json",
                 headers={"Referer": "https://lesmenuires.com/"}).json()
    except Exception as e:
        rep.error = str(e)
        return rep
    depth = (d.get("snow") or {}).get("snow_depth") or {}
    rep.valley_alt_m, rep.valley_cm = int(low_alt), depth.get(low_alt)
    rep.mountain_alt_m, rep.mountain_cm = 2900, depth.get("2900")
    try:
        rep.updated = datetime.strptime(d.get("date", "")[:10], "%Y-%m-%d").date()
    except ValueError:
        pass
    return rep


def laplagne() -> SnowReport:
    """ouvertures.la-plagne.com datas_dynamics.json, the lift scraper's feed.

    "snow" holds snowTotal per weather point; "weather" names each point and
    gives its altitude (Village 1250, Station 2000, LIVE 3000) and date.
    """
    rep = SnowReport(source="ouvertures.la-plagne.com")
    try:
        d = _get("https://ouvertures.la-plagne.com/datas_dynamics.json",
                 headers={"Referer": "https://en.la-plagne.com/"}).json()
    except Exception as e:
        rep.error = str(e)
        return rep
    meta = {w["id"]: w for w in d.get("weather", [])}
    points = []
    for s in d.get("snow", []):
        w = meta.get(s.get("id"))
        if w and w.get("altitude") and s.get("snowTotal") is not None:
            points.append((int(w["altitude"]), int(s["snowTotal"])))
            try:
                rep.updated = datetime.strptime(w.get("date", ""), "%Y-%m-%d").date()
            except ValueError:
                pass
    return _pick(points, rep)


def saasfee() -> SnowReport:
    """saas-fee.ch: "Snow depth" cards with "At 1'800m" footers.

    Points: Saas-Fee village 1800, ski slopes 2500 (often blank),
    Mittelallalin 3500. The page carries no date; it is the live lift page.
    """
    rep = SnowReport(source="saas-fee.ch")
    try:
        soup = BeautifulSoup(_get("https://www.saas-fee.ch/en/open-lifts/saas-fee").text, "lxml")
    except Exception as e:
        rep.error = str(e)
        return rep
    points = []
    for card in soup.select(".saasfee-card"):
        head = card.select_one(".__header")
        if not head or "snow depth" not in head.get_text(" ", strip=True).lower():
            continue
        cm = _cm(card.select_one(".__label").get_text(" ", strip=True) if card.select_one(".__label") else "")
        foot = card.select_one(".__footer")
        alt = _cm((foot.get_text("", strip=True) if foot else "").replace("'", "").replace("’", ""))
        if alt is not None and cm is not None:
            points.append((alt, cm))
    rep.updated = date.today()
    if not points:
        rep.error = "no snow depth on the page"
    return _pick(points, rep)


def skiarlberg(slug: str) -> SnowReport:
    """skiarlberg.at snow & avalanche report for st-anton or lech-zuers."""
    url = f"https://www.skiarlberg.at/en/{slug}/live-info/snow-avalanche-report"
    rep = SnowReport(source="skiarlberg.at")
    try:
        text = BeautifulSoup(_get(url).text, "lxml").get_text(" ", strip=True)
    except Exception as e:
        rep.error = str(e)
        return rep
    text = re.sub(r"\s+", " ", text)
    # The report block: "Snow depth Valley 15 cm Mountain 75 cm". The page
    # header's "75 cm on the mountain" teaser is the fallback for the top.
    block = re.search(r"Snow depth Valley (\d{1,4})\s*cm Mountain (\d{1,4})\s*cm", text, re.I)
    if block:
        rep.valley_cm, rep.mountain_cm = int(block.group(1)), int(block.group(2))
    else:
        mtn = re.search(r"(\d{1,4})\s*cm\s+on the mountain", text, re.I)
        rep.mountain_cm = int(mtn.group(1)) if mtn else None
    rep.updated = date.today()
    if rep.mountain_cm is None and rep.valley_cm is None:
        rep.error = "no snow depth on the page"
    return rep


def digisnow(url: str) -> SnowReport:
    """WordPress "ws-digisnow" plugin (montgenevre.com/hiver/en-direct/infos-neige).

    .ws-digisnow-snow holds one .zone per point ("Bas station", "Haut station")
    with no altitude given; "Dernière mise à jour : 27/11/26 11h00" dates it.
    """
    rep = SnowReport(source=url.split("/")[2])
    try:
        soup = BeautifulSoup(_get(url).text, "lxml")
    except Exception as e:
        rep.error = str(e)
        return rep
    box = soup.select_one(".ws-digisnow-snow")
    if not box:
        rep.error = "no snow block on the page"
        return rep
    for zone in box.select(".zone"):
        title = zone.select_one(".zone-title")
        cm = _cm(zone.select_one(".snow-amount-value").get_text(" ", strip=True)
                 if zone.select_one(".snow-amount-value") else None)
        name = (title.get_text(" ", strip=True) if title else "").lower()
        if "haut" in name:
            rep.mountain_cm = cm
        elif "bas" in name:
            rep.valley_cm = cm
    m = re.search(r"mise à jour\s*:\s*(\d{1,2})/(\d{1,2})/(\d{2})", soup.get_text(" ", strip=True), re.I)
    if m:
        rep.updated = date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return rep


PARSERS = {
    "digisnow": lambda cfg: digisnow(cfg["url"]),
    "snowflake": lambda cfg: snowflake(cfg["url"]),
    "lesmenuires": lambda cfg: lesmenuires(cfg["low_alt"]),
    "laplagne": lambda cfg: laplagne(),
    "saasfee": lambda cfg: saasfee(),
    "skiarlberg": lambda cfg: skiarlberg(cfg["slug"]),
}


def fetch(cfg: dict) -> SnowReport:
    parser = PARSERS.get(cfg.get("parser"))
    if parser is None:
        return SnowReport(source="?", error=f"unknown snow parser {cfg.get('parser')!r}")
    try:
        rep = parser(cfg)
    except Exception as e:   # a parser bug must not cost the lift reading
        return SnowReport(source=cfg.get("parser"), error=f"{type(e).__name__}: {e}")
    if rep.updated and (date.today() - rep.updated).days > STALE_AFTER_DAYS:
        rep.error = f"report last updated {rep.updated}"
    return rep
