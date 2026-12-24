"""选品调研供应商寻源步骤单元测试（离线）。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from contexts.product_research.application.steps import run_supplier_step
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    DomainError,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    StepStatus,
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
)
from contexts.product_research.domain.rules import SUPPLIER_LEAD_NOTE
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeSupplierAdapter,
)

NOW = datetime(2026, 12, 24, 13, 0, tzinfo=UTC)
SOURCE_1688 = "1688 供应商搜索页（1688.com）"


def _intent(
    params: dict | None = None,
    *,
    keyword: str = "water fountain",
    marketplace: Marketplace = Marketplace.US,
) -> IntentResult:
    """直接构造意图结果，便于测试参数校验。"""
    return IntentResult(
        query=f"{keyword} 供应商寻源",
        intent=Intent.SUPPLIER,
        keyword=keyword,
        marketplace=marketplace,
        additional_params=params or {},
    )


def _supplier(
    name: str,
    price: Decimal | None,
    *,
    moq: int | None = 100,
    rating: float | None = 4.8,
    platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
    currency: str = "CNY",
) -> SupplierItem:
    """构造供应商报价夹具。"""
    return SupplierItem(
        name=name,
        platform=platform,
        price=price,
        min_order_quantity=moq,
        shop_rating=rating,
        revenue="年营收 500 万",
        contact="联系供应商",
        url=f"https://detail.1688.com/offer/{name}.html",
        currency=currency,
    )


def _result(
    suppliers: tuple[SupplierItem, ...],
    *,
    platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
    source: DataSource = DataSource.LIVE,
    confidence: Confidence = Confidence.HIGH,
    available: bool = True,
    message: str = "",
    source_name: str = SOURCE_1688,
) -> SupplierSearchResult:
    """构造供应商寻源结果夹具。"""
    return SupplierSearchResult(
        product_name="water fountain",
        platform=platform,
        suppliers=suppliers,
        source=source,
        source_name=source_name,
        fetched_at=NOW,
        confidence=confidence,
        available=available,
        message=message,
    )


def test_supplier_step_defaults_to_1688_and_returns_sorted_suppliers() -> None:
    """默认查 1688，归一化输出供应商字段、升序与报价区间并标注线索性质。"""
    suppliers = (
        _supplier("C", Decimal("15.00"), moq=50),
        _supplier("A", Decimal("8.80"), moq=120),
        _supplier("B", Decimal("12.50"), moq=80),
    )
    adapter = FakeSupplierAdapter(search_result=_result(suppliers))

    output = run_supplier_step(adapter, _intent())

    assert adapter.calls == [
        (
            "water fountain",
            SupplierPlatform.ALIBABA_1688,
            None,
            None,
            None,
            10,
        )
    ]
    assert output.step is PipelineStep.SUPPLIER
    assert output.status is StepStatus.COMPLETED
    assert output.llm_calls == 0
    assert output.source is DataSource.LIVE
    assert output.confidence is Confidence.HIGH

    data = output.data
    assert data["keyword"] == "water fountain"
    assert data["marketplace"] == "US"
    assert data["product_name"] == "water fountain"
    assert data["platform"] == "1688"
    assert data["min_price"] is None
    assert data["max_price"] is None
    assert data["min_order_quantity"] is None
    assert data["limit"] == 10
    assert data["supplier_count"] == 3
    assert [item["name"] for item in data["suppliers"]] == ["A", "B", "C"]
    assert data["suppliers"][0] == {
        "name": "A",
        "platform": "1688",
        "price": 8.8,
        "min_order_quantity": 120,
        "shop_rating": 4.8,
        "revenue": "年营收 500 万",
        "contact": "联系供应商",
        "url": "https://detail.1688.com/offer/A.html",
        "currency": "CNY",
    }
    assert data["price_range"] == {"min": 8.8, "max": 15.0}
    assert data["currency"] == "CNY"
    assert data["source"] == "live"
    assert data["confidence"] == "high"
    assert data["source_name"] == SOURCE_1688
    assert data["fetched_at"] == NOW.isoformat()
    assert data["available"] is True
    assert SOURCE_1688 in data["message"]
    assert SUPPLIER_LEAD_NOTE in data["message"]
    assert output.message == data["message"]


def test_supplier_step_switches_to_alibaba_and_applies_filters() -> None:
    """参数指定 Alibaba 时切换平台，并应用价格区间、起订量与数量过滤。"""
    suppliers = tuple(
        _supplier(
            name,
            price,
            moq=moq,
            platform=SupplierPlatform.ALIBABA,
            currency="USD",
        )
        for name, price, moq in (
            ("too-cheap", Decimal("4.00"), 100),
            ("moq-too-large", Decimal("8.00"), 300),
            ("no-price", None, 100),
            ("best", Decimal("6.00"), 100),
            ("second", Decimal("10.00"), 150),
            ("third", Decimal("12.50"), 120),
            ("too-pricey", Decimal("20.00"), 100),
        )
    )
    adapter = FakeSupplierAdapter(
        search_result=_result(
            suppliers,
            platform=SupplierPlatform.ALIBABA,
            source_name="Alibaba 供应商搜索页（alibaba.com）",
        )
    )

    output = run_supplier_step(
        adapter,
        _intent(
            {
                "platform": " Alibaba ",
                "min_price": "5",
                "max_price": 13,
                "min_order_quantity": "150",
                "supplier_count": "2",
            }
        ),
    )

    assert adapter.calls == [
        (
            "water fountain",
            SupplierPlatform.ALIBABA,
            Decimal("5"),
            Decimal("13"),
            150,
            2,
        )
    ]
    data = output.data
    assert data["platform"] == "alibaba"
    assert data["min_price"] == 5.0
    assert data["max_price"] == 13.0
    assert data["min_order_quantity"] == 150
    assert data["limit"] == 2
    assert data["supplier_count"] == 2
    assert [item["name"] for item in data["suppliers"]] == ["best", "second"]
    assert all(item["platform"] == "alibaba" for item in data["suppliers"])
    assert all(item["currency"] == "USD" for item in data["suppliers"])
    assert data["price_range"] == {"min": 6.0, "max": 10.0}
    assert data["currency"] == "USD"
    assert data["available"] is True
    assert data["source"] == "live"


def test_supplier_step_accepts_platform_enum_and_ignores_none() -> None:
    """platform 参数支持枚举；显式 None 回退默认 1688。"""
    adapter = FakeSupplierAdapter(
        search_result=_result((_supplier("A", Decimal("8.80")),))
    )

    run_supplier_step(
        adapter, _intent({"platform": SupplierPlatform.ALIBABA})
    )
    run_supplier_step(adapter, _intent({"platform": None}))

    assert adapter.calls[0][1] is SupplierPlatform.ALIBABA
    assert adapter.calls[1][1] is SupplierPlatform.ALIBABA_1688


def test_supplier_step_does_not_duplicate_lead_note_in_message() -> None:
    """适配器说明已含线索性质提示时，步骤不重复追加。"""
    message = f"仅基于 {SOURCE_1688} 解析到 1 家供应商；{SUPPLIER_LEAD_NOTE}"
    adapter = FakeSupplierAdapter(
        search_result=_result(
            (_supplier("A", Decimal("8.80")),), message=message
        )
    )

    output = run_supplier_step(adapter, _intent())

    assert output.message == message
    assert output.message.count(SUPPLIER_LEAD_NOTE) == 1


def test_supplier_step_appends_lead_note_to_custom_message() -> None:
    """适配器自定义说明缺少线索性质提示时，步骤追加提示。"""
    adapter = FakeSupplierAdapter(
        search_result=_result(
            (_supplier("A", Decimal("8.80")),), message="自定义来源说明"
        )
    )

    output = run_supplier_step(adapter, _intent())

    assert output.message == f"自定义来源说明；{SUPPLIER_LEAD_NOTE}"


def test_supplier_step_returns_empty_fallback_when_adapter_unavailable() -> None:
    """适配器返回兜底空结构时，步骤输出空供应商、空区间与低置信度降级说明。"""
    adapter = FakeSupplierAdapter(now=lambda: NOW)

    output = run_supplier_step(adapter, _intent())

    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    data = output.data
    assert data["product_name"] == "water fountain"
    assert data["platform"] == "1688"
    assert data["supplier_count"] == 0
    assert data["suppliers"] == []
    assert data["price_range"] == {"min": None, "max": None}
    assert data["currency"] == "CNY"
    assert data["source"] == "fallback"
    assert data["confidence"] == "low"
    assert data["available"] is False
    assert data["fetched_at"] == NOW.isoformat()
    assert "兜底" in data["message"]
    assert output.message == data["message"]


def test_supplier_step_degrades_when_available_but_empty() -> None:
    """适配器标记可用但无供应商时，同样降级为空结构 + Low。"""
    adapter = FakeSupplierAdapter(
        search_result=_result((), available=True, confidence=Confidence.MEDIUM)
    )

    output = run_supplier_step(adapter, _intent())

    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["available"] is False
    assert output.data["supplier_count"] == 0
    assert output.data["suppliers"] == []
    assert output.data["price_range"] == {"min": None, "max": None}
    assert "不可获取" in output.message


def test_supplier_step_degrades_when_filters_exclude_all() -> None:
    """筛选条件过滤掉全部供应商时，步骤降级为空结构并说明原因。"""
    adapter = FakeSupplierAdapter(
        search_result=_result((_supplier("A", Decimal("20.00")),))
    )

    output = run_supplier_step(adapter, _intent({"max_price": "10"}))

    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    data = output.data
    assert data["available"] is False
    assert data["supplier_count"] == 0
    assert data["suppliers"] == []
    assert data["price_range"] == {"min": None, "max": None}
    assert data["min_price"] is None
    assert data["max_price"] == 10.0
    assert "筛选后无匹配" in output.message


@pytest.mark.parametrize(
    ("params", "keyword"),
    [
        ({}, "   "),
        ({"platform": "amazon"}, "water fountain"),
        ({"platform": 1688}, "water fountain"),
        ({"min_price": -1}, "water fountain"),
        ({"max_price": "-0.5"}, "water fountain"),
        ({"min_price": "abc"}, "water fountain"),
        ({"min_price": "NaN"}, "water fountain"),
        ({"min_price": 10, "max_price": 5}, "water fountain"),
        ({"min_order_quantity": 0}, "water fountain"),
        ({"min_order_quantity": -1}, "water fountain"),
        ({"min_order_quantity": 1.5}, "water fountain"),
        ({"min_order_quantity": True}, "water fountain"),
        ({"min_order_quantity": "abc"}, "water fountain"),
        ({"supplier_count": 0}, "water fountain"),
        ({"supplier_count": -3}, "water fountain"),
        ({"supplier_count": 1.5}, "water fountain"),
        ({"supplier_count": True}, "water fountain"),
        ({"supplier_count": "abc"}, "water fountain"),
    ],
)
def test_supplier_step_rejects_invalid_params_without_calling_adapter(
    params: dict, keyword: str
) -> None:
    """非法参数抛 DomainError，且不调用供应商适配器。"""
    adapter = FakeSupplierAdapter()

    with pytest.raises(DomainError):
        run_supplier_step(adapter, _intent(params, keyword=keyword))

    assert adapter.calls == []


def test_supplier_step_handles_marketplace_non_us() -> None:
    """非 US 站点的意图结果原样透传到步骤数据。"""
    adapter = FakeSupplierAdapter(
        search_result=_result((_supplier("A", Decimal("8.80")),))
    )

    output = run_supplier_step(
        adapter, _intent(keyword="  water   fountain  ", marketplace=Marketplace.DE)
    )

    assert adapter.calls[0][0] == "water fountain"
    assert output.data["keyword"] == "water fountain"
    assert output.data["product_name"] == "water fountain"
    assert output.data["marketplace"] == "DE"
