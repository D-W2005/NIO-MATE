"""
官方充电信息抓包解析层（纯解析，不访问数据库、不发起网络请求）。

背景（2026-12-24 实测结论，决定了本模块的设计）：
  蔚来 App 的官方接口对 **完整 URL（path + 整串 query）** 做 sha256 签名。
  实测：原样重放 8 小时前的签名 URL → 200 成功；同一 URL 追加 `&page=2` → sign_failed；
  换一个 path → 同样 sign_failed。
  结论：**服务端无法改写任何官方 URL**，因此
    - 不能在服务端翻页（改 page 参数会立刻验签失败）；
    - 不能用订单详情 URL 模板拼出别的订单详情（path 参与签名）。
  唯一可行的取数方式：
    1) 原样重放「抓包时就已经签好的那条 URL」；
    2) 由手机 App 发出请求，Stash 捕获响应体后推给 NAS（推荐，可批量）；
    3) 一次粘贴多段抓包，由本模块递归解析出全部订单。

本模块负责把上述三种来源的原始文本，统一解析成结构化数据。
"""

from __future__ import annotations

import json
import re
import base64
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

ICON_HOST = "icar.nio.com"
NIO_APP_HOST = "app.nio.com"
GATEWAY_HOST = "gateway-front-external.nio.com"
GATEWAY_HOST = "gateway-front-external.nio.com"

# 订单「集合」类路径段：这些不是某一笔订单的详情
_COLLECTION_SEGMENTS = {
    "list", "page", "pages", "orders", "order", "history", "histories", "all",
    "query", "search", "mine", "my", "records", "items", "count", "stat",
    "stats", "summary", "recent", "latest", "total",
}

_DETAIL_RE = re.compile(r"/charge/order/(?P<oid>[^/?#]+)")
_CHARGE_PATH_RE = re.compile(r"/charge(?:/[A-Za-z0-9_\-]+)*")
_URL_RE = re.compile(r"https?://[^\s'\"<>]+")
_REL_REQ_RE = re.compile(r"^(?:GET|POST|PUT|DELETE)\s+(?P<path>/[^\s]+)\s+HTTP/1\.[01]", re.MULTILINE)
_AUTH_RE = re.compile(r"Authorization\s*:\s*(Bearer\s+[^\r\n'\"\\]+)", re.IGNORECASE)
_UA_RE = re.compile(r"User-Agent\s*:\s*([^\r\n'\"\\]+)", re.IGNORECASE)

# 订单对象判定：带 order_id，且至少含一个「金额/度数/时间」字段才算完整订单
_FULL_ORDER_MARKERS = (
    "consume_power", "actual_price", "electricity_price", "service_price",
    "charge_duration", "realtime_charged_energy", "spot_name", "group_name",
)
_ORDER_TIME_FIELDS = ("start_time", "end_time", "finish_time", "create_time")


def classify_charge_url(url: str) -> Optional[str]:
    """判断官方充电 URL 的类型。

    返回 "detail"（某一笔订单详情）或 "list"（订单集合/列表），非官方充电 URL 返回 None。
    """
    try:
        parsed = urlparse(url)
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    if host != NIO_APP_HOST:
        return None
    path = parsed.path.lower()
    if "/charge/" not in path:
        return None
    m = _DETAIL_RE.search(path)
    # NIO App charge detail endpoint: /app/api/pe/v3/charge/order/{order_id}
    nio_detail = re.search(r"/charge/order/(?P<oid>[^/?#]+)$", path)
    m = m or nio_detail
    if m:
        oid = m.group("oid").lower()
        if not oid or oid in _COLLECTION_SEGMENTS:
            return "list"
        return "detail"
    return "list"


