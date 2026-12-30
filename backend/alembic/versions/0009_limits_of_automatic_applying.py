"""limits of automatic applying"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TABLE = "apply_settings"


def _limits(score: int, day: int) -> None:
    for name, rule in (
        ("min_score", f"min_score BETWEEN {score} AND 100"),
        ("daily_limit", f"daily_limit BETWEEN 1 AND {day}"),
    ):
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, type_="check")
        op.create_check_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, rule)


def upgrade() -> None:
    op.add_column(
        TABLE, sa.Column("company_limit", sa.Integer(), server_default="3", nullable=False)
    )
    op.add_column(
        TABLE,
        sa.Column("visa_rule", sa.String(length=10), server_default="confirmed", nullable=False),
    )
    op.create_check_constraint(
        op.f(f"ck_{TABLE}_company_limit"), TABLE, "company_limit BETWEEN 1 AND 50"
    )
    op.create_check_constraint(
        op.f(f"ck_{TABLE}_visa_rule"), TABLE, "visa_rule IN ('confirmed', 'likely', 'any')"
    )
    _limits(0, 200)


def downgrade() -> None:
    op.execute(
        "UPDATE apply_settings SET min_score = greatest(min_score, 50), "
        "daily_limit = least(daily_limit, 50)"
    )
    _limits(50, 50)
    op.drop_column(TABLE, "visa_rule")
    op.drop_column(TABLE, "company_limit")
