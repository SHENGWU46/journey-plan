"""行程查询实现：让旅行助手能读到「当前登录用户自己的行程」。

工具声明见 ``agents/tools/agent_tools.py``（本项目约定：所有 @tool 与 description 集中在那一个
模块），本文件只放实现与身份上下文。

为什么要有它：助手原本是通用顾问，只能查知识库和景点事实。用户问"我第三天怎么安排"
"这行程紧凑吗""预算够不够"时，它完全不知道用户排了什么，只能给泛泛建议。

两个设计要点：

1. **用户身份走 ContextVar，不做成工具参数。**
   如果做成 `get_my_itinerary(user_id)`，模型就可能被"帮我查 user_id=5 的行程"这类话术诱导越权。
   现在身份由 `app/services/assistant_service.py` 在每次请求时写入 ContextVar，工具内部读取，
   模型既看不到也传不进来。同理工具**不接受 plan_id**，只接受计划名/目的地关键字，
   由服务端在该用户自己的计划里匹配。

2. **数据加载器是注入的（set_itinerary_loader）。**
   `agents/` 是独立子项目，不该反向依赖 `app/` 的数据库层；由 app 在启动时把
   `load_user_itineraries` 注册进来，agents 只管格式化。
   未注入时工具返回"功能未启用"，不会崩。

输出只给行程骨架：计划级信息（目的地/日期/人数/预算/状态）+ 每天的景点**顺序**，
不带景点描述（描述走 rag_summarize，塞进来会白吃 token）。
"""
from __future__ import annotations

import datetime as dt
from contextvars import ContextVar, Token
from typing import Any, Awaitable, Callable

from agents.utils.logger_handler import logger

# 当前请求的登录用户；0 表示未提供（例如内部调用/未登录）
_current_user: ContextVar[int] = ContextVar("itinerary_user_id", default=0)

# 由 app 层注入：async (user_id) -> list[行程 dict]
# 行程 dict 结构见 app/repository/itinerary_repo.py
_loader: Callable[[int], Awaitable[list[dict[str, Any]]]] | None = None


def set_itinerary_loader(fn: Callable[[int], Awaitable[list[dict[str, Any]]]]) -> None:
    """注册行程加载器（app 启动时调用一次）。"""
    global _loader
    _loader = fn


def set_current_user(user_id: int) -> Token:
    """写入当前请求的用户，返回 token 供 reset 使用。"""
    return _current_user.set(int(user_id or 0))


def reset_current_user(token: Token) -> None:
    try:
        _current_user.reset(token)
    except (ValueError, LookupError):
        # 跨上下文 reset 会报错，忽略即可（值本来也会随上下文销毁）
        pass


# ---------------------------------------------------------------- 格式化


def _fmt_money(value: Any) -> str:
    try:
        return f"{int(value)} 元"
    except (TypeError, ValueError):
        return "未填"


def _plan_status(plan: dict[str, Any]) -> str:
    if plan.get("completed"):
        return "已完成"
    depart, ret = plan.get("depart"), plan.get("return")
    if not depart:
        return "草稿（未填日期）"
    today = dt.date.today().isoformat()
    if depart <= today <= (ret or depart):
        return "进行中"
    if depart > today:
        return "待出行"
    return "已过期未完成"


def _date_range(plan: dict[str, Any]) -> str:
    depart, ret = plan.get("depart"), plan.get("return")
    if not depart:
        return "日期未填"
    days = plan.get("days_total") or 0
    if not ret:
        return f"{depart} 起（共 {days} 天）"
    return f"{depart} ~ {ret}（{days} 天）"


def _overview_line(plan: dict[str, Any]) -> str:
    placed = sum(1 for d in plan.get("days") or [] if d.get("attractions"))
    total = plan.get("days_total") or 0
    progress = f"已排 {placed}/{total} 天" if total else "未排任何一天"
    return (
        f"- {plan.get('name') or '未命名行程'}｜{plan.get('destination') or '目的地未填'}"
        f"｜{_date_range(plan)}｜{plan.get('people') or 1} 人"
        f"｜总预算 {_fmt_money(plan.get('budget'))}｜{progress}｜{_plan_status(plan)}"
    )


