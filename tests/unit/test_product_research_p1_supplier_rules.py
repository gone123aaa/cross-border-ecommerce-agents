"""选品调研供应商寻源领域规则单元测试（离线）。

覆盖平台归一化、供应商价格区间与最小起订量过滤、按价格升序与数量限制。
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from contexts.product_research.domain.models import (
    DomainError,
    SupplierItem,
    SupplierPlatform,
)
from contexts.product_research.domain.rules import (
    normalize_supplier_platform,
    select_suppliers,
)


def _supplier(
    name: str,
    price: Decimal | None,
    *,
    moq: int | None = 100,
    platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
) -> SupplierItem:
    """构造供应商报价夹具。"""
    return SupplierItem(
        name=name,
        platform=platform,
        price=price,
        min_order_quantity=moq,
        shop_rating=4.8,
        revenue="年营收 1000 万",
        contact="联系供应商",
        url=f"https://example.com/{name}",
        currency="CNY",
    )


def test_normalize_supplier_platform_accepts_enum_and_strings() -> None:
    """平台枚举原样返回，字符串去空白并大小写不敏感归一。"""
    assert (
        normalize_supplier_platform(SupplierPlatform.ALIBABA_1688)
        is SupplierPlatform.ALIBABA_1688
    )
    assert normalize_supplier_platform("1688") is SupplierPlatform.ALIBABA_1688
    assert normalize_supplier_platform(" 1688 ") is SupplierPlatform.ALIBABA_1688
    assert normalize_supplier_platform("alibaba") is SupplierPlatform.ALIBABA
    assert normalize_supplier_platform(" Alibaba ") is SupplierPlatform.ALIBABA


@pytest.mark.parametrize("value", ["", "  ", "amazon", "taobao", 1688, None])
def test_normalize_supplier_platform_rejects_unsupported(value) -> None:
    """非支持平台抛 DomainError。"""
    with pytest.raises(DomainError):
        normalize_supplier_platform(value)


def test_select_suppliers_sorts_by_price_ascending_with_missing_last() -> None:
    """无筛选条件时按价格升序，缺失价格排最后，同价保持原顺序。"""
    suppliers = (
        _supplier("missing", None),
        _supplier("high", Decimal("15.00")),
        _supplier("low-first", Decimal("8.80")),
        _supplier("low-second", Decimal("8.80")),
        _supplier("mid", Decimal("12.50")),
    )

    selected = select_suppliers(suppliers)

    assert [item.name for item in selected] == [
        "low-first",
        "low-second",
        "mid",
        "high",
        "missing",
    ]
    assert isinstance(selected, tuple)


def test_select_suppliers_filters_price_range_inclusively() -> None:
    """价格区间为闭区间；设置价格筛选时排除缺失价格的供应商。"""
    suppliers = (
        _supplier("below", Decimal("4.99")),
        _supplier("lower-bound", Decimal("5.00")),
        _supplier("middle", Decimal("10.00")),
        _supplier("upper-bound", Decimal("13.00")),
        _supplier("above", Decimal("13.01")),
        _supplier("missing", None),
    )

    selected = select_suppliers(
        suppliers,
        min_price=Decimal("5"),
        max_price=Decimal("13"),
    )

    assert [item.name for item in selected] == [
        "lower-bound",
        "middle",
        "upper-bound",
    ]


def test_select_suppliers_min_price_only_excludes_missing_price() -> None:
    """仅设置最低价时，缺失价格同样无法确认达标，予以排除。"""
    suppliers = (
        _supplier("cheap", Decimal("3.00")),
        _supplier("ok", Decimal("6.00")),
        _supplier("missing", None),
    )

    selected = select_suppliers(suppliers, min_price=Decimal("5"))

    assert [item.name for item in selected] == ["ok"]


def test_select_suppliers_filters_by_acceptable_min_order_quantity() -> None:
    """最小起订量参数表示可接受上限：保留起订量 <= 该值的供应商。"""
    suppliers = (
        _supplier("moq-50", Decimal("9.00"), moq=50),
        _supplier("moq-100", Decimal("8.00"), moq=100),
        _supplier("moq-150", Decimal("7.00"), moq=150),
        _supplier("moq-missing", Decimal("6.00"), moq=None),
    )

    selected = select_suppliers(suppliers, min_order_quantity=100)

    assert [item.name for item in selected] == ["moq-100", "moq-50"]


def test_select_suppliers_does_not_exclude_missing_moq_without_filter() -> None:
    """未设置起订量筛选时，缺失起订量的供应商保留并按价格排序。"""
    suppliers = (
        _supplier("moq-missing", Decimal("9.00"), moq=None),
        _supplier("moq-500", Decimal("5.00"), moq=500),
    )

    selected = select_suppliers(suppliers)

    assert [item.name for item in selected] == ["moq-500", "moq-missing"]


def test_select_suppliers_applies_limit_after_sorting() -> None:
    """数量限制在筛选与排序后截断，保留价格最低的供应商。"""
    suppliers = (
        _supplier("c", Decimal("12.50")),
        _supplier("a", Decimal("8.80")),
        _supplier("d", Decimal("20.00")),
        _supplier("b", Decimal("10.00")),
    )

    selected = select_suppliers(suppliers, limit=2)

    assert [item.name for item in selected] == ["a", "b"]


def test_select_suppliers_combines_filters_sort_and_limit() -> None:
    """价格、起订量、排序与数量限制可组合使用。"""
    suppliers = (
        _supplier("too-cheap", Decimal("3.00"), moq=10),
        _supplier("moq-too-large", Decimal("8.00"), moq=300),
        _supplier("best", Decimal("7.00"), moq=80),
        _supplier("second", Decimal("9.00"), moq=120),
        _supplier("third", Decimal("11.00"), moq=60),
    )

    selected = select_suppliers(
        suppliers,
        min_price=Decimal("5"),
        max_price=Decimal("12"),
        min_order_quantity=150,
        limit=2,
    )

    assert [item.name for item in selected] == ["best", "second"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_price": Decimal("-0.01")},
        {"max_price": Decimal("-1")},
        {"min_price": Decimal("10"), "max_price": Decimal("9.99")},
        {"min_price": Decimal("NaN")},
        {"max_price": Decimal("Infinity")},
        {"min_order_quantity": 0},
        {"min_order_quantity": -1},
        {"min_order_quantity": True},
        {"limit": 0},
        {"limit": -2},
        {"limit": True},
    ],
)
def test_select_suppliers_rejects_invalid_filters(kwargs: dict) -> None:
    """非法价格区间、起订量筛选值或数量限制抛 DomainError。"""
    suppliers = (_supplier("a", Decimal("10.00")),)

    with pytest.raises(DomainError):
        select_suppliers(suppliers, **kwargs)
