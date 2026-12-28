from datetime import datetime
from math import atan2, cos, radians, sin, sqrt
from typing import Optional

from fastapi import APIRouter, Header, HTTPException

from backend.adapters.simulator import seed_demo_data_if_empty
from backend.db import get_db, get_latest_snapshot, get_setting
from backend.models import VehicleTelemetry
from backend.security import verify_token
from backend.services.battery_profile import battery_status, resolve_battery_capacity
from backend.services.collector import collector

router = APIRouter(prefix="/api/v1", tags=["vehicle"])


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """两点球面距离（km），用于由 GPS 坐标累积里程。"""
    r = 6371.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return r * 2 * atan2(sqrt(a), sqrt(1 - a))


def _power_curve_from_trip(trip_id: int, battery_kwh: float, max_km: float) -> list[dict]:
    """从 trip_points 的 SOC 变化推算瞬时功率（kW），按里程排序返回。

    官方接口不提供行驶放电功率，此处用 SOC 差分近似：
        power_kw ≈ -(ΔSOC/100) × battery_kwh / Δt_hours
    只保留 speed_kmh > 0 且 dt > 0 的点，避免怠速/驻车噪声。
    返回字段：distance_km（从行程起点累计）、power_kw、speed_kmh、timestamp。
    """
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT timestamp, latitude, longitude, soc, speed_kmh
            FROM trip_points
            WHERE trip_id = ?
            ORDER BY timestamp ASC
            """,
            (trip_id,),
        ).fetchall()

    if len(rows) < 2:
        return []

    points: list[dict] = []
    prev = None
    cum_km = 0.0
    for r in rows:
        lat, lon = r["latitude"], r["longitude"]
        soc = r["soc"]
        speed = r["speed_kmh"] or 0.0
        ts = datetime.fromisoformat(r["timestamp"]) if isinstance(r["timestamp"], str) else r["timestamp"]
        if prev is not None:
            dt_hours = (ts - prev["timestamp"]).total_seconds() / 3600.0
            d_soc = prev["soc"] - soc  # SOC 下降为正
            step_km = _haversine_km(prev["lat"], prev["lon"], lat, lon)
            cum_km += step_km
            if dt_hours > 0 and d_soc != 0 and step_km > 0:
                power_kw = round((d_soc / 100.0) * battery_kwh / dt_hours, 1)
                points.append({
                    "distance_km": round(cum_km, 3),
                    "power_kw": power_kw,
                    "speed_kmh": speed,
                    "timestamp": ts.isoformat(),
                })
        prev = {"lat": lat, "lon": lon, "soc": soc, "timestamp": ts}

    # 只保留最后 max_km 公里
    if cum_km > max_km and points:
        cutoff = cum_km - max_km
        filtered = [p for p in points if p["distance_km"] >= cutoff]
        if not filtered:
            return []
        # 找到 cutoff 前后两个点，在 cutoff 处插值一个起点
        before = [p for p in points if p["distance_km"] < cutoff]
        if before:
            p0, p1 = before[-1], filtered[0]
            span = p1["distance_km"] - p0["distance_km"]
            if span > 0:
                ratio = (cutoff - p0["distance_km"]) / span
                interp = {
                    "distance_km": cutoff,
                    "power_kw": round(p0["power_kw"] + (p1["power_kw"] - p0["power_kw"]) * ratio, 1),
                    "speed_kmh": round(p0["speed_kmh"] + (p1["speed_kmh"] - p0["speed_kmh"]) * ratio, 1),
                    "timestamp": p1["timestamp"],
                }
                filtered.insert(0, interp)
        # 重新归零距离
        base = filtered[0]["distance_km"]
        for p in filtered:
            p["distance_km"] = round(p["distance_km"] - base, 3)
        points = filtered

    # 按距离等距重采样，确保 X 轴数据分布均匀
    if len(points) >= 2:
        points = _resample_power_curve(points, max_km)

    return points


def _resample_power_curve(points: list[dict], max_km: float, num_samples: int = 50) -> list[dict]:
    """将功率曲线按距离等距重采样，消除数据点聚集问题。"""
    if len(points) < 2:
        return points

    # 按 distance_km 排序
    points.sort(key=lambda p: p["distance_km"])

    # 确定实际距离范围
    d_min = points[0]["distance_km"]
    d_max = points[-1]["distance_km"]
    if d_max <= d_min:
        return points

    # 生成等距采样点
    resampled = []
    step = (d_max - d_min) / (num_samples - 1)

    for i in range(num_samples):
        d = d_min + i * step
        # 找到 d 前后的两个点进行线性插值
        for j in range(len(points) - 1):
            p0, p1 = points[j], points[j + 1]
            if p0["distance_km"] <= d <= p1["distance_km"]:
                span = p1["distance_km"] - p0["distance_km"]
                if span > 0:
                    ratio = (d - p0["distance_km"]) / span
                    power = round(p0["power_kw"] + (p1["power_kw"] - p0["power_kw"]) * ratio, 1)
                    speed = round(p0["speed_kmh"] + (p1["speed_kmh"] - p0["speed_kmh"]) * ratio, 1)
                else:
                    power = p0["power_kw"]
                    speed = p0["speed_kmh"]
                resampled.append({
                    "distance_km": round(d, 3),
                    "power_kw": power,
                    "speed_kmh": speed,
                    "timestamp": p1["timestamp"],
                })
                break
        else:
            # d 超出范围，取最近点
            if d <= d_min:
                resampled.append(points[0].copy())
            else:
                resampled.append(points[-1].copy())

    return resampled


@router.get("/vehicle/recent-power")
def get_recent_power(km: float = 10.0):
    """返回最近一次行程中最后 km 公里的功率-里程曲线。

    若最近一段行程里程不足 km，则向前合并更早的行程直到累计够 km。
    """
    battery_kwh, _ = resolve_battery_capacity()
    max_km = max(1.0, min(float(km or 10.0), 50.0))

    with get_db() as conn:
        # 找最近一段 completed 行程
        trips = conn.execute(
            """
            SELECT id, distance_km, started_at
            FROM trips
            WHERE status = 'completed' AND distance_km > 0
            ORDER BY started_at DESC
            LIMIT 10
            """
        ).fetchall()

    if not trips:
        return {"km": max_km, "points": [], "trip_id": None}

    # 从最近行程开始累计，直到够 max_km
    selected: list[int] = []
    total_km = 0.0
    for t in trips:
        selected.append(t["id"])
        total_km += t["distance_km"] or 0
        if total_km >= max_km:
            break

    # 合并多段行程的功率点，按时间顺序拼接
    all_points: list[dict] = []
    for tid in reversed(selected):  # 旧→新
        all_points.extend(_power_curve_from_trip(tid, battery_kwh, max_km))

    # 如果只保留了最后 max_km，需要把距离轴重新对齐到 0~max_km
    if all_points:
        # 按 distance_km 排序（跨行程时 distance 会重置，这里只取最后一个行程的点更干净）
        # 简化：只返回最后一段行程的曲线，若不足 km 则补充前一段
        last_trip_points = _power_curve_from_trip(selected[-1], battery_kwh, max_km)
        if len(last_trip_points) >= 2:
            all_points = last_trip_points
        else:
            # 最后一段太短，把前一段的尾部接上
            prev_points = _power_curve_from_trip(selected[-2], battery_kwh, max_km) if len(selected) > 1 else []
            all_points = prev_points[-len(last_trip_points):] + last_trip_points if prev_points else last_trip_points

    return {
        "km": max_km,
        "trip_id": selected[-1] if selected else None,
        "battery_kwh": battery_kwh,
        "points": all_points,
    }


@router.get("/vehicle/status")
def get_vehicle_status():
    snap = get_latest_snapshot()
    basic = get_setting("nio_basic_stats", {}) or {}
    with get_db() as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_trips,
                COALESCE(SUM(distance_km), 0) AS total_trip_km,
                COALESCE(AVG(NULLIF(consumption_kwh_per_100km, 0)), 0) AS avg_consumption,
                COUNT(DISTINCT substr(started_at, 1, 10)) AS driving_days
            FROM trips WHERE status = 'completed'
            """
        ).fetchone()
        charge_totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_sessions,
                COALESCE(SUM(energy_added_kwh), 0) AS total_kwh,
                COALESCE(SUM(cost_cny), 0) AS total_cost,
                SUM(CASE WHEN charge_type = 'swap' THEN 1 ELSE 0 END) AS swap_count
            FROM charge_sessions WHERE status = 'completed'
            """
        ).fetchone()

    return {
        "vehicle_name": get_setting("vehicle_name", "我的蔚来"),
        # 电池：版本（75 kWh 三元锂 / 100 kWh 三元锂）、标称容量、实测可用容量、生效容量
        **battery_status(),
        "active_adapter": collector.get_active_adapter_name(),
        "last_poll_at": collector.last_poll_at,
        "last_error": collector.last_error,
        "basic_stats": basic,
        "snapshot": snap,
        "summary": {
            "total_trips": totals["total_trips"],
            "total_trip_km": round(totals["total_trip_km"], 1),
            "avg_consumption": round(totals["avg_consumption"], 2),
            "driving_days": totals["driving_days"] or 0,
            "total_charge_sessions": charge_totals["total_sessions"],
            "total_energy_kwh": round(charge_totals["total_kwh"], 1),
            "total_cost_cny": round(charge_totals["total_cost"], 2),
            "swap_count": charge_totals["swap_count"] or 0,
        },
    }


@router.get("/vehicle/exterior")
async def get_vehicle_exterior():
    """返回车辆外观/车型信息。

    优先使用 /switch/cars 同步的 vehicle_profile（含官方 CDN 渲染图）；
    若尚未同步则回退到手动配置的 vehicle_exterior。
    """
    profile = get_setting("vehicle_profile", None)
    if profile and profile.get("image"):
        # 优先从 option_list 解析具体车型描述（如 "2026款 ES8六座行政签名版"）
        # fallback: model_type/car_model_desc → display_name/nick_name
        specific_model = ""
        option_list = profile.get("option_list")
        if option_list:
            try:
                import json
                opts = json.loads(option_list) if isinstance(option_list, str) else option_list
                if isinstance(opts, list):
                    for opt in opts:
                        if isinstance(opt, dict) and opt.get("type") == "F00001":
                            specific_model = opt.get("desc") or ""
                            break
            except (json.JSONDecodeError, TypeError):
                pass
        generation_name = (
            specific_model
            or profile.get("car_model_desc")
            or profile.get("model_type")
            or profile.get("display_name")
            or profile.get("nick_name")
            or ""
        )
        model_name = profile.get("model_type") or profile.get("car_model_desc") or ""
        return {
            "generation_name": generation_name,
            "model_name": model_name,
            "img_url": profile.get("image"),
            "source": "nio_api",
        }
    return get_setting("vehicle_exterior", None)


@router.post("/vehicle/poll")
async def trigger_poll():
    return await collector.poll_once()


@router.post("/simulator/action/{mode}")
async def simulator_action(mode: str):
    if mode == "seed_demo":
        # 演示数据只在数据库完全为空时注入，避免污染真实账本
        with get_db() as conn:
            has_real_data = False
            for table in ("trips", "charge_sessions", "vehicle_snapshots", "parked_sessions"):
                count = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
                if count > 0:
                    has_real_data = True
                    break
        if has_real_data:
            return {
                "ok": False,
                "message": "检测到已有真实数据，已跳过演示数据生成（避免污染真车账本）。如需演示请使用全新的实例。",
            }
        seed_demo_data_if_empty()
        return {"ok": True, "message": "已生成演示行程数据"}
    new_mode = collector.simulator.trigger_mode(mode)
    res = await collector.poll_once()
    return {"ok": True, "mode": new_mode, "poll": res}


@router.post("/ingest/telemetry")
async def ingest_telemetry(
    payload: VehicleTelemetry,
    x_webhook_token: Optional[str] = Header(default=None),
):
    # P1 修复：密钥为空时原先直接放行，等于关掉鉴权；现在失败关闭。
    if not verify_token(x_webhook_token):
        raise HTTPException(status_code=401, detail="Invalid X-Webhook-Token")
    payload.raw_source = "webhook"
    return await collector.ingest_telemetry(payload)