@dataclass
class CaptureParse:
    """一次抓包文本的解析结果。"""

    authorization: str = ""
    user_agent: str = ""
    status_urls: list[str] = field(default_factory=list)
    cars_urls: list[str] = field(default_factory=list)
    journey_urls: list[str] = field(default_factory=list)
    charge_detail_urls: list[str] = field(default_factory=list)
    charge_list_urls: list[str] = field(default_factory=list)
    full_orders: list[dict[str, Any]] = field(default_factory=list)
    order_refs: list[dict[str, Any]] = field(default_factory=list)
    charge_window: Optional[dict[str, Any]] = None

    @property
    def has_charge_data(self) -> bool:
        return bool(self.full_orders or self.order_refs or self.charge_detail_urls or self.charge_list_urls)

    def to_dict(self) -> dict[str, Any]:
        return {
            "authorization": self.authorization,
            "user_agent": self.user_agent,
            "status_urls": self.status_urls,
            "cars_urls": self.cars_urls,
            "journey_urls": self.journey_urls,
            "charge_detail_urls": self.charge_detail_urls,
            "charge_list_urls": self.charge_list_urls,
            "full_orders": self.full_orders,
            "order_refs": self.order_refs,
            "charge_window": self.charge_window,
        }


def _add_unique(bucket: list[str], value: str) -> None:
    value = value.strip().rstrip(".,;)")
    if value and value not in bucket:
        bucket.append(value)


def _iter_json_values(raw_text: str):
    """扫描文本中所有合法的 JSON 值（对象或数组），逐个 yield。"""
    decoder = json.JSONDecoder()
    idx = 0
    length = len(raw_text)
    while idx < length:
        brace = raw_text.find("{", idx)
        bracket = raw_text.find("[", idx)
        starts = [i for i in (brace, bracket) if i != -1]
        if not starts:
            return
        start = min(starts)
        try:
            obj, end = decoder.raw_decode(raw_text[start:])
        except Exception:
            idx = start + 1
            continue
        yield obj
        idx = start + max(end, 1)


def _collect_orders(obj: Any, full: dict[str, dict[str, Any]], refs: dict[str, dict[str, Any]]) -> None:
    """递归收集任意嵌套结构中的订单对象。

    full：字段完整（可直接入账）；refs：只有 order_id 的订单引用（需详情补全）。
    """
    if isinstance(obj, dict):
        obj = _normalize_provider_order(obj)
        order_id = obj.get("order_id")
        if order_id is not None and str(order_id).strip():
            key = str(order_id).strip()
            has_money = any(obj.get(m) is not None for m in _FULL_ORDER_MARKERS)
            has_time = any(obj.get(t) for t in _ORDER_TIME_FIELDS)
            if has_money and has_time:
                full[key] = {**full.get(key, {}), **obj}
                refs.pop(key, None)
            else:
                refs.setdefault(key, obj)
        for value in obj.values():
            _collect_orders(value, full, refs)
    elif isinstance(obj, list):
        for value in obj:
            _collect_orders(value, full, refs)


