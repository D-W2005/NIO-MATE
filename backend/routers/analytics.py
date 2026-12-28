from datetime import datetime

from fastapi import APIRouter

from backend.db import get_db
from backend.services.battery_health import compute_battery_health
from backend.services.battery_profile import resolve_battery_capacity

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _historical_park_estimates(conn, existing_parked):
    """根据相邻官方行程 SOC 推算历史停放掉电，返回只读虚拟记录。"""
    trips = conn.execute(
        """
        SELECT id, started_at, ended_at, start_soc, end_soc,
               start_lat, start_lng, end_lat, end_lng, end_address, start_address
        FROM trips
        WHERE status = 'completed' AND ended_at IS NOT NULL
          AND start_soc > 0 AND end_soc > 0
        ORDER BY ended_at ASC
        """
    ).fetchall()
    charges = conn.execute(
        "SELECT started_at, COALESCE(ended_at, started_at) AS ended_at FROM charge_sessions"
    ).fetchall()
    capacity_kwh, _ = resolve_battery_capacity()

    def overlaps(a_start, a_end, b_start, b_end):
        return a_start < b_end and a_end > b_start

    def distance_m(a, b):
        from math import asin, cos, radians, sin, sqrt

        lat1, lon1, lat2, lon2 = map(
            radians, (a["end_lat"], a["end_lng"], b["start_lat"], b["start_lng"])
        )
        dlat, dlng = lat2 - lat1, lon2 - lon1
        h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlng / 2) ** 2
        return 6_371_000 * 2 * asin(sqrt(h))

    estimates = []
    skipped_soc_rise = 0
    for previous, following in zip(trips, trips[1:]):
        start = datetime.fromisoformat(previous["ended_at"])
        end = datetime.fromisoformat(following["started_at"])
        duration_h = (end - start).total_seconds() / 3600.0
        soc_drop = round(float(previous["end_soc"]) - float(following["start_soc"]), 2)
        if duration_h < 0.5:
            continue
        if soc_drop < 0:
            skipped_soc_rise += 1
            continue
        if soc_drop < 0.5:
            continue

        coords = (previous["end_lat"], previous["end_lng"], following["start_lat"], following["start_lng"])
        if all(value is not None for value in coords) and distance_m(previous, following) > 2_000:
            continue
        if any(
            overlaps(
                start, end,
                datetime.fromisoformat(charge["started_at"]),
                datetime.fromisoformat(charge["ended_at"]),
            )
            for charge in charges
        ):
            continue
        if any(
            overlaps(
                start, end,
                datetime.fromisoformat(park["started_at"]),
                datetime.fromisoformat(park["ended_at"] or park["started_at"]),
            )
            for park in existing_parked
        ):
            continue

        energy_drop = round(soc_drop / 100.0 * capacity_kwh, 2)
        location = previous["end_address"] or following["start_address"] or "停放点"
        estimates.append({
            "id": -((int(previous["id"]) * 1_000_000) + int(following["id"])),
            "started_at": previous["ended_at"],
            "ended_at": following["started_at"],
            "status": "completed",
            "start_soc": float(previous["end_soc"]),
            "end_soc": float(following["start_soc"]),
            "soc_drop": soc_drop,
            "energy_drop_kwh": energy_drop,
            "duration_hours": round(duration_h, 2),
            "drain_pct_per_day": round(soc_drop / duration_h * 24.0, 2),
            "latitude": previous["end_lat"] or following["start_lat"],
            "longitude": previous["end_lng"] or following["start_lng"],
            "location_name": f"历史估算 · {location}",
            "avg_outside_temp_c": None,
            "is_estimated": True,
        })
    return estimates, skipped_soc_rise


@router.get("/battery-health")
def analytics_battery_health():
    return compute_battery_health()


@router.get("/overview")
def analytics_overview():
    with get_db() as conn:
        daily = conn.execute(
            """
            SELECT
                substr(started_at, 1, 10) AS day,
                ROUND(SUM(distance_km), 1) AS distance_km,
                ROUND(SUM(energy_used_kwh), 2) AS energy_kwh,
                ROUND(AVG(NULLIF(consumption_kwh_per_100km, 0)), 2) AS avg_consumption,
                COUNT(*) AS trip_count
            FROM trips
            WHERE status = 'completed'
            GROUP BY substr(started_at, 1, 10)
            ORDER BY day DESC
            LIMIT 30
            """
        ).fetchall()

        temp_buckets = conn.execute(
            """
            WITH enriched_trips AS (
                SELECT t.*,
                       COALESCE(t.avg_outside_temp_c, (
                           SELECT AVG(tp.outside_temp_c) FROM trip_points tp
                           WHERE tp.trip_id = t.id AND tp.outside_temp_c IS NOT NULL
                       ), (
                           SELECT AVG(s.outside_temp_c) FROM vehicle_snapshots s
                           WHERE s.timestamp >= t.started_at
                             AND s.timestamp <= t.ended_at
                             AND s.outside_temp_c IS NOT NULL
                       )) AS observed_temp_c
                FROM trips t
            )
            SELECT
                CASE
                    WHEN observed_temp_c < 5 THEN '< 5°C'
                    WHEN observed_temp_c < 15 THEN '5-15°C'
                    WHEN observed_temp_c < 25 THEN '15-25°C'
                    ELSE '> 25°C'
                END AS bucket,
                ROUND(AVG(consumption_kwh_per_100km), 2) AS avg_consumption,
                COUNT(*) AS trips
            FROM enriched_trips
            WHERE status = 'completed' AND observed_temp_c IS NOT NULL AND consumption_kwh_per_100km > 0
            GROUP BY bucket
            """
        ).fetchall()

        speed_buckets = conn.execute(
            """
            SELECT
                CASE
                    WHEN avg_speed_kmh < 30 THEN '城区低速 (<30)'
                    WHEN avg_speed_kmh < 60 THEN '城市快速 (30-60)'
                    WHEN avg_speed_kmh < 90 THEN '环路/高架 (60-90)'
                    ELSE '高速巡航 (>90)'
                END AS bucket,
                ROUND(AVG(consumption_kwh_per_100km), 2) AS avg_consumption,
                COUNT(*) AS trips
            FROM trips
            WHERE status = 'completed' AND consumption_kwh_per_100km > 0
            GROUP BY bucket
            """
        ).fetchall()

        parked = conn.execute("SELECT * FROM parked_sessions").fetchall()
        parked_records = [dict(row) for row in parked]
        estimates, skipped_soc_rise = _historical_park_estimates(conn, parked)
        parked_records.extend(estimates)
        parked_records.sort(key=lambda row: row["started_at"], reverse=True)

        charge_by_type = conn.execute(
            """
            SELECT
                charge_type,
                COUNT(*) AS sessions,
                ROUND(SUM(energy_added_kwh), 2) AS total_kwh,
                ROUND(SUM(cost_cny), 2) AS total_cost
            FROM charge_sessions
            WHERE status = 'completed'
            GROUP BY charge_type
            """
        ).fetchall()

    return {
        "battery_health": compute_battery_health(),
        "daily": [dict(r) for r in reversed(daily)],
        "temp_buckets": [dict(r) for r in temp_buckets],
        "speed_buckets": [dict(r) for r in speed_buckets],
        "parked_sessions": parked_records,
        "parked_estimate_notice": (
            f"历史回溯中有 {skipped_soc_rise} 段相邻行程 SOC 回升，已跳过（可能存在未导入的充电或换电），不计作停放掉电。"
        ),
        "charge_by_type": [dict(r) for r in charge_by_type],
    }
