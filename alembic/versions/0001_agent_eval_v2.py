"""Agent Eval Hub v2 schema: container sandboxes, decoupled online events, multi-tenant projects, multi-reviewer consensus.

Revision ID: 0001_agent_eval_v2
Revises: None
Create Date: 2026-12-16
"""
from __future__ import annotations

from alembic import op

from eval_hub.db import Base, Database

revision = "0001_agent_eval_v2"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    db = Database.__new__(Database)
    db.engine = bind.engine
    db._ensure_upgrade_columns()


def downgrade() -> None:
    op.drop_table("eval_online_events")
    op.drop_table("eval_settings")
