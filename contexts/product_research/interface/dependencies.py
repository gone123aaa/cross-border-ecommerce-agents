"""选品调研接口层依赖：服务容器组装、请求级会话注入、RBAC 权限校验与异常转换。

容器只在首次使用时懒加载真实 LLM / Amazon / Google Trends / 类目 / 评论 / 关键词 / 供应商适配器，
构造容器本身不触网、不读取外部资源；测试可注入离线 Fake 适配器。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from threading import RLock

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from contexts.product_research.application.orchestrator import (
    ProductResearchOrchestrator,
)
from contexts.product_research.application.service import ProductResearchService
from contexts.product_research.domain.models import Permission, Role
from contexts.product_research.domain.rules import check_permission
from contexts.product_research.infrastructure.amazon_adapter import AmazonProductAdapter
from contexts.product_research.infrastructure.amazon_category_adapter import (
    AmazonCategoryAdapter,
)
from contexts.product_research.infrastructure.amazon_keyword_adapter import (
    AmazonKeywordAdapter,
)
from contexts.product_research.infrastructure.amazon_review_adapter import (
    AmazonReviewAdapter,
)
from contexts.product_research.infrastructure.amazon_review_renderer import (
    AmazonReviewPageRenderer,
)
from contexts.product_research.infrastructure.compliance_http import (
    ComplianceHttpClient,
    CrawlerPolicy,
)
from contexts.product_research.infrastructure.fallback_adapters import (
    FallbackAmazonAdapter,
    FallbackCategoryAdapter,
    FallbackKeywordAdapter,
    FallbackReviewAdapter,
    FallbackSupplierAdapter,
    FallbackTrendAdapter,
)
from contexts.product_research.infrastructure.google_trends_adapter import (
    GoogleTrendsAdapter,
)
from contexts.product_research.infrastructure.llm_adapter import (
    OpenAICompatibleLLMAdapter,
)
from contexts.product_research.infrastructure.memory_cache import MemoryResearchCache
from contexts.product_research.infrastructure.okdata_adapter import (
    OkDataHttpClient,
    OkDataResearchAdapter,
)
from contexts.product_research.infrastructure.repositories import (
    SqlResearchRunRepository,
)
from contexts.product_research.infrastructure.supplier_adapter import (
    SupplierSearchAdapter,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    PlaywrightSupplierRenderer,
)
from shared.common.exception.base import (
    BadRequestError,
    ForbiddenError,
    InternalError,
)
from shared.infrastructure.config import Settings
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.security.dependency import get_current_user


class ProductResearchContainer:
    """选品调研服务容器：按配置/注入项组装 LLM、数据源与编排器。"""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        llm: object | None = None,
        amazon: object | None = None,
        trend: object | None = None,
        category: object | None = None,
        review: object | None = None,
        keyword: object | None = None,
        supplier: object | None = None,
        okdata: object | None = None,
    ) -> None:
        """保存配置、会话工厂与可选的测试适配器覆盖项。

        Args:
            settings: 应用配置（LLM、爬虫策略与调用预算等）。
            session_factory: 控制面数据库会话工厂。
            llm: 可选的 LLM 端口实现（测试注入）；缺省懒加载真实适配器。
            amazon: 可选的 Amazon 端口实现（测试注入）；缺省懒加载真实适配器。
            trend: 可选的趋势端口实现（测试注入）；缺省懒加载真实适配器。
            category: 可选的类目端口实现（测试注入）；缺省懒加载真实适配器。
            review: 可选的评论端口实现（测试注入）；缺省懒加载真实适配器。
            keyword: 可选的关键词端口实现（测试注入）；缺省懒加载真实适配器。
            supplier: 可选的供应商端口实现（测试注入）；缺省懒加载真实适配器。
            okdata: 可选的 OKData 适配器覆盖（测试注入）；缺省按配置懒创建。
        """
        self._settings = settings
        self._session_factory = session_factory
        # 懒初始化锁：并发请求首次装配基础适配器时只创建一次（第 193 轮 O3）。
        self._init_lock = RLock()
        self._llm_override = llm
        self._amazon_override = amazon
        self._trend_override = trend
        self._category_override = category
        self._review_override = review
        self._keyword_override = keyword
        self._supplier_override = supplier
        self._okdata_override = okdata
        self._okdata_client: OkDataHttpClient | None = None
        self._okdata: object | None = None
        self._llm: object | None = None
        self._amazon: object | None = None
        self._trend: object | None = None
        self._category: object | None = None
        self._review: object | None = None
        self._keyword: object | None = None
        self._supplier: object | None = None
        # 运行级内存缓存：同一容器跨请求共享，TTL 取配置 research_cache_ttl_hours（默认 6）。
        self._cache = MemoryResearchCache(
            ttl_hours=settings.research_cache_ttl_hours
        )

    @property
    def settings(self) -> Settings:
        """返回应用配置。"""
        return self._settings

    @property
    def session_factory(self) -> sessionmaker[Session]:
        """返回控制面数据库会话工厂。"""
        return self._session_factory

    def _build_policy(self) -> CrawlerPolicy:
        """按配置构造爬虫合规与超时策略（对 429/503 做有限重试）。"""
        return CrawlerPolicy(
            timeout_seconds=self._settings.crawler_timeout_seconds,
            max_retries=self._settings.crawler_max_retries,
            min_delay_seconds=self._settings.crawler_min_delay_seconds,
            max_delay_seconds=self._settings.crawler_max_delay_seconds,
            retry_blocked_status=True,
        )

    def _resolve_adapters(self) -> tuple[object, ...]:
        """懒加载 LLM、Amazon、趋势与 P1 四个适配器（线程安全包装）。"""
        with self._init_lock:
            return self._resolve_adapters_locked()

    def _resolve_adapters_locked(self) -> tuple[object, ...]:
        """懒加载基础适配器（调用方持锁）；真实适配器共享 HTTP 客户端。

        Returns:
            (llm, amazon, trend, category, review, keyword, supplier) 七元组；
            真实 HTTP 适配器共享同一懒创建的 ComplianceHttpClient。
        """
        if self._llm is None:
            if self._llm_override is not None:
                self._llm = self._llm_override
            else:
                self._llm = OpenAICompatibleLLMAdapter(
                    self._settings.llm_base_url,
                    self._settings.llm_api_key,
                    self._settings.llm_model,
                    max_calls=self._settings.llm_max_calls_per_run,
                    timeout_seconds=self._settings.llm_timeout_seconds,
                )
        pending = (
            self._amazon is None
            or self._trend is None
            or self._category is None
            or self._review is None
            or self._keyword is None
            or self._supplier is None
        )
        if pending:
            policy = self._build_policy()
            http_client: ComplianceHttpClient | None = None

            def _shared_http() -> ComplianceHttpClient:
                # 同一容器内 Amazon 与 P1 真实适配器复用同一限流客户端
                nonlocal http_client
                if http_client is None:
                    # 应用装配层启用浏览器请求头并关闭 robots 检查（参考抓取脚本策略）
                    http_client = ComplianceHttpClient(
                        policy=policy,
                        browser_headers=True,
                        respect_robots=False,
                    )
                return http_client

            if self._amazon is None:
                if self._amazon_override is not None:
                    self._amazon = self._amazon_override
                else:
                    self._amazon = AmazonProductAdapter(_shared_http())
            if self._trend is None:
                if self._trend_override is not None:
                    self._trend = self._trend_override
                else:
                    self._trend = GoogleTrendsAdapter(policy=policy)
            if self._category is None:
                if self._category_override is not None:
                    self._category = self._category_override
                else:
                    self._category = AmazonCategoryAdapter(_shared_http())
            if self._review is None:
                if self._review_override is not None:
                    self._review = self._review_override
                else:
                    review_cookie = self._settings.amazon_review_cookie.strip()
                    review_proxy = self._settings.amazon_review_proxy_url.strip()
                    if review_cookie:
                        # 配置 Amazon 评论登录 Cookie：优先无头 Edge 渲染（不再用 HTTP/代理）
                        renderer = AmazonReviewPageRenderer(
                            cookie=review_cookie,
                            proxy_url=review_proxy or None,
                        )
                        self._review = AmazonReviewAdapter(
                            _shared_http(), renderer=renderer
                        )
                    elif review_proxy:
                        # 配置评论代理时仅评论适配器使用独立代理客户端，其余保持共享直连
                        review_http = ComplianceHttpClient(
                            policy=policy,
                            browser_headers=True,
                            respect_robots=False,
                            proxy_url=review_proxy,
                        )
                        self._review = AmazonReviewAdapter(review_http)
                    else:
                        self._review = AmazonReviewAdapter(_shared_http())
            if self._keyword is None:
                if self._keyword_override is not None:
                    self._keyword = self._keyword_override
                else:
                    self._keyword = AmazonKeywordAdapter(_shared_http())
            if self._supplier is None:
                if self._supplier_override is not None:
                    self._supplier = self._supplier_override
                else:
                    # 方案 A：开关开启时为 1688 装配无头浏览器渲染器（构造不启动浏览器）
                    renderer = None
                    if self._settings.supplier_browser_render_enabled:
                        renderer = PlaywrightSupplierRenderer(
                            cookie=self._settings.supplier_1688_cookie,
                            timeout_seconds=(
                                self._settings.supplier_render_timeout_seconds
                            ),
                            min_interval_seconds=(
                                self._settings.supplier_render_min_interval_seconds
                            ),
                        )
                    self._supplier = SupplierSearchAdapter(
                        _shared_http(), renderer=renderer
                    )
        return (
            self._llm,
            self._amazon,
            self._trend,
            self._category,
            self._review,
            self._keyword,
            self._supplier,
        )

    def _resolve_okdata(self) -> object:
        """懒创建 OKData 适配器（线程安全；无 Key 时仍返回适配器，调用时按 fallback 降级）。"""
        with self._init_lock:
            if self._okdata_override is not None:
                return self._okdata_override
            if self._okdata is None:
                self._okdata_client = OkDataHttpClient(
                    self._settings.okdata_base_url,
                    self._settings.okdata_api_key,
                    timeout_seconds=self._settings.crawler_timeout_seconds * 3,
                    max_calls=self._settings.research_okdata_max_calls_per_run,
                )
                self._okdata = OkDataResearchAdapter(self._okdata_client)
            return self._okdata

    def _build_orchestrator(self, source: str) -> ProductResearchOrchestrator:
        """按数据源选择组装编排器：scraper / okdata / auto。

        LLM 预算与 OKData 调用计数按运行作用域隔离（第 193 轮 O3）：
        - 注入覆盖适配器由调用方持有并共享（测试/自定义）；
        - 真实 LLM 适配器每次构建运行级实例（共享 HTTP 客户端、独立 LLMCallBudget）；
        - 真实 OKData 适配器每次构建运行级客户端（共享 HTTP 客户端、独立计数/费用），
          不再对共享客户端执行 reset_run()，避免并发运行互相清零。
        """
        base_llm, amazon, trend, category, review, keyword, supplier = (
            self._resolve_adapters()
        )
        if self._llm_override is not None:
            llm = base_llm
        elif isinstance(base_llm, OpenAICompatibleLLMAdapter):
            llm = base_llm.new_run_adapter()
        else:  # 自定义注入对象未提供运行级复制能力时保持共享
            llm = base_llm
        if self._okdata_override is not None:
            okdata = self._okdata_override
        else:
            self._resolve_okdata()
            if self._okdata_client is not None:
                okdata = OkDataResearchAdapter(self._okdata_client.new_run_client())
            else:  # pragma: no cover - _resolve_okdata 已保证存在
                okdata = self._okdata
        overseas = okdata
        okdata_trend = okdata if callable(getattr(okdata, "fetch_trend", None)) else None
        if source == "okdata":
            return ProductResearchOrchestrator(
                llm,  # type: ignore[arg-type]
                okdata,  # type: ignore[arg-type]
                okdata_trend or trend,  # type: ignore[arg-type]
                category=okdata,  # type: ignore[arg-type]
                review=okdata,  # type: ignore[arg-type]
                keyword=okdata,  # type: ignore[arg-type]
                supplier=okdata,  # type: ignore[arg-type]
                overseas=overseas,
                max_llm_calls=self._settings.llm_max_calls_per_run,
            )
        if source == "auto" and (
            self._okdata_override is not None
            or bool(self._settings.okdata_api_key.strip())
        ):
            auto_trend = (
                FallbackTrendAdapter(trend, okdata) if okdata_trend is not None else trend
            )
            return ProductResearchOrchestrator(
                llm,  # type: ignore[arg-type]
                FallbackAmazonAdapter(okdata, amazon),  # type: ignore[arg-type]
                auto_trend,  # type: ignore[arg-type]
                category=FallbackCategoryAdapter(okdata, category),  # type: ignore[arg-type]
                review=FallbackReviewAdapter(okdata, review),  # type: ignore[arg-type]
                keyword=FallbackKeywordAdapter(okdata, keyword),  # type: ignore[arg-type]
                supplier=FallbackSupplierAdapter(okdata, supplier),  # type: ignore[arg-type]
                overseas=overseas,
                max_llm_calls=self._settings.llm_max_calls_per_run,
            )
        return ProductResearchOrchestrator(
            llm,  # type: ignore[arg-type]
            amazon,  # type: ignore[arg-type]
            trend,  # type: ignore[arg-type]
            category=category,  # type: ignore[arg-type]
            review=review,  # type: ignore[arg-type]
            keyword=keyword,  # type: ignore[arg-type]
            supplier=supplier,  # type: ignore[arg-type]
            overseas=overseas,
            max_llm_calls=self._settings.llm_max_calls_per_run,
        )

    def service(self, session: Session) -> ProductResearchService:
        """构造绑定给定数据库会话的选品调研应用服务。

        Args:
            session: 控制面数据库会话。

        Returns:
            注入编排器与 SQL 仓储的应用服务。
        """
        default_source = self._settings.research_data_source
        orchestrator = self._build_orchestrator(default_source)
        return ProductResearchService(
            orchestrator=orchestrator,
            repository=SqlResearchRunRepository(session),
            cache=self._cache,
            orchestrator_factory=self._build_orchestrator,
            default_data_source=default_source,
        )


def build_product_research_container(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    llm: object | None = None,
    amazon: object | None = None,
    trend: object | None = None,
    category: object | None = None,
    review: object | None = None,
    keyword: object | None = None,
    supplier: object | None = None,
    okdata: object | None = None,
) -> ProductResearchContainer:
    """构造选品调研服务容器。

    Args:
        settings: 应用配置。
        session_factory: 控制面数据库会话工厂。
        llm: 可选的 LLM 端口实现（测试注入）。
        amazon: 可选的 Amazon 端口实现（测试注入）。
        trend: 可选的趋势端口实现（测试注入）。
        category: 可选的类目端口实现（测试注入）。
        review: 可选的评论端口实现（测试注入）。
        keyword: 可选的关键词端口实现（测试注入）。
        supplier: 可选的供应商端口实现（测试注入）。
        okdata: 可选的 OKData 适配器覆盖（测试注入）。

    Returns:
        选品调研服务容器。
    """
    return ProductResearchContainer(
        settings,
        session_factory,
        llm=llm,
        amazon=amazon,
        trend=trend,
        category=category,
        review=review,
        keyword=keyword,
        supplier=supplier,
        okdata=okdata,
    )


def cleanup_interrupted_research_runs(
    session_factory: sessionmaker[Session],
) -> int:
    """应用启动时把遗留 running 选品调研运行标记 failed，返回清理数量。

    Args:
        session_factory: 控制面数据库会话工厂。

    Returns:
        被标记为失败的遗留运行中记录数量。
    """
    with session_factory() as session:
        return SqlResearchRunRepository(session).mark_running_runs_failed(
            "服务重启，调研被中断"
        )


def get_product_research(request: Request) -> ProductResearchContainer:
    """取当前应用的选品调研容器；未预先注入时按应用配置懒加载。

    Args:
        request: 当前请求（从 app.state 取容器、配置与会话工厂）。

    Returns:
        选品调研服务容器。

    Raises:
        InternalError: 应用未初始化配置或会话工厂。
    """
    container = getattr(request.app.state, "product_research", None)
    if isinstance(container, ProductResearchContainer):
        return container
    settings = getattr(request.app.state, "settings", None)
    session_factory = getattr(request.app.state, "session_factory", None)
    if not isinstance(settings, Settings) or session_factory is None:
        raise InternalError("选品调研服务未初始化")
    container = build_product_research_container(settings, session_factory)
    request.app.state.product_research = container
    return container


def get_service(
    container: ProductResearchContainer = Depends(get_product_research),
) -> Iterator[ProductResearchService]:
    """为单次请求提供绑定独立会话的选品调研应用服务。

    Args:
        container: 选品调研服务容器。

    Yields:
        请求级应用服务；请求结束后自动关闭数据库会话。
    """
    with container.session_factory() as session:
        yield container.service(session)


def resolve_role(user: CurrentUser) -> Role:
    """把当前用户账号表中的角色字符串解析为领域角色。

    Args:
        user: 当前登录用户。

    Returns:
        对应的领域角色。

    Raises:
        ForbiddenError: 账号角色不在已知角色集合中。
    """
    try:
        return Role(user.role)
    except ValueError as exc:
        raise ForbiddenError("账号角色无效，无权访问") from exc


def require_permission(permission: Permission):
    """构造 RBAC 依赖：校验当前登录用户具备指定权限。

    Args:
        permission: 所需领域权限。

    Returns:
        依赖函数，返回通过校验的领域角色。

    Raises:
        ForbiddenError: 角色不具备所需权限。
    """

    def _dependency(user: CurrentUser = Depends(get_current_user)) -> Role:
        role = resolve_role(user)
        if not check_permission(role, permission):
            raise ForbiddenError(
                f"角色 {role.value} 无权执行操作 {permission.value}"
            )
        return role

    return _dependency


@contextmanager
def translate_domain_errors() -> Iterator[None]:
    """把选品调研领域异常转换为统一的 AppException。

    Raises:
        ForbiddenError: 领域越权异常（内置 PermissionError）。
        BadRequestError: 业务参数或前置条件不满足（ValueError/DomainError）。
    """
    try:
        yield
    except PermissionError as exc:
        raise ForbiddenError(str(exc)) from exc
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
