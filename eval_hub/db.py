from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# Native PostgreSQL JSONB in production, portable JSON fallback for in-memory SQLite unit tests
JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class AgentTargetRow(Base):
    __tablename__ = "eval_agents"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    short_name = Column(String(64), nullable=False)
    avatar = Column(String(8), nullable=False, default="AG")
    protocol = Column(String(32), nullable=False, default="openai_compat")
    endpoint = Column(String(512), nullable=False)
    description = Column(Text, nullable=False, default="")
    config = Column(JSONType, nullable=False, default=dict)
    status = Column(String(24), nullable=False, default="online")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class DatasetRow(Base):
    __tablename__ = "eval_datasets"

    id = Column(String(64), primary_key=True)
    name = Column(String(180), nullable=False)
    description = Column(Text, nullable=False, default="")
    origin = Column(String(16), nullable=False, default="custom")  # system | custom
    tags = Column(JSONType, nullable=False, default=list)
    version = Column(String(32), nullable=False, default="v1.0")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class DatasetBindingRow(Base):
    __tablename__ = "eval_dataset_bindings"
    __table_args__ = (UniqueConstraint("dataset_id", "agent_id", name="uq_dataset_agent"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(String(64), ForeignKey("eval_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String(64), ForeignKey("eval_agents.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class EvalCaseRow(Base):
    __tablename__ = "eval_cases"

    id = Column(String(64), primary_key=True)
    dataset_id = Column(String(64), ForeignKey("eval_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(240), nullable=False, default="")
    dimension = Column(String(64), nullable=False, default="general")
    actor = Column(String(64), nullable=False, default="user")
    prompt = Column(Text, nullable=False)
    expected_summary = Column(Text, nullable=False, default="")
    gate_label = Column(String(64), nullable=False, default="Anchor Match")
    hard_gate = Column(Boolean, nullable=False, default=False)
    assertions = Column(JSONType, nullable=False, default=dict)
    extra_metadata = Column("metadata", JSONType, nullable=False, default=dict)
    sort_order = Column(Integer, nullable=False, default=0)


class EvalRunRow(Base):
    __tablename__ = "eval_runs"

    id = Column(String(64), primary_key=True)
    seq = Column(Integer, nullable=False, index=True)
    agent_id = Column(String(64), ForeignKey("eval_agents.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_ids = Column(JSONType, nullable=False, default=list)
    status = Column(String(24), nullable=False, default="queued", index=True)
    progress = Column(Float, nullable=False, default=0.0)
    current_step = Column(String(240), nullable=False, default="")
    repeat_k = Column(Integer, nullable=False, default=1)
    grader_mode = Column(String(24), nullable=False, default="rules")
    baseline_run_id = Column(String(64), nullable=True)
    label = Column(String(160), nullable=False, default="")
    summary = Column(JSONType, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, index=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)


class EvalResultRow(Base):
    __tablename__ = "eval_results"

    id = Column(String(64), primary_key=True)
    run_id = Column(String(64), ForeignKey("eval_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_id = Column(String(64), nullable=False)
    case_id = Column(String(64), nullable=False, index=True)
    case_title = Column(String(240), nullable=False, default="")
    dimension = Column(String(64), nullable=False, default="general")
    passed = Column(Boolean, nullable=False, default=False)
    hard_gate_passed = Column(Boolean, nullable=False, default=True)
    pass_at_k = Column(Float, nullable=False, default=1.0)
    pass_pow_k = Column(Float, nullable=False, default=1.0)
    latency_ms = Column(Float, nullable=False, default=0.0)
    ttft_ms = Column(Float, nullable=True)
    steps = Column(Integer, nullable=False, default=1)
    total_tokens = Column(Integer, nullable=False, default=0)
    failure_category = Column(String(64), nullable=True)
    diagnosis = Column(Text, nullable=False, default="")
    answer_preview = Column(Text, nullable=False, default="")
    scores = Column(JSONType, nullable=False, default=list)
    spans = Column(JSONType, nullable=False, default=list)


Index("ix_eval_runs_agent_created", EvalRunRow.agent_id, EvalRunRow.created_at)


class Database:
    """Thin PostgreSQL-first SQLAlchemy 2.0 session manager."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        connect_args: dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine: Engine = create_engine(
            database_url,
            pool_pre_ping=True,
            future=True,
            connect_args=connect_args,
        )
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    @property
    def dialect_name(self) -> str:
        return self.engine.dialect.name

    def init_schema(self) -> None:
        Base.metadata.create_all(bind=self.engine)

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    def session(self) -> Session:
        return self.SessionLocal()
