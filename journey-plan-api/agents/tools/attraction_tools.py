"""景点信息查询实现：通过高德地图 MCP 获取景点的客观事实信息。

工具声明见 ``agents/tools/agent_tools.py``（本项目约定：所有工具的 @tool 与 description
都集中在那一个模块），本文件只放实现，可脱离 langchain 单独调用 ``search_attraction_impl``。

分工（与知识库互补）：
- 知识库（``rag_summarize``）：攻略类信息——预算、建议游玩时长、最佳季节、玩法推荐；
- 本工具：事实类实时信息——地址、坐标、开放时间、景区等级、评分、所在行政区；
- 两者可组合使用；都查不到时要求模型如实说明，不得编造。

**判定"高德没收录"不能只看有没有返回结果**，实测依据（2026-10）：
- ``清水寺`` → 返回「清水县城关清真寺」「清凉寺」（甘肃清水县噪音），无一条含"清水寺"
- ``埃菲尔铁塔`` → 返回「世界公园-埃菲尔铁塔」（北京世界公园仿建）
- ``大本钟`` → 返回「泗阳大本钟」（江苏）
- ``东京塔`` → 0 条
故采用名称形态匹配：POI 名按 ``- — · ( （`` 切段，首段须等于关键词或以其开头。
``九寨沟``→``九寨沟游客中心`` 通过；``世界公园-埃菲尔铁塔`` 首段是「世界公园」，被排除。
全部候选都被排除即判定高德未收录。

高德只覆盖国内景点；境外景点统一返回"暂未收录"，由模型如实告知用户。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from mcp import ClientSession

from agents.mcp.client import MCPUnavailable, get_amap_client
from agents.utils.logger_handler import logger

# 缓存：同一景点短时间内重复提问（含一轮对话内的重复调用）直接复用
_CACHE_TTL = 10 * 60
_CACHE_MAX = 200
_cache: dict[str, tuple[float, str]] = {}

# POI 名称分段符：排除"世界公园-埃菲尔铁塔"这类带前缀的仿建/附属点
_NAME_SPLIT = re.compile(r"[-—·(（]")

# 景区本体常见后缀：同名候选中优先取"本体"而非其附属设施（售票处、停车场、某寺）。
# 实测「黄龙」+松潘 会返回「黄龙洞」「黄龙古寺」「黄龙国家级风景名胜区」，靠此权重才能挑中本体。
_SCENIC_SUFFIX = (
    "风景名胜区", "风景区", "景区", "古镇", "古城", "公园", "博物院", "博物馆",
    "遗址", "寺", "宫", "塔", "湖", "山", "瀑布", "岛", "园",
)

# 高德 POI 分类代码前缀：11xx = 风景名胜/旅游景点。
# 仅靠名称匹配会被同名酒店/商铺带偏（实测「稻城亚丁」会先命中「稻城亚丁寻悦酒店」），
# 故先用 typecode 过滤；过滤后为空再退回全部候选，避免误伤分类异常的景点。
_ATTRACTION_TYPECODE_PREFIX = "11"


# ---------------------------------------------------------------- 解析辅助


def _loads(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _text_of(result: Any) -> str:
    return "\n".join(getattr(item, "text", "") for item in (getattr(result, "content", None) or []))


def _first_segment(name: str) -> str:
    return _NAME_SPLIT.split(name or "", maxsplit=1)[0].strip()


def _name_matches(name: str, keyword: str) -> bool:
    """POI 名称是否可信地指向用户问的景点。

    首段等于关键词，或首段以关键词开头（关键词至少 2 字）。
    「九寨沟游客中心」能通过；「世界公园-埃菲尔铁塔」「清水县城关清真寺」会被挡掉。
    """
    seg = _first_segment(name)
    if not seg or not keyword:
        return False
    if seg == keyword:
        return True
    return len(keyword) >= 2 and seg.startswith(keyword)


def _format_amap(poi: dict[str, Any], detail: dict[str, Any], others: list[dict[str, Any]] | None = None) -> str:
    """把高德返回压成模型易读、且不吃 token 的紧凑文本。"""
    name = detail.get("name") or poi.get("name", "")
    tags = []
    if detail.get("level"):
        tags.append(str(detail["level"]))
    if detail.get("rating"):
        tags.append(f"评分 {detail['rating']}")
    head = f"【高德地图】{name}" + (f"（{'｜'.join(tags)}）" if tags else "")

    lines = [head]

    def add(label: str, value: Any) -> None:
        if value not in (None, "", [], {}):
            lines.append(f"{label}：{value}")

    add("所在城市", detail.get("city"))
    add("地址", detail.get("address") or poi.get("address"))
    add("商圈", detail.get("business_area"))
    add("坐标", detail.get("location"))
    add("类型", detail.get("type"))
    add("别名", detail.get("alias"))
    add("开放时间", detail.get("opentime2") or detail.get("open_time"))
    add("门票价", detail.get("cost"))

    # 同名/近名候选：高德常把不同城市同前缀的景点混在一起（如「黄龙」→「黄龙溪古镇」），
    # 把候选名与地址一并给出，让模型能自行判断是否指错了地方。
    if others:
        lines.append("其它候选（若上面不是用户所指，请结合城市或地址核对）：")
        for cand in others[:4]:
            cname = str(cand.get("name", "")).strip()
            caddr = str(cand.get("address", "")).strip()
            lines.append(f"- {cname}（{caddr}）" if caddr else f"- {cname}")

    lines.append("数据来源：高德地图 MCP（maps_text_search + maps_search_detail）")
    return "\n".join(lines)


# ---------------------------------------------------------------- 高德通道


async def _amap_lookup(keyword: str, city: str) -> tuple[bool, str, str]:
    """高德通道，返回 (是否成功, 格式化文本, 失败原因)。

    整个流程在**同一个 MCP 会话**内完成（一次建连 + 两次工具调用），
    避免"每次工具调用重新握手"带来的额外 1~1.5s。
    """
    client = get_amap_client()
    if not client.configured:
        return False, "", "未配置高德 MCP 端点（需要 AMAP_API_KEY）"

    args: dict[str, Any] = {"keywords": keyword}
    if city:
        args["city"] = city

    async def flow(session: ClientSession):
        search_res = await session.call_tool("maps_text_search", args)
        if search_res.isError:
            return None, _text_of(search_res)[:200], 0

        pois = [p for p in (_loads(_text_of(search_res)).get("pois") or []) if isinstance(p, dict)]
        matched = [p for p in pois if _name_matches(str(p.get("name", "")), keyword)]
        if not matched:
            return None, "", len(pois)

        # 先用 typecode 收敛到旅游景点类，避免同名酒店/商铺抢位；为空则退回全部候选
        scenic = [p for p in matched if str(p.get("typecode", "")).startswith(_ATTRACTION_TYPECODE_PREFIX)]
        pool = scenic or matched

        # 排序：名称完全相等 > 以景区类后缀结尾 > 名称更长（通常更接近官方全称）。
        # 这只是启发式，真正的纠错保障是把候选清单一起返回给模型。
        def rank(p: dict[str, Any]) -> tuple[int, int, int]:
            name = str(p.get("name", "")).strip()
            return (
                0 if name == keyword else 1,
                0 if name.endswith(_SCENIC_SUFFIX) else 1,
                -len(name),
            )

        pool.sort(key=rank)
        top = pool[0]
        detail: dict[str, Any] = {}
        poi_id = str(top.get("id", "")).strip()
        if poi_id:
            detail_res = await session.call_tool("maps_search_detail", {"id": poi_id})
            if not detail_res.isError:
                detail = _loads(_text_of(detail_res))
        return (top, detail, pool[1:]), "", len(pois)

    try:
        result, err, total = await client.with_session(flow)
    except MCPUnavailable as e:
        return False, "", f"高德 MCP 不可用：{e}"

    if result is None:
        if err:
            reason = f"高德搜索失败：{err}"
        elif total == 0 and not city:
            # 实测：不带 city 时高德对不少景点直接返回 0 条（黄龙、东京塔均如此），
            # 这条提示能让模型自己补上 city 再调一次，而不是直接放弃。
            reason = (
                f"高德未返回结果（未指定城市）。请补充 city 参数重试："
                f"「{keyword}」需指定所在城市或区县（如 '松潘'、'阿坝'、'成都'）。"
            )
        else:
            reason = f"高德未收录「{keyword}」（返回 {total} 条但均不匹配该景点）"
            if city:
                reason += f"，目的地：{city}"
        return False, "", reason

    poi, detail, others = result
    return True, _format_amap(poi, detail, others), ""


# ---------------------------------------------------------------- 实现
# 工具声明（@tool 与 description）统一放在 agents/tools/agent_tools.py，与本项目其它工具一致；
# 本模块只保留实现逻辑，便于脱离 langchain 单独测试。


async def search_attraction_impl(keyword: str, city: str = "") -> str:
    keyword = (keyword or "").strip()
    city = (city or "").strip()
    if not keyword:
        return "请提供要查询的景点名称。"

    cache_key = f"{keyword}|{city}"
    hit = _cache.get(cache_key)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        logger.info(f"[景点工具] 命中缓存：{cache_key}")
        return hit[1]

    try:
        ok, text, reason = await _amap_lookup(keyword, city)
        if ok:
            result = text
        else:
            result = (
                f"未查询到「{keyword}」的景点信息：{reason}\n"
                "请如实告知用户该景点暂未收录（境外景点通常不在高德数据范围内），"
                "不要编造地址、开放时间或票价。"
            )
    except Exception as e:  # noqa: BLE001
        logger.exception(f"[景点工具] 查询「{keyword}」异常")
        result = f"景点信息查询失败：{type(e).__name__}: {e}。请如实告知用户稍后再试，不要编造信息。"

    if len(_cache) >= _CACHE_MAX:
        _cache.clear()
    _cache[cache_key] = (time.time(), result)
    return result


def clear_cache() -> None:
    _cache.clear()
