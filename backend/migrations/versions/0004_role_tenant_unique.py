"""Enforce tenant-scoped role code uniqueness."""
from alembic import op
import sqlalchemy as sa

revision = "0004_role_tenant_unique"
down_revision = "0003_p2_p7_enterprise"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Prevent duplicate role codes inside the same tenant.

    Check existing data first so an upgrade fails with an actionable message
    instead of a low-level database constraint error.
    """
    bind = op.get_bind()
    duplicate = bind.execute(
        sa.text(
            """
            SELECT tenant_id, role_code, COUNT(*) AS duplicate_count
            FROM roles
            GROUP BY tenant_id, role_code
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()

    if duplicate is not None:
        tenant_id, role_code, duplicate_count = duplicate
        raise RuntimeError(
            "Cannot add uq_roles_tenant_code: duplicate role code "
            f"{role_code!r} exists {duplicate_count} times in tenant {tenant_id}. "
            "Resolve the duplicate roles and rerun the migration."
        )

    op.create_unique_constraint(
        "uq_roles_tenant_code",
        "roles",
        ["tenant_id", "role_code"],
    )


def downgrade() -> None:
    """Remove tenant-scoped role code uniqueness."""
    op.drop_constraint("uq_roles_tenant_code", "roles", type_="unique")
