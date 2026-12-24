"""选品调研类目穿透领域规则单元测试（离线）。"""

from __future__ import annotations

import pytest

from contexts.product_research.domain.models import CategoryNode, DomainError
from contexts.product_research.domain.rules import (
    MAX_CATEGORY_DEPTH,
    MAX_CATEGORY_NODES,
    estimate_category_bsr_benchmark,
    estimate_category_market_size,
    limit_category_tree,
    match_category_name,
    normalize_category_name,
)


def _node(
    name: str,
    node_id: str,
    level: int,
    children: tuple[CategoryNode, ...] = (),
) -> CategoryNode:
    """构造测试用类目节点。"""
    return CategoryNode(
        name=name,
        node_id=node_id,
        level=level,
        bsr_benchmark=estimate_category_bsr_benchmark(level),
        market_size_estimate=estimate_category_market_size(level),
        children=children,
    )


def test_normalize_category_name_collapses_whitespace_and_case() -> None:
    """类目名称归一化：去首尾空白、合并空白并忽略大小写。"""
    assert normalize_category_name("  Pet   Supplies ") == "pet supplies"
    assert normalize_category_name("HOME & GARDEN") == "home & garden"
    assert normalize_category_name("") == ""


def test_match_category_name_prefers_exact_then_partial() -> None:
    """节点名称匹配：先精确匹配，再按包含关系部分匹配，空名称或无匹配返回 None。"""
    names = ["Home & Garden", "Pet Supplies", "Pet Supplies & Accessories"]

    assert match_category_name(names, " pet  supplies ") == 1
    assert match_category_name(names, "pet") == 1
    assert match_category_name(names, "Accessories") == 2
    assert match_category_name(names, "Outdoor") is None
    assert match_category_name(names, "") is None
    assert match_category_name([], "pet") is None


def test_match_category_name_prefers_exact_over_earlier_partial() -> None:
    """部分匹配会命中更早节点，但精确匹配始终优先。"""
    names = ["Pet Supplies & Accessories", "Pet Supplies"]

    assert match_category_name(names, "Pet Supplies") == 1
    assert match_category_name(names, "Pet") == 0


@pytest.mark.parametrize(
    ("level", "expected"),
    [(1, 1000), (2, 5000), (3, 20000), (4, 50000), (9, 50000)],
)
def test_estimate_bsr_benchmark_by_level(level: int, expected: int) -> None:
    """BSR 基准线按层级分档估算，层级越深阈值越大。"""
    assert estimate_category_bsr_benchmark(level) == expected


@pytest.mark.parametrize("level", [0, -1, True, "1", 1.5])
def test_estimate_bsr_benchmark_rejects_invalid_level(level: object) -> None:
    """非法层级抛 DomainError。"""
    with pytest.raises(DomainError):
        estimate_category_bsr_benchmark(level)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (1, "大（估计月销量 5 万+）"),
        (2, "中（估计月销量 1 万–5 万）"),
        (3, "小（估计月销量 1 千–1 万）"),
        (4, "细分（估计月销量 1 千以下）"),
        (8, "细分（估计月销量 1 千以下）"),
    ],
)
def test_estimate_category_market_size_by_level(level: int, expected: str) -> None:
    """类目规模估计按层级给出参考描述，并标注为估计值。"""
    assert estimate_category_market_size(level) == expected
    assert "估计" in expected


@pytest.mark.parametrize("level", [0, -1, True, "2", 2.5])
def test_estimate_category_market_size_rejects_invalid_level(level: object) -> None:
    """非法层级抛 DomainError。"""
    with pytest.raises(DomainError):
        estimate_category_market_size(level)  # type: ignore[arg-type]


def _sample_tree() -> tuple[CategoryNode, ...]:
    """构造两级样例类目树。"""
    return (
        _node(
            "Pet Supplies",
            "pet-supplies",
            1,
            (
                _node(
                    "Dog Fountains",
                    "2975445011",
                    2,
                    (_node("Large Dog Fountains", "2975445011-large", 3),),
                ),
                _node("Cat Fountains", "2975446011", 2),
            ),
        ),
        _node("Kitchen & Dining", "kitchen", 1),
    )


def test_limit_category_tree_truncates_depth() -> None:
    """按 depth 保留层级：depth=1 去掉子节点，depth=2 保留到第二层。"""
    tree = _sample_tree()

    depth_one = limit_category_tree(tree, depth=1)

    assert [node.name for node in depth_one] == ["Pet Supplies", "Kitchen & Dining"]
    assert depth_one[0].children == ()
    assert depth_one[0].node_id == "pet-supplies"
    assert depth_one[0].bsr_benchmark == 1000

    depth_two = limit_category_tree(tree, depth=2)
    assert [child.name for child in depth_two[0].children] == [
        "Dog Fountains",
        "Cat Fountains",
    ]
    assert depth_two[0].children[0].children == ()
    assert depth_two[0].children[1].node_id == "2975446011"


def test_limit_category_tree_caps_nodes_breadth_first() -> None:
    """节点上限按层级广度优先计数：优先保留浅层节点，再考虑更深层节点。"""
    tree = _sample_tree()

    limited = limit_category_tree(tree, depth=3, max_nodes=3)

    assert [node.name for node in limited] == ["Pet Supplies", "Kitchen & Dining"]
    assert [child.name for child in limited[0].children] == ["Dog Fountains"]
    assert limited[0].children[0].children == ()
    assert limited[1].children == ()

    limited_two = limit_category_tree(tree, depth=3, max_nodes=2)
    assert [node.name for node in limited_two] == ["Pet Supplies", "Kitchen & Dining"]
    assert limited_two[0].children == ()

    limited_four = limit_category_tree(tree, depth=3, max_nodes=4)
    assert [child.name for child in limited_four[0].children] == [
        "Dog Fountains",
        "Cat Fountains",
    ]
    assert limited_four[0].children[0].children == ()


def test_limit_category_tree_preserves_original_tree() -> None:
    """截断返回新元组，不修改传入节点对象。"""
    tree = _sample_tree()

    limited = limit_category_tree(tree, depth=1)

    assert limited is not tree
    assert len(tree[0].children) == 2
    assert tree[0].children[0].children != ()


@pytest.mark.parametrize("depth", [0, -1, True, "2", 1.5, MAX_CATEGORY_DEPTH + 1])
def test_limit_category_tree_rejects_invalid_depth(depth: object) -> None:
    """非法 depth 抛 DomainError。"""
    with pytest.raises(DomainError):
        limit_category_tree(_sample_tree(), depth=depth)  # type: ignore[arg-type]


@pytest.mark.parametrize("max_nodes", [0, -1, True, "3", 1.5])
def test_limit_category_tree_rejects_invalid_max_nodes(max_nodes: object) -> None:
    """非法节点上限抛 DomainError。"""
    with pytest.raises(DomainError):
        limit_category_tree(
            _sample_tree(), depth=2, max_nodes=max_nodes  # type: ignore[arg-type]
        )


def test_category_limits_are_positive_constants() -> None:
    """类目深度与节点上限为显式常量，避免魔法数字散落。"""
    assert MAX_CATEGORY_DEPTH == 5
    assert MAX_CATEGORY_NODES == 30
