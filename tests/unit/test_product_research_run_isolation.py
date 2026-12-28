"""选品调研运行级预算/计数隔离测试（第 193 轮 O3，全离线不触网）。"""

from __future__ import annotations

import threading
import time

import httpx
import pytest

from contexts.product_research.domain.models import (
    LLMBudgetExceededError,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.llm_adapter import (
    OpenAICompatibleLLMAdapter,
)
from contexts.product_research.infrastructure.okdata_adapter import (
    OkDataHttpClient,
    OkDataResearchAdapter,
)
from contexts.product_research.interface import dependencies as dependencies_module
from contexts.product_research.interface.dependencies import ProductResearchContainer
from shared.infrastructure.config import Settings


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "sqlite:///:memory:",
        "jwt_secret": "unit-test-jwt-secret-0123456789abcdef",
        "llm_base_url": "https://llm.example.local/v1",
        "llm_api_key": "sk-test-secret-key",
        "llm_model": "test-model",
        "llm_max_calls_per_run": 2,
        "okdata_api_key": "okd_test_key",
        "research_okdata_max_calls_per_run": 2,
        "research_data_source": "scraper",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _container(**settings_overrides: object) -> ProductResearchContainer:
    return ProductResearchContainer(
        _settings(**settings_overrides),
        None,  # type: ignore[arg-type]
        amazon=FakeAmazonProductAdapter(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
    )


def _ok_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"role": "assistant", "content": "hello"}}]},
    )


def test_new_run_adapter_isolates_llm_budget_with_fake_transport() -> None:
    """运行级适配器各自拥有独立预算：A 用满不影响 B，跨运行不累计。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok_response()

    base = OpenAICompatibleLLMAdapter(
        "https://llm.example.local/v1",
        "sk-test-secret-key",
        "test-model",
        max_calls=1,
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
    )
    run_a = base.new_run_adapter()
    run_b = base.new_run_adapter()

    assert run_a is not base and run_b is not base
    assert run_a.budget is not run_b.budget
    assert run_a.budget.limit == 1
    assert run_a.budget.used == 0 and run_b.budget.used == 0
    assert base.budget.used == 0

    assert run_a.chat("sys", "user") == "hello"
    with pytest.raises(LLMBudgetExceededError):
        run_a.chat("sys", "user")
    assert run_b.budget.used == 0
    assert run_b.chat("sys", "user") == "hello"
    assert run_a.budget.used == 1
    assert run_b.budget.used == 1
    assert base.budget.used == 0
    assert len(calls) == 2


def test_container_builds_distinct_llm_budget_per_orchestrator() -> None:
    """同一容器连续构建两个运行编排器：LLM 适配器与预算实例相互独立。"""
    container = _container(llm_max_calls_per_run=2)
    try:
        first = container._build_orchestrator("scraper")
        second = container._build_orchestrator("scraper")
        llm_a = first._llm
        llm_b = second._llm
        assert isinstance(llm_a, OpenAICompatibleLLMAdapter)
        assert isinstance(llm_b, OpenAICompatibleLLMAdapter)
        assert llm_a is not llm_b
        assert llm_a.budget is not llm_b.budget
        assert llm_a.budget.limit == 2

        for _ in range(2):
            llm_a.budget.consume()
        with pytest.raises(LLMBudgetExceededError):
            llm_a.budget.consume()
        assert llm_a.budget.used == 2
        assert llm_b.budget.used == 0
        assert llm_b.budget.remaining == 2
        llm_b.budget.consume()
        assert llm_b.budget.used == 1
        assert llm_a.budget.used == 2
    finally:
        base = container._llm
        if base is not None:
            base.close()


def test_container_builds_isolated_okdata_client_per_run() -> None:
    """同一容器连续构建运行编排器：OKData 调用计数按运行隔离且新运行不 reset 其他运行。"""
    container = _container(research_okdata_max_calls_per_run=2)
    try:
        first = container._build_orchestrator("okdata")
        second = container._build_orchestrator("okdata")
        ok_a = first._overseas
        ok_b = second._overseas
        assert isinstance(ok_a, OkDataResearchAdapter)
        assert isinstance(ok_b, OkDataResearchAdapter)
        client_a = ok_a._client
        client_b = ok_b._client
        assert client_a is not client_b
        assert client_a.max_calls == 2

        client_a.calls = 2
        client_a.total_cost = client_a.total_cost + 1
        assert client_b.calls == 0
        assert client_b.total_cost == 0

        third = container._build_orchestrator("okdata")
        client_c = third._overseas._client  # type: ignore[attr-defined]
        assert client_c is not client_a and client_c is not client_b
        assert client_c.calls == 0
        assert client_a.calls == 2
        assert client_b.calls == 0
    finally:
        base = container._llm
        if base is not None:
            base.close()
        base_client = container._okdata_client
        if base_client is not None:
            base_client.close()


def test_okdata_new_run_client_isolates_counters_and_cost() -> None:
    """OkDataHttpClient.new_run_client 共享传输但独立调用计数与费用。"""
    requests: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(1)
        return httpx.Response(200, json={"code": "ok", "data": {"items": []}})

    shared_http = httpx.Client(transport=httpx.MockTransport(handler))
    base = OkDataHttpClient(
        "https://okdata.example.local",
        "okd_test_key",
        client=shared_http,
        max_calls=2,
    )
    run_a = base.new_run_client()
    run_b = base.new_run_client()
    assert run_a is not run_b
    run_a.call("amazon.list.search_suggestions", {"query": "cup"})
    run_a.call("amazon.list.search_suggestions", {"query": "cup"})
    assert run_a.calls == 2
    assert run_b.calls == 0
    assert base.calls == 0
    run_b.call("amazon.list.search_suggestions", {"query": "cup"})
    assert run_b.calls == 1
    assert run_a.calls == 2
    assert len(requests) == 3


def test_resolve_adapters_lazy_init_is_thread_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """并发首次构建运行编排器时，容器级基础适配器只懒初始化一次。"""
    original_cls = dependencies_module.OpenAICompatibleLLMAdapter
    created: list[int] = []
    created_lock = threading.Lock()

    class _SlowLLM(original_cls):
        def __init__(self, *args, **kwargs) -> None:
            time.sleep(0.05)
            with created_lock:
                created.append(1)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(dependencies_module, "OpenAICompatibleLLMAdapter", _SlowLLM)
    container = _container()
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def _build() -> None:
        try:
            barrier.wait(timeout=5)
            container._build_orchestrator("scraper")
        except Exception as exc:  # pragma: no cover - 测试诊断
            errors.append(exc)

    threads = [threading.Thread(target=_build) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert len(created) == 1
    base = container._llm
    if base is not None:
        base.close()
