"""add origin to plans

Revision ID: e6f4b8c3d002
Revises: d5e3a7b2c001
Create Date: 2026-12-04 18:45:00.000000

出发地：查城际车次（火车/航班）需要"从哪到哪"，此前 plans 只有 destination（目的地），
无法确定行程起点。该字段可空——历史计划补填前一律为空，前端只在"查车次"时要求有值。
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e6f4b8c3d002"
down_revision: Union[str, None] = "d5e3a7b2c001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "plans",
        sa.Column("origin", sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("plans", "origin")
