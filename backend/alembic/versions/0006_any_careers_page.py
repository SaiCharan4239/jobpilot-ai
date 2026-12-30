"""any careers page"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TABLE = "user_companies"
NAME = "ck_user_companies_status"


def upgrade() -> None:
    op.alter_column("company_sources", "token", type_=sa.String(600))
    op.execute(
        "UPDATE user_companies SET status = 'error', status_message = "
        "'JobPilot can read more websites now. Choose \"Look again\".' "
        "WHERE status = 'unsupported'"
    )
    op.drop_constraint(op.f(NAME), TABLE)
    op.create_check_constraint(
        op.f(NAME), TABLE, "status IN ('pending', 'connected', 'choose', 'not_found', 'error')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(NAME), TABLE)
    op.create_check_constraint(
        op.f(NAME),
        TABLE,
        "status IN ('pending', 'connected', 'choose', 'not_found', 'unsupported', 'error')",
    )
    # Boards on platforms that the older version does not know.
    op.execute(
        "UPDATE user_companies SET status = 'error', company_id = NULL WHERE company_id IN "
        "(SELECT company_id FROM company_sources "
        "WHERE ats IN ('site', 'workday', 'oracle', 'icims', 'google'))"
    )
    op.execute(
        "DELETE FROM company_sources WHERE ats IN ('site', 'workday', 'oracle', 'icims', 'google')"
    )
    op.alter_column("company_sources", "token", type_=sa.String(100))
