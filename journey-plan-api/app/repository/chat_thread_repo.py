"""会话索引仓储：user_id ↔ thread_id 的读写。

设计要点：
- **get_or_create 必须容忍并发**。用户首次打开助手页时，前端可能因双击、
  重试或 onShow 重复触发而并发发出两个请求；两个请求都会"查不到 → 去插入"，
  第二个必然撞 uq_chat_thread_user_id。捕获 IntegrityError 后回读即可，
  不能把异常抛给用户（否则表现为偶发 500）。
- **updated_at 只能显式刷新**。聊天过程只写 checkpoint，不修改本表行，
  所以 onupdate / ON UPDATE CURRENT_TIMESTAMP 都不会触发，必须由 touch 主动更新。
- 删除只按 user_id：调用方（service）已经从鉴权上下文拿到 user_id，
  thread_id 由本表查出，不信任任何外部传入的 thread_id。
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_thread import ChatThread


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def get_by_user(session: AsyncSession, user_id: int) -> str | None:
    """返回该用户的 thread_id，没有会话时返回 None。"""
    return await session.scalar(
        select(ChatThread.thread_id).where(ChatThread.user_id == user_id)
    )


async def get_or_create(session: AsyncSession, user_id: int) -> str:
    """取用户的 thread_id，不存在则创建一条（uuid4）。

    并发安全：撞唯一约束时回滚并回读已存在的那条。
    """
    stmt = select(ChatThread.thread_id).where(ChatThread.user_id == user_id)
    thread_id = await session.scalar(stmt)
    if thread_id:
        return thread_id

    thread_id = str(uuid.uuid4())
    session.add(ChatThread(user_id=user_id, thread_id=thread_id))
    try:
        await session.commit()
    except IntegrityError:
        # 并发场景：另一个请求抢先插入成功。回滚后回读对方的 thread_id。
        await session.rollback()
        thread_id = await session.scalar(stmt)
        if thread_id is None:
            # 唯一冲突不是来自 user_id 而是 thread_id（uuid 碰撞，概率可忽略），
            # 这种情况不该静默吞掉，交给上层暴露出来。
            raise
    return thread_id


async def touch(session: AsyncSession, thread_id: str) -> None:
    """刷新最后活跃时间。每次问答成功后调用。"""
    await session.execute(
        update(ChatThread)
        .where(ChatThread.thread_id == thread_id)
        .values(updated_at=_utcnow())
    )
    await session.commit()


async def delete_by_user(session: AsyncSession, user_id: int) -> int:
    """删除该用户的会话索引，返回受影响行数。

    注意：调用方必须**先**删除 checkpoint 快照，再调用本函数。
    顺序反了的话，一旦快照删除失败，旧 thread_id 已从索引消失，
    那批快照就再也无法被定位到（孤儿数据）。
    """
    result = await session.execute(
        delete(ChatThread).where(ChatThread.user_id == user_id)
    )
    await session.commit()
    return result.rowcount or 0
