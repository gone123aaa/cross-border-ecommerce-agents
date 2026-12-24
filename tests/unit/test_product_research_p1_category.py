"""选品调研类目穿透步骤单元测试（离线）。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from contexts.product_research.application.steps import run_category_step
from contexts.product_research.domain.models import (
    CategoryNode,
    CategoryTreeResult,
    Confidence,
    DataSource,
    DomainError,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    StepStatus,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeCategoryAdapter,
)

NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)

TREE = (
    CategoryNode(
        name="Pet Supplies",
        node_id="pet-supplies",
        level=1,
        bsr_benchmark=1000,
        market_size_estimate="大（估计月销量 5 万+）",
        children=(
            CategoryNode(
                name="Dog Fountains",
                node_id="2975445011",
                level=2,
                bsr_benchmark=5000,
                market_size_estimate="中（估计月销量 1 万–5 万）",
            ),
            CategoryNode(
                name="Cat Fountains",
                node_id="2975446011",
                level=2,
                bsr_benchmark=5000,
                market_size_estimate="中（估计月销量 1 万–5 万）",
            ),
        ),
    ),
    CategoryNode(
        name="Kitchen & Dining",
        node_id="kitchen",
        level=1,
        bsr_benchmark=1000,
        market_size_estimate="大（估计月销量 5 万+）",
    ),
)

ROOT_TREE = (
    CategoryNode(
        name="Pet Supplies",
        node_id="pet-supplies",
        level=1,
        bsr_benchmark=1000,
        market_size_estimate="大（估计月销量 5 万+）",
    ),
    CategoryNode(
        name="Kitchen & Dining",
        node_id="kitchen",
        level=1,
        bsr_benchmark=1000,
        market_size_estimate="大（估计月销量 5 万+）",
    ),
)


def _intent(params: dict | None = None, keyword: str = "water fountain") -> IntentResult:
    """直接构造意图结果，便于测试参数校验。"""
    return IntentResult(
        query=f"{keyword} 类目分析",
        intent=Intent.CATEGORY,
        keyword=keyword,
        marketplace=Marketplace.US,
        additional_params=params or {},
    )


def _result(
    tree: tuple[CategoryNode, ...] = TREE,
    *,
    category_name: str = "Pet Supplies",
    depth: int = 2,
    **overrides: object,
) -> CategoryTreeResult:
    """构造预置类目树结果。"""
    base: dict[str, object] = {
        "category_name": category_name,
        "marketplace": Marketplace.US,
        "depth": depth,
        "tree": tree,
        "source": DataSource.LIVE,
        "source_name": "Amazon Best Sellers 类目页（amazon.com）",
        "fetched_at": NOW,
        "confidence": Confidence.MEDIUM,
        "available": True,
        "message": "仅基于 Amazon Best Sellers 类目页匹配类目「Pet Supplies」",
    }
    base.update(overrides)
    return CategoryTreeResult(**base)  # type: ignore[arg-type]


def test_category_step_returns_nested_tree_and_estimates() -> None:
    """实时类目树：输出嵌套节点、层级、BSR/规模估计与来源信息。"""
    adapter = FakeCategoryAdapter(category_tree=_result())

    output = run_category_step(adapter, _intent({"category_name": "Pet Supplies"}))

    assert output.step is PipelineStep.CATEGORY
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.LIVE
    assert output.confidence is Confidence.MEDIUM
    assert output.llm_calls == 0
    assert adapter.calls == [("Pet Supplies", Marketplace.US, 2)]

    data = output.data
    assert data["keyword"] == "water fountain"
    assert data["marketplace"] == "US"
    assert data["category_name"] == "Pet Supplies"
    assert data["depth"] == 2
    assert data["node_count"] == 4
    assert data["source"] == "live"
    assert data["confidence"] == "medium"
    assert data["source_name"] == "Amazon Best Sellers 类目页（amazon.com）"
    assert data["fetched_at"] == NOW.isoformat()
    assert data["available"] is True
    assert "Pet Supplies" in data["message"]

    tree = data["category_tree"]
    assert len(tree) == 2
    root = tree[0]
    assert root == {
        "name": "Pet Supplies",
        "node_id": "pet-supplies",
        "level": 1,
        "bsr_benchmark": 1000,
        "market_size_estimate": "大（估计月销量 5 万+）",
        "children": [
            {
                "name": "Dog Fountains",
                "node_id": "2975445011",
                "level": 2,
                "bsr_benchmark": 5000,
                "market_size_estimate": "中（估计月销量 1 万–5 万）",
                "children": [],
            },
            {
                "name": "Cat Fountains",
                "node_id": "2975446011",
                "level": 2,
                "bsr_benchmark": 5000,
                "market_size_estimate": "中（估计月销量 1 万–5 万）",
                "children": [],
            },
        ],
    }
    assert tree[1] == {
        "name": "Kitchen & Dining",
        "node_id": "kitchen",
        "level": 1,
        "bsr_benchmark": 1000,
        "market_size_estimate": "大（估计月销量 5 万+）",
        "children": [],
    }


def test_category_step_defaults_to_root_tree_when_category_missing() -> None:
    """未指定类目节点时向适配器传空名称，返回根类目树。"""
    adapter = FakeCategoryAdapter(
        category_tree=_result(
            ROOT_TREE,
            category_name="",
            depth=2,
            confidence=Confidence.MEDIUM,
            message="仅基于 Amazon Best Sellers 类目页返回根类目树",
        )
    )

    output = run_category_step(adapter, _intent())

    assert adapter.calls == [("", Marketplace.US, 2)]
    assert output.data["category_name"] == ""
    assert output.data["depth"] == 2
    assert output.data["node_count"] == 2
    assert [node["name"] for node in output.data["category_tree"]] == [
        "Pet Supplies",
        "Kitchen & Dining",
    ]


def test_category_step_treats_none_and_blank_name_as_empty() -> None:
    """category_name 为 None 或空白时归一化为空名称。"""
    adapter = FakeCategoryAdapter(
        category_tree=_result(ROOT_TREE, category_name="", depth=2)
    )

    assert run_category_step(adapter, _intent({"category_name": None})).data[
        "category_name"
    ] == ""
    assert run_category_step(adapter, _intent({"category_name": "   "})).data[
        "category_name"
    ] == ""
    assert adapter.calls == [
        ("", Marketplace.US, 2),
        ("", Marketplace.US, 2),
    ]


def test_category_step_normalizes_name_and_accepts_numeric_depth() -> None:
    """类目名称合并空白；depth 支持数字字符串并转为整数。"""
    adapter = FakeCategoryAdapter(category_tree=_result(depth=3))

    output = run_category_step(
        adapter,
        _intent({"category_name": "  Pet   Supplies ", "depth": "3"}),
    )

    assert adapter.calls == [("Pet Supplies", Marketplace.US, 3)]
    assert output.data["category_name"] == "Pet Supplies"
    assert output.data["depth"] == 3


def test_category_step_uses_result_depth_when_positive() -> None:
    """结果携带正数 depth 时以结果为准，便于适配器反映实际下钻层数。"""
    adapter = FakeCategoryAdapter(
        category_tree=_result(ROOT_TREE, category_name="", depth=1)
    )

    output = run_category_step(adapter, _intent({"depth": 4}))

    assert output.data["depth"] == 1


def test_category_step_empty_message_falls_back_to_summary() -> None:
    """结果 message 为空时生成含节点数与估计说明的摘要。"""
    adapter = FakeCategoryAdapter(category_tree=_result(message=""))

    output = run_category_step(adapter, _intent({"category_name": "Pet Supplies"}))

    message = output.message
    assert "4 个节点" in message
    assert "估计值" in message
    assert output.data["message"] == message


def test_category_step_fake_default_returns_empty_fallback_low() -> None:
    """默认 Fake 不可用时返回空树与 fallback/Low 并保留兜底说明。"""
    adapter = FakeCategoryAdapter()

    output = run_category_step(adapter, _intent({"category_name": "Pet Supplies"}))

    assert adapter.calls == [("Pet Supplies", Marketplace.US, 2)]
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["available"] is False
    assert output.data["category_tree"] == []
    assert output.data["node_count"] == 0
    assert output.data["source"] == "fallback"
    assert output.data["confidence"] == "low"
    assert output.data["category_name"] == "Pet Supplies"
    assert output.data["depth"] == 2
    assert "兜底" in output.message


def test_category_step_available_but_empty_tree_is_low_fallback() -> None:
    """适配器标记可用但树为空时仍降级为空结构并保留原因。"""
    adapter = FakeCategoryAdapter(
        category_tree=_result(
            (),
            category_name="Unknown",
            available=True,
            message="未匹配到类目节点：Unknown",
        )
    )

    output = run_category_step(adapter, _intent({"category_name": "Unknown"}))

    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["available"] is False
    assert output.data["category_tree"] == []
    assert output.data["node_count"] == 0
    assert output.message == "未匹配到类目节点：Unknown"


def test_category_step_empty_tree_without_reason_uses_generic_message() -> None:
    """无原因说明时使用通用不可获取文案。"""
    adapter = FakeCategoryAdapter(
        category_tree=_result((), category_name="", available=False, message="")
    )

    output = run_category_step(adapter, _intent())

    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.message == "类目数据不可获取"


def test_category_step_fallback_preserves_result_name_and_depth() -> None:
    """降级输出保留结果中的类目名与正数深度。"""
    adapter = FakeCategoryAdapter(
        category_tree=_result(
            (),
            category_name="Pet Supplies",
            depth=3,
            available=False,
            source_name="Amazon Best Sellers 类目页（amazon.com）",
            message="获取失败",
        )
    )

    output = run_category_step(adapter, _intent({"category_name": "Pet"}))

    assert output.data["category_name"] == "Pet Supplies"
    assert output.data["depth"] == 3
    assert output.data["source_name"] == "Amazon Best Sellers 类目页（amazon.com）"
    assert output.data["fetched_at"] == NOW.isoformat()
    assert output.message == "获取失败"


@pytest.mark.parametrize("category_name", [123, 1.5, True, ["Pet"], {"name": "Pet"}])
def test_category_step_rejects_invalid_category_name(category_name: object) -> None:
    """非法 category_name 抛 DomainError 且不调用适配器。"""
    adapter = FakeCategoryAdapter()

    with pytest.raises(DomainError):
        run_category_step(adapter, _intent({"category_name": category_name}))

    assert adapter.calls == []


@pytest.mark.parametrize("depth", [0, -1, True, "abc", 1.5, 6, "2.5", None, []])
def test_category_step_rejects_invalid_depth(depth: object) -> None:
    """非法 depth 抛 DomainError 且不调用适配器。"""
    adapter = FakeCategoryAdapter()

    with pytest.raises(DomainError):
        run_category_step(adapter, _intent({"depth": depth}))

    assert adapter.calls == []


def test_category_step_accepts_max_depth_and_rejects_above() -> None:
    """depth=5 合法，depth=6 非法。"""
    adapter = FakeCategoryAdapter(category_tree=_result(depth=5))

    output = run_category_step(adapter, _intent({"depth": 5}))
    assert adapter.calls == [("", Marketplace.US, 5)]
    assert output.data["depth"] == 5

    with pytest.raises(DomainError):
        run_category_step(adapter, _intent({"depth": 6}))
    assert adapter.calls == [("", Marketplace.US, 5)]