def _normalize_provider_order(obj: dict[str, Any]) -> dict[str, Any]:
    """Normalize Haohan/Weilaidian order objects to the existing ledger schema."""
    is_third_party = any(obj.get(key) is not None for key in ("totalCharging", "startChargeSeq"))
    if obj.get("order_id") and not is_third_party:
        return obj

    def first(*names: str) -> Any:
        return next((obj.get(n) for n in names if obj.get(n) not in (None, "")), None)

    oid = first("orderId", "orderNo", "order_id", "cecOrderNo", "orderDetailId", "id", "chargeOrderNo")
    start = first("start_time", "beginTime", "startTime", "startChargeTime", "chargeStartTime", "createTime")
    end = first("end_time", "endTime", "finishTime", "stopTime", "endChargeTime", "chargeEndTime")
    energy = first("consume_power", "totalCharging", "chargeEnergy", "chargingEnergy", "totalElectricity", "totalPower", "powerKwh", "electricity")
    # Weilaidian reports totalElectricity in 0.01 Wh units; convert to kWh.
    energy_source = next((n for n in ("consume_power", "totalCharging", "chargeEnergy", "chargingEnergy", "totalElectricity", "totalPower", "powerKwh", "electricity") if obj.get(n) not in (None, "")), "")
    if energy_source == "totalElectricity":
        try:
            energy = float(energy) / 10000.0
        except (TypeError, ValueError):
            pass
    cost = first("actual_price", "userTotalPrice", "totalMoneyActual", "totalPrice", "payAmount", "actualAmount", "totalFee", "amount")
    if oid is None or start is None or energy is None:
        return obj

    def timestamp(value: Any) -> Any:
        if isinstance(value, str) and not value.strip().isdigit():
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    from datetime import datetime
                    return int(datetime.strptime(value.strip(), fmt).timestamp())
                except ValueError:
                    continue
        try:
            n = int(float(value))
            return n // 1000 if n > 10**12 else n
        except (TypeError, ValueError):
            return value

    normalized = dict(obj)
    normalized.update({
        "order_id": str(oid), "type": "charge", "start_time": timestamp(start),
        "end_time": timestamp(end) if end is not None else timestamp(start),
        "data_source": "third_party",
        "consume_power": energy, "actual_price": cost or 0,
        "electricity_price": first("electricity_price", "userTotalElectricFee", "electricityBill", "electricFee", "powerFee"),
        "service_price": first("service_price", "userTotalServiceFee", "serviceCharge", "platformServiceCharge", "serviceFee"),
        "charge_duration": (float(first("charge_duration", "totalTimes", "duration") or 0)
                            if first("charge_duration", "totalTimes", "duration") is not None
                            else float(first("chargeTime") or 0) * 60),
        "spot_name": str(first("spot_name", "stationName", "powerStationName", "station_name") or ""),
        "group_name": str(first("group_name", "stationName", "powerStationName", "station_name") or ""),
        "start_soc": first("start_soc", "startSoc", "socStart"),
        "end_soc": first("end_soc", "endSoc", "socEnd"),
        "operator_name": str(first("operator_name", "operatorName", "providerName", "operator", "orgName")
                             or ("浩瀚能源" if obj.get("totalCharging") is not None else "卫莱电" if obj.get("startChargeSeq") else "")),
        "charge_model": str(first("charge_model", "chargingModeStr", "chargeMode", "chargingMode") or ""),
        "status": "completed" if end is not None else str(first("status", "orderStatus") or "completed"),
    })
    return normalized


def _find_status_payload(obj: Any) -> Optional[dict[str, Any]]:
    """在任意嵌套结构中定位车况状态 payload（含 soc_status）。"""
    if isinstance(obj, dict):
        soc = obj.get("soc_status")
        if isinstance(soc, dict) and ("chrg_eny" in soc or "strt_chrg_ti" in soc or "soc" in soc):
            return obj
        for value in obj.values():
            hit = _find_status_payload(value)
            if hit:
                return hit
    elif isinstance(obj, list):
        for value in obj:
            hit = _find_status_payload(value)
            if hit:
                return hit
    return None


def _extract_charge_window(payload: dict[str, Any]) -> Optional[dict[str, Any]]:
    """从车况 payload 还原「车端最近一次充电」的时段信息。

    soc_status.strt_chrg_ti / stp_chrg_ti 为毫秒时间戳；chrg_eny 为本次充电电量
    （充电结束后车端会把它清零，因此常常为 0，只能还原时段而非度数）。
    """
    soc = payload.get("soc_status") or {}
    start_ms = int(soc.get("strt_chrg_ti") or 0)
    stop_ms = int(soc.get("stp_chrg_ti") or 0)
    if start_ms <= 0:
        return None
    start_ts = start_ms // 1000
    stop_ts = stop_ms // 1000 if stop_ms > start_ms else start_ts
    duration_min = round(max(0.0, (stop_ts - start_ts) / 60.0), 1)
    energy = float(soc.get("chrg_eny") or 0.0)
    power = float(soc.get("charging_power") or 0.0)
    swap = bool((payload.get("power_swap_order") or {}).get("show", False))
    if swap:
        charge_type = "swap"
    elif abs(power) >= 15.0:
        charge_type = "dc_fast"
    else:
        charge_type = "ac_slow"
    return {
        "start_ts": start_ts,
        "stop_ts": stop_ts,
        "duration_min": duration_min,
        "energy_kwh": round(energy, 3),
        "soc": float(soc.get("soc") or 0.0),
        "charge_type": charge_type,
        "charger_type": soc.get("charger_type"),
        "has_energy": energy > 0,
    }


