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


def _alt(text: str | None) -> int | None:
    """An altitude written "1,976 m", "1.976 m", "1'800m" or "2100 M"."""
    m = re.search(r"(\d[\d,.'’ ]*\d|\d)\s*m\b", text or "", re.I)
    return int(re.sub(r"\D", "", m.group(1))) if m else None


def _pick(points: list[tuple[int, int | None]], rep: SnowReport) -> SnowReport:
    """Highest point to mountain, lowest to valley. points = [(altitude, cm)]."""
    points = sorted(points)
    if points:
        rep.valley_alt_m, rep.valley_cm = points[0]
        if len(points) > 1:
            rep.mountain_alt_m, rep.mountain_cm = points[-1]
    return rep


def _named(points: dict[str, tuple[int | None, int | None]], cfg: dict,
           rep: SnowReport) -> SnowReport:
    """Choose points by name when the config names them, else by altitude.

    points = {name: (altitude or None, cm)}. Naming is for resorts whose
    lowest published point is not on the ski area (a valley town) or whose
    points carry no altitude.
    """
    if cfg.get("mountain") or cfg.get("valley"):
        for side in ("mountain", "valley"):
            name = cfg.get(side)
            if name and name in points:
                alt, cm = points[name]
                setattr(rep, f"{side}_alt_m", alt)
                setattr(rep, f"{side}_cm", cm)
        if rep.mountain_cm is None and rep.valley_cm is None:
            rep.error = f"named points not found; page has {sorted(points)}"
        return rep
    return _pick([(a, c) for a, c in points.values() if a is not None and c is not None], rep)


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


def _soup(url: str, **kw) -> BeautifulSoup:
    return BeautifulSoup(_get(url, **kw).text, "lxml")


