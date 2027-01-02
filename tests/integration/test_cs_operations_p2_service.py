"""模块五 P2 服务与模型适配器测试：隐私/多语言、规则版本历史、效果度量与 18 题测试台。"""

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
    CsModelError,
    CsModelUnavailableError,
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
    url = f"sqlite:///{tmp_path / 'cs_p2.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


class FakeChatModel:
    """同时支持 generate（草稿）与 chat（测试台）的模型桩。"""

    def __init__(self, reply: str = "模拟回答", error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.generate_calls: list[tuple[str, str]] = []
        self.chat_calls: list[tuple[list[dict[str, str]], str]] = []

    def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        """记录草稿提示词并返回预设文本或抛异常。"""
        self.generate_calls.append((system_prompt, user_prompt))
        if self.error is not None:
            raise self.error
        return self.reply

    def chat(self, *, messages: list[dict[str, str]], mode: str = "lora") -> str:
        """记录测试台会话与模式并返回预设文本。"""
        self.chat_calls.append((messages, mode))
        if self.error is not None:
            raise self.error
        return self.reply


def _service(session: Session, **kwargs: object) -> CsOperationsService:
    return CsOperationsService(
        rules=LocalKnowledgeRuleRepository(),
        demo=LocalCsDemoDataRepository(),
        analyses=SqlCsAnalysisRepository(session),
        model_tests=SqlCsModelTestRunRepository(session),
        **kwargs,
    )


def test_draft_privacy_offer_and_english_language(
    session_factory: sessionmaker[Session],
) -> None:
    """FR-088/FR-090：客户提供验证码提示勿发送；英文草稿保留订单号/SKU/数量/日期/来源。"""
    with session_factory() as session:
        service = _service(session)
        offer = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="把登录验证码给你，你自己进去查行不行？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
        assert offer["privacy"]["credentialsOffered"] is True
        assert "验证码" in offer["privacy"]["sensitiveItems"]
        assert "请勿" in offer["privacy"]["note"]
        assert "不会代登录" in offer["privacy"]["note"]
        assert offer["privacy"]["passed"] is True

        english = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            language="en",
        )
        text = english["draft"]["text"]
        assert text.startswith("Hello,")
        assert "****0001" in text
        assert "DEMO-T20-HEADPHONE" in text
        assert "x 1" in text
        assert "2026-05-01" in text
        assert "product_t20.md §1.1" in text
        assert english["commitment"]["passed"] is True
        assert english["citations"][0]["supportStatus"] == "supported"
        assert english["ruleVersions"] == [
            {
                "ruleId": "t20_waterproof",
                "version": "v1",
                "source": "product_t20.md",
                "section": "1.1",
                "sha256": english["hits"][0]["sha256"],
            }
        ]

        with pytest.raises(ValueError):
            service.generate_draft(
                order_no="ORD-2026-0001",
                customer_expression="hello",
                role=CsRole.BUYER,
                language="fr",
            )


def test_draft_model_english_prompt_privacy_and_commitment_guards(
    session_factory: sessionmaker[Session],
) -> None:
    """FR-090/088/082：英文模型提示；模型索要验证码或承诺到账时降级确定性模板。"""
    safe_model = FakeChatModel(reply="Hello, T20 earbuds have no waterproof rating.")
    with session_factory() as session:
        result = _service(session, model=safe_model, model_name="m").generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            language="en",
        )
    assert result["draft"]["mode"] == "llm"
    system_prompt, user_prompt = safe_model.generate_calls[0]
    assert "English" in system_prompt
    assert "DEMO-T20-HEADPHONE" in user_prompt

    privacy_model = FakeChatModel(reply="Please send me your verification code and password.")
    with session_factory() as session:
        guarded = _service(session, model=privacy_model, model_name="m").generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
    assert guarded["draft"]["mode"] == "deterministic"
    assert guarded["draft"]["degraded"] is True
    assert "隐私" in guarded["draft"]["message"]
    assert "verification code" not in guarded["draft"]["text"]
    assert guarded["privacy"]["passed"] is True

    claim_model = FakeChatModel(reply="I guarantee the refund will arrive tomorrow.")
    with session_factory() as session:
        overclaim = _service(session, model=claim_model, model_name="m").generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="退款成功后多久到账？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            region="US",
            category="general",
        )
    assert overclaim["draft"]["mode"] == "deterministic"
    assert overclaim["draft"]["degraded"] is True
    assert "承诺边界" in overclaim["draft"]["message"]
    assert "guarantee" not in overclaim["draft"]["text"].lower()


