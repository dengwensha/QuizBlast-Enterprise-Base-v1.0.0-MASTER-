"""Isolated CI-only successor; never installed in product revisions."""
from alembic import op
from sqlalchemy import text

revision = "0003_test"
down_revision = "0002_runtime_lock_columns"
branch_labels = None
depends_on = None

DDL = (
    "CREATE TABLE public.qb_ci_revision_probe (probe_id text NOT NULL, probe_value text NOT NULL, CONSTRAINT qb_ci_revision_probe_pkey PRIMARY KEY (probe_id))",
)


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("Synthetic successor requires PostgreSQL 16.")
    version = bind.execute(text("SHOW server_version_num")).scalar_one()
    if not isinstance(version, str) or not version.isdecimal() or int(version) // 10000 != 16:
        raise RuntimeError("Synthetic successor requires PostgreSQL 16.")
    for statement in DDL:
        op.execute(statement)


def downgrade():
    raise RuntimeError("Synthetic downgrade is not authorized")
