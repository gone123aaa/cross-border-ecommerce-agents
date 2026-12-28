"""选品调研控制面仓储集成测试：临时 SQLite + Alembic，验证落库编码与事务。"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.product_research.application.dto import ExecutionPath
from contexts.product_research.application.service import (
    ResearchRunRecord,
    ResearchStepRecord,
)
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    RunStatus,
    StepStatus,
    StopReason,
)
from contexts.product_research.infrastructure.repositories import SqlResearchRunRepository
from shared.infrastructure.db.models.product_research import (
    ResearchResultModel,
    ResearchRunModel,
)
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_TIME = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'research-repositories.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


@pytest.fixture
def make_session(
    session_factory: sessionmaker[Session],
) -> Iterator[Callable[[], Session]]:
    sessions: list[Session] = []

    def _make() -> Session:
        session = session_factory()
        sessions.append(session)
        return session

    yield _make
    for session in sessions:
        session.close()


def _pipeline_record(
    run_id: str = "run-pipeline-1",
    *,
    created_at: datetime | None = None,
) -> ResearchRunRecord:
    intent_result = IntentResult(
        query="美国站宠物饮水机调研",
        intent=Intent.FULL_PIPELINE,
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        additional_params={"selling_price": 29.99, "size_tier": "small_standard"},
    )
    steps = (
        ResearchStepRecord(
            step=PipelineStep.MARKET_OVERVIEW,
            status=StepStatus.COMPLETED,
            source=DataSource.LIVE,
            confidence=Confidence.HIGH,
            message="",
            data={
                "keyword": "宠物饮水机",
                "total_product_count": 12,
                "price_stats": {"std_dev": 1.5, "average": 29.99},
            },
            llm_calls=0,
        ),
        ResearchStepRecord(
            step=PipelineStep.CATEGORY,
            status=StepStatus.COMPLETED,
            source=DataSource.FALLBACK,
            confidence=Confidence.LOW,
            message="暂未接入数据源",
            data={"category_tree": [], "available": False},
            llm_calls=0,
        ),
        ResearchStepRecord(
            step=PipelineStep.SCORE,
            status=StepStatus.SKIPPED,
            source=DataSource.NONE,
            confidence=None,
            message="",
            data={},
            llm_calls=0,
        ),
    )
    return ResearchRunRecord(
        run_id=run_id,
        intent_result=intent_result,
        path=ExecutionPath.PIPELINE,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        steps=steps,
        report="# 调研报告\n\n综合评分 75。",
        answer="",
        llm_calls=4,
        message="报告已生成",
        language="zh-CN",
        created_by="planner",
        created_at=created_at,
        updated_at=created_at,
    )


def _qna_record(
    run_id: str,
    *,
    query: str = "选品问题",
    created_at: datetime | None = None,
    path: ExecutionPath = ExecutionPath.QNA,
    answer: str = "通用回答内容",
) -> ResearchRunRecord:
    return ResearchRunRecord(
        run_id=run_id,
        intent_result=IntentResult(
            query=query,
            intent=Intent.QNA,
            keyword=query,
            marketplace=Marketplace.US,
        ),
        path=path,
        status=RunStatus.COMPLETED,
        stop_reason=StopReason.LLM_BUDGET_EXCEEDED if path is ExecutionPath.SINGLE_STEP else None,
        steps=(),
        report="",
        answer=answer,
        llm_calls=2,
        message="",
        language=None,
        created_by="buyer",
        created_at=created_at,
        updated_at=created_at,
    )


def test_save_and_get_roundtrip_across_sessions(make_session: Callable[[], Session]) -> None:
    """保存后可从新会话读取完整运行、步骤快照与报告，params_json 采用约定编码。"""
    record = _pipeline_record()
    saved = SqlResearchRunRepository(make_session()).save(record)

    assert saved.run_id == "run-pipeline-1"
    assert saved.created_at is not None and saved.created_at.tzinfo is not None
    assert saved.updated_at is not None and saved.updated_at.tzinfo is not None
    assert saved.report == record.report
    assert saved.answer == ""
    assert saved.language == "zh-CN"
    assert saved.message == "报告已生成"
    assert saved.llm_calls == 4
    assert saved.intent_result == record.intent_result
    assert saved.steps == record.steps

    loaded = SqlResearchRunRepository(make_session()).get("run-pipeline-1")
    assert loaded is not None
    assert loaded == saved
    assert loaded.intent_result.additional_params == {
        "selling_price": 29.99,
        "size_tier": "small_standard",
    }
    assert loaded.steps[0].data["total_product_count"] == 12

    with make_session() as session:
        run_row = session.get(ResearchRunModel, "run-pipeline-1")
        assert run_row is not None
        params = json.loads(run_row.params_json)
        assert set(params) == {
            "language",
            "path",
            "llmCalls",
            "message",
            "answer",
            "intentResult",
            "cached",
        }
        assert params["cached"] is False
        assert params["path"] == "pipeline"
        assert params["llmCalls"] == 4
        assert params["language"] == "zh-CN"
        assert params["answer"] == ""
        assert params["intentResult"] == {
            "query": "美国站宠物饮水机调研",
            "intent": "full_pipeline",
            "keyword": "宠物饮水机",
            "marketplace": "US",
            "additionalParams": {"selling_price": 29.99, "size_tier": "small_standard"},
        }
        assert run_row.report_markdown == record.report
        assert run_row.created_at is not None
        rows = session.scalars(
            select(ResearchResultModel)
            .where(ResearchResultModel.run_id == "run-pipeline-1")
            .order_by(ResearchResultModel.id)
        ).all()
        assert [row.step for row in rows] == [
            PipelineStep.MARKET_OVERVIEW.value,
            PipelineStep.CATEGORY.value,
            PipelineStep.SCORE.value,
        ]
        assert rows[0].status == "completed"
        assert rows[0].source == "live"
        assert rows[0].confidence == "high"
        snapshot = json.loads(rows[0].result_json)
        assert snapshot["step"] == "market_overview"
        assert snapshot["status"] == "completed"
        assert snapshot["source"] == "live"
        assert snapshot["confidence"] == "high"
        assert snapshot["data"]["total_product_count"] == 12
        assert snapshot["message"] == ""
        assert snapshot["llmCalls"] == 0
        assert json.loads(rows[2].result_json)["data"] == {}


def test_qna_path_persists_answer_and_no_steps(make_session: Callable[[], Session]) -> None:
    """纯问答路径把回答存入 report_markdown，步骤列表为空且不写步骤行。"""
    record = _qna_record("run-qna-1")
    saved = SqlResearchRunRepository(make_session()).save(record)

    assert saved.report == ""
    assert saved.answer == "通用回答内容"
    assert saved.steps == ()
    assert saved.stop_reason is None

    with make_session() as session:
        row = session.get(ResearchRunModel, "run-qna-1")
        assert row is not None
        assert row.report_markdown == "通用回答内容"
        params = json.loads(row.params_json)
        assert params["path"] == "qna"
        assert params["answer"] == "通用回答内容"
        count = session.scalar(
            select(func.count())
            .select_from(ResearchResultModel)
            .where(ResearchResultModel.run_id == "run-qna-1")
        )
        assert count == 0
    loaded = SqlResearchRunRepository(make_session()).get("run-qna-1")
    assert loaded is not None
    assert loaded.report == ""
    assert loaded.answer == "通用回答内容"
    assert loaded.steps == ()


def test_get_missing_returns_none(make_session: Callable[[], Session]) -> None:
    """查询不存在的运行返回 None。"""
    assert SqlResearchRunRepository(make_session()).get("not-exist") is None


def test_list_page_orders_newest_first_and_paginates(
    make_session: Callable[[], Session],
) -> None:
    """列表按创建时间倒序并正确分页，摘要携带路径与状态字段。"""
    repository = SqlResearchRunRepository(make_session())
    repository.save(
        _pipeline_record("run-old", created_at=BASE_TIME)
    )
    repository.save(
        _qna_record("run-mid", query="中间问题", created_at=BASE_TIME + timedelta(minutes=1))
    )
    repository.save(
        _qna_record("run-new", query="最新问题", created_at=BASE_TIME + timedelta(minutes=2))
    )

    first_page, total = SqlResearchRunRepository(make_session()).list_page(page=1, page_size=2)
    assert total == 3
    assert [item.run_id for item in first_page] == ["run-new", "run-mid"]
    assert first_page[0].query == "最新问题"
    assert first_page[0].path is ExecutionPath.QNA
    assert first_page[0].status is RunStatus.COMPLETED
    assert first_page[0].created_by == "buyer"

    second_page, total = SqlResearchRunRepository(make_session()).list_page(page=2, page_size=2)
    assert total == 3
    assert [item.run_id for item in second_page] == ["run-old"]
    assert second_page[0].path is ExecutionPath.PIPELINE
    assert second_page[0].intent is Intent.FULL_PIPELINE
    assert second_page[0].stop_reason is None
    assert second_page[0].keyword == "宠物饮水机"

    third_page, total = SqlResearchRunRepository(make_session()).list_page(page=3, page_size=2)
    assert total == 3
    assert third_page == []


def test_duplicate_run_id_rolls_back_run_and_step_rows(
    make_session: Callable[[], Session],
) -> None:
    """同一运行 ID 重复写入时整体回滚，不留下步骤行或覆盖原记录。"""
    repository = SqlResearchRunRepository(make_session())
    repository.save(_pipeline_record("run-dup"))

    duplicate = _pipeline_record("run-dup", created_at=BASE_TIME + timedelta(hours=1))
    assert duplicate.steps[0].data["total_product_count"] == 12
    with pytest.raises(ValueError):
        SqlResearchRunRepository(make_session()).save(duplicate)

    with make_session() as session:
        row = session.get(ResearchRunModel, "run-dup")
        assert row is not None
        assert row.report_markdown == "# 调研报告\n\n综合评分 75。"
        step_rows = session.scalars(
            select(ResearchResultModel).where(ResearchResultModel.run_id == "run-dup")
        ).all()
        assert len(step_rows) == 3
    loaded = SqlResearchRunRepository(make_session()).get("run-dup")
    assert loaded is not None
    assert loaded.report == "# 调研报告\n\n综合评分 75。"


def test_cached_flag_roundtrip_in_params_and_summary(
    make_session: Callable[[], Session],
) -> None:
    """cached 标记写入 params_json 并在详情与列表摘要中还原（不改表结构）。"""
    from dataclasses import replace

    record = replace(
        _pipeline_record("run-cached", created_at=BASE_TIME),
        cached=True,
    )
    saved = SqlResearchRunRepository(make_session()).save(record)
    assert saved.cached is True

    loaded = SqlResearchRunRepository(make_session()).get("run-cached")
    assert loaded is not None
    assert loaded.cached is True

    with make_session() as session:
        row = session.get(ResearchRunModel, "run-cached")
        assert row is not None
        assert json.loads(row.params_json)["cached"] is True

    items, total = SqlResearchRunRepository(make_session()).list_page(page=1, page_size=10)
    assert total == 1
    assert items[0].run_id == "run-cached"
    assert items[0].cached is True


def test_append_step_and_update_run_support_incremental_progress(
    make_session: Callable[[], Session],
) -> None:
    """运行中追加步骤不影响终态字段；update_run 更新终态并保留创建时间与步骤。"""
    from dataclasses import replace

    base_time = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    running = replace(
        _pipeline_record("run-async-1"),
        status=RunStatus.RUNNING,
        steps=(),
        report="",
        message="",
        llm_calls=0,
        created_at=base_time,
        updated_at=base_time,
    )
    repo = SqlResearchRunRepository(make_session())
    saved = repo.save(running)
    assert saved.status is RunStatus.RUNNING
    assert saved.steps == ()

    first_step = ResearchStepRecord(
        step=PipelineStep.MARKET_OVERVIEW,
        status=StepStatus.COMPLETED,
        source=DataSource.LIVE,
        confidence=Confidence.HIGH,
        message="",
        data={"total_product_count": 3},
        llm_calls=0,
    )
    repo.append_step("run-async-1", first_step)
    mid = SqlResearchRunRepository(make_session()).get("run-async-1")
    assert mid is not None
    assert mid.status is RunStatus.RUNNING
    assert mid.steps == (first_step,)
    assert mid.created_at == base_time

    updated_step = replace(first_step, message="更新后的步骤说明", data={"total_product_count": 5})
    repo.append_step("run-async-1", updated_step)
    mid2 = SqlResearchRunRepository(make_session()).get("run-async-1")
    assert mid2 is not None
    assert len(mid2.steps) == 1
    assert mid2.steps[0] == updated_step

    final = replace(
        _pipeline_record("run-async-1"),
        status=RunStatus.COMPLETED,
        steps=(updated_step,),
        created_at=None,
        updated_at=None,
    )
    final_saved = SqlResearchRunRepository(make_session()).update_run(final)
    assert final_saved.status is RunStatus.COMPLETED
    assert final_saved.report == final.report
    assert final_saved.created_at == base_time
    assert final_saved.updated_at is not None and final_saved.updated_at >= base_time
    assert final_saved.steps == (updated_step,)

    # 终态字段不被后续 append_step 覆盖
    second_step = replace(first_step, step=PipelineStep.TREND, data={"direction": "up"})
    repo.append_step("run-async-1", second_step)
    after = SqlResearchRunRepository(make_session()).get("run-async-1")
    assert after is not None
    assert after.status is RunStatus.COMPLETED
    assert after.report == final.report
    assert [step.step for step in after.steps] == [
        PipelineStep.MARKET_OVERVIEW,
        PipelineStep.TREND,
    ]


def test_mark_running_runs_failed_marks_only_running(
    make_session: Callable[[], Session],
) -> None:
    """启动清理把遗留 running 运行标记 failed 并写入中断说明，不影响终态运行。"""
    from dataclasses import replace

    repo = SqlResearchRunRepository(make_session())
    repo.save(
        replace(
            _pipeline_record("run-stale"),
            status=RunStatus.RUNNING,
            steps=(),
            report="",
            message="",
            llm_calls=0,
        )
    )
    repo.save(_pipeline_record("run-done"))

    count = repo.mark_running_runs_failed("服务重启，调研被中断")
    assert count == 1

    stale = SqlResearchRunRepository(make_session()).get("run-stale")
    assert stale is not None
    assert stale.status is RunStatus.FAILED
    assert stale.message == "服务重启，调研被中断"
    done = SqlResearchRunRepository(make_session()).get("run-done")
    assert done is not None
    assert done.status is RunStatus.COMPLETED
    assert repo.mark_running_runs_failed("再次清理") == 0