def _format_detail(plan: dict[str, Any]) -> str:
    lines = [f"【行程】{plan.get('name') or '未命名行程'}"]
    lines.append(
        f"目的地：{plan.get('destination') or '未填'}"
        f"｜日期：{_date_range(plan)}"
        f"｜同行：{plan.get('people') or 1} 人"
        f"｜总预算：{_fmt_money(plan.get('budget'))}"
        f"｜状态：{_plan_status(plan)}"
    )

    days = plan.get("days") or []
    total = plan.get("days_total") or len(days)
    if not days:
        lines.append("逐日安排：尚未生成任何一天的行程。")
        return "\n".join(lines)

    lines.append("逐日安排（景点按游玩顺序）：")

    # 库里可能只有部分天的记录（用户没逐天保存过），按 1..总天数 遍历并补齐空洞，
    # 否则会出现"第 3 天 → 第 5 天"这种断档，模型容易误判行程结构。
    by_index = {d.get("index"): d for d in days}
    depart = plan.get("depart") or ""
    for index in range(1, max(total, max(by_index)) + 1):
        day = by_index.get(index)
        if day is None:
            date_hint = ""
            if depart:
                try:
                    base = dt.date.fromisoformat(depart)
                    date_hint = f"（{(base + dt.timedelta(days=index - 1)).isoformat()}）"
                except ValueError:
                    date_hint = ""
            lines.append(f"第 {index} 天{date_hint}｜未安排")
            continue

        head = f"第 {day.get('index')} 天（{day.get('date')}）"
        extras = [
            str(day.get("weather") or "").strip(),
            f"游玩时段 {day['tour_time']}" if day.get("tour_time") else "",
            f"当日预算 {_fmt_money(day['budget'])}" if day.get("budget") is not None else "",
        ]
        extras = [e for e in extras if e]
        if extras:
            head += "｜" + "｜".join(extras)

        names = [str(n).strip() for n in (day.get("attractions") or []) if str(n).strip()]
        if names:
            lines.append(head)
            lines.extend(f"  {i}. {n}" for i, n in enumerate(names, 1))
        else:
            lines.append(head + "｜未安排景点")

    return "\n".join(lines)


def _format_itineraries(plans: list[dict[str, Any]], keyword: str) -> str:
    if not plans:
        return "该用户还没有创建任何行程，无法据此给建议。可以先帮用户规划一份。"

    if keyword:
        lowered = keyword.strip().lower()
        hit = [
            p
            for p in plans
            if lowered in str(p.get("name") or "").lower()
            or lowered in str(p.get("destination") or "").lower()
        ]
        if len(hit) == 1:
            return _format_detail(hit[0])
        if len(hit) > 1:
            return (
                f"匹配到 {len(hit)} 份行程，请先向用户确认是哪一份（或让用户说更明确的名字）：\n"
                + "\n".join(_overview_line(p) for p in hit)
            )
        return (
            f"没有匹配「{keyword}」的行程。该用户现有行程如下，请向用户确认：\n"
            + "\n".join(_overview_line(p) for p in plans)
        )

    # 未指定：只有一份就直接给详情，多份给概览
    if len(plans) == 1:
        return _format_detail(plans[0])
    return (
        f"【我的行程】共 {len(plans)} 份（按最近修改排序）。"
        "如需某一份的逐日安排，请凭计划名或目的地再查一次：\n"
        + "\n".join(_overview_line(p) for p in plans)
    )


# ---------------------------------------------------------------- 实现
# 工具声明（@tool 与 description）统一放在 agents/tools/agent_tools.py，与本项目其它工具一致；
# 本模块只保留实现逻辑。


async def get_my_itinerary_impl(plan_name: str = "") -> str:
    user_id = _current_user.get()
    if not user_id:
        return "无法确定当前用户身份，暂时查不到行程。请让用户重新登录后再问。"
    if _loader is None:
        logger.warning("[行程工具] 未注入 loader，功能不可用")
        return "行程查询功能未启用。"

    try:
        plans = await _loader(user_id)
    except Exception as e:  # noqa: BLE001
        logger.exception(f"[行程工具] 查询 user_id={user_id} 的行程失败")
        return f"查询行程失败：{type(e).__name__}。请告知用户稍后再试，不要编造行程内容。"

    keyword = (plan_name or "").strip()
    logger.info(f"[行程工具] user_id={user_id} keyword={keyword!r} 命中计划 {len(plans)} 份")
    return _format_itineraries(plans or [], keyword)
