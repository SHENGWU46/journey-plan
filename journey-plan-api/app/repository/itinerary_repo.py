"""用户行程查询：把 plans + day_plans 组装成助手可直接朗读的结构。

只做读操作，不做归属校验以外的业务判断（越权由 user_id 过滤天然保证：
所有查询都带 `where(plans.user_id == user_id)`）。

返回结构（供 agents/tools/itinerary_tools.py 格式化）：
    [{
        "id": 1, "name": "川西秋色之旅", "destination": "川西",
        "depart": "2026-11-01", "return": "2026-11-03", "days_total": 3,
        "people": 2, "budget": 3000, "completed": False,
        "days": [
            {"index": 1, "date": "2026-11-01", "weather": "晴 18°C",
             "tour_time": "09:00-18:00", "budget": 800,
             "attractions": ["四姑娘山", "毕棚沟"]},
        ],
    }]
`attractions` 只取景点名（按用户保存的顺序），不含描述——描述交给知识库检索。
`candidate_cards`（看过但没入路线的候选）故意不返回：混进列表会让模型误以为已在行程里。
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AsyncSessionFactory, DayPlan, Plan


def _parse_attraction_names(raw: str | None) -> list[str]:
    """从 attractions 的 JSON 文本里抽出景点名（保持用户保存的顺序）。"""
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    names: list[str] = []
    for item in items:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
        elif isinstance(item, str):
            name = item.strip()
        else:
            name = ""
        if name:
            names.append(name)
    return names


def _days_total(depart, ret, day_count: int) -> int:
    """行程天数：优先按往返日期算（含首尾），缺日期时退回已生成的天数。"""
    if depart and ret:
        return (ret - depart).days + 1
    return day_count


async def load_user_itineraries(session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    """读取某用户的全部行程（含逐日景点），按最近修改倒序。"""
    plans = (
        await session.scalars(
            select(Plan).where(Plan.user_id == user_id).order_by(Plan.updated_at.desc())
        )
    ).all()
    if not plans:
        return []

    plan_ids = [p.id for p in plans]
    day_rows = (
        await session.scalars(
            select(DayPlan).where(DayPlan.plan_id.in_(plan_ids)).order_by(DayPlan.day_index)
        )
    ).all()

    by_plan: dict[int, list[DayPlan]] = {}
    for row in day_rows:
        by_plan.setdefault(row.plan_id, []).append(row)

    result: list[dict[str, Any]] = []
    for plan in plans:
        rows = by_plan.get(plan.id, [])
        days = [
            {
                "index": row.day_index,
                "date": row.day_date.isoformat() if row.day_date else "",
                "weather": row.weather or "",
                "tour_time": row.tour_time or "",
                "budget": row.daily_budget,
                "attractions": _parse_attraction_names(row.attractions),
            }
            for row in rows
        ]
        result.append(
            {
                "id": plan.id,
                "name": plan.name,
                "destination": plan.destination or "",
                "depart": plan.depart_date.isoformat() if plan.depart_date else "",
                "return": plan.return_date.isoformat() if plan.return_date else "",
                "days_total": _days_total(plan.depart_date, plan.return_date, len(days)),
                "people": plan.people_count,
                "budget": plan.total_budget,
                "completed": bool(plan.completed),
                "days": days,
            }
        )
    return result


async def load_user_itineraries_by_factory(user_id: int) -> list[dict[str, Any]]:
    """供 agents 层调用的入口：自建会话，避免把 session 生命周期泄漏到工具里。"""
    async with AsyncSessionFactory() as session:
        return await load_user_itineraries(session, user_id)
