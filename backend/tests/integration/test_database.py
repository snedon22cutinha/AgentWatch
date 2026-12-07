"""Schema-level tests: migrations, constraints, cascades, and the allowed quality dimensions."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.models import (
    ErrorRecord,
    Evaluation,
    EvaluationDimension,
    EvaluationStatus,
    EventLevel,
    ModelPricing,
    Project,
    Span,
    SpanKind,
    SpanStatus,
    TelemetryEvent,
    Trace,
    TraceStatus,
    User,
)
from tests.conftest import run_alembic

NOW = datetime(2026, 1, 1, tzinfo=UTC)


async def _project(db) -> Project:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x")
    db.add(user)
    await db.flush()
    project = Project(owner_id=user.id, name="p")
    db.add(project)
    await db.flush()
    return project


async def _trace_and_span(db, project):
    trace = Trace(
        project_id=project.id,
        external_trace_id="t1",
        name="run",
        status=TraceStatus.SUCCESS,
        started_at=NOW,
    )
    db.add(trace)
    await db.flush()
    span = Span(
        trace_id=trace.id,
        project_id=project.id,
        external_span_id="s1",
        name="llm",
        kind=SpanKind.LLM,
        status=SpanStatus.OK,
        started_at=NOW,
    )
    db.add(span)
    await db.flush()
    return trace, span


def test_migrations_match_models():
    result = run_alembic("check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_migration_downgrade_and_upgrade_roundtrip():
    assert run_alembic("downgrade", "base").returncode == 0
    r = run_alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr


async def test_all_expected_tables_exist(db):
    rows = await db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
    assert {
        "users",
        "projects",
        "api_keys",
        "agents",
        "traces",
        "spans",
        "telemetry_events",
        "evaluations",
        "model_pricing",
        "errors",
        "alembic_version",
    } <= set(rows)


async def test_full_telemetry_graph_persists_and_defaults(db):
    project = await _project(db)
    trace, span = await _trace_and_span(db, project)
    db.add_all(
        [
            TelemetryEvent(
                project_id=project.id,
                trace_id=trace.id,
                span_id=span.id,
                name="note",
                level=EventLevel.INFO,
                timestamp=NOW,
            ),
            ErrorRecord(
                project_id=project.id,
                trace_id=trace.id,
                span_id=span.id,
                error_type="ValueError",
                fingerprint="abc",
                occurred_at=NOW,
            ),
            Evaluation(
                project_id=project.id,
                trace_id=trace.id,
                span_id=span.id,
                dimension=EvaluationDimension.CLARITY,
                score=0.8,
                evaluator="judge",
                evaluator_version="1",
                status=EvaluationStatus.COMPLETED,
            ),
            ModelPricing(
                provider="p",
                model="m",
                input_price_per_mtok=Decimal("1.5"),
                output_price_per_mtok=Decimal("7.5"),
                effective_from=NOW,
            ),
        ]
    )
    await db.commit()
    await db.refresh(span)
    assert span.input_tokens is None and span.output_tokens is None, "unavailable, not 0"
    assert span.estimated_cost_usd is None, "unknown cost must be NULL, not 0"
    assert span.attributes == {}
    await db.refresh(trace)
    assert trace.total_estimated_cost_usd is None and trace.error_count == 0


async def test_project_delete_cascades_to_all_telemetry(db):
    project = await _project(db)
    trace, span = await _trace_and_span(db, project)
    db.add_all(
        [
            TelemetryEvent(
                project_id=project.id,
                trace_id=trace.id,
                name="n",
                level=EventLevel.DEBUG,
                timestamp=NOW,
            ),
            ErrorRecord(
                project_id=project.id,
                span_id=span.id,
                error_type="E",
                fingerprint="f",
                occurred_at=NOW,
            ),
            Evaluation(
                project_id=project.id,
                span_id=span.id,
                dimension=EvaluationDimension.RELEVANCE,
                evaluator="j",
                evaluator_version="1",
                status=EvaluationStatus.PENDING,
            ),
        ]
    )
    await db.commit()
    await db.delete(project)
    await db.commit()
    for model in (Trace, Span, TelemetryEvent, ErrorRecord, Evaluation):
        assert await db.scalar(select(func.count()).select_from(model)) == 0, model


@pytest.mark.parametrize(
    "bad", ["hallucination", "groundedness", "faithfulness", "factuality", "accuracy", ""]
)
async def test_database_rejects_non_allowed_quality_dimensions(db, bad):
    project = await _project(db)
    await db.commit()
    with pytest.raises(IntegrityError):
        await db.execute(
            text(
                "INSERT INTO evaluations (id, project_id, dimension, evaluator, evaluator_version, status)"
                " VALUES (:id, :p, :d, 'e', '1', 'pending')"
            ),
            {"id": uuid.uuid4(), "p": project.id, "d": bad},
        )
        await db.flush()
    await db.rollback()


def test_only_four_quality_dimensions_exist():
    assert {d.value for d in EvaluationDimension} == {
        "relevance",
        "clarity",
        "completeness",
        "instruction_following",
    }


@pytest.mark.parametrize("score", [-0.1, 1.1])
async def test_evaluation_score_range_enforced(db, score):
    project = await _project(db)
    db.add(
        Evaluation(
            project_id=project.id,
            dimension=EvaluationDimension.CLARITY,
            score=score,
            evaluator="j",
            evaluator_version="1",
            status=EvaluationStatus.COMPLETED,
        )
    )
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


async def test_span_and_trace_uniqueness_and_token_check(db):
    project = await _project(db)
    trace, _ = await _trace_and_span(db, project)
    await db.commit()
    # rollback() expires loaded objects, so keep plain ids for later use.
    tid, pid = trace.id, project.id
    db.add(
        Span(
            trace_id=tid,
            project_id=pid,
            external_span_id="s1",
            name="dup",
            kind=SpanKind.TOOL,
            status=SpanStatus.OK,
            started_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    db.add(
        Span(
            trace_id=tid,
            project_id=pid,
            external_span_id="s2",
            name="neg",
            kind=SpanKind.TOOL,
            status=SpanStatus.OK,
            started_at=NOW,
            input_tokens=-1,
        )
    )
    with pytest.raises((IntegrityError, DBAPIError)):
        await db.commit()
    await db.rollback()


async def test_invalid_span_kind_rejected_at_db_level(db):
    project = await _project(db)
    trace = Trace(
        project_id=project.id,
        external_trace_id="t",
        name="n",
        status=TraceStatus.RUNNING,
        started_at=NOW,
    )
    db.add(trace)
    await db.commit()
    with pytest.raises(IntegrityError):
        await db.execute(
            text(
                "INSERT INTO spans (id, trace_id, project_id, external_span_id, name, kind, status, started_at)"
                " VALUES (:id, :t, :p, 'x', 'n', 'bogus', 'ok', now())"
            ),
            {"id": uuid.uuid4(), "t": trace.id, "p": project.id},
        )
    await db.rollback()


async def test_model_pricing_versioning_unique(db):
    args = dict(
        provider="p",
        model="m",
        input_price_per_mtok=Decimal("1"),
        output_price_per_mtok=Decimal("2"),
    )
    db.add(ModelPricing(effective_from=NOW, **args))
    await db.commit()
    db.add(ModelPricing(effective_from=NOW, **args))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    db.add(ModelPricing(effective_from=datetime(2026, 6, 1, tzinfo=UTC), **args))
    await db.commit()