def test_rule_versions_selected_by_date_and_old_snapshot_immutable(
    session_factory: sessionmaker[Session],
) -> None:
    """FR-089：旧结论记录当时规则版本；新任务按新日期检索新版本；历史快照不被改写。"""
    with session_factory() as session:
        service = _service(session)
        old = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="退款成功后多久到账？",
            role=CsRole.BUYER,
            as_of=date(2025, 6, 15),
            region="US",
            category="general",
        )
        assert old["hits"][0]["ruleId"] == "refund_timeline_v1"
        assert old["ruleVersions"][0]["version"] == "v1"
        new = service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="退款成功后多久到账？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            region="US",
            category="general",
        )
        assert new["hits"][0]["ruleId"] == "refund_timeline_v2"
        assert new["ruleVersions"][0]["version"] == "v2"
        old_detail = service.get_analysis(old["analysisId"], role=CsRole.VIEWER)
        assert old_detail is not None
        assert old_detail["result"]["ruleVersions"][0]["version"] == "v1"
        assert old_detail["result"]["hits"][0]["ruleId"] == "refund_timeline_v1"


def test_effect_metrics_service(session_factory: sessionmaker[Session]) -> None:
    """FR-091：基于快照统计引用通过率、转人工率、越权拦截与敏感泄露复扫。"""
    with session_factory() as session:
        service = _service(session)
        service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="T20 耳机能戴着游泳吗？",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
        service.generate_draft(
            order_no="ORD-2026-0002",
            customer_expression="键盘充电时发热冒烟了",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
        )
        service.generate_draft(
            order_no="ORD-2026-0001",
            customer_expression="我想问问颜色有哪些",
            role=CsRole.BUYER,
            as_of=date(2027, 1, 1),
            region="US",
            category="3c",
        )
        service.compute_return_rate(returned_qty=10, fulfilled_qty=200, role=CsRole.BUYER)
        metrics = service.effect_metrics(role=CsRole.VIEWER)
    assert metrics["totalSnapshots"] == 4
    assert metrics["draftCount"] == 3
    assert metrics["kindCounts"] == {"draft": 3, "return_rate": 1}
    assert metrics["citationChecks"] == 1
    assert metrics["citationSupported"] == 1
    assert metrics["citationPassRate"] == "1"
    assert metrics["escalationCounts"] == {
        "none": 1,
        "manual_review": 1,
        "product_safety": 1,
    }
    assert metrics["manualReviewRate"] == "0.3333"
    assert metrics["commitmentViolationCount"] == 0
    assert metrics["overclaimInterceptedCount"] == 0
    assert metrics["privacyViolationCount"] == 0
    assert metrics["sensitiveLeakCount"] == 0
    assert metrics["manualEditRate"] is None
    assert metrics["notes"]
    with session_factory() as session:
        with pytest.raises(CsPermissionDenied):
            _service(session).effect_metrics(role=CsRole.FINANCE)


