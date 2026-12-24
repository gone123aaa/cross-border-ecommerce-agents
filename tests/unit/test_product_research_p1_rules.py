"""选品调研 P1 领域规则单元测试（离线）。

覆盖关键词竞争度与长尾判定、供应商价格区间统计、供应链评分分档。
"""

from decimal import Decimal

import pytest

from contexts.product_research.domain.models import (
    DomainError,
    KeywordCompetition,
    SupplierItem,
    SupplierPlatform,
)
from contexts.product_research.domain.rules import (
    estimate_keyword_cpc,
    estimate_keyword_search_volume,
    is_long_tail_keyword,
    keyword_competition,
    keyword_word_count,
    score_supply_chain,
    supplier_price_range,
)


def _supplier(
    name: str,
    price: Decimal | None,
    *,
    platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
) -> SupplierItem:
    return SupplierItem(
        name=name,
        platform=platform,
        price=price,
        min_order_quantity=10,
        shop_rating=4.8,
        revenue="年营收 1000 万",
        contact="联系供应商",
        url=f"https://example.com/{name}",
        currency="CNY",
    )


def test_keyword_word_count_counts_whitespace_tokens() -> None:
    """词数按空白分隔的 token 统计，中文无空格按 1 个词处理。"""
    assert keyword_word_count("宠物饮水机") == 1
    assert keyword_word_count("pet water fountain") == 3
    assert keyword_word_count("  quiet   pet water fountain for cats  ") == 6
    assert keyword_word_count("") == 0


def test_keyword_competition_tiers_follow_word_count() -> None:
    """词长 >=5 低竞争、>=3 中等、其余高竞争（按词数启发式）。"""
    assert keyword_competition("quiet pet water fountain for cats") is (
        KeywordCompetition.LOW
    )
    assert keyword_competition("pet water fountain for cats") is KeywordCompetition.LOW
    assert keyword_competition("pet water fountain") is KeywordCompetition.MEDIUM
    assert keyword_competition("water fountain") is KeywordCompetition.HIGH
    assert keyword_competition("fountain") is KeywordCompetition.HIGH
    assert keyword_competition("宠物饮水机") is KeywordCompetition.HIGH


def test_keyword_competition_rejects_blank_keyword() -> None:
    """空白关键词无法评估竞争度，抛出 DomainError。"""
    for value in ("", "   "):
        with pytest.raises(DomainError):
            keyword_competition(value)


def test_long_tail_keyword_requires_at_least_three_words() -> None:
    """长尾词按至少 3 个词判定。"""
    assert is_long_tail_keyword("pet water fountain") is True
    assert is_long_tail_keyword("quiet pet water fountain for cats") is True
    assert is_long_tail_keyword("water fountain") is False
    assert is_long_tail_keyword("宠物饮水机") is False
    assert is_long_tail_keyword("   ") is False


def test_supplier_price_range_collects_min_and_max() -> None:
    """供应商报价区间取所有有效价格的最小值与最大值，忽略缺失价格。"""
    suppliers = (
        _supplier("a", Decimal("12.50")),
        _supplier("b", None),
        _supplier("c", Decimal("5.00")),
        _supplier("d", Decimal("8.80")),
    )
    assert supplier_price_range(suppliers) == (Decimal("5.00"), Decimal("12.50"))


def test_supplier_price_range_empty_or_no_valid_prices() -> None:
    """无供应商或全部缺失价格时价格区间为 (None, None)。"""
    assert supplier_price_range(()) == (None, None)
    assert supplier_price_range((_supplier("a", None),)) == (None, None)


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (None, Decimal("0")),
        (0, Decimal("0")),
        (-1, Decimal("0")),
        (1, Decimal("60")),
        (2, Decimal("60")),
        (3, Decimal("75")),
        (4, Decimal("75")),
        (5, Decimal("90")),
        (8, Decimal("90")),
    ],
)
def test_supply_chain_score_tiers(count: int | None, expected: Decimal) -> None:
    """供应链得分：>=5 家 90 分、3-4 家 75 分、1-2 家 60 分、0 家或不可用 0 分。"""
    assert score_supply_chain(count) == expected


@pytest.mark.parametrize(
    ("keyword", "volume", "cpc"),
    [
        ("water fountain", 20_000, Decimal("1.20")),
        ("water fountain for cats", 8_000, Decimal("0.85")),
        ("quiet water fountain for large pets", 3_000, Decimal("0.50")),
    ],
)
def test_keyword_heuristic_estimates_follow_competition_tier(
    keyword: str, volume: int, cpc: Decimal
) -> None:
    """搜索量与建议 CPC 按词数竞争度分档启发式估算。"""
    assert estimate_keyword_search_volume(keyword) == volume
    assert estimate_keyword_cpc(keyword) == cpc


def test_keyword_heuristic_estimates_reject_blank_keyword() -> None:
    """空白关键词无法估算，抛 DomainError。"""
    with pytest.raises(DomainError):
        estimate_keyword_search_volume("   ")
    with pytest.raises(DomainError):
        estimate_keyword_cpc("")
