"""模块五 P1 服务与模型适配器测试：退货根因 / 服装尺码 / 合规预审 / 本地 LoRA 适配器降级。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.cs_operations.application.service import CsOperationsService
from contexts.cs_operations.domain.models import (
    ComplianceMaterial,
    CsModelError,
    CsPermissionDenied,
    CsRole,
)
from contexts.cs_operations.infrastructure.model_adapter import LocalDraftModelAdapter
from contexts.cs_operations.infrastructure.repositories import (
    LocalCsDemoDataRepository,
    LocalKnowledgeRuleRepository,
    SqlCsAnalysisRepository,
    SqlCsModelTestRunRepository,
)
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'cs_p1.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


class FakeDraftModel:
    """可控草稿模型桩：记录调用并返回固定文本或抛出异常。"""

    def __init__(self, reply: str | None = None, error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        """记录提示词并返回预设结果或抛出预设异常。"""
        self.calls.append((system_prompt, user_prompt))
        if self.error is not None:
            raise self.error
        return self.reply or ""


def _service(session: Session, **kwargs: object) -> CsOperationsService:
    return CsOperationsService(
        rules=LocalKnowledgeRuleRepository(),
        demo=LocalCsDemoDataRepository(),
        analyses=SqlCsAnalysisRepository(session),
        model_tests=SqlCsModelTestRunRepository(session),
        **kwargs,
    )


def test_p1_service_methods_save_snapshots_and_enforce_permissions(
    session_factory: sessionmaker[Session],
) -> None:
    """FR-075/085/087：三类分析落库快照；viewer/finance 不可发起。"""
    with session_factory() as session:
        service = _service(session)
        root = service.analyze_return_root_cause(
            style="基础圆领 T 恤",
            size="M",
            batch="B2026-01",
            site="US",
            returned_qty=30,
            fulfilled_qty=200,
            reason_labels=(("偏小", 18), ("破损", 5), ("不喜欢", 7)),
            review_quotes=("M 码明显偏小",),
            inspection_records=("同批实测胸围比尺码表小 3cm",),
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
        assert root["kind"] == "return_root_cause"
        assert root["dominantReason"] == "偏小"
        assert root["rate"]["rate"] == "0.15"
        assert root["analysisId"]
        detail = service.get_analysis(root["analysisId"], role=CsRole.VIEWER)
        assert detail is not None and detail["result"]["dominantReason"] == "偏小"

        sizing = service.analyze_sizing_case(
            style="基础圆领 T 恤",
            size="M",
            returned_qty=30,
            fulfilled_qty=200,
            size_chart_version="v3",
            measured_version="v3",
            description_version="v3",
            buyer_reason="偏小",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
        assert sizing["kind"] == "sizing_case"
        assert sizing["consistent"] is True
        assert sizing["draftText"]

        precheck = service.precheck_compliance(
            product_name="K87 机械键盘",
            category="3c",
            sales_regions=("US", "EU"),
            features=("wireless",),
            materials=(
                ComplianceMaterial(
                    key="fcc", name="FCC 认证证书", status="provided", source="供应商"
                ),
            ),
            role=CsRole.PLANNER,
            as_of=date(2027, 1, 1),
        )
        assert precheck["kind"] == "compliance_precheck"
        assert precheck["conclusionStatus"] == "insufficient"
        assert "CE 认证" in precheck["missingItems"]

        for role in (CsRole.VIEWER, CsRole.FINANCE):
            with pytest.raises(CsPermissionDenied):
                service.analyze_return_root_cause(
                    style="x",
                    size="M",
                    batch="b",
                    site="US",
                    returned_qty=1,
                    fulfilled_qty=10,
                    reason_labels=(("偏小", 1),),
                    role=role,
                )


def test_draft_model_llm_path_uses_context_single_call_and_masks_pii(
    session_factory: sessionmaker[Session],
) -> None:
    """FR-083：开启本地模型时仅 1 次调用、提示含订单事实/规则/脱敏客户表达，输出过守卫。"""
    model = FakeDraftModel(
        reply="您好，T20 耳机资料未标注防水等级，不能确认游泳适用性，建议暂勿下水。"
    )
    with session_factory() as session:
        service = _service(session, model=model, model_name="qwen2.5-3b-ecommerce-lora-v3")
        result = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？电话 13812345678",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
    assert len(model.calls) == 1
    system_prompt, user_prompt = model.calls[0]
    assert "只依据已提供的订单事实与适用规则" in system_prompt
    assert "T20 蓝牙耳机" in user_prompt
    assert "未标注防水等级" in user_prompt
    assert "138****5678" in user_prompt
    assert "13812345678" not in user_prompt
    assert result["draft"]["mode"] == "llm"
    assert result["draft"]["degraded"] is False
    assert result["draft"]["model"] == "qwen2.5-3b-ecommerce-lora-v3"
    assert result["draft"]["text"].startswith("您好，T20 耳机")
    assert result["commitment"]["passed"] is True
    assert result["citations"][0]["supportStatus"] == "supported"


def test_draft_model_failure_empty_and_overclaim_degrade(
    session_factory: sessionmaker[Session],
) -> None:
    """模型失败/空输出/触发承诺边界 → 降级确定性草稿模板并标 degraded，不重试。"""
    failing = FakeDraftModel(error=RuntimeError("timeout"))
    with session_factory() as session:
        result = _service(session, model=failing, model_name="m").generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
    assert len(failing.calls) == 1
    assert result["draft"]["mode"] == "deterministic"
    assert result["draft"]["degraded"] is True
    assert "降级" in result["draft"]["message"]
    assert result["citations"][0]["supportStatus"] == "supported"

    with session_factory() as session:
        empty = _service(session, model=FakeDraftModel(reply="   "), model_name="m")
        empty_result = empty.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
    assert empty_result["draft"]["mode"] == "deterministic"
    assert empty_result["draft"]["degraded"] is True

    overclaim = FakeDraftModel(reply="您的退款明天一定到账，请放心。")
    with session_factory() as session:
        guarded = _service(session, model=overclaim, model_name="m").generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="退款成功后多久到账？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            region="US",
            category="general",
        )
    assert len(overclaim.calls) == 1
    assert guarded["draft"]["mode"] == "deterministic"
    assert guarded["draft"]["degraded"] is True
    assert "承诺边界" in guarded["draft"]["message"]
    assert "一定到账" not in guarded["draft"]["text"]
    assert guarded["commitment"]["passed"] is True


def test_draft_model_skipped_on_safety_conflict_and_no_hits(
    session_factory: sessionmaker[Session],
) -> None:
    """安全升级、规则冲突、无适用规则时都不调用模型（零调用）。"""
    model = FakeDraftModel(reply="不应被调用")
    with session_factory() as session:
        service = _service(session, model=model, model_name="m")
        safety = service.generate_draft(
            order_no="ORD-2026-0002",
            customer_expression="键盘充电时发热冒烟了",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
        assert safety["escalation"] == "product_safety"
        conflict = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="优惠活动怎么叠加",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            region="",
            category="",
        )
        assert conflict["autoSuggestionBlocked"] is True
        no_rules = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="我想问问颜色有哪些",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            region="US",
            category="3c",
        )
        assert no_rules["escalation"] == "manual_review"
    assert model.calls == []


def test_local_draft_model_adapter_request_and_errors() -> None:
    """HTTP 适配器：POST /generate，解析 text；非 2xx/超时/非法响应/空文本抛 CsModelError。"""
    captured: list[dict[str, object]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:8010/generate"
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"text": "模型草稿"})

    adapter = LocalDraftModelAdapter(
        "http://127.0.0.1:8010/", "qwen-lora", timeout=5, transport=httpx.MockTransport(ok_handler)
    )
    assert adapter.generate(system_prompt="你是客服", user_prompt="T20 问题") == "模型草稿"
    assert captured[0]["system"] == "你是客服"
    assert captured[0]["user"] == "T20 问题"
    assert captured[0]["maxNewTokens"] == 256

    def error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(CsModelError):
        LocalDraftModelAdapter(
            "http://127.0.0.1:8010", "m", transport=httpx.MockTransport(error_handler)
        ).generate(system_prompt="s", user_prompt="u")

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    with pytest.raises(CsModelError):
        LocalDraftModelAdapter(
            "http://127.0.0.1:8010", "m", transport=httpx.MockTransport(timeout_handler)
        ).generate(system_prompt="s", user_prompt="u")

    def empty_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "  "})

    with pytest.raises(CsModelError):
        LocalDraftModelAdapter(
            "http://127.0.0.1:8010", "m", transport=httpx.MockTransport(empty_handler)
        ).generate(system_prompt="s", user_prompt="u")

    def bad_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    with pytest.raises(CsModelError):
        LocalDraftModelAdapter(
            "http://127.0.0.1:8010", "m", transport=httpx.MockTransport(bad_json_handler)
        ).generate(system_prompt="s", user_prompt="u")
