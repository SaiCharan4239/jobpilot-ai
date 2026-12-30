"""phase 7 tracking"""

import sqlalchemy as sa
from alembic import op

from app.core.crypto import EncryptedJSON

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TRIGGER = "ck_applications_trigger"


def upgrade() -> None:
    op.create_table(
        "application_events",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("by", sa.String(length=5), nullable=False),
        sa.Column("happened_on", sa.Date(), nullable=True),
        sa.Column("note", sa.LargeBinary(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("by IN ('agent', 'user')", name=op.f("ck_application_events_by")),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_events_application_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_application_events_user_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_events")),
    )
    op.create_index(
        op.f("ix_application_events_application_id"),
        "application_events",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        "ix_application_events_user_id_created_at",
        "application_events",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "interviews",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=True),
        sa.Column("details", sa.LargeBinary(), nullable=False),
        sa.Column("day_reminder_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hour_reminder_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('phone', 'video', 'onsite', 'assessment', 'other')",
            name=op.f("ck_interviews_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_interviews_application_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_interviews_user_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interviews")),
    )
    op.create_index(
        op.f("ix_interviews_application_id"), "interviews", ["application_id"], unique=False
    )
    op.create_index(op.f("ix_interviews_starts_at"), "interviews", ["starts_at"], unique=False)
    op.create_index(op.f("ix_interviews_user_id"), "interviews", ["user_id"], unique=False)
    op.add_column("applications", sa.Column("stage", sa.String(length=12), nullable=True))
    op.add_column(
        "applications", sa.Column("title", sa.String(length=300), server_default="", nullable=False)
    )
    op.add_column(
        "applications",
        sa.Column("company", sa.String(length=200), server_default="", nullable=False),
    )
    op.add_column(
        "applications",
        sa.Column("countries", sa.ARRAY(sa.String()), server_default="{}", nullable=False),
    )
    op.add_column("applications", sa.Column("notes", sa.LargeBinary(), nullable=True))
    op.add_column("applications", sa.Column("follow_up_on", sa.Date(), nullable=True))
    op.add_column("applications", sa.Column("follow_up_note", sa.LargeBinary(), nullable=True))
    op.add_column(
        "applications",
        sa.Column("follow_up_reminded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        op.f("ix_applications_follow_up_on"), "applications", ["follow_up_on"], unique=False
    )
    op.add_column(
        "email_preferences",
        sa.Column("include_reminders", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "email_preferences",
        sa.Column("alert_submissions", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "email_preferences",
        sa.Column("alert_reminders", sa.Boolean(), server_default="true", nullable=False),
    )
    _copy_from_snapshots()
    for column in ("title", "company", "countries"):
        op.alter_column("applications", column, server_default=None)
    op.execute("UPDATE applications SET stage = 'applied' WHERE status = 'submitted'")
    # These were sent before there were emails about it.
    op.execute("UPDATE applications SET alerted_at = now() WHERE status = 'submitted'")
    # The history starts with what is known: when it was asked for, and when it was sent.
    op.execute(
        "INSERT INTO application_events (id, user_id, application_id, kind, by, created_at) "
        "SELECT gen_random_uuid(), user_id, id, 'queued', "
        "CASE WHEN trigger = 'user' THEN 'user' ELSE 'agent' END, created_at FROM applications"
    )
    op.execute(
        "INSERT INTO application_events (id, user_id, application_id, kind, by, created_at) "
        "SELECT gen_random_uuid(), user_id, id, 'applied', "
        "CASE WHEN confirmed_by = 'user' THEN 'user' ELSE 'agent' END, submitted_at "
        "FROM applications WHERE submitted_at IS NOT NULL"
    )
    op.drop_constraint(op.f(TRIGGER), "applications")
    op.create_check_constraint(
        op.f(TRIGGER), "applications", "trigger IN ('user', 'automatic', 'manual')"
    )
    op.create_check_constraint(
        op.f("ck_applications_stage"),
        "applications",
        "stage IN ('applied', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn')",
    )
    op.create_check_constraint(
        op.f("ck_applications_stage_once_sent"),
        "applications",
        "(status = 'submitted') = (stage IS NOT NULL)",
    )


def _copy_from_snapshots() -> None:
    table = sa.table(
        "applications",
        sa.column("id", sa.Uuid()),
        sa.column("snapshot", EncryptedJSON()),
        sa.column("title", sa.String()),
        sa.column("company", sa.String()),
        sa.column("countries", sa.ARRAY(sa.String())),
    )
    db = op.get_bind()
    for row in db.execute(sa.select(table.c.id, table.c.snapshot)).all():
        job = row.snapshot
        db.execute(
            table.update()
            .where(table.c.id == row.id)
            .values(
                title=job["title"][:300], company=job["company"][:200], countries=job["countries"]
            )
        )


def downgrade() -> None:
    # The older version cannot show applications that the user entered.
    op.execute("DELETE FROM applications WHERE trigger = 'manual'")
    op.drop_constraint(op.f("ck_applications_stage_once_sent"), "applications")
    op.drop_constraint(op.f("ck_applications_stage"), "applications")
    op.drop_constraint(op.f(TRIGGER), "applications")
    op.create_check_constraint(op.f(TRIGGER), "applications", "trigger IN ('user', 'automatic')")
    op.drop_column("email_preferences", "alert_reminders")
    op.drop_column("email_preferences", "alert_submissions")
    op.drop_column("email_preferences", "include_reminders")
    op.drop_index(op.f("ix_applications_follow_up_on"), table_name="applications")
    op.drop_column("applications", "follow_up_reminded_at")
    op.drop_column("applications", "follow_up_note")
    op.drop_column("applications", "follow_up_on")
    op.drop_column("applications", "notes")
    op.drop_column("applications", "countries")
    op.drop_column("applications", "company")
    op.drop_column("applications", "title")
    op.drop_column("applications", "stage")
    op.drop_index(op.f("ix_interviews_user_id"), table_name="interviews")
    op.drop_index(op.f("ix_interviews_starts_at"), table_name="interviews")
    op.drop_index(op.f("ix_interviews_application_id"), table_name="interviews")
    op.drop_table("interviews")
    op.drop_index("ix_application_events_user_id_created_at", table_name="application_events")
    op.drop_index(op.f("ix_application_events_application_id"), table_name="application_events")
    op.drop_table("application_events")
