"""数据模型：chat_thread 表（旅行助手会话索引）。

**为什么需要这张表**
LangGraph 的 checkpoint 存在独立的 SQLite 文件里，业务数据在 MySQL，两者无法 JOIN。
"按用户查会话"这件事因此必须有一个落在 MySQL 的索引，否则后端根本不知道当前用户
该读哪一个 thread_id。

字段契约：
- user_id:   会话归属用户（外键语义，不建 FK：会话被清理时不应牵连用户）
- thread_id: LangGraph 的会话标识，uuid4 字符串。重置会话时会重新生成
- created_at / updated_at: 默认当前 UTC 时间；
  updated_at **不会自动刷新**——聊天只写 checkpoint，不改这一行，
  所以由 service 在每次问答成功后显式 touch（见 chat_thread_repo.touch）。

唯一性：
- user_id 唯一 = 「一用户一会话」的数据库级保证
- thread_id 唯一 = 防止 uuid 碰撞，同时让按 thread 反查走索引

将来若要做多会话（会话列表 UI），去掉 uq_chat_thread_user_id、改加
(user_id, updated_at) 复合索引即可，已有数据无需迁移。
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base


def _utcnow() -> datetime:
    """返回无时区 UTC 当前时间，跨 SQLite/MySQL 均存储为 naive datetime。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ChatThread(Base):
    __tablename__ = "chat_thread"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_chat_thread_user_id"),
        UniqueConstraint("thread_id", name="uq_chat_thread_thread_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    def __repr__(self) -> str:
        return (
            f"<ChatThread id={self.id} user_id={self.user_id} "
            f"thread_id={self.thread_id}>"
        )
