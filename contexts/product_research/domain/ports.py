"""选品调研领域端口定义（Protocol）。

本模块只依赖标准库与领域模型，定义 LLM、Amazon 数据源与趋势数据源端口，
供应用层编排调用、基础设施层适配器实现、测试用假适配器替换。
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol, runtime_checkable

from contexts.product_research.domain.models import (
    DEFAULT_CATEGORY_DEPTH,
    DEFAULT_KEYWORD_COUNT,
    DEFAULT_MARKETPLACE,
    DEFAULT_PRODUCT_COUNT,
    DEFAULT_REVIEW_COUNT,
    DEFAULT_SUPPLIER_COUNT,
    AmazonProductDetail,
    AmazonSearchResult,
    CategoryTreeResult,
    KeywordSuggestionResult,
    Marketplace,
    OverseasResult,
    ResearchCacheEntry,
    ResearchCacheStats,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
    ReviewFetchResult,
    SupplierPlatform,
    SupplierSearchResult,
    TrendSeries,
)


@runtime_checkable
class LLMPort(Protocol):
    """LLM 对话端口：输入 system/user 提示词，返回模型文本。"""

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """调用一次对话补全。

        Args:
            system_prompt: 系统提示词。
            user_prompt: 用户提示词。

        Returns:
            模型返回的文本内容（去除首尾空白）。

        Raises:
            Exception: 具体实现定义的调用/配置/预算/响应异常。
        """
        ...


@runtime_checkable
class AmazonProductPort(Protocol):
    """Amazon 数据端口：关键词搜索结果与商品详情。"""

    def search_products(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_PRODUCT_COUNT,
    ) -> AmazonSearchResult:
        """按关键词搜索商品。

        Args:
            keyword: 搜索关键词。
            marketplace: 目标站点，默认 US。
            limit: 最多返回商品数，默认 10。

        Returns:
            搜索结果集合（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: 关键词为空或 limit 非法。
        """
        ...

    def fetch_product_detail(
        self,
        asin: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
    ) -> AmazonProductDetail:
        """获取单个商品详情。

        Args:
            asin: Amazon 商品 ASIN。
            marketplace: 目标站点，默认 US。

        Returns:
            商品详情（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: ASIN 为空或站点非法。
        """
        ...


@runtime_checkable
class TrendPort(Protocol):
    """趋势数据端口：按关键词、站点与时间范围返回趋势序列。"""

    def fetch_trend(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        timeframe: str = "12m",
    ) -> TrendSeries:
        """获取关键词趋势序列。

        Args:
            keyword: 搜索关键词。
            marketplace: 目标站点，默认 US。
            timeframe: 时间范围（如 12m/3m/30d/5y 或 pytrends 原生格式）。

        Returns:
            趋势序列（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: 关键词为空或站点非法。
        """
        ...


@runtime_checkable
class CategoryPort(Protocol):
    """类目穿透端口：按类目节点名称与下钻深度返回类目树。"""

    def fetch_category_tree(
        self,
        category_name: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        depth: int = DEFAULT_CATEGORY_DEPTH,
    ) -> CategoryTreeResult:
        """获取类目树。

        Args:
            category_name: 起始类目节点名称；为空时返回可获取的根类目。
            marketplace: 目标站点，默认 US。
            depth: 下钻深度，默认 2。

        Returns:
            类目树结果（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: 站点或深度非法。
        """
        ...


@runtime_checkable
class ReviewPort(Protocol):
    """评论分析端口：按 ASIN 列表抓取评论原始数据。"""

    def fetch_reviews(
        self,
        asins: Sequence[str],
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_REVIEW_COUNT,
    ) -> ReviewFetchResult:
        """获取指定 ASIN 的评论。

        Args:
            asins: Amazon 商品 ASIN 列表。
            marketplace: 目标站点，默认 US。
            limit: 最大评论数，默认 20。

        Returns:
            评论抓取结果（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: ASIN 列表为空、站点或数量非法。
        """
        ...


@runtime_checkable
class KeywordPort(Protocol):
    """关键词研究端口：按种子关键词返回搜索建议。"""

    def fetch_keyword_suggestions(
        self,
        seed_keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_KEYWORD_COUNT,
    ) -> KeywordSuggestionResult:
        """获取关键词搜索建议。

        Args:
            seed_keyword: 种子关键词。
            marketplace: 目标站点，默认 US。
            limit: 最大建议数量，默认 20。

        Returns:
            搜索建议原始结果（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: 种子关键词为空、站点或数量非法。
        """
        ...


@runtime_checkable
class SupplierPort(Protocol):
    """供应商寻源端口：按产品名称与筛选条件返回供应商报价。"""

    def search_suppliers(
        self,
        product_name: str,
        platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        min_order_quantity: int | None = None,
        limit: int = DEFAULT_SUPPLIER_COUNT,
    ) -> SupplierSearchResult:
        """搜索供应商报价。

        Args:
            product_name: 产品名称。
            platform: 寻源平台，默认 1688。
            min_price: 目标最低价（可选）。
            max_price: 目标最高价（可选）。
            min_order_quantity: 最小起订量筛选值（可选）。
            limit: 最多返回供应商数，默认 10。

        Returns:
            供应商寻源结果（含来源、获取时间、置信度与可用性）。

        Raises:
            ValueError: 产品名称为空、价格区间或数量非法。
        """
        ...


@runtime_checkable
class ResearchCachePort(Protocol):
    """选品调研结果缓存端口：按缓存键读写带 TTL 的运行结果快照。"""

    def get(self, key: str) -> ResearchCacheEntry | None:
        """按缓存键读取未过期条目并记录命中/未命中；过期条目自动失效。"""
        ...

    def set(self, key: str, record: ResearchRunRecord) -> ResearchCacheEntry:
        """写入或覆盖缓存条目并返回条目。"""
        ...

    def delete(self, key: str) -> bool:
        """删除指定缓存条目；存在并删除返回 True。"""
        ...

    def clear(self) -> int:
        """清空全部缓存条目并返回清除条数。"""
        ...

    def stats(self) -> ResearchCacheStats:
        """返回当前有效条目数、累计命中/未命中次数与 TTL。"""
        ...


class ResearchRunRepository(Protocol):
    """选品调研运行仓储端口：保存运行与步骤快照、增量追加步骤、更新终态并分页列出摘要。"""

    def save(self, record: ResearchRunRecord) -> ResearchRunRecord:
        """保存运行与步骤快照并返回读取后的记录。"""
        ...

    def append_step(self, run_id: str, step: ResearchStepRecord) -> None:
        """增量追加/更新单步快照，不覆盖运行的终态字段。"""
        ...

    def update_run(self, record: ResearchRunRecord) -> ResearchRunRecord:
        """更新运行终态字段与步骤快照并返回读取后的记录。"""
        ...

    def mark_running_runs_failed(self, message: str) -> int:
        """把遗留 running 运行标记 failed 并记录原因，返回受影响数量。"""
        ...

    def get(self, run_id: str) -> ResearchRunRecord | None:
        """按运行 ID 读取完整记录；不存在返回 None。"""
        ...

    def list_page(
        self, *, page: int, page_size: int
    ) -> tuple[list[ResearchRunSummaryRecord], int]:
        """按创建时间倒序分页返回摘要列表与总数。"""
        ...

    def delete(self, run_id: str) -> bool:
        """删除运行记录及其步骤快照；不存在返回 False。"""
        ...


@runtime_checkable
class OverseasPort(Protocol):
    """海外补充数据端口：按所选海外数据源返回商品/榜单条目。"""

    def fetch_overseas(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        sources: Sequence[str] = (),
        limit: int = 10,
    ) -> OverseasResult:
        """获取海外补充数据。

        Args:
            keyword: 调研关键词。
            marketplace: 目标站点。
            sources: 所选海外数据源键（walmart/ebay/tiktok_shop）。
            limit: 每个数据块最多返回条目数。

        Returns:
            OverseasResult（按数据源分块，含来源、获取时间、置信度与降级说明）。
        """
        ...
