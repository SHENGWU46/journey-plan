"""车次查询（12306）。

为什么不用 MCP（重要，勿改回去）
--------------------------------
`mcp-server-12306` 只暴露 **stdio** 传输。实测把 stdio 客户端嵌到 uvicorn 里后：

- 每次调用都会拉起一个 `uvx mcp-server-12306` 子进程；
- 第一次调用成功，**同一进程内之后的调用必定失败**
  （``ExceptionGroup: unhandled errors in a TaskGroup``，0.1s 内速败，子进程根本没起来）；
- 失败还会触发 MCPToolClient 的 10 分钟熔断，把功能整体打死。

结论：该包内部的 service 层可直接 await，绕开 MCP 协议与子进程，稳定且更快。
代价是对其内部 API（``*_validated``）有耦合 —— 升级该包时要复核下面三个函数的签名。

设计要点
--------
1. **只查不订**：只读余票/票价，本项目用来展示"可选车次"。
2. **站名要解析**：用户填城市/景点名（「成都」「九寨沟」），12306 需要标准站名
   （「成都东」「黄龙九寨」）。实测「九寨沟」直查报"车站名称无效"，裁成「九寨」才命中。
3. **两个接口取并**：``query_tickets`` 给余票状态、``query_ticket_price`` 给票价。
4. **TTL 缓存 5 分钟**：避免用户反复开关弹窗就打 12306。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from mcp_12306.services.ticket_service import (
    query_ticket_price_validated,
    query_tickets_validated,
    search_stations_validated,
    station_service,
)

from agents.utils.logger_handler import logger

_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_CACHE_TTL = 300.0

# 站名表（3423 个站）必须显式加载一次：MCP server 启动时会做，直接调 service 层时没人替我们做。
# 未加载时所有站名解析都会失败（连「成都」都查不到），只会报"车站名称无效"。
_stations_ready = False
_stations_lock = asyncio.Lock()


async def _ensure_stations() -> None:
    global _stations_ready
    if _stations_ready:
        return
    async with _stations_lock:
        if _stations_ready:
            return
        await station_service.load_stations()
        _stations_ready = True
        logger.info("[trains] 站名表已加载")


class TrainQueryError(RuntimeError):
    """车次查询失败（站名无效 / 12306 不可用等），消息可直接展示给用户。"""


def _payload(contents) -> dict[str, Any]:
    """把 service 返回的 content 列表拼成 dict。

    注意：``mcp_12306`` 的 ``*_validated`` 返回的是 ``list[dict]``（形如
    ``{"type": "text", "text": "{...}"}``），不是 ``TextContent`` 对象，两种都要兼容。
    """
    parts: list[str] = []
    for item in contents or []:
        if isinstance(item, dict):
            parts.append(str(item.get("text", "")))
        else:
            parts.append(str(getattr(item, "text", "")))
    text = "\n".join(p for p in parts if p)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        raise TrainQueryError("车次服务返回了无法解析的内容")
    if not isinstance(data, dict):
        raise TrainQueryError("车次服务返回格式异常")
    return data


def _norm_seats(seats: dict[str, Any] | None) -> dict[str, str]:
    if not isinstance(seats, dict):
        return {}
    return {k: str(v) for k, v in seats.items() if v is not None}


def _to_available(text: str) -> str:
    """把二等座余票状态映射成界面三态标签：有票 / 候补 / 无票。"""
    text = (text or "").strip()
    if not text:
        return "未知"
    if text == "有":
        return "有票"
    if text.isdigit():
        return "有票" if int(text) > 0 else "无票"
    if "候补" in text:
        return "候补"
    if text in ("无", "-", "--"):
        return "无票"
    return text


async def _search(query: str) -> list[str]:
    data = _payload(await search_stations_validated({"query": query, "limit": 8}))
    if not data.get("success"):
        return []
    return [s.get("name", "") for s in (data.get("stations") or []) if s.get("name")]


async def _resolve_station(raw: str) -> str:
    """把用户输入解析成 12306 能识别的站名；解析不出时原样返回，由查询接口报错。"""
    raw = (raw or "").strip()
    if not raw:
        return ""

    names = await _search(raw)
    if raw in names:
        # 城市名本身有效（如「成都」），保留原名——12306 会展开同城所有车站
        return raw
    if names:
        return names[0]
    # 逐字裁剪：「九寨沟」→「九寨」→「九」
    for cut in range(len(raw) - 1, 0, -1):
        prefix = raw[:cut]
        if len(prefix) < 2:
            break
        names = await _search(prefix)
        if names:
            return names[0]
    return raw


async def query_trains(from_city: str, to_city: str, travel_date: str) -> list[dict[str, Any]]:
    """查询指定日期从 ``from_city`` 到 ``to_city`` 的火车车次。

    返回按出发时间升序的列表，字段：
    ``train_no / from_station / to_station / depart_time / arrive_time / duration /
    second_class_price / availability / train_class``
    """
    from_city = (from_city or "").strip()
    to_city = (to_city or "").strip()
    if not from_city or not to_city:
        raise TrainQueryError("请先在计划里填写出发地和目的地")
    if not travel_date:
        raise TrainQueryError("缺少出行日期")

    cache_key = f"{from_city}|{to_city}|{travel_date}"
    hit = _CACHE.get(cache_key)
    if hit and hit[0] > time.time():
        return hit[1]

    try:
        await _ensure_stations()
        from_station = await _resolve_station(from_city)
        to_station = await _resolve_station(to_city)
        tickets = _payload(
            await query_tickets_validated(
                {"from_station": from_station, "to_station": to_station, "train_date": travel_date}
            )
        )
        prices = _payload(
            await query_ticket_price_validated(
                {"from_station": from_station, "to_station": to_station, "train_date": travel_date}
            )
        )
    except TrainQueryError:
        raise
    except Exception as e:  # noqa: BLE001
        # 12306 接口/包内部异常一律转成可展示文案，避免 500 把原始堆栈抛给前端
        logger.warning(f"[trains] 查询失败 {from_city}→{to_city} {travel_date}: {type(e).__name__}: {e}")
        raise TrainQueryError("车次查询失败，请稍后再试") from e

    if not tickets.get("success"):
        hint = tickets.get("hint") or tickets.get("error") or "未查询到车次"
        raise TrainQueryError(str(hint))

    # 以「余票接口」为车次主源（更稳定），票价按 (车次号, 到达站) 从价格接口补。
    # 反过来不行：实测 12306 偶发对价格接口回空（限流时 300ms 内返回空 data），
    # 若以价格接口为主源，就会把"有 11 趟车"误报成"没有直达车次"。
    price_map: dict[tuple[str, str], dict[str, Any]] = {}
    for row in prices.get("data") or []:
        price_map[(str(row.get("train_code") or ""), str(row.get("to_station") or ""))] = row

    merged: list[dict[str, Any]] = []
    for t in tickets.get("trains") or []:
        train_no = str(t.get("train_no") or "")
        if not train_no:
            continue
        arrive_station = str(t.get("to_station") or "")
        price_row = price_map.get((train_no, arrive_station)) or {}
        seat_map = price_row.get("prices") or {}
        second = seat_map.get("二等座")
        if second is None:
            # 少数车次没有二等座（如商务座专列），退一等座/硬座，宁可显示有也不留空
            for alt in ("硬座", "一等座", "无座"):
                if seat_map.get(alt) is not None:
                    second = seat_map[alt]
                    break
        merged.append(
            {
                "train_no": train_no,
                "from_station": str(t.get("from_station") or ""),
                "to_station": arrive_station,
                "depart_time": str(t.get("start_time") or ""),
                "arrive_time": str(t.get("arrive_time") or ""),
                "duration": str(t.get("duration") or ""),
                "second_class_price": float(second) if second is not None else None,
                "availability": _to_available(_norm_seats(t.get("seats")).get("second_class", "")),
                "train_class": str(price_row.get("train_class_name") or ""),
                # 各席别余票原文（"有" / "无" / 张数 / "候补"），
                # 供前端按 二等/一等/商务/无座 渲染明细行（12306 卡片的核心信息）
                "seats": _norm_seats(t.get("seats")),
            }
        )

    # 只保留终点是目标站的车次（12306 会把经停其它站的车次也返回）；
    # 目标站是城市名（如「成都」）时不会有精确匹配，此时保留全部同城车次。
    exact = [m for m in merged if m["to_station"] == to_station]
    if exact:
        merged = exact

    merged.sort(key=lambda m: m["depart_time"])
    # 只缓存非空结果：12306 偶发返回空数据（限流时 price 接口会在 300ms 内回空），
    # 若把空列表也缓存 5 分钟，用户会连续 5 分钟看到"当天没有直达车次"的假结论。
    if merged:
        _CACHE[cache_key] = (time.time() + _CACHE_TTL, merged)
    logger.info(f"[trains] {from_city}→{to_city} {travel_date} 共 {len(merged)} 趟")
    return merged


def clear_cache() -> None:
    _CACHE.clear()