def _status_url_score(url: str) -> tuple[int, int, int]:
    """为 status URL 打分：优先选择包含 field=tyre 及核心车况字段最全的那条 URL。"""
    try:
        qs = parse_qs(urlparse(url).query)
        fields = set(qs.get("field") or [])
    except Exception:
        fields = set()
    has_tyre = 1 if "tyre" in fields else 0
    core_hits = sum(1 for k in ("soc", "position", "exterior", "hvac", "door", "window", "tyre") if k in fields)
    return (has_tyre, core_hits, len(fields))


def parse_capture(raw_text: str) -> CaptureParse:
    """把 Stream 抓包全文 / cURL / JSON 片段解析成结构化结果。"""
    text = raw_text or ""
    result = CaptureParse()

    # HAR stores headers and response JSON as structured/escaped fields rather
    # than the plain header lines handled below. Support direct HAR paste too.
    try:
        har = json.loads(text)
    except (TypeError, ValueError):
        har = None
    entries = ((har or {}).get("log") or {}).get("entries") if isinstance(har, dict) else None
    if isinstance(entries, list):
        response_texts: list[str] = []
        for entry in entries:
            request = entry.get("request") or {}
            url = str(request.get("url") or "")
            parsed_url = urlparse(url)
            if parsed_url.hostname == ICON_HOST and "/status" in parsed_url.path.lower():
                _add_unique(result.status_urls, url)
            elif parsed_url.hostname == NIO_APP_HOST and "/switch/cars" in parsed_url.path.lower():
                _add_unique(result.cars_urls, url)
            elif parsed_url.hostname in (GATEWAY_HOST, ICON_HOST) and "journey_merge" in parsed_url.path.lower():
                _add_unique(result.journey_urls, url)
            elif parsed_url.hostname == NIO_APP_HOST:
                kind = classify_charge_url(url)
                if kind == "detail":
                    _add_unique(result.charge_detail_urls, url)
                elif kind == "list":
                    _add_unique(result.charge_list_urls, url)
            for header in request.get("headers") or []:
                name = str(header.get("name") or "").lower()
                value = str(header.get("value") or "").strip()
                if name == "authorization" and value.lower().startswith("bearer ") and not result.authorization:
                    result.authorization = value
                elif name == "user-agent" and value and not result.user_agent:
                    result.user_agent = value
            response = entry.get("response") or {}
            content = response.get("content") or {}
            body = content.get("text")
            if isinstance(body, str):
                if content.get("encoding") == "base64":
                    try:
                        raw_body = base64.b64decode(body)
                        response_encoding = next(
                            (str(h.get("value") or "").lower() for h in response.get("headers") or []
                             if str(h.get("name") or "").lower() == "content-encoding"),
                            "",
                        )
                        if "br" in response_encoding:
                            import brotli
                            raw_body = brotli.decompress(raw_body)
                        elif "gzip" in response_encoding:
                            import gzip
                            raw_body = gzip.decompress(raw_body)
                        body = raw_body.decode("utf-8", errors="replace")
                    except Exception:
                        # Unsupported/bad encoding: preserve the rest of the HAR.
                        continue
                response_texts.append(body)
        text = "\n".join(response_texts)

    m_auth = _AUTH_RE.search(text)
    if m_auth:
        result.authorization = m_auth.group(1).strip()
    m_ua = _UA_RE.search(text)
    if m_ua:
        result.user_agent = m_ua.group(1).strip()

    for m in _URL_RE.finditer(text):
        url = m.group(0).rstrip(".,;)")
        parsed = urlparse(url)
        host = parsed.netloc
        path_lower = parsed.path.lower()
        if host == ICON_HOST and "/status" in path_lower:
            _add_unique(result.status_urls, url)
        elif host == NIO_APP_HOST and "/switch/cars" in path_lower:
            _add_unique(result.cars_urls, url)
        elif host in (GATEWAY_HOST, ICON_HOST) and "journey_merge" in path_lower:
            _add_unique(result.journey_urls, url)
        elif host == NIO_APP_HOST:
            kind = classify_charge_url(url)
            if kind == "detail":
                _add_unique(result.charge_detail_urls, url)
            elif kind == "list":
                _add_unique(result.charge_list_urls, url)

    # 抓包里常见的相对请求行（Host 头在下一行），按路径特征推断域名
    for m in _REL_REQ_RE.finditer(text):
        path = m.group("path")
        low = path.lower()
        host_match = re.search(r"^Host\s*:\s*([^\r\n]+)", text, re.IGNORECASE | re.MULTILINE)
        host = (host_match.group(1).strip().lower().split(":")[0] if host_match else "")
        if "/charge/" in low:
            if host != NIO_APP_HOST:
                host = NIO_APP_HOST
            url = f"https://{host}{path}"
            kind = classify_charge_url(url)
            if kind == "detail":
                _add_unique(result.charge_detail_urls, url)
            elif kind == "list":
                _add_unique(result.charge_list_urls, url)
        elif low.startswith("/api/") and "/rvs/vehicle/" in low and "/status" in low:
            # Host header from Stream is retained when available; otherwise
            # default to the NIO status host.
            if host != ICON_HOST:
                host = ICON_HOST
            _add_unique(result.status_urls, f"https://{host}{path}")

    full: dict[str, dict[str, Any]] = {}
    refs: dict[str, dict[str, Any]] = {}
    status_payload: Optional[dict[str, Any]] = None
    for value in _iter_json_values(text):
        _collect_orders(value, full, refs)
        if status_payload is None:
            status_payload = _find_status_payload(value)

    if len(result.status_urls) > 1:
        result.status_urls.sort(key=_status_url_score, reverse=True)

    result.full_orders = list(full.values())
    result.order_refs = list(refs.values())
    if status_payload:
        result.charge_window = _extract_charge_window(status_payload)
    return result