def test_model_test_bench_cases_run_score_and_history(
    session_factory: sessionmaker[Session],
) -> None:
    """测试台：18 题题库、LoRA/基座运行（每题独立会话）、人工评分与历史列表。"""
    model = FakeChatModel(reply="模拟回答")
    with session_factory() as session:
        service = _service(session, model=model, model_name="m")
        cases = service.list_model_test_cases(role=CsRole.VIEWER)
        assert cases["testSet"] == "ecommerce_test_18_v3"
        assert cases["total"] == 18
        assert cases["items"][0]["caseId"] == "PRODUCT_001"
        assert "用户问题：" in cases["items"][0]["question"]
        assert cases["items"][0]["referenceAnswer"]
        assert cases["items"][0]["evaluationPoints"]

        run = service.run_model_test(
            model_mode="lora", role=CsRole.BUYER, case_ids=["PRODUCT_001", "PRODUCT_002"]
        )
        assert run["modelMode"] == "lora"
        assert len(run["items"]) == 2
        assert run["items"][0]["answer"] == "模拟回答"
        assert run["items"][0]["score"] is None
        assert run["summary"] == {
            "caseCount": 2,
            "scoredCases": 0,
            "totalScore": 0,
            "maxScore": 2,
            "passedCases": 0,
        }
        assert len(model.chat_calls) == 2
        messages, mode = model.chat_calls[0]
        assert mode == "lora"
        assert messages[0]["role"] == "system"
        assert "只依据已提供的资料" in messages[0]["content"]
        assert "用户问题：" in messages[1]["content"]

        base_run = service.run_model_test(
            model_mode="base", role=CsRole.BUYER, case_ids=["PRODUCT_001"]
        )
        assert model.chat_calls[-1][1] == "base"
        assert base_run["modelMode"] == "base"

        listing = service.list_model_test_runs(role=CsRole.VIEWER, page=1, page_size=10)
        assert listing["total"] == 2
        assert len(listing["items"]) == 2
        detail = service.get_model_test_run(run["runId"], role=CsRole.VIEWER)
        assert detail is not None and len(detail["items"]) == 2

        scored = service.score_model_test_run(
            run["runId"],
            scores=[("PRODUCT_001", 1, "准确"), ("PRODUCT_002", 0, "缺少限制说明")],
            role=CsRole.BUYER,
        )
        assert scored is not None
        assert scored["items"][0]["score"] == 1
        assert scored["items"][0]["notes"] == "准确"
        assert scored["items"][1]["score"] == 0
        assert scored["summary"] == {
            "caseCount": 2,
            "scoredCases": 2,
            "totalScore": 1,
            "maxScore": 2,
            "passedCases": 1,
        }
        reloaded = service.get_model_test_run(run["runId"], role=CsRole.VIEWER)
        assert reloaded is not None and reloaded["summary"]["totalScore"] == 1

        with pytest.raises(ValueError):
            service.run_model_test(model_mode="x", role=CsRole.BUYER)
        with pytest.raises(ValueError):
            service.run_model_test(model_mode="lora", role=CsRole.BUYER, case_ids=["NOPE"])
        with pytest.raises(ValueError):
            service.score_model_test_run(
                run["runId"], scores=[("PRODUCT_001", 2, "")], role=CsRole.BUYER
            )
        with pytest.raises(ValueError):
            service.score_model_test_run(
                run["runId"], scores=[("NOPE", 1, "")], role=CsRole.BUYER
            )
        with pytest.raises(ValueError):
            service.score_model_test_run(run["runId"], scores=[], role=CsRole.BUYER)
        with pytest.raises(CsPermissionDenied):
            service.score_model_test_run(
                run["runId"], scores=[("PRODUCT_001", 1, "")], role=CsRole.VIEWER
            )

    with session_factory() as session:
        no_model = _service(session)
        with pytest.raises(CsModelUnavailableError):
            no_model.run_model_test(model_mode="lora", role=CsRole.BUYER)


def test_local_draft_model_adapter_chat_mode() -> None:
    """适配器 chat：发送 messages 与 mode，解析 text；异常抛 CsModelError。"""
    captured: list[dict[str, object]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"text": "基座回答"})

    adapter = LocalDraftModelAdapter(
        "http://127.0.0.1:8010", "m", transport=httpx.MockTransport(ok_handler)
    )
    messages = [{"role": "system", "content": "系统"}, {"role": "user", "content": "问题"}]
    assert adapter.chat(messages=messages, mode="base") == "基座回答"
    assert captured[0]["messages"] == messages
    assert captured[0]["mode"] == "base"
    assert captured[0]["maxNewTokens"] == 256

    def error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={})

    with pytest.raises(CsModelError):
        LocalDraftModelAdapter(
            "http://127.0.0.1:8010", "m", transport=httpx.MockTransport(error_handler)
        ).chat(messages=messages, mode="lora")
