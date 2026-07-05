from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa


revision = "0002_llm_provider_model"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if context.is_offline_mode():
        op.alter_column("summaries", "openrouter_model", new_column_name="llm_provider_model")
        return
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("summaries")}
    if "openrouter_model" in columns and "llm_provider_model" not in columns:
        op.alter_column("summaries", "openrouter_model", new_column_name="llm_provider_model")


def downgrade() -> None:
    if context.is_offline_mode():
        op.alter_column("summaries", "llm_provider_model", new_column_name="openrouter_model")
        return
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("summaries")}
    if "llm_provider_model" in columns and "openrouter_model" not in columns:
        op.alter_column("summaries", "llm_provider_model", new_column_name="openrouter_model")
