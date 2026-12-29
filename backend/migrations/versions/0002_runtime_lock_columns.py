"""Add fixed-constant columns for least-privilege row locking.

Revision ID: 0002_runtime_lock_columns
Revises: 0001_baseline
Product artifact only; the normal Alembic execution environment remains disabled.
"""

from alembic import op
from sqlalchemy import text

revision = "0002_runtime_lock_columns"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

DDL = (
    "ALTER TABLE public.event_game_sessions ADD COLUMN qb_lock_constant boolean NOT NULL DEFAULT true, ADD CONSTRAINT ck_event_game_sessions_qb_lock_constant CHECK (qb_lock_constant = true)",
    "ALTER TABLE public.event_step_sessions ADD COLUMN qb_lock_constant boolean NOT NULL DEFAULT true, ADD CONSTRAINT ck_event_step_sessions_qb_lock_constant CHECK (qb_lock_constant = true)",
    "ALTER TABLE public.published_quiz_sets ADD COLUMN qb_lock_constant boolean NOT NULL DEFAULT true, ADD CONSTRAINT ck_published_quiz_sets_qb_lock_constant CHECK (qb_lock_constant = true)",
    "ALTER TABLE public.quizzes ADD COLUMN qb_lock_constant boolean NOT NULL DEFAULT true, ADD CONSTRAINT ck_quizzes_qb_lock_constant CHECK (qb_lock_constant = true)",
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("Successor requires PostgreSQL 16.")
    version = bind.execute(text("SHOW server_version_num")).scalar_one()
    if not isinstance(version, str) or not version.isdecimal() or int(version) // 10000 != 16:
        raise RuntimeError("Successor requires PostgreSQL 16.")
    # The reviewed runner must verify target identity, exact V1 source,
    # maintenance/quiescence and lock ordering before calling this revision.
    # No IF NOT EXISTS, grants, application DML, explicit commits or repair.
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("Automatic successor downgrade is prohibited.")
