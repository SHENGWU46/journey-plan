"""add chat_thread table

Revision ID: d5e3a7b2c001
Revises: c4d2f6a8b001
Create Date: 2026-12-04 18:05:00.000000

变更内容：
新建 chat_thread 表，作为 LangGraph checkpoint（存在独立 SQLite 文件）与
MySQL 业务数据之间的会话索引：user_id → thread_id。

两个唯一约束都承担实际职责，不是冗余：
- uq_chat_thread_user_id：保证「一用户一会话」，也是并发首次建会话时
  get_or_create 捕获 IntegrityError 的依据；
- uq_chat_thread_thread_id：防 uuid 碰撞，并为按 thread_id 反查提供索引。

created_at / updated_at 不带 server_default：与项目既有模型（day_plans）
保持一致，由 ORM 侧 default=_utcnow 赋值，避免 autogenerate 出现默认值漂移。
updated_at 不设 onupdate —— 聊天只写 checkpoint、不改本行，
刷新时机由 chat_thread_repo.touch() 显式控制。
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5e3a7b2c001"
down_revision: Union[str, None] = "c4d2f6a8b001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_thread",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_thread")),
        sa.UniqueConstraint("user_id", name=op.f("uq_chat_thread_user_id")),
        sa.UniqueConstraint("thread_id", name=op.f("uq_chat_thread_thread_id")),
    )


def downgrade() -> None:
    op.drop_table("chat_thread")
