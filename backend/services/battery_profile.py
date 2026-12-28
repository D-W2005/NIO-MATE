"""蔚来电池版本识别与可用容量校准。

蔚来（ES8 等车型）有两款常见电池（均为设计/标称容量）：
  - 75 kWh 三元锂，CLTC 465 km
  - 100 kWh 三元锂，CLTC 635 km

「设计容量」不等于「可用容量」：车端 SOC 显示窗口只覆盖电池的一部分，
所以用标称容量反推能耗会系统性偏高。实测（ES8 100 kWh 车，按行程 SOC 差反推）：
约 0.94 倍标称值。

怎么认出装的是哪款电池：
车端 remaining_range 是 CLTC 表显续航，与 SOC 严格线性：

    满电 CLTC 续航 = remaining_range / (soc / 100)

于是：满电续航 ≈465 → 75 kWh；≈635 → 100 kWh。
这个信号来自车辆自身状态接口，不需要用户手填，也不需要等官方行程同步。

可用容量的取值优先级（见 resolve_battery_capacity）：
  1. 用户手动覆盖（明确意图，最高优先）
  2. 官方行程实测（dump_energy ÷ SOC，与电池版本无关，最准）
  3. 标称容量 × 可用系数估算（未实测时；系数 0.94 为 ES8 100 kWh 实测估算值，
     75 kWh 版沿用同一系数，属未经验证的估算）
"""

from typing import Any, Optional

from backend.adapters.charge_capture import estimate_battery_capacity_from_trip as _estimate_capacity
from backend.db import get_setting, set_setting

__all__ = [
    "PACKS",
    "DEFAULT_PACK",
    "pack_info",
    "full_cltc_range_km",
    "detect_pack",
    "estimate_battery_capacity_from_trip",
    "resolve_battery_capacity",
    "apply_pack",
    "battery_status",
]

# 电池版本表：设计容量 / CLTC 续航 / 化学体系 / 可用系数
# key 为通用标识，label 为前端显示名
PACKS: dict[str, dict[str, Any]] = {
    # ES8 NMC
    "es8_75": {
        "nominal_kwh": 75.0,
        "cltc_range_km": 465.0,
        "chemistry": "NMC",
        "chemistry_label": "三元锂",
        "label": "75 kWh 三元锂（ES8）",
        "usable_ratio": 0.94,
        "usable_ratio_verified": False,
        "models": ["ES8"],
    },
    "es8_100": {
        "nominal_kwh": 100.0,
        "cltc_range_km": 635.0,
        "chemistry": "NMC",
        "chemistry_label": "三元锂",
        "label": "100 kWh 三元锂（ES8）",
        "usable_ratio": 0.94,
        "usable_ratio_verified": True,
        "models": ["ES8"],
    },
    # ET5T LFP（磷酸铁锂）
    "et5t_75": {
        "nominal_kwh": 75.0,
        "cltc_range_km": 530.0,
        "chemistry": "LFP",
        "chemistry_label": "磷酸铁锂",
        "label": "75 kWh 磷酸铁锂（ET5T）",
        "usable_ratio": 0.92,
        "usable_ratio_verified": False,
        "models": ["ET5T", "ET5"],
    },
    "et5t_100": {
        "nominal_kwh": 100.0,
        "cltc_range_km": 605.0,
        "chemistry": "LFP",
        "chemistry_label": "磷酸铁锂",
        "label": "100 kWh 磷酸铁锂（ET5T）",
        "usable_ratio": 0.92,
        "usable_ratio_verified": False,
        "models": ["ET5T", "ET5"],
    },
    # ES6 LFP
    "es6_75": {
        "nominal_kwh": 75.0,
        "cltc_range_km": 510.0,
        "chemistry": "LFP",
        "chemistry_label": "磷酸铁锂",
        "label": "75 kWh 磷酸铁锂（ES6）",
        "usable_ratio": 0.92,
        "usable_ratio_verified": False,
        "models": ["ES6"],
    },
    "es6_100": {
        "nominal_kwh": 100.0,
        "cltc_range_km": 625.0,
        "chemistry": "LFP",
        "chemistry_label": "磷酸铁锂",
        "label": "100 kWh 磷酸铁锂（ES6）",
        "usable_ratio": 0.92,
        "usable_ratio_verified": False,
        "models": ["ES6"],
    },
    # ET7 NMC
    "et7_75": {
        "nominal_kwh": 75.0,
        "cltc_range_km": 500.0,
        "chemistry": "NMC",
        "chemistry_label": "三元锂",
        "label": "75 kWh 三元锂（ET7）",
        "usable_ratio": 0.94,
        "usable_ratio_verified": False,
        "models": ["ET7"],
    },
    "et7_100": {
        "nominal_kwh": 100.0,
        "cltc_range_km": 660.0,
        "chemistry": "NMC",
        "chemistry_label": "三元锂",
        "label": "100 kWh 三元锂（ET7）",
        "usable_ratio": 0.94,
        "usable_ratio_verified": False,
        "models": ["ET7"],
    },
    # 通用兜底（未知车型时按 CLTC 续航最接近的版本匹配）
    "generic_75": {
        "nominal_kwh": 75.0,
        "cltc_range_km": 500.0,
        "chemistry": "NMC",
        "chemistry_label": "三元锂",
        "label": "75 kWh 电池",
        "usable_ratio": 0.92,
        "usable_ratio_verified": False,
        "models": [],
    },
    "generic_100": {
        "nominal_kwh": 100.0,
        "cltc_range_km": 635.0,
        "chemistry": "NMC",
        "chemistry_label": "三元锂",
        "label": "100 kWh 电池",
        "usable_ratio": 0.92,
        "usable_ratio_verified": False,
        "models": [],
    },
}

