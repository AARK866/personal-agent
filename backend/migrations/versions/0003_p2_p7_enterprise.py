"""P2-P7: memory vectors, automation, audit, tool execution, agent teams."""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0003_p2_p7_enterprise"
down_revision = "0002_p0_p1_identity"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("memories", sa.Column("embedding", Vector(1536), nullable=True))
    op.execute(
        "CREATE INDEX ix_memories_embedding_hnsw ON memories "
        "USING hnsw (embedding vector_cosine_ops)"
    )
    op.create_index("uq_tasks_tenant_user_idempotency", "tasks",
        ["tenant_id", "user_id", "idempotency_key"], unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"))
    op.create_index("ix_memories_status", "memories", ["status"])
    op.create_table("automations",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("trigger_type", sa.String(32), server_default="interval"),
        sa.Column("interval_seconds", sa.Integer(), server_default="3600"),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("task_template", sa.JSON(), server_default="{}"),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true()),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()))
    op.create_index("ix_automations_tenant_id", "automations", ["tenant_id"])
    op.create_index("ix_automations_user_id", "automations", ["user_id"])
    op.create_index("ix_automations_next_run_at", "automations", ["next_run_at"])
    op.create_table("audit_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger(), sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128)),
        sa.Column("outcome", sa.String(20), server_default="success"),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("details", sa.JSON(), server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()))
    op.create_index("ix_audit_logs_tenant_id", "audit_logs", ["tenant_id"])
    op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_table("tool_executions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("tool_name", sa.String(128), nullable=False),
        sa.Column("arguments", sa.JSON(), server_default="{}"),
        sa.Column("status", sa.String(32), server_default="pending"),
        sa.Column("risk_level", sa.String(16), server_default="L1"),
        sa.Column("approval_id", sa.BigInteger(), sa.ForeignKey("approvals.id")),
        sa.Column("result", sa.JSON(), server_default="{}"),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()))
    op.create_index("ix_tool_executions_tenant_id", "tool_executions", ["tenant_id"])
    op.create_index("ix_tool_executions_user_id", "tool_executions", ["user_id"])
    op.create_table("agent_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("parent_agent_id", sa.BigInteger(), sa.ForeignKey("agents.id"), nullable=False),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("plan", sa.JSON(), server_default="{}"),
        sa.Column("result", sa.JSON(), server_default="{}"),
        sa.Column("status", sa.String(32), server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()))
    op.create_index("ix_agent_runs_tenant_id", "agent_runs", ["tenant_id"])
    op.create_index("ix_agent_runs_user_id", "agent_runs", ["user_id"])
    op.create_table("agent_dependencies",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("parent_agent_id", sa.BigInteger(), sa.ForeignKey("agents.id"), nullable=False),
        sa.Column("child_agent_id", sa.BigInteger(), sa.ForeignKey("agents.id"), nullable=False),
        sa.Column("role", sa.String(64), server_default="specialist"),
        sa.UniqueConstraint("parent_agent_id", "child_agent_id"))
    op.create_index("ix_agent_dependencies_tenant_id", "agent_dependencies", ["tenant_id"])
    op.create_table("role_permissions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("role_id", sa.BigInteger(), sa.ForeignKey("roles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("permission_code", sa.String(128), nullable=False),
        sa.UniqueConstraint("role_id", "permission_code"))
    op.create_index("ix_role_permissions_role_id", "role_permissions", ["role_id"])
    op.create_table("resource_acls",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("subject_user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=False),
        sa.Column("permission", sa.String(32), server_default="read"),
        sa.UniqueConstraint("tenant_id", "resource_type", "resource_id", "subject_user_id", "permission"))
    op.create_index("ix_resource_acls_tenant_id", "resource_acls", ["tenant_id"])
    op.create_index("ix_resource_acls_owner_user_id", "resource_acls", ["owner_user_id"])
    op.create_index("ix_resource_acls_subject_user_id", "resource_acls", ["subject_user_id"])

def downgrade():
    for table in ["resource_acls","role_permissions","agent_dependencies","agent_runs","tool_executions","audit_logs","automations"]:
        op.drop_table(table)
    op.drop_index("uq_tasks_tenant_user_idempotency", table_name="tasks")
    op.execute("DROP INDEX IF EXISTS ix_memories_embedding_hnsw")
    op.drop_index("ix_memories_status", table_name="memories")
    op.drop_column("memories", "embedding")