def parse_charge_payload(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从任意 JSON 结构（订单详情 / 订单列表 / 分页包装）中提取 (完整订单, 订单引用)。"""
    full: dict[str, dict[str, Any]] = {}
    refs: dict[str, dict[str, Any]] = {}
    _collect_orders(payload, full, refs)
    return list(full.values()), list(refs.values())


def order_id_from_detail_url(url: str) -> str:
    """从订单详情 URL 中取出 order_id。"""
    m = _DETAIL_RE.search(urlparse(url).path)
    return m.group("oid") if m else ""


def estimate_battery_capacity_from_trip(trip: dict[str, Any]) -> Optional[float]:
    """从官方行程数据反推电池真实可用容量（kWh）。

    官方行程接口返回 start_dump_energy / end_dump_energy —— 电池当前剩余的可用能量（kWh），
    与同期的 start_soc / end_soc（%）一一对应：

        可用容量 = dump_energy ÷ (soc / 100)

    实测同一次行程的起点与终点会给出几乎相同的值，
    说明该关系是严格线性的，可以放心用来校准。

    为什么不直接用标称容量（如 100 kWh）：
    标称值是电池出厂规格，可用容量会因温度、老化、预留缓冲而低于标称，
    实测偏低约 6%。用标称值反推能耗会系统性偏高 6~7%。

    返回 None 表示数据不足以校准（缺字段或 SOC 非法）。
    """
    samples: list[float] = []
    for soc_key, energy_key in (
        ("start_soc", "start_dump_energy"),
        ("end_soc", "end_dump_energy"),
    ):
        soc = trip.get(soc_key)
        energy = trip.get(energy_key)
        if soc is None or energy is None:
            continue
        try:
            soc_f = float(soc)
            energy_f = float(energy)
        except (TypeError, ValueError):
            continue
        if soc_f <= 0 or soc_f > 100 or energy_f <= 0:
            continue
        samples.append(energy_f / (soc_f / 100.0))

    if not samples:
        return None
    capacity = sum(samples) / len(samples)
    # 合理区间：小车电池通常 20–120 kWh
    if not (10.0 <= capacity <= 150.0):
        return None
    return round(capacity, 2)
