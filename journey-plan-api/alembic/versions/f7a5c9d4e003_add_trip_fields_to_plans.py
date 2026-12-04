"""add trip fields to plans

Revision ID: f7a5c9d4e003
Revises: e6f4b8c3d002
Create Date: 2026-12-04 19:20:00.000000

去程/返程车次：用户在总览页选中的车次需要落库，否则退出页面再进入就丢。
存 JSON 文本（与 day_plans.candidate_cards 同样的做法），读取时由 PlanOut 反序列化。
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f7a5c9d4e003"
down_revision: Union[str, None] = "e6f4b8c3d002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("outbound_trip", sa.Text(), nullable=True))
    op.add_column("plans", sa.Column("inbound_trip", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("plans", "inbound_trip")
    op.drop_column("plans", "outbound_trip")