# 满电 CLTC 续航容差（±6%）
_RANGE_TOLERANCE = 0.06
_MIN_SOC_FOR_DETECT = 30.0

# 旧 key → 新 key 兼容（DB 中可能存有 "75"/"100"）
_LEGACY_PACK_MAP = {"75": "es8_75", "100": "es8_100"}

DEFAULT_PACK = "es8_100"


def _normalize_pack_key(pack: str) -> str:
    """兼容旧 key（75/100）→ 新 key（es8_75/es8_100）。"""
    return _LEGACY_PACK_MAP.get(pack, pack)


def pack_info(pack: str) -> dict[str, Any]:
    key = _normalize_pack_key(pack)
    return PACKS.get(key, PACKS[DEFAULT_PACK])


def full_cltc_range_km(soc: float, remaining_range_km: float) -> Optional[float]:
    """由 SOC 与表显续航反推满电 CLTC 续航（km）。

    SOC 太低时表显续航非线性误差被放大，不参与判定。
    """
    try:
        soc_f = float(soc)
        rng_f = float(remaining_range_km)
    except (TypeError, ValueError):
        return None
    if soc_f < _MIN_SOC_FOR_DETECT or soc_f > 100 or rng_f <= 0:
        return None
    return rng_f / (soc_f / 100.0)


def detect_pack(soc: float, remaining_range_km: float, model_type: str = "") -> Optional[str]:
    """根据 SOC + 表显续航 + 车型识别电池版本。

    充电状态下表显续航可能已含充电预估（不再与 SOC 线性），调用方需自行跳过。
    model_type 用于过滤候选电池包（如 ET5T 只匹配 ET5T/通用条目）。
    """
    full = full_cltc_range_km(soc, remaining_range_km)
    if full is None:
        return None
    # 优先匹配车型专属条目，其次通用条目
    candidates = []
    for key, info in PACKS.items():
        models = info.get("models", [])
        if model_type and models and model_type in models:
            candidates.append((key, info, 0))  # 车型专属优先级最高
        elif not models:
            candidates.append((key, info, 1))  # 通用条目次之
        # 非本车型且非通用的条目跳过
    if not candidates:
        # 没有车型匹配时退回全部条目
        candidates = [(k, v, 2) for k, v in PACKS.items()]

    best: Optional[str] = None
    best_diff = float("inf")
    best_priority = 99
    for key, info, priority in candidates:
        diff = abs(full - info["cltc_range_km"]) / info["cltc_range_km"]
        if diff <= _RANGE_TOLERANCE:
            # 优先选车型专属，其次 diff 最小
            if priority < best_priority or (priority == best_priority and diff < best_diff):
                best = key
                best_diff = diff
                best_priority = priority
    return best


