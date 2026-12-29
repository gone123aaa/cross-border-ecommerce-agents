"""第 205 轮 N3：LLM 解释生成后数字校验——三模块代码块逐字一致与纯函数行为测试。"""

from __future__ import annotations

from pathlib import Path

from contexts.ads_operations.application import service as ads_service
from contexts.profit_recon.application import service as profit_service
from contexts.supply_chain.application import services as supply_service

REPO_ROOT = Path(__file__).resolve().parents[2]
BLOCK_START = "# === 第 205 轮 N3：LLM 解释生成后数字校验（三模块逐字一致代码块）==="
BLOCK_END = "# === 第 205 轮 N3 代码块结束 ==="
BLOCK_FILES = (
    REPO_ROOT / "contexts/profit_recon/application/service.py",
    REPO_ROOT / "contexts/ads_operations/application/service.py",
    REPO_ROOT / "contexts/supply_chain/application/services.py",
)
MODULES = (profit_service, ads_service, supply_service)


def _extract_block(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index(BLOCK_START)
    end = text.index(BLOCK_END, start)
    return text[start:end]


def test_n3_explanation_number_guard_block_is_identical_across_three_modules() -> None:
    """三模块校验代码块必须逐字一致（203 对齐纪律，机械比对）。"""
    blocks = [_extract_block(path) for path in BLOCK_FILES]
    assert all(block == blocks[0] for block in blocks)


def test_n3_number_guard_format_variants_and_percent_scaling() -> None:
    facts = {"total": 1234.5, "rate": 0.38, "count": 38, "negative": -42.52}
    text = "合计 1,234.50；转化 38%；比率 0.38；数量 38.00；+38；-42.52；38.0。"
    for module in MODULES:
        assert module.explanation_number_mismatches(text, facts) == []


def test_n3_number_guard_rejects_rounding_and_unscaled_percent() -> None:
    for module in MODULES:
        assert module.explanation_number_mismatches("ROAS 4.17", {"roas": 4.1667}) == ["4.17"]
        assert module.explanation_number_mismatches("ROAS 4.1667", {"roas": "4.1667"}) == []
        assert module.explanation_number_mismatches("转化 24.5%", {"acos": 0.24}) == ["24.5%"]
        assert module.explanation_number_mismatches("转化 24%", {"acos": 0.24}) == []
        assert module.explanation_number_mismatches("转化 24", {"acos": 0.24}) == ["24"]


def test_n3_number_guard_ignores_identifiers_and_dates() -> None:
    text = (
        "SKU TEE-RD-2026，PO-2026-0001，ads-af24a894，v2，"
        "2026-01-01，2026-01-05T10:20:30，2026年1月5日，数值 5。"
    )
    for module in MODULES:
        assert module.explanation_number_mismatches(text, {"x": 5}) == []


def test_n3_number_guard_accepts_trusted_reference_text_and_tail_zero_equality() -> None:
    for module in MODULES:
        assert module.explanation_number_mismatches("共 2 组", {}, reference_text="共 2 组") == []
        assert module.explanation_number_mismatches("数值 38.00", {"x": 38}) == []
        assert module.explanation_number_mismatches("数值 38.01", {"x": 38}) == ["38.01"]
