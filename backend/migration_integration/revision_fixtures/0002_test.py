"""Synthetic CI-only successor; never copy into the product revision directory."""
from alembic import op

revision = "0002_test"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE public.users ADD COLUMN qb_revision_probe boolean")


def downgrade():
    raise RuntimeError("Synthetic downgrade is not authorized")
