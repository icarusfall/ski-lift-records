"""Database connection and schema management."""
import os
from pathlib import Path
import psycopg2
import psycopg2.extras
from contextlib import contextmanager

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

DATABASE_URL = os.environ.get("DATABASE_URL", "")


def get_conn():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL environment variable not set")
    return psycopg2.connect(DATABASE_URL)


@contextmanager
def cursor():
    conn = get_conn()
    try:
        with conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                yield cur
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS resorts (
    id          VARCHAR(50) PRIMARY KEY,
    name        VARCHAR(200) NOT NULL,
    country     CHAR(2),
    area        VARCHAR(100),
    top_altitude_m  INTEGER,
    bergfex_slug    VARCHAR(100),
    primary_url     TEXT,
    scraper_type    VARCHAR(50),
    notes           TEXT,
    created_at  TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS lifts (
    id          SERIAL PRIMARY KEY,
    resort_id   VARCHAR(50) REFERENCES resorts(id),
    name        VARCHAR(200) NOT NULL,
    lift_type   VARCHAR(50),
    is_link     BOOLEAN DEFAULT FALSE,
    first_seen  DATE,
    last_seen   DATE,
    UNIQUE (resort_id, name)
);

CREATE TABLE IF NOT EXISTS pistes (
    id          SERIAL PRIMARY KEY,
    resort_id   VARCHAR(50) REFERENCES resorts(id),
    name        VARCHAR(200) NOT NULL,
    colour      VARCHAR(20),
    first_seen  DATE,
    last_seen   DATE,
    UNIQUE (resort_id, name)
);

CREATE TABLE IF NOT EXISTS snapshots (
    id              SERIAL PRIMARY KEY,
    resort_id       VARCHAR(50) REFERENCES resorts(id),
    snapshot_time   TIMESTAMP NOT NULL,
    snapshot_date   DATE NOT NULL,
    lifts_open      INTEGER,
    lifts_total     INTEGER,
    pct_lifts_open  NUMERIC(5,1),
    pistes_open_km  NUMERIC(7,1),
    pistes_total_km NUMERIC(7,1),
    source          VARCHAR(50),
    is_uk_school_holiday    BOOLEAN DEFAULT FALSE,
    holiday_name    VARCHAR(100),
    scrape_error    TEXT,
    snow_depth_mountain_cm  INTEGER,
    snow_depth_valley_cm    INTEGER,
    snow_condition          VARCHAR(100),
    last_snowfall_date      DATE,
    piste_conditions        VARCHAR(50),
    avalanche_danger        SMALLINT,
    wind_gust_max_kmh      NUMERIC(5,1),
    wind_speed_max_kmh     NUMERIC(5,1),
    temp_min_c             NUMERIC(4,1),
    temp_max_c             NUMERIC(4,1),
    fresh_snow_cm          NUMERIC(5,1),
    precipitation_mm       NUMERIC(5,1),
    weather_code           SMALLINT,
    slot            VARCHAR(10) NOT NULL DEFAULT 'midday',
    freezing_level_max_m   INTEGER,
    freezing_level_min_m   INTEGER,
    wind_700hpa_max_kmh    NUMERIC(5,1),
    sunshine_hours         NUMERIC(4,1),
    created_at      TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS lift_readings (
    id          SERIAL PRIMARY KEY,
    snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE CASCADE,
    lift_id     INTEGER REFERENCES lifts(id),
    status      VARCHAR(20) NOT NULL,
    created_at  TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS piste_readings (
    id          SERIAL PRIMARY KEY,
    snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE CASCADE,
    piste_id    INTEGER REFERENCES pistes(id),
    status      VARCHAR(20) NOT NULL,
    colour      VARCHAR(20),
    created_at  TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_snapshots_resort_date ON snapshots (resort_id, snapshot_date DESC);
CREATE INDEX IF NOT EXISTS idx_lift_readings_snapshot ON lift_readings (snapshot_id);
CREATE INDEX IF NOT EXISTS idx_piste_readings_snapshot ON piste_readings (snapshot_id);

ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS snow_depth_mountain_cm INTEGER;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS snow_depth_valley_cm INTEGER;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS snow_source VARCHAR(100);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS snow_condition VARCHAR(100);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS last_snowfall_date DATE;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS piste_conditions VARCHAR(50);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS avalanche_danger SMALLINT;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS wind_gust_max_kmh NUMERIC(5,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS wind_speed_max_kmh NUMERIC(5,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS temp_min_c NUMERIC(4,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS temp_max_c NUMERIC(4,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS fresh_snow_cm NUMERIC(5,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS precipitation_mm NUMERIC(5,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS weather_code SMALLINT;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS slot VARCHAR(10) NOT NULL DEFAULT 'midday';
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS freezing_level_max_m INTEGER;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS freezing_level_min_m INTEGER;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS wind_700hpa_max_kmh NUMERIC(5,1);
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS sunshine_hours NUMERIC(4,1);

-- Wind direction, added 4 Sep 2026. Season 1 has none, which is why the
-- crosswind hypothesis could only be tested against ERA5's 25 km daily
-- dominant direction, and why that test came back null. See scraper/crosswind.py.
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS wind_dir_dominant_deg SMALLINT;
ALTER TABLE snapshots ADD COLUMN IF NOT EXISTS wind_700hpa_dir_deg SMALLINT;

-- Multiple captures per day: the old one-row-per-resort-per-day constraint is
-- replaced by a unique index that includes the slot (morning / midday).
ALTER TABLE snapshots DROP CONSTRAINT IF EXISTS snapshots_resort_id_snapshot_date_key;
CREATE UNIQUE INDEX IF NOT EXISTS idx_snapshots_resort_date_slot
    ON snapshots (resort_id, snapshot_date, slot);

CREATE TABLE IF NOT EXISTS app_settings (
    key         VARCHAR(50) PRIMARY KEY,
    value       TEXT,
    updated_at  TIMESTAMP DEFAULT NOW()
);

ALTER TABLE resorts ADD COLUMN IF NOT EXISTS enabled BOOLEAN DEFAULT TRUE;

CREATE TABLE IF NOT EXISTS source_readings (
    id              SERIAL PRIMARY KEY,
    snapshot_id     INTEGER REFERENCES snapshots(id) ON DELETE CASCADE,
    source          VARCHAR(50) NOT NULL,
    lifts_open      INTEGER,
    lifts_total     INTEGER,
    pistes_open_km  NUMERIC(7,1),
    pistes_total_km NUMERIC(7,1),
    error           TEXT,
    created_at      TIMESTAMP DEFAULT NOW(),
    UNIQUE (snapshot_id, source)
);
CREATE INDEX IF NOT EXISTS idx_source_readings_snapshot ON source_readings (snapshot_id);

CREATE TABLE IF NOT EXISTS holiday_periods (
    id          SERIAL PRIMARY KEY,
    country     CHAR(2) NOT NULL,
    region      VARCHAR(50) NOT NULL DEFAULT '',
    name        VARCHAR(100) NOT NULL,
    start_date  DATE NOT NULL,
    end_date    DATE NOT NULL,
    created_at  TIMESTAMP DEFAULT NOW(),
    UNIQUE (country, region, name)
);
CREATE INDEX IF NOT EXISTS idx_holiday_periods_dates ON holiday_periods (start_date, end_date);

-- The site's own wording for a lift's state, kept verbatim alongside our
-- normalised status so "closed" can later be split into wind hold, seasonal
-- closure, maintenance and so on.
ALTER TABLE lift_readings ADD COLUMN IF NOT EXISTS raw_status VARCHAR(100);

-- Renamed lifts: alias_of points at the canonical lift so history survives a
-- rename. Never set automatically — renames are only ever suggested, because
-- names like 'Loze A'/'Loze B' are different lifts, not a rename.
ALTER TABLE lifts ADD COLUMN IF NOT EXISTS alias_of INTEGER REFERENCES lifts(id);
CREATE INDEX IF NOT EXISTS idx_lifts_alias_of ON lifts (alias_of);

-- Long-run daily weather from the ERA5 reanalysis (Open-Meteo archive API),
-- one row per resort per day back to 1991. This is what makes a single season
-- of lift observations useful: the resort data measures how lifts RESPOND to
-- weather, and this measures how often that weather actually occurs.
CREATE TABLE IF NOT EXISTS climate_daily (
    resort_id       VARCHAR(50) REFERENCES resorts(id),
    date            DATE NOT NULL,
    wind_gust_max_kmh   NUMERIC(5,1),
    wind_speed_max_kmh  NUMERIC(5,1),
    temp_min_c          NUMERIC(4,1),
    temp_max_c          NUMERIC(4,1),
    temp_mean_c         NUMERIC(4,1),
    snowfall_cm         NUMERIC(6,2),
    precipitation_mm    NUMERIC(6,1),
    precip_hours        NUMERIC(4,1),
    sunshine_hours      NUMERIC(4,1),
    -- Modelled snow reservoir at the requested elevation. At glacier altitudes
    -- this runs to tens of metres (permanent snow/ice), so treat it as a
    -- year-on-year relative signal, never as piste depth in cm.
    snow_depth_model_m  NUMERIC(6,2),
    weather_code        SMALLINT,
    PRIMARY KEY (resort_id, date)
);
CREATE INDEX IF NOT EXISTS idx_climate_daily_date ON climate_daily (date);

-- Direction matters as much as strength: a lift shuts when the wind is across
-- it, so gust speed alone cannot explain which lifts go. Cloud cover stands in
-- for the visibility closures that wind cannot explain.
ALTER TABLE climate_daily ADD COLUMN IF NOT EXISTS wind_dir_dominant_deg SMALLINT;
ALTER TABLE climate_daily ADD COLUMN IF NOT EXISTS cloud_cover_pct SMALLINT;

-- Not everything a resort lists under "lifts" is a lift. Sites mix in sector
-- status (a whole village or linked area), groomed routes, bike parks and
-- children's play areas. Those rows carry readings like any other — and
-- because a playground does not shut in a gale, they hold pct_lifts_open up
-- on exactly the windy days this project exists to measure, damping the
-- signal. `kind` decides what counts as a lift.
--
-- The default is 'lift': an unrecognised name must keep counting rather than
-- silently vanish from the record (same lesson as the roster diff tool).
ALTER TABLE lifts ADD COLUMN IF NOT EXISTS kind VARCHAR(20) NOT NULL DEFAULT 'lift';

-- Physical type, from OSM where a way is matched. The closure-ordering model
-- needs it: a magic carpet in a sheltered nursery slope and a high cable car
-- fail at completely different wind speeds.
ALTER TABLE lifts ADD COLUMN IF NOT EXISTS osm_type VARCHAR(40);

-- The reading insert in store.py has always carried ON CONFLICT DO NOTHING, but
-- there was no unique key for it to conflict on, so the guard never fired: every
-- re-scrape of a snapshot appended another copy of every lift rather than being
-- ignored. 6% of lift_readings (2,112 rows) were duplicates when this was found,
-- La Plagne worst at 64 days with each lift stored three times. Per-lift stats
-- count readings directly, so those days carried triple weight.
--
-- Adding the key is what makes the existing guard work. It cannot be applied
-- while duplicates remain, so say so rather than failing a deploy.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conname = 'lift_readings_snapshot_lift_key') THEN
        IF EXISTS (SELECT 1 FROM lift_readings
                    GROUP BY snapshot_id, lift_id HAVING COUNT(*) > 1) THEN
            RAISE NOTICE 'lift_readings still has duplicates - run: python -m scraper.db --dedupe';
        ELSE
            ALTER TABLE lift_readings
                ADD CONSTRAINT lift_readings_snapshot_lift_key
                UNIQUE (snapshot_id, lift_id);
        END IF;
    END IF;
END $$;

-- Lift geometry from OpenStreetMap: real positions, types and bearings.
-- lift_id links a mapped way to a lift we actually observe; it stays NULL
-- until a match is confident, since similar names are often different lifts.
CREATE TABLE IF NOT EXISTS lift_geometry (
    osm_id      BIGINT NOT NULL,
    resort_id   VARCHAR(50) REFERENCES resorts(id),
    name        VARCHAR(200),
    aerialway   VARCHAR(40),
    bearing_deg SMALLINT,
    length_m    INTEGER,
    bottom_lat  NUMERIC(9,6), bottom_lon NUMERIC(9,6),
    top_lat     NUMERIC(9,6), top_lon    NUMERIC(9,6),
    geometry    JSONB,
    lift_id     INTEGER REFERENCES lifts(id),
    match_score NUMERIC(4,3),
    fetched_at  TIMESTAMP DEFAULT NOW(),
    -- Keyed by resort AND way: neighbouring resorts' search boxes overlap, and
    -- a lift on a shared border genuinely belongs to both. Keying on the way
    -- alone let each resort's fetch steal the previous resort's lifts.
    PRIMARY KEY (resort_id, osm_id)
);
CREATE INDEX IF NOT EXISTS idx_lift_geometry_resort ON lift_geometry (resort_id);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'lift_geometry_pkey'
          AND conrelid = 'lift_geometry'::regclass
          AND array_length(conkey, 1) = 1
    ) THEN
        DELETE FROM lift_geometry;
        ALTER TABLE lift_geometry DROP CONSTRAINT lift_geometry_pkey;
        ALTER TABLE lift_geometry ALTER COLUMN osm_id SET NOT NULL;
        ALTER TABLE lift_geometry ADD PRIMARY KEY (resort_id, osm_id);
    END IF;
END $$;

-- Monthly teleconnection indices. NAO drives Alpine winters far more than
-- ENSO does, so both are recorded and neither is treated as a predictor.
CREATE TABLE IF NOT EXISTS climate_indices (
    index_name  VARCHAR(10) NOT NULL,
    year        SMALLINT NOT NULL,
    month       SMALLINT NOT NULL,
    value       NUMERIC(6,2),
    PRIMARY KEY (index_name, year, month)
);

-- Measured snow depth from Alpine weather stations (Matiu et al. 2021), as a
-- check on the modelled climate_daily.snow_depth_model_m above. `Name` is
-- unique across the whole dataset by construction, so it serves as the key.
CREATE TABLE IF NOT EXISTS snow_stations (
    id            VARCHAR(120) PRIMARY KEY,
    provider      VARCHAR(24) NOT NULL,
    country       CHAR(2),
    latitude      NUMERIC(9,6),
    longitude     NUMERIC(9,6),
    elevation_m   INTEGER,
    hs_year_start SMALLINT,
    hs_year_end   SMALLINT,
    -- Austria and Switzerland licensed monthly means only; France and Italy
    -- published daily. A station is one or the other, never both.
    cadence       VARCHAR(8) NOT NULL
);

-- Candidate stations per resort, ranked. Never collapsed to a single
-- automatic answer: a station 12 km away and 1,900 m below the summit is not
-- this resort's snow, and only a human can say so.
CREATE TABLE IF NOT EXISTS resort_stations (
    resort_id   VARCHAR(50) NOT NULL REFERENCES resorts(id),
    station_id  VARCHAR(120) NOT NULL REFERENCES snow_stations(id),
    rank        SMALLINT NOT NULL,
    distance_km NUMERIC(6,2),
    elev_diff_m INTEGER,
    chosen      BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (resort_id, station_id)
);

CREATE TABLE IF NOT EXISTS station_snow (
    station_id   VARCHAR(120) NOT NULL REFERENCES snow_stations(id),
    -- First of the month for monthly-cadence stations.
    date         DATE NOT NULL,
    hs_cm        NUMERIC(6,1),   -- quality-checked, never imputed
    hs_filled_cm NUMERIC(6,1),   -- gap-filled variant, for trends over gaps
    hn_cm        NUMERIC(6,1),   -- depth of new snowfall
    PRIMARY KEY (station_id, date)
);
CREATE INDEX IF NOT EXISTS idx_station_snow_date ON station_snow (date);

-- Piste geometry from OpenStreetMap. Keyed on (resort_id, osm_id) for the same
-- reason lift_geometry is: neighbouring resorts' bounding boxes overlap, and a
-- run on a shared border genuinely belongs to both.
CREATE TABLE IF NOT EXISTS piste_geometry (
    osm_id      BIGINT NOT NULL,
    resort_id   VARCHAR(50) NOT NULL REFERENCES resorts(id),
    name        VARCHAR(200),
    -- OSM piste:difficulty. Rendered on the European convention — easy is
    -- BLUE and intermediate is RED, not the North American scheme.
    difficulty  VARCHAR(20),
    piste_type  VARCHAR(30),
    length_m    INTEGER,
    geometry    JSONB,
    fetched_at  TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (resort_id, osm_id)
);
CREATE INDEX IF NOT EXISTS idx_piste_geometry_resort ON piste_geometry (resort_id);

-- Metres above sea level for each vertex of `geometry`, same order and length.
-- Sampled from a local SRTM tile rather than queried in the browser, where
-- queryTerrainElevation returns null and killed the strung-cable rendering.
ALTER TABLE lift_geometry ADD COLUMN IF NOT EXISTS elevations JSONB;

-- Where the terrain skyline sits, seen from one point: `horizon` holds the
-- angle up to the highest ground in each compass direction, every
-- `azimuth_step` degrees starting at north. Built once from the local DEM;
-- the sun is up whenever it clears the value for its own bearing.
CREATE TABLE IF NOT EXISTS sun_points (
    id           SERIAL PRIMARY KEY,
    resort_id    VARCHAR(50) NOT NULL REFERENCES resorts(id),
    kind         VARCHAR(8) NOT NULL,          -- 'base' or 'top'
    name         VARCHAR(200),
    latitude     NUMERIC(9,6) NOT NULL,
    longitude    NUMERIC(9,6) NOT NULL,
    elevation_m  INTEGER,
    azimuth_step SMALLINT NOT NULL,
    horizon      JSONB NOT NULL,
    built_at     TIMESTAMP DEFAULT NOW(),
    UNIQUE (resort_id, latitude, longitude)
);
CREATE INDEX IF NOT EXISTS idx_sun_points_resort ON sun_points (resort_id);

-- A compact terrain patch per resort, so the deployed app can work out the sun
-- at an arbitrary point without carrying the 284 MB of SRTM tiles the ingest
-- runs from. Two tiers: full 1-arcsec detail near the resort, where anyone will
-- actually click, and 6-arcsec out to 0.3 degrees for the distant ridges that
-- still block a low winter sun. About 0.9 MB per resort.
-- Grids are big-endian int16, row 0 at the NORTH edge, like the source tiles.
CREATE TABLE IF NOT EXISTS dem_patches (
    resort_id   VARCHAR(50) PRIMARY KEY REFERENCES resorts(id),
    near_north  NUMERIC(9,6) NOT NULL,
    near_west   NUMERIC(9,6) NOT NULL,
    near_arcsec SMALLINT NOT NULL,
    near_size   SMALLINT NOT NULL,
    near_grid   BYTEA NOT NULL,
    far_north   NUMERIC(9,6) NOT NULL,
    far_west    NUMERIC(9,6) NOT NULL,
    far_arcsec  SMALLINT NOT NULL,
    far_size    SMALLINT NOT NULL,
    far_grid    BYTEA NOT NULL,
    built_at    TIMESTAMP DEFAULT NOW()
);

-- The official avalanche danger for each resort's warning region, one row per
-- resort per day, from the EAWS bulletin archive (every Alpine country plus
-- Andorra and Aran, back to winter 2021/22). Danger is the European 1-5 scale.
-- Where a bulletin splits by elevation, danger_low is below elevation_split
-- and danger_high above it; danger_max is the worst rating that day.
CREATE TABLE IF NOT EXISTS avalanche_daily (
    resort_id       VARCHAR(50) NOT NULL REFERENCES resorts(id),
    date            DATE NOT NULL,
    region_id       VARCHAR(30) NOT NULL,
    danger_max      SMALLINT,
    danger_low      SMALLINT,
    danger_high     SMALLINT,
    elevation_split VARCHAR(20),
    problems        TEXT,
    bulletin_id     TEXT,
    published_at    TIMESTAMPTZ,
    fetched_at      TIMESTAMP DEFAULT NOW(),
    PRIMARY KEY (resort_id, date)
);
CREATE INDEX IF NOT EXISTS idx_avalanche_daily_date ON avalanche_daily (date);

-- Hour-by-hour model weather at each resort's top altitude, from Open-Meteo's
-- historical forecast archive. The snapshot columns keep only daily peaks;
-- this keeps the timing, which is what separates a morning wind hold from a
-- day-long closure. Modelled, not measured: a grid cell, not an anemometer.
-- time is UTC.
CREATE TABLE IF NOT EXISTS weather_hourly (
    resort_id           VARCHAR(50) NOT NULL REFERENCES resorts(id),
    time                TIMESTAMP NOT NULL,
    wind_gust_kmh       NUMERIC(5,1),
    wind_speed_kmh      NUMERIC(5,1),
    wind_dir_deg        SMALLINT,
    wind_700hpa_kmh     NUMERIC(5,1),
    wind_700hpa_dir_deg SMALLINT,
    temp_c              NUMERIC(4,1),
    snowfall_cm         NUMERIC(5,2),
    precipitation_mm    NUMERIC(5,1),
    cloud_cover_pct     SMALLINT,
    cloud_cover_low_pct SMALLINT,
    visibility_m        INTEGER,
    freezing_level_m    INTEGER,
    weather_code        SMALLINT,
    PRIMARY KEY (resort_id, time)
);

-- What the forecast said a day or two ahead, for the same hours as
-- weather_hourly. From Open-Meteo's previous-runs archive (from late January
-- 2024). lead_days 1 is the forecast issued about 24 hours before the hour,
-- 2 about 48. Answers "was this closure predictable the night before?".
CREATE TABLE IF NOT EXISTS forecast_hourly (
    resort_id        VARCHAR(50) NOT NULL REFERENCES resorts(id),
    time             TIMESTAMP NOT NULL,
    lead_days        SMALLINT NOT NULL,
    wind_gust_kmh    NUMERIC(5,1),
    wind_speed_kmh   NUMERIC(5,1),
    wind_dir_deg     SMALLINT,
    temp_c           NUMERIC(4,1),
    snowfall_cm      NUMERIC(5,2),
    precipitation_mm NUMERIC(5,1),
    cloud_cover_pct  SMALLINT,
    weather_code     SMALLINT,
    PRIMARY KEY (resort_id, time, lead_days)
);

-- Measured weather from official stations near the lifts (config/stations.json).
-- The modelled wind above is a grid cell; these are real anemometers, kept to
-- test whether the crosswind null was the instrument's fault.
CREATE TABLE IF NOT EXISTS stations (
    id           VARCHAR(40) PRIMARY KEY,     -- e.g. meteoswiss-GOR, slf-ZER1
    source       VARCHAR(20) NOT NULL,
    code         VARCHAR(20) NOT NULL,
    name         TEXT NOT NULL,
    latitude     NUMERIC(8,5),
    longitude    NUMERIC(8,5),
    elevation_m  INTEGER,
    resort_ids   TEXT,                         -- comma-separated resorts it serves
    note         TEXT
);

-- One row per station-hour. time is UTC and marks the END of the hour, the
-- same convention as weather_hourly (Open-Meteo gusts are "max of the
-- preceding hour"). Half-hourly SLF readings are rolled up into the hour
-- they end in; n_samples says how many went in.
CREATE TABLE IF NOT EXISTS station_hourly (
    station_id     VARCHAR(40) NOT NULL REFERENCES stations(id),
    time           TIMESTAMP NOT NULL,
    temp_c         NUMERIC(4,1),
    rh_pct         SMALLINT,
    wind_speed_kmh NUMERIC(5,1),
    wind_gust_kmh  NUMERIC(5,1),
    wind_dir_deg   SMALLINT,
    precip_mm      NUMERIC(5,1),
    sunshine_min   SMALLINT,
    pressure_hpa   NUMERIC(5,1),
    snow_depth_cm  SMALLINT,
    n_samples      SMALLINT,
    PRIMARY KEY (station_id, time)
);
"""


def get_setting(key: str, default: str | None = None) -> str | None:
    with cursor() as cur:
        cur.execute("SELECT value FROM app_settings WHERE key = %s", (key,))
        row = cur.fetchone()
        return row["value"] if row and row["value"] else default


def set_setting(key: str, value: str):
    with cursor() as cur:
        cur.execute("""
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (%s, %s, NOW())
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
        """, (key, value))


def get_disabled_resorts() -> set[str]:
    with cursor() as cur:
        cur.execute("SELECT id FROM resorts WHERE enabled = FALSE")
        return {row["id"] for row in cur.fetchall()}


def set_resort_enabled(resort_id: str, enabled: bool):
    with cursor() as cur:
        cur.execute("UPDATE resorts SET enabled = %s WHERE id = %s", (enabled, resort_id))


def get_collected_resorts(snapshot_date, slot: str) -> set[str]:
    """Resort ids that already have a clean snapshot for this date and slot.

    A resort whose bergfex counts are deliberately not used counts as
    collected: scraping it again would give the same answer.
    """
    from .scrapers import NOT_TRUSTED
    with cursor() as cur:
        cur.execute("""
            SELECT resort_id FROM snapshots
            WHERE snapshot_date = %s AND slot = %s
              AND (scrape_error IS NULL OR scrape_error = %s)
        """, (snapshot_date, slot, NOT_TRUSTED))
        return {row["resort_id"] for row in cur.fetchall()}


def get_last_collection() -> dict | None:
    """Most recent snapshot date plus how many resorts were clean that day."""
    with cursor() as cur:
        cur.execute("""
            SELECT snapshot_date,
                   COUNT(*) AS resorts,
                   SUM(CASE WHEN scrape_error IS NULL THEN 1 ELSE 0 END) AS clean
            FROM snapshots
            WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM snapshots)
            GROUP BY snapshot_date
        """)
        return cur.fetchone()


def upsert_holiday(h: dict):
    with cursor() as cur:
        cur.execute("""
            INSERT INTO holiday_periods (country, region, name, start_date, end_date)
            VALUES (%(country)s, %(region)s, %(name)s, %(start)s, %(end)s)
            ON CONFLICT (country, region, name) DO UPDATE SET
                start_date = EXCLUDED.start_date,
                end_date   = EXCLUDED.end_date
        """, {**h, "region": h.get("region") or ""})


def init_db():
    with cursor() as cur:
        cur.execute(SCHEMA)
    print("Database schema initialised.")


def upsert_resort(resort: dict):
    with cursor() as cur:
        cur.execute("""
            INSERT INTO resorts (id, name, country, area, top_altitude_m,
                                 bergfex_slug, primary_url, scraper_type, notes)
            VALUES (%(id)s, %(name)s, %(country)s, %(area)s, %(top_altitude_m)s,
                    %(bergfex_slug)s, %(primary_url)s, %(scraper)s, %(notes)s)
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                country = EXCLUDED.country,
                area = EXCLUDED.area,
                top_altitude_m = EXCLUDED.top_altitude_m,
                bergfex_slug = EXCLUDED.bergfex_slug,
                primary_url = EXCLUDED.primary_url,
                scraper_type = EXCLUDED.scraper_type,
                notes = EXCLUDED.notes
        """, {**resort, "notes": resort.get("notes"), "primary_url": resort.get("primary_url")})


def dedupe_lift_readings() -> int:
    """Remove repeated readings of one lift within one snapshot.

    Keeps the highest id in each group — the most recent write, so where a
    re-scrape disagreed with the original the later observation survives.
    Only 24 of the ~2,100 duplicate groups disagreed at all; the rest were
    byte-identical copies.
    """
    with cursor() as cur:
        cur.execute("""
            DELETE FROM lift_readings a
             USING lift_readings b
             WHERE a.snapshot_id = b.snapshot_id
               AND a.lift_id     = b.lift_id
               AND a.id          < b.id
        """)
        return cur.rowcount


def main():
    import sys
    args = sys.argv[1:]
    if "--dedupe" in args:
        removed = dedupe_lift_readings()
        print(f"Removed {removed:,} duplicate lift reading(s).")
        init_db()          # the unique key can be added once they are gone
        return 0
    if "--init" in args:
        init_db()
        return 0
    print(__doc__)
    print("  python -m scraper.db --init      apply schema and migrations")
    print("  python -m scraper.db --dedupe    drop duplicate lift readings, then init")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
