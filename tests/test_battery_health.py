"""电池健康与参考容量推算单元测试（蔚来 ES8 100 kWh 电池包）。"""

from backend.db import get_db
from backend.services.battery_health import compute_battery_health


def test_battery_health_combines_drive_and_charge_and_filters_noise():
    with get_db() as conn:
        # 1. 合法官方行驶样本（ΔSOC=20%, 耗电 18.8 kWh -> 94.0 kWh）
        conn.execute(
            """
            INSERT INTO trips (
                external_trip_id, started_at, ended_at, status,
                start_soc, end_soc, distance_km, duration_min, energy_used_kwh,
                start_lat, start_lng
            ) VALUES
                ('t1', '2026-12-20T08:00:00', '2026-12-20T09:00:00', 'completed', 90, 70, 50, 60, 18.8, 31.23, 121.47),
                ('t2', '2026-12-21T08:00:00', '2026-12-21T09:00:00', 'completed', 85, 55, 80, 75, 28.2, 31.23, 121.47),
                -- ΔSOC 只有 5%（< 10%），应被过滤
                ('t_small', '2026-12-22T08:00:00', '2026-12-22T08:15:00', 'completed', 80, 75, 10, 15, 2.5, 31.23, 121.47),
                -- 非官方行程（external_trip_id 为空），避免循环论证应被过滤
                (NULL, '2026-12-22T09:00:00', '2026-12-22T10:00:00', 'completed', 90, 60, 70, 60, 10.0, 31.23, 121.47)
            """
        )

        # 2. 合法车端充电样本（ΔSOC=50%, 车端实测 47.0 kWh -> 94.0 kWh）
        #    + 官方超充订单（ΔSOC=40%, 桩端 40.0 kWh * 0.94 = 37.6 -> 94.0 kWh）
        #    + 换电记录（应剔除）
        #    + estimated 推算记录（应剔除）
        conn.execute(
            """
            INSERT INTO charge_sessions (
                started_at, ended_at, status, charge_type,
                start_soc, end_soc, start_range_km, end_range_km,
                energy_added_kwh, duration_min, cost_cny, price_per_kwh,
                latitude, longitude, location_name, data_source
            ) VALUES
                ('2026-12-20T22:00:00', '2026-12-21T01:00:00', 'completed', 'ac_slow', 30, 80, 191, 508, 47.0, 180, 14.6, 0.31, 31.23, 121.47, '家充', 'vehicle'),
                ('2026-12-22T12:00:00', '2026-12-22T12:40:00', 'completed', 'dc_fast', 20, 60, 127, 381, 40.0, 40, 59.6, 1.49, 31.23, 121.47, '超充', 'official'),
                ('2026-12-22T18:00:00', '2026-12-22T18:05:00', 'completed', 'swap', 20, 92, 127, 584, 67.7, 5, 94.8, 1.40, 31.23, 121.47, '换电站', 'official'),
                ('2026-12-23T12:00:00', '2026-12-23T14:00:00', 'completed', 'ac_slow', 30, 80, 191, 508, 15.0, 120, 5.0, 0.33, 31.23, 121.47, '推算', 'estimated')
            """
        )

    report = compute_battery_health()
    assert report["battery_pack"] == "es8_100"
    assert report["drive_sample_count"] == 2
    assert report["charge_sample_count"] == 2
    assert report["total_sample_count"] == 4
    assert 93.8 <= report["drive_estimated_kwh"] <= 94.2
    assert 93.8 <= report["charge_estimated_kwh"] <= 94.2
    assert 93.8 <= report["reference_usable_kwh"] <= 94.2
    # 基准可用 = 标称 100 × 可用系数 0.94 = 94.0 → SOH 100%
    assert 98.0 <= report["soh_pct"] <= 100.0
    assert len(report["trend"]) == 4