def _dmy(text: str) -> date | None:
    """First dd/mm/yy or dd/mm/yyyy in the text."""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b", text or "")
    if not m:
        return None
    y = int(m.group(3))
    try:
        return date(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def tignes(cfg: dict) -> SnowReport:
    """tignes.net: the snow block is loaded by POST admin-ajax.php
    action=get_data_neige, lieu=all. Each .neige__station "Tignes Lac - 2100 m"
    is followed by a .station__content whose "Hauteur totale de neige" holds
    the depth. No update stamp, only the last snowfall date.
    """
    rep = SnowReport(source="tignes.net")
    try:
        r = requests.post("https://www.tignes.net/wp-admin/admin-ajax.php",
                          data={"action": "get_data_neige", "lieu": "all"},
                          headers={**HEADERS, "Referer": "https://www.tignes.net/meteo-tignes"},
                          timeout=TIMEOUT)
        r.raise_for_status()
        soup = BeautifulSoup(r.json().get("data") or "", "lxml")
    except Exception as e:
        rep.error = str(e)
        return rep
    points = {}
    for st in soup.select(".neige__station"):
        name = st.get_text(" ", strip=True)
        content = st.find_next(class_="station__content")
        if not content:
            continue
        for block in content.find_all("div", recursive=False):
            h = block.find("h3")
            if h and "totale" in h.get_text().lower():
                points[name.split(" - ")[0].strip()] = (_alt(name), _cm(block.find("span").get_text()))
    if not points:
        rep.error = "no snow stations in the response"
    return _named(points, cfg, rep)


def lesarcs(cfg: dict) -> SnowReport:
    """lesarcs.com/en/weather-report: every zone's tiles are in the page,
    one data-live-weather-zone block each (arc_1600_1800, aiguille_rouge,
    bourg_st_maurice); "Total depth" is a live_tile-grid_column. The page
    header says "Updated on 27/11/26".
    """
    rep = SnowReport(source="lesarcs.com")
    try:
        soup = _soup("https://www.lesarcs.com/en/weather-report")
    except Exception as e:
        rep.error = str(e)
        return rep
    points = {}
    for zone in soup.select("[data-live-weather-zone]"):
        for col in zone.select(".live_tile-grid_column"):
            label = col.select_one(".live_tile-grid_column-label")
            if label and label.get_text(strip=True).lower() == "total depth":
                val = col.select_one(".live_tile-grid_column-value")
                points[zone["data-live-weather-zone"]] = (None, _cm(val.get_text() if val else None))
    m = re.search(r"Updated on\s*(\S+)", soup.get_text(" ", strip=True))
    rep.updated = _dmy(m.group(1)) if m else None
    return _named(points, cfg, rep)


def infoneige(url: str) -> SnowReport:
    """WordPress "info-neige" block (valthorens.com/en/infos-neige/):
    th.infoneige-table--snowbottom's cell reads "Bottom: 80 cm / Top: 150 cm";
    the block heading says "Last update: 27/11/2026, at ...". No altitudes.
    """
    rep = SnowReport(source=url.split("/")[2])
    try:
        soup = _soup(url)
    except Exception as e:
        rep.error = str(e)
        return rep
    th = soup.select_one("th.infoneige-table--snowbottom")
    cell = th.find_next("td").get_text(" ", strip=True) if th else ""
    lo = re.search(r"Bottom\s*:\s*(\d+)", cell, re.I)
    hi = re.search(r"Top\s*:\s*(\d+)", cell, re.I)
    rep.valley_cm = int(lo.group(1)) if lo else None
    rep.mountain_cm = int(hi.group(1)) if hi else None
    head = soup.select_one(".wp-block-info-neige-station__heading__date")
    rep.updated = _dmy(head.get_text()) if head else None
    if not th:
        rep.error = "no info-neige snow table on the page"
    return rep


def lumiplan_api(url: str) -> SnowReport:
    """A resort site's own proxy of Lumiplan's snow API (courchevel.com
    /api/lumiplan/get-snow): content.resorts[].snowZones[] each with
    altitude.value and snowTotalDepth.value. No per-zone update time.
    """
    rep = SnowReport(source=url.split("/")[2])
    try:
        d = _get(url).json()
    except Exception as e:
        rep.error = str(e)
        return rep
    points = []
    for resort in (d.get("content") or {}).get("resorts", []):
        for z in resort.get("snowZones", []):
            alt = (z.get("altitude") or {}).get("value")
            cm = (z.get("snowTotalDepth") or {}).get("value")
            if alt is not None and cm is not None:
                points.append((int(alt), int(cm)))
    if not points:
        rep.error = "no snow zones in the response"
    return _pick(points, rep)


def skiplan(cfg: dict) -> SnowReport:
    """Skiplan weather export (Alpe d'Huez: s3.alpilink.cloud .../meteo_200.json).
    SKIPLAN.STATION[0].METEO.PARAMETRES[0].ZONE[] is today: Nom, altitude,
    CUMUL (total depth; NEIGE is new snow). DATEINFO "27/11/2026 11:22".
    """
    rep = SnowReport(source=cfg["url"].split("/")[2])
    try:
        d = _get(cfg["url"]).json()["SKIPLAN"]
        st = d["STATION"][0]
        zones = st["METEO"]["PARAMETRES"][0]["ZONE"]
    except Exception as e:
        rep.error = f"{type(e).__name__}: {e}"
        return rep
    points = {z["Nom"]: (_cm(z.get("altitude")), _cm(z.get("CUMUL"))) for z in zones}
    rep.updated = _dmy(d.get("DATEINFO", ""))
    return _named(points, cfg, rep)


def cervinia(cfg: dict) -> SnowReport:
    """cervinia.it/en/meteo: a Location / Snow / Last snowfall table
    (Plateau Rosa, Cime Bianche Laghi, Plan Maison, Breuil) with no
    altitudes, under "Updated on 27/11/2026 - 11:00".
    """
    rep = SnowReport(source="cervinia.it")
    try:
        soup = _soup("https://www.cervinia.it/en/meteo")
    except Exception as e:
        rep.error = str(e)
        return rep
    points = {}
    for tr in soup.select("table tbody tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(tds) >= 2 and re.fullmatch(r"\d{1,4}\s*cm", tds[1]):
            points[tds[0]] = (None, _cm(tds[1]))
    # The page has several "Updated on" stamps (one from 2021); the snow
    # report's own follows its heading.
    m = re.search(r"Snow report\s+Updated on\s*(\S+)", soup.get_text(" ", strip=True))
    rep.updated = _dmy(m.group(1)) if m else None
    return _named(points, cfg, rep)


def ischgl() -> SnowReport:
    """ischgl.com/en/winter/snow-report: .snow-report__item with a value
    ("55 cm") and title ("Mountain (2320 m)", "Valley (1400 m)"). Ischgl and
    Samnaun each give a mountain and a valley point.
    """
    rep = SnowReport(source="ischgl.com")
    try:
        soup = _soup("https://www.ischgl.com/en/winter/snow-report")
    except Exception as e:
        rep.error = str(e)
        return rep
    points = []
    for it in soup.select(".snow-report__item"):
        v, t = it.select_one(".snow-report__item__value"), it.select_one(".snow-report__item__title")
        alt, cm = _alt(t.get_text() if t else None), _cm(v.get_text() if v else None)
        if alt is not None and cm is not None:
            points.append((alt, cm))
    rep.updated = date.today()
    if not points:
        rep.error = "no snow report items on the page"
    return _pick(points, rep)


def stubai() -> SnowReport:
    """stubaier-gletscher.com snow report: .snow-height-valley and
    .snow-height-mountain tiles, titled "Valley 1700 m" / "Mountain 3000 m"."""
    rep = SnowReport(source="stubaier-gletscher.com")
    try:
        soup = _soup("https://www.stubaier-gletscher.com/en/stubai-live/snow-report/")
    except Exception as e:
        rep.error = str(e)
        return rep
    for side, cls in (("valley", ".snow-height-valley"), ("mountain", ".snow-height-mountain")):
        tile = soup.select_one(cls)
        if tile:
            t = tile.select_one(".bg-light-box__item-title")
            v = tile.select_one(".bg-light-box__item-value")
            setattr(rep, f"{side}_alt_m", _alt(t.get_text() if t else None))
            setattr(rep, f"{side}_cm", _cm(v.get_text() if v else None))
    rep.updated = date.today()
    if rep.mountain_cm is None and rep.valley_cm is None:
        rep.error = "no snow height tiles on the page"
    return rep


def kitzsteinhorn() -> SnowReport:
    """kitzsteinhorn.at weather page: details.weather-table--snow lists
    .weather-table__location ("Langwied<br><small>1,976 m</small>") each
    followed by a .weather-table__temperature holding "35 cm". The table
    head gives the day ("Nov" / "27").
    """
    rep = SnowReport(source="kitzsteinhorn.at")
    try:
        soup = _soup("https://www.kitzsteinhorn.at/en/winter/information/weather-webcams")
    except Exception as e:
        rep.error = str(e)
        return rep
    table = soup.select_one(".weather-table--snow")
    if not table:
        rep.error = "no snow table on the page"
        return rep
    points = []
    for loc in table.select(".weather-table__location"):
        val = loc.find_next(class_="weather-table__temperature")
        alt, cm = _alt(loc.get_text(" ", strip=True)), _cm(val.get_text() if val else None)
        if alt is not None and cm is not None:
            points.append((alt, cm))
    mon = table.select_one(".weather-table__month")
    day = table.select_one(".weather-table__day")
    if mon and day:
        mi = {m[:3]: i for m, i in _MONTHS.items()}.get(mon.get_text(strip=True).lower()[:3])
        if mi:
            y = date.today().year - (1 if mi > date.today().month + 1 else 0)
            try:
                rep.updated = date(y, mi, int(day.get_text(strip=True)))
            except ValueError:
                pass
    return _pick(points, rep)


def oetztal(cfg: dict) -> SnowReport:
    """Ötztal sites (soelden.com, gurgl.com): the live-info widget feed
    /en/nui/live-info/widget-data?documentId=N returns tiles; the one with
    icon "snow" reads "0-87 cm" = valley-mountain. No altitudes or date.
    """
    host = cfg["host"]
    rep = SnowReport(source=host)
    try:
        tiles = _get(f"https://{host}/en/nui/live-info/widget-data?documentId={cfg['document_id']}",
                     headers={"Accept": "application/json"}).json()
    except Exception as e:
        rep.error = str(e)
        return rep
    for t in tiles or []:
        if t.get("icon") == "snow":
            m = re.match(r"\s*(\d+)\s*-\s*(\d+)\s*cm", t.get("label", ""))
            if m:
                rep.valley_cm, rep.mountain_cm = int(m.group(1)), int(m.group(2))
    rep.updated = date.today()
    if rep.mountain_cm is None:
        rep.error = "no snow tile in the widget feed"
    return rep


def grandvalira() -> SnowReport:
    """grandvalira.com live widget: "Snow levels Min. 10 cm Max. 15 cm"
    (min to valley, max to mountain; no altitudes)."""
    rep = SnowReport(source="grandvalira.com")
    try:
        soup = _soup("https://www.grandvalira.com/en/resort/weather")
    except Exception as e:
        rep.error = str(e)
        return rep
    link = soup.select_one(".live-widget__link--snow")
    box = link.find_next(class_="live-widget__data") if link else None
    if box:
        for w in box.select(".live-widget__data-wrapper"):
            label = (w.select_one(".label").get_text(strip=True) if w.select_one(".label") else "").lower()
            cm = _cm(w.select_one(".value").get_text() if w.select_one(".value") else None)
            if label.startswith("min"):
                rep.valley_cm = cm
            elif label.startswith("max"):
                rep.mountain_cm = cm
    rep.updated = date.today()
    if rep.mountain_cm is None and rep.valley_cm is None:
        rep.error = "no snow levels in the live widget"
    return rep


PARSERS = {
    "tignes": tignes,
    "lesarcs": lesarcs,
    "infoneige": lambda cfg: infoneige(cfg["url"]),
    "lumiplan_api": lambda cfg: lumiplan_api(cfg["url"]),
    "skiplan": skiplan,
    "cervinia": cervinia,
    "ischgl": lambda cfg: ischgl(),
    "stubai": lambda cfg: stubai(),
    "kitzsteinhorn": lambda cfg: kitzsteinhorn(),
    "oetztal": oetztal,
    "grandvalira": lambda cfg: grandvalira(),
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