def estimate_battery_capacity_from_trip(trip: dict[str, Any]) -> Optional[float]:
    """从官方行程数据反推电池真实可用容量（kWh）。

    实现见 backend/adapters/charge_capture.py，此处直接转出，
    避免同一算法在两处各写一份导致口径漂移。
    """
    return _estimate_capacity(trip)


def resolve_battery_capacity() -> tuple[float, str]:
    """返回 (生效可用容量 kWh, 来源标记)。

    来源标记：override=用户手动覆盖 / measured=官方行程实测 / estimated=标称估算
    """
    override = get_setting("battery_capacity_override_kwh", None)
    if override is not None:
        try:
            value = float(override)
            if 10.0 <= value <= 150.0:
                return value, "override"
        except (TypeError, ValueError):
            pass

    measured = get_setting("battery_capacity_measured_kwh", None)
    if measured is not None:
        try:
            value = float(measured)
            if 10.0 <= value <= 150.0:
                return value, "measured"
        except (TypeError, ValueError):
            pass
    pack = _normalize_pack_key(str(get_setting("battery_pack", DEFAULT_PACK) or DEFAULT_PACK))
    info = pack_info(pack)
    return round(info["nominal_kwh"] * info["usable_ratio"], 2), "estimated"


def apply_pack(pack: str, user_set: bool = False) -> bool:
    """把识别到的电池版本写入设置（标称容量 / 化学体系 / CLTC 续航）。

    user_set=True 表示这是用户主动选择的版本，自动识别不再覆盖。
    返回是否发生了写入。

    注意：实测可用容量是针对具体电池包测出来的，换版本后必须作废，
    否则会把旧电池包的容量用到新包上。
    """
    pack = _normalize_pack_key(pack)
    if pack not in PACKS:
        return False
    info = PACKS[pack]
    changed = False
    previous = get_setting("battery_pack", None)
    if previous != pack:
        set_setting("battery_pack", pack)
        changed = True
        # 换了电池版本 → 旧包的实测容量作废，等新版本的官方行程重新校准
        if get_setting("battery_capacity_measured_kwh", None) is not None:
            set_setting("battery_capacity_measured_kwh", None)
    if get_setting("battery_capacity_kwh", None) != info["nominal_kwh"]:
        set_setting("battery_capacity_kwh", info["nominal_kwh"])
        changed = True
    if get_setting("battery_chemistry", None) != info["chemistry"]:
        set_setting("battery_chemistry", info["chemistry"])
        changed = True
    if get_setting("cltc_range_km", None) != info["cltc_range_km"]:
        set_setting("cltc_range_km", info["cltc_range_km"])
        changed = True
    if user_set and not get_setting("battery_pack_user_set", False):
        set_setting("battery_pack_user_set", True)
        changed = True
    return changed


def battery_status() -> dict[str, Any]:
    """给前端用的电池状态汇总。"""
    pack = _normalize_pack_key(str(get_setting("battery_pack", DEFAULT_PACK) or DEFAULT_PACK))
    info = pack_info(pack)
    measured = get_setting("battery_capacity_measured_kwh", None)
    override = get_setting("battery_capacity_override_kwh", None)
    effective, source = resolve_battery_capacity()
    detected = get_setting("battery_pack_detected", None)
    return {
        "battery_pack": pack,
        "battery_pack_label": info["label"],
        "battery_chemistry": info["chemistry"],
        "battery_chemistry_label": info["chemistry_label"],
        "battery_pack_user_set": bool(get_setting("battery_pack_user_set", False)),
        "battery_pack_detected": detected,
        "battery_capacity_nominal_kwh": info["nominal_kwh"],
        "battery_capacity_measured_kwh": measured,
        "battery_capacity_override_kwh": override,
        "battery_capacity_effective_kwh": effective,
        "battery_capacity_source": source,
        "cltc_range_km": float(get_setting("cltc_range_km", info["cltc_range_km"]) or info["cltc_range_km"]),
    }
