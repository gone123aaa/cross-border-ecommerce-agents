"""供应链可选 LLM 解释接口测试（第 191 轮，全离线 fake LLM）。"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

from contexts.supply_chain.domain.models import (
    AutonomyLevel,
    Role,
    Run,
    RunStatus,
)
from contexts.supply_chain.infrastructure.repositories import SqlRunRepository
from tests.api.api_support import ApiHarness
from tests.integration.orchestration_support import AS_OF, SKU

BASE = "/api/v1/supply-chain"


class FakeExplainer:
    """记录提示词与调用次数的假解释模型。"""

    def __init__(self, response: str = "", error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls = 0
        self.system_prompts: list[str] = []
        self.user_prompts: list[str] = []

    def explain(self, *, system_prompt: str, user_prompt: str) -> str:
        self.calls += 1
        self.system_prompts.append(system_prompt)
        self.user_prompts.append(user_prompt)
        if self.error is not None:
            raise self.error
        return self.response


def _create_run(
    api: ApiHarness,
    key: str,
    *,
    autonomy: AutonomyLevel | None = None,
) -> Run:
    with api.service() as service:
        return service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key=key,
            role=Role.PLANNER,
            autonomy_level=autonomy,
        )


def _save_running_run(api: ApiHarness, run_id: str = "run-running") -> Run:
    with api.session_factory() as session:
        return SqlRunRepository(session).save(
            Run(
                run_id=run_id,
                sku=SKU,
                as_of=date(2026, 3, 31),
                idempotency_key=f"{run_id}-key",
                status=RunStatus.RUNNING,
                explanation=f"SKU {SKU} 运行进行中。",
                created_by="planner",
            )
        )


def _explain(api: ApiHarness, run_id: str, headers: dict[str, str]):
    return api.client.post(f"{BASE}/runs/{run_id}/explanation", headers=headers)


def test_disabled_returns_409_and_detail_exposes_null_flags(tmp_path) -> None:
    """开关默认关闭：详情含 llmExplanation=null 与 enabled=false，生成解释返回 409。"""
    api = ApiHarness(tmp_path)
    try:
        run = _create_run(api, "explain-disabled")
        headers = api.login_headers("planner")
        detail = api.client.get(f"{BASE}/runs/{run.run_id}", headers=headers)
        assert detail.status_code == 200, detail.text
        data = detail.json()["data"]
        assert data["llmExplanation"] is None
        assert data["llmExplanationEnabled"] is False

        resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 409, resp.text
        payload = resp.json()
        assert payload["code"] == 40900
        assert "未启用" in payload["message"]
        assert "LLM" in payload["message"]
    finally:
        api.close()


def test_enabled_generates_guards_persists_and_deduplicates(tmp_path) -> None:
    """终态+开启：生成解释经守卫替换无证据表述，数字来自输入，二次调用不重复调用 LLM。"""
    fake = FakeExplainer(
        "SKU TEE-RD-S 建议补货 72 件，货值 2808 CNY，审批路由 auto；"
        "该结论已证实且导致浪费。"
    )
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
        llm_model="gpt-test-model",
    )
    try:
        run = _create_run(api, "explain-ok")
        headers = api.login_headers("planner")
        before = api.client.get(f"{BASE}/runs/{run.run_id}", headers=headers).json()["data"]
        assert before["llmExplanation"] is None
        assert before["llmExplanationEnabled"] is True

        resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["runId"] == run.run_id
        assert data["mode"] == "llm"
        assert data["guarded"] is True
        assert "【待验证假设】" in data["text"]
        assert "已证实" not in data["text"]
        assert "72" in data["text"]
        assert "2808" in data["text"]
        assert "auto" in data["text"]
        assert "已证实" in data["replacedClaims"]
        # 第 203 轮用户批准语义变更：裸常用词「导致/浪费」不再替换、不进入 replacedClaims
        assert "导致" in data["text"]
        assert "导致" not in data["replacedClaims"]
        assert data["degraded"] is False
        assert data["model"] == "gpt-test-model"
        assert data["savedAt"]
        assert data["requestedBy"] == "planner"
        assert fake.calls == 1

        system_prompt = fake.system_prompts[0]
        assert "只解释" in system_prompt
        assert "不得修改" in system_prompt
        assert "数字" in system_prompt
        user_prompt = fake.user_prompts[0]
        assert SKU in user_prompt
        assert "72" in user_prompt
        assert "2808" in user_prompt
        assert "auto" in user_prompt

        again = _explain(api, run.run_id, headers)
        assert again.status_code == 200, again.text
        assert again.json()["data"] == data
        assert fake.calls == 1

        detail = api.client.get(f"{BASE}/runs/{run.run_id}", headers=headers).json()["data"]
        assert detail["llmExplanationEnabled"] is True
        saved = detail["llmExplanation"]
        assert saved is not None
        assert saved["mode"] == "llm"
        assert saved["text"] == data["text"]
        assert saved["guarded"] is True
        assert saved["savedAt"] == data["savedAt"]
    finally:
        api.close()


def test_llm_failure_degrades_and_retries_on_next_call(tmp_path) -> None:
    """LLM 抛异常降级确定性并落库；降级结果不去重，二次调用重试并覆盖新降级结果。"""
    fake = FakeExplainer(error=RuntimeError("model timeout"))
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        run = _create_run(api, "explain-fail")
        headers = api.login_headers("planner")
        detail_before = api.client.get(
            f"{BASE}/runs/{run.run_id}", headers=headers
        ).json()["data"]

        resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["mode"] == "deterministic"
        assert data["degraded"] is True
        assert data["text"] == detail_before["explanation"]
        assert "降级" in data["message"]
        assert "RuntimeError" in data["message"]
        assert fake.calls == 1

        again = _explain(api, run.run_id, headers)
        assert again.status_code == 200, again.text
        again_data = again.json()["data"]
        assert again_data["mode"] == "deterministic"
        assert again_data["degraded"] is True
        assert again_data["text"] == data["text"]
        assert again_data["savedAt"] != data["savedAt"]
        assert fake.calls == 2

        detail = api.client.get(f"{BASE}/runs/{run.run_id}", headers=headers).json()["data"]
        assert detail["llmExplanation"]["mode"] == "deterministic"
        assert detail["llmExplanation"]["degraded"] is True
        assert detail["llmExplanation"]["savedAt"] == again_data["savedAt"]
    finally:
        api.close()


def test_degraded_result_retry_success_overwrites_to_llm_and_deduplicates(
    tmp_path,
) -> None:
    """先降级确定性，后续重试 LLM 成功则覆盖为 mode=llm；此后同运行不再调用模型。"""
    fake = FakeExplainer(
        error=RuntimeError("model timeout"),
        response="SKU TEE-RD-S 建议补货 72 件，货值 2808 CNY，审批路由 auto。",
    )
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        run = _create_run(api, "explain-retry")
        headers = api.login_headers("planner")

        degraded = _explain(api, run.run_id, headers)
        assert degraded.status_code == 200, degraded.text
        assert degraded.json()["data"]["mode"] == "deterministic"
        assert fake.calls == 1

        # 模拟模型恢复：第二次调用重试成功并覆盖落库
        fake.error = None
        recovered = _explain(api, run.run_id, headers)
        assert recovered.status_code == 200, recovered.text
        recovered_data = recovered.json()["data"]
        assert recovered_data["mode"] == "llm"
        assert recovered_data["degraded"] is False
        assert "72" in recovered_data["text"]
        assert fake.calls == 2

        # 已有 LLM 解释后第三次调用直接返回已存结果，不再调用模型
        cached = _explain(api, run.run_id, headers)
        assert cached.status_code == 200, cached.text
        assert cached.json()["data"]["mode"] == "llm"
        assert cached.json()["data"]["text"] == recovered_data["text"]
        assert cached.json()["data"]["savedAt"] == recovered_data["savedAt"]
        assert fake.calls == 2

        detail = api.client.get(f"{BASE}/runs/{run.run_id}", headers=headers).json()["data"]
        saved = detail["llmExplanation"]
        assert saved["mode"] == "llm"
        assert saved["degraded"] is False
        assert saved["savedAt"] == recovered_data["savedAt"]
    finally:
        api.close()


def test_non_terminal_runs_return_409_without_llm_call(tmp_path) -> None:
    """running 与 pending_approval 运行不可生成解释，返回 409 且不调用 LLM。"""
    fake = FakeExplainer("不应被调用")
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        headers = api.login_headers("planner")
        pending = _create_run(
            api, "explain-pending", autonomy=AutonomyLevel.SEMI_AUTO
        )
        assert pending.status is RunStatus.PENDING_APPROVAL
        running = _save_running_run(api)

        for run in (pending, running):
            resp = _explain(api, run.run_id, headers)
            assert resp.status_code == 409, (run.status, resp.text)
            payload = resp.json()
            assert payload["code"] == 40900
            assert "终态" in payload["message"]
        assert fake.calls == 0
    finally:
        api.close()


def test_rbac_and_missing_run_for_explanation(tmp_path) -> None:
    """viewer/finance 返回 403 且不调用 LLM；运行不存在返回 404；buyer 可生成。"""
    fake = FakeExplainer("SKU TEE-RD-S 建议补货 72 件，货值 2808 CNY，审批路由 auto。")
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        run = _create_run(api, "explain-rbac")
        viewer = api.login_headers("viewer")
        finance = api.login_headers("finance")
        planner = api.login_headers("planner")
        buyer = api.login_headers("buyer")

        for headers in (viewer, finance):
            resp = _explain(api, run.run_id, headers)
            assert resp.status_code == 403, resp.text
            assert resp.json()["code"] == 40300
        assert fake.calls == 0

        missing = _explain(api, "run-missing", planner)
        assert missing.status_code == 404, missing.text
        assert missing.json()["code"] == 40400

        allowed = _explain(api, run.run_id, buyer)
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["data"]["mode"] == "llm"
        assert allowed.json()["data"]["requestedBy"] == "buyer"
        assert fake.calls == 1
    finally:
        api.close()


def test_llm_failure_logs_warning_with_run_id_and_without_sensitive_data(
    tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    """LLM 异常降级产生 warning 日志：含 run_id 与异常类型，不含凭据/响应正文。"""
    fake = FakeExplainer(
        error=RuntimeError("secret-token-abc response-body-secret")
    )
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        run = _create_run(api, "explain-log")
        headers = api.login_headers("planner")
        with caplog.at_level(logging.WARNING):
            resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["degraded"] is True

        warnings = [
            record for record in caplog.records if record.levelno == logging.WARNING
        ]
        assert warnings
        text = "\n".join(record.getMessage() for record in warnings)
        assert run.run_id in text
        assert "RuntimeError" in text
        assert "secret-token-abc" not in caplog.text
        assert "response-body-secret" not in caplog.text
    finally:
        api.close()


def test_concurrent_explanation_same_run_calls_llm_once(tmp_path) -> None:
    """双线程并发 POST 同一运行解释：仅调用一次 LLM，后到请求返回已存解释。"""

    class _BlockingExplainer(FakeExplainer):
        def __init__(self, response: str) -> None:
            super().__init__(response=response)
            self.started = threading.Event()
            self.release = threading.Event()

        def explain(self, *, system_prompt: str, user_prompt: str) -> str:
            self.calls += 1
            self.started.set()
            if not self.release.wait(timeout=5):
                raise RuntimeError("test release timeout")
            return self.response

    fake = _BlockingExplainer(
        "SKU TEE-RD-S 建议补货 72 件，货值 2808 CNY，审批路由 auto。"
    )
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    results: list[tuple[int, dict]] = []

    def _call() -> None:
        client = TestClient(api.app)
        try:
            resp = client.post(
                f"{BASE}/runs/{explain_run_id}/explanation", headers=headers
            )
            results.append((resp.status_code, resp.json().get("data") or {}))
        finally:
            client.close()

    try:
        run = _create_run(api, "explain-concurrent")
        explain_run_id = run.run_id
        headers = api.auth_headers("planner")

        first = threading.Thread(target=_call, daemon=True)
        first.start()
        try:
            assert fake.started.wait(timeout=5), "首个请求未进入解释模型"
            second = threading.Thread(target=_call, daemon=True)
            second.start()
            time.sleep(0.3)
            fake.release.set()
            first.join(timeout=10)
            second.join(timeout=10)
            assert not first.is_alive() and not second.is_alive()
        finally:
            fake.release.set()

        assert fake.calls == 1
        assert len(results) == 2
        assert all(status == 200 for status, _ in results)
        assert {data["mode"] for _, data in results} == {"llm"}
        assert len({data["savedAt"] for _, data in results}) == 1

        detail = api.client.get(
            f"{BASE}/runs/{run.run_id}", headers=headers
        ).json()["data"]
        assert detail["llmExplanation"]["mode"] == "llm"
    finally:
        api.close()


def test_concurrent_explanation_different_runs_do_not_block_each_other(
    tmp_path,
) -> None:
    """不同运行的解释并发互不阻塞（per-run 锁而非全局锁）。"""

    class _FirstBlockingExplainer(FakeExplainer):
        def __init__(self, response: str) -> None:
            super().__init__(response=response)
            self.started = threading.Event()
            self.release = threading.Event()
            self.guard = threading.Lock()

        def explain(self, *, system_prompt: str, user_prompt: str) -> str:
            with self.guard:
                self.calls += 1
                index = self.calls
            if index == 1:
                self.started.set()
                if not self.release.wait(timeout=5):
                    raise RuntimeError("test release timeout")
            return self.response

    fake = _FirstBlockingExplainer(
        "SKU TEE-RD-S 建议补货 72 件，货值 2808 CNY，审批路由 auto。"
    )
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    statuses: list[int] = []

    def _call(run_id: str) -> None:
        client = TestClient(api.app)
        try:
            resp = client.post(
                f"{BASE}/runs/{run_id}/explanation", headers=headers
            )
            statuses.append(resp.status_code)
        finally:
            client.close()

    try:
        run_a = _create_run(api, "explain-diff-a")
        run_b = _create_run(api, "explain-diff-b")
        headers = api.auth_headers("planner")

        thread_a = threading.Thread(target=_call, args=(run_a.run_id,), daemon=True)
        thread_a.start()
        try:
            assert fake.started.wait(timeout=5), "第一个运行未进入解释模型"
            thread_b = threading.Thread(
                target=_call, args=(run_b.run_id,), daemon=True
            )
            thread_b.start()
            thread_b.join(timeout=5)
            assert not thread_b.is_alive(), "不同运行被阻塞"
        finally:
            fake.release.set()
        thread_a.join(timeout=10)
        assert not thread_a.is_alive()

        assert fake.calls == 2
        assert statuses == [200, 200]
    finally:
        api.close()


class SequencedExplainer(FakeExplainer):
    """按调用次序返回预设响应/异常的供应链假解释器（第 205 轮 N3 用例）。"""

    def __init__(self, responses: list) -> None:
        super().__init__(response=str(responses[0]))
        self.responses = list(responses)

    def explain(self, *, system_prompt: str, user_prompt: str) -> str:
        self.calls += 1
        self.system_prompts.append(system_prompt)
        self.user_prompts.append(user_prompt)
        item = self.responses[min(self.calls - 1, len(self.responses) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


def test_n3_supply_explanation_number_check_retries_once_then_llm(tmp_path, caplog) -> None:
    """第 205 轮 N3：含不可溯源数字重生成一次，第二次通过 mode=llm，日志无正文。"""
    good = "SKU TEE-RD-S 建议补货 72 件，货值 2808 CNY，审批路由 auto。"
    bad = "金额应为 99.99 元。"
    fake = SequencedExplainer([bad, good])
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        run = _create_run(api, "n3-s1")
        headers = api.login_headers("planner")
        with caplog.at_level(logging.WARNING):
            resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["mode"] == "llm"
        assert data["text"] == good
        assert fake.calls == 2
        warnings = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
        assert any(
            run.run_id in message
            and "1 个不可溯源数字" in message
            and "第 1 次" in message
            for message in warnings
        )
        assert all("99.99" not in message for message in warnings)
    finally:
        api.close()


def test_n3_supply_explanation_number_fail_twice_degrades_no_third_call(tmp_path) -> None:
    """第 205 轮 N3：两次均不可溯源 → 降级 deterministic，无第三次调用。"""
    bad = "金额应为 99.99 元。"
    fake = SequencedExplainer([bad, bad])
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
    )
    try:
        run = _create_run(api, "n3-s2")
        headers = api.login_headers("planner")
        resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["mode"] == "deterministic"
        assert data["degraded"] is True
        assert "不可溯源数字" in data["message"]
        assert fake.calls == 2
    finally:
        api.close()


def test_n3_supply_explanation_budget_exhausted_skips_retry(tmp_path) -> None:
    """第 205 轮 N3：运行级预算仅 1 次 → 不重生成直接降级。"""
    bad = "金额应为 99.99 元。"
    fake = SequencedExplainer([bad])
    api = ApiHarness(
        tmp_path,
        supply_chain_explainer=fake,
        supply_chain_llm_explanation_enabled=True,
        llm_max_calls_per_run=1,
    )
    try:
        run = _create_run(api, "n3-s3")
        headers = api.login_headers("planner")
        resp = _explain(api, run.run_id, headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["mode"] == "deterministic"
        assert "不可溯源数字" in data["message"]
        assert fake.calls == 1
    finally:
        api.close()
