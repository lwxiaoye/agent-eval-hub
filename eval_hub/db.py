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
    inspect,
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


class ProjectRow(Base):
    __tablename__ = "eval_projects"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class AgentTargetRow(Base):
    __tablename__ = "eval_agents"

    id = Column(String(64), primary_key=True)
    project_id = Column(String(64), nullable=False, default="default", index=True)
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
    project_id = Column(String(64), nullable=False, default="default", index=True)
    name = Column(String(180), nullable=False)
    description = Column(Text, nullable=False, default="")
    origin = Column(String(16), nullable=False, default="custom")  # system | custom
    tags = Column(JSONType, nullable=False, default=list)
    version = Column(String(32), nullable=False, default="v1.0")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class DatasetSnapshotRow(Base):
    __tablename__ = "eval_dataset_snapshots"

    id = Column(String(64), primary_key=True)
    dataset_id = Column(String(64), ForeignKey("eval_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(32), nullable=False)
    case_count = Column(Integer, nullable=False, default=0)
    cases_snapshot = Column(JSONType, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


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
    turns = Column(JSONType, nullable=False, default=list)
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
    judge_template_ids = Column(JSONType, nullable=False, default=list)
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
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    total_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0.0)
    failure_category = Column(String(64), nullable=True)
    diagnosis = Column(Text, nullable=False, default="")
    prompt = Column(Text, nullable=False, default="")
    answer_preview = Column(Text, nullable=False, default="")
    full_answer = Column(Text, nullable=False, default="")
    transcript = Column(JSONType, nullable=False, default=list)
    tool_calls = Column(JSONType, nullable=False, default=list)
    retrieved_chunks = Column(JSONType, nullable=False, default=list)
    scores = Column(JSONType, nullable=False, default=list)
    spans = Column(JSONType, nullable=False, default=list)
    trials = Column(JSONType, nullable=False, default=list)


class JudgeTemplateRow(Base):
    __tablename__ = "eval_judge_templates"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="")
    score_type = Column(String(24), nullable=False, default="binary")  # binary | numeric_1_5
    pass_threshold = Column(Float, nullable=False, default=1.0)
    system_prompt = Column(Text, nullable=False)
    model = Column(String(120), nullable=False, default="")
    is_builtin = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class AnnotationRow(Base):
    __tablename__ = "eval_annotations"

    id = Column(String(64), primary_key=True)
    result_id = Column(String(64), ForeignKey("eval_results.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    case_id = Column(String(64), nullable=False, index=True)
    verdict = Column(String(16), nullable=False)  # pass | fail | unsure
    score = Column(Float, nullable=True)
    labels = Column(JSONType, nullable=False, default=list)
    comment = Column(Text, nullable=False, default="")
    reviewer = Column(String(80), nullable=False, default="reviewer")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class IngestedTraceRow(Base):
    __tablename__ = "eval_ingested_traces"

    trace_id = Column(String(128), primary_key=True)
    service_name = Column(String(160), nullable=False, default="unknown", index=True)
    agent_id = Column(String(64), nullable=True, index=True)
    run_id = Column(String(64), nullable=True, index=True)
    case_id = Column(String(64), nullable=True, index=True)
    session_id = Column(String(128), nullable=True, index=True)
    user_id = Column(String(128), nullable=True, index=True)
    root_span_name = Column(String(240), nullable=False, default="")
    status = Column(String(16), nullable=False, default="ok")
    total_duration_ms = Column(Float, nullable=False, default=0.0)
    total_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0.0)
    online_passed = Column(Boolean, nullable=True)
    online_scores = Column(JSONType, nullable=False, default=list)
    spans = Column(JSONType, nullable=False, default=list)
    resource_attributes = Column(JSONType, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, index=True)


class OnlineEvalRuleRow(Base):
    __tablename__ = "eval_online_rules"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    service_name = Column(String(160), nullable=False, default="*")
    sample_rate = Column(Float, nullable=False, default=1.0)
    judge_template_id = Column(String(64), nullable=False)
    auto_enqueue_on_fail = Column(Boolean, nullable=False, default=True)
    webhook_url = Column(Text, nullable=False, default="")
    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class EvalScheduleRow(Base):
    __tablename__ = "eval_schedules"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    agent_id = Column(String(64), ForeignKey("eval_agents.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_ids = Column(JSONType, nullable=False, default=list)
    interval_minutes = Column(Integer, nullable=False, default=60)
    repeat_k = Column(Integer, nullable=False, default=1)
    grader_mode = Column(String(24), nullable=False, default="rules")
    judge_template_ids = Column(JSONType, nullable=False, default=list)
    webhook_url = Column(Text, nullable=False, default="")
    alert_on_fail_only = Column(Boolean, nullable=False, default=True)
    enabled = Column(Boolean, nullable=False, default=True)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    last_run_id = Column(String(64), nullable=True)
    last_status = Column(String(32), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class PromptTemplateRow(Base):
    __tablename__ = "eval_prompts"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    label = Column(String(32), nullable=False, default="staging")  # staging | production | draft
    system_prompt = Column(Text, nullable=False)
    model = Column(String(120), nullable=False, default="")
    temperature = Column(Float, nullable=False, default=0.0)
    description = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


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
        self._apply_additive_migrations()

    def _apply_additive_migrations(self) -> None:
        """Idempotently add new columns to existing tables so upgrades never break existing DBs."""
        inspector = inspect(self.engine)
        json_sql = "JSONB" if self.dialect_name == "postgresql" else "JSON"
        table_additions = {
            "eval_agents": [
                ("project_id", "VARCHAR(64) NOT NULL DEFAULT 'default'"),
            ],
            "eval_datasets": [
                ("project_id", "VARCHAR(64) NOT NULL DEFAULT 'default'"),
            ],
            "eval_cases": [
                ("turns", f"{json_sql} NOT NULL DEFAULT '[]'"),
            ],
            "eval_results": [
                ("prompt_tokens", "INTEGER NOT NULL DEFAULT 0"),
                ("completion_tokens", "INTEGER NOT NULL DEFAULT 0"),
                ("estimated_cost_usd", "DOUBLE PRECISION NOT NULL DEFAULT 0.0" if self.dialect_name == "postgresql" else "FLOAT NOT NULL DEFAULT 0.0"),
                ("prompt", "TEXT NOT NULL DEFAULT ''"),
                ("full_answer", "TEXT NOT NULL DEFAULT ''"),
                ("transcript", f"{json_sql} NOT NULL DEFAULT '[]'"),
                ("tool_calls", f"{json_sql} NOT NULL DEFAULT '[]'"),
                ("retrieved_chunks", f"{json_sql} NOT NULL DEFAULT '[]'"),
                ("trials", f"{json_sql} NOT NULL DEFAULT '[]'"),
            ],
            "eval_runs": [
                ("judge_template_ids", f"{json_sql} NOT NULL DEFAULT '[]'"),
            ],
            "eval_ingested_traces": [
                ("online_passed", "BOOLEAN NULL"),
                ("online_scores", f"{json_sql} NOT NULL DEFAULT '[]'"),
            ],
        }
        with self.engine.begin() as conn:
            for table_name, additions in table_additions.items():
                if not inspector.has_table(table_name):
                    continue
                existing = {col["name"] for col in inspector.get_columns(table_name)}
                for col_name, col_def in additions:
                    if col_name not in existing:
                        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}"))

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    def session(self) -> Session:
        return self.SessionLocal()
