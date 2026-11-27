"""Persist a ResortSnapshot to the database."""
from datetime import date, datetime, timezone
from .db import cursor
from .scrapers.base import ResortSnapshot
from .holidays import is_uk_school_holiday


def save_snapshot(snap: ResortSnapshot, snapshot_date: date | None = None,
                  slot: str = "midday") -> int | None:
    if snapshot_date is None:
        snapshot_date = datetime.now(timezone.utc).date()

    is_hol, hol_name = is_uk_school_holiday(snapshot_date)

    with cursor() as cur:
        # Upsert snapshot (one per resort per day)
        cur.execute("""
            INSERT INTO snapshots
                (resort_id, snapshot_time, snapshot_date,
                 lifts_open, lifts_total, pct_lifts_open,
                 pistes_open_km, pistes_total_km,
                 source, is_uk_school_holiday, holiday_name, scrape_error,
                 snow_depth_mountain_cm, snow_depth_valley_cm, snow_source,
                 snow_condition, last_snowfall_date, piste_conditions, avalanche_danger,
                 wind_gust_max_kmh, wind_speed_max_kmh,
                 temp_min_c, temp_max_c,
                 fresh_snow_cm, precipitation_mm, weather_code,
                 sunshine_hours, freezing_level_max_m, freezing_level_min_m,
                 wind_700hpa_max_kmh, wind_dir_dominant_deg,
                 wind_700hpa_dir_deg, slot)
            VALUES
                (%(resort_id)s, %(now)s, %(date)s,
                 %(lifts_open)s, %(lifts_total)s, %(pct_open)s,
                 %(pistes_open_km)s, %(pistes_total_km)s,
                 %(source)s, %(is_hol)s, %(hol_name)s, %(error)s,
                 %(snow_mountain)s, %(snow_valley)s, %(snow_source)s,
                 %(snow_condition)s, %(last_snowfall_date)s, %(piste_conditions)s, %(avalanche_danger)s,
                 %(wind_gust)s, %(wind_speed)s,
                 %(temp_min)s, %(temp_max)s,
                 %(fresh_snow)s, %(precipitation)s, %(weather_code)s,
                 %(sunshine)s, %(fl_max)s, %(fl_min)s,
                 %(wind700)s, %(wind_dir)s, %(wind700_dir)s, %(slot)s)
            ON CONFLICT (resort_id, snapshot_date, slot) DO UPDATE SET
                snapshot_time          = EXCLUDED.snapshot_time,
                lifts_open             = EXCLUDED.lifts_open,
                lifts_total            = EXCLUDED.lifts_total,
                pct_lifts_open         = EXCLUDED.pct_lifts_open,
                pistes_open_km         = EXCLUDED.pistes_open_km,
                pistes_total_km        = EXCLUDED.pistes_total_km,
                source                 = EXCLUDED.source,
                scrape_error           = EXCLUDED.scrape_error,
                snow_depth_mountain_cm = EXCLUDED.snow_depth_mountain_cm,
                snow_depth_valley_cm   = EXCLUDED.snow_depth_valley_cm,
                snow_source            = EXCLUDED.snow_source,
                snow_condition         = EXCLUDED.snow_condition,
                last_snowfall_date     = EXCLUDED.last_snowfall_date,
                piste_conditions       = EXCLUDED.piste_conditions,
                avalanche_danger       = EXCLUDED.avalanche_danger,
                wind_gust_max_kmh      = EXCLUDED.wind_gust_max_kmh,
                wind_speed_max_kmh     = EXCLUDED.wind_speed_max_kmh,
                temp_min_c             = EXCLUDED.temp_min_c,
                temp_max_c             = EXCLUDED.temp_max_c,
                fresh_snow_cm          = EXCLUDED.fresh_snow_cm,
                precipitation_mm       = EXCLUDED.precipitation_mm,
                weather_code           = EXCLUDED.weather_code,
                sunshine_hours         = EXCLUDED.sunshine_hours,
                freezing_level_max_m   = EXCLUDED.freezing_level_max_m,
                freezing_level_min_m   = EXCLUDED.freezing_level_min_m,
                wind_700hpa_max_kmh    = EXCLUDED.wind_700hpa_max_kmh,
                wind_dir_dominant_deg  = EXCLUDED.wind_dir_dominant_deg,
                wind_700hpa_dir_deg    = EXCLUDED.wind_700hpa_dir_deg
            RETURNING id
        """, {
            "resort_id":     snap.resort_id,
            "now":           datetime.now(timezone.utc),
            "date":          snapshot_date,
            "lifts_open":    snap.lifts_open if not snap.error else None,
            "lifts_total":   snap.lifts_total if not snap.error else None,
            "pct_open":      snap.pct_open if not snap.error else None,
            "pistes_open_km":  snap.pistes_open_km,
            "pistes_total_km": snap.pistes_total_km,
            "source":        snap.source,
            "is_hol":        is_hol,
            "hol_name":      hol_name,
            "error":         snap.error,
            "snow_mountain":       snap.snow_depth_mountain_cm,
            "snow_valley":         snap.snow_depth_valley_cm,
            "snow_source":         snap.snow_source,
            "snow_condition":      snap.snow_condition,
            "last_snowfall_date":  snap.last_snowfall_date,
            "piste_conditions":    snap.piste_conditions,
            "avalanche_danger":    snap.avalanche_danger,
            "wind_gust":           snap.wind_gust_max_kmh,
            "wind_speed":          snap.wind_speed_max_kmh,
            "temp_min":            snap.temp_min_c,
            "temp_max":            snap.temp_max_c,
            "fresh_snow":          snap.fresh_snow_cm,
            "precipitation":       snap.precipitation_mm,
            "weather_code":        snap.weather_code,
            "sunshine":            snap.sunshine_hours,
            "fl_max":              snap.freezing_level_max_m,
            "fl_min":              snap.freezing_level_min_m,
            "wind700":             snap.wind_700hpa_max_kmh,
            "wind_dir":            snap.wind_dir_dominant_deg,
            "wind700_dir":         snap.wind_700hpa_dir_deg,
            "slot":                slot,
        })
        row = cur.fetchone()
        if row is None:
            return None
        snapshot_id = row["id"]

        # Save per-source aggregate readings (primary + bergfex side by side)
        for rd in snap.source_readings:
            cur.execute("""
                INSERT INTO source_readings
                    (snapshot_id, source, lifts_open, lifts_total,
                     pistes_open_km, pistes_total_km, error)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (snapshot_id, source) DO UPDATE SET
                    lifts_open      = EXCLUDED.lifts_open,
                    lifts_total     = EXCLUDED.lifts_total,
                    pistes_open_km  = EXCLUDED.pistes_open_km,
                    pistes_total_km = EXCLUDED.pistes_total_km,
                    error           = EXCLUDED.error
            """, (snapshot_id, rd.source, rd.lifts_open, rd.lifts_total,
                  rd.pistes_open_km, rd.pistes_total_km, rd.error))

        # Save individual lifts (only if we have named lifts, i.e. from primary scrapers)
        named_lifts = [l for l in snap.lifts if not l.name.startswith("lift_")]
        if named_lifts:
            for lift in named_lifts:
                # Upsert lift record
                cur.execute("""
                    INSERT INTO lifts (resort_id, name, is_link, first_seen, last_seen)
                    VALUES (%(resort_id)s, %(name)s, %(is_link)s, %(date)s, %(date)s)
                    ON CONFLICT (resort_id, name) DO UPDATE SET
                        last_seen = EXCLUDED.last_seen,
                        is_link   = EXCLUDED.is_link
                    RETURNING id
                """, {
                    "resort_id": snap.resort_id,
                    "name":      lift.name,
                    "is_link":   lift.is_link,
                    "date":      snapshot_date,
                })
                lift_row = cur.fetchone()
                if lift_row:
                    cur.execute("""
                        INSERT INTO lift_readings (snapshot_id, lift_id, status, raw_status)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT DO NOTHING
                    """, (snapshot_id, lift_row["id"], lift.status, lift.raw_status or None))

        # Save individual pistes (only if we have named pistes)
        named_pistes = [p for p in snap.pistes if p.name]
        if named_pistes:
            for piste in named_pistes:
                cur.execute("""
                    INSERT INTO pistes (resort_id, name, colour, first_seen, last_seen)
                    VALUES (%(resort_id)s, %(name)s, %(colour)s, %(date)s, %(date)s)
                    ON CONFLICT (resort_id, name) DO UPDATE SET
                        last_seen = EXCLUDED.last_seen,
                        colour    = EXCLUDED.colour
                    RETURNING id
                """, {
                    "resort_id": snap.resort_id,
                    "name":      piste.name,
                    "colour":    piste.colour,
                    "date":      snapshot_date,
                })
                piste_row = cur.fetchone()
                if piste_row:
                    cur.execute("""
                        INSERT INTO piste_readings (snapshot_id, piste_id, status, colour)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT DO NOTHING
                    """, (snapshot_id, piste_row["id"], piste.status, piste.colour))

    return snapshot_id
