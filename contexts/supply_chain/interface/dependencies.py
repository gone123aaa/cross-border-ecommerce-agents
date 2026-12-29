"""供应链接口层依赖：服务容器组装、请求级会话注入、RBAC 权限校验与异常转换。

容器只在首次使用时懒加载 ERP 适配器，默认写路径使用本地 Fake 适配器，不触网。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from contexts.supply_chain.application.scan_scheduler import ReplenishmentScanScheduler
from contexts.supply_chain.application.services import SupplyChainService
from contexts.supply_chain.domain.models import (
    DataSourceError,
    DemoResetUnavailableError,
    IdempotencyConflictError,
    IllegalTransitionError,
    LLMExplanationUnavailableError,
    Permission,
    PermissionDenied,
    ReplenishmentScanSchedule,
    Role,
    ScanInProgressError,
    ScanRunningError,
    StopConditionError,
)
from contexts.supply_chain.domain.ports import LLMExplanationPort
from contexts.supply_chain.domain.rules import check_permission
from contexts.supply_chain.infrastructure.erp_read_adapter import ErpReadAdapter
from contexts.supply_chain.infrastructure.erp_write_adapter import ErpWriteAdapter
from contexts.supply_chain.infrastructure.fake_erp_write import FakeErpWriteAdapter
from contexts.supply_chain.infrastructure.llm_explainer import (
    OpenAICompatibleExplainer,
)
from contexts.supply_chain.infrastructure.repositories import (
    SqlActionLedgerRepository,
    SqlApprovalRepository,
    SqlDemoDataResetRepository,
    SqlDraftRepository,
    SqlIdempotencyKeyRepository,
    SqlPolicyVersionRepository,
    SqlPurchaseOrderRepository,
    SqlReplenishmentScanRepository,
    SqlReplenishmentScanScheduleRepository,
    SqlRunRepository,
)
from shared.common.exception.base import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    InternalError,
)
from shared.infrastructure.config import Settings
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.security.dependency import get_current_user


class SupplyChainContainer:
    """供应链服务容器：按配置/注入项组装只读主数据适配器与 ERP 写适配器。"""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        master_data: object | None = None,
        erp: object | None = None,
        explainer: LLMExplanationPort | None = None,
    ) -> None:
        """保存配置、会话工厂与可选的测试适配器覆盖项。

        Args:
            settings: 应用配置（ERP 地址、演示 SKU、预算等）。
            session_factory: 控制面数据库会话工厂。
            master_data: 可选的只读主数据端口实现（测试注入）；缺省使用 ErpReadAdapter。
            erp: 可选的 ERP 读写端口实现（测试注入）；缺省按写开关选择 Fake/真实适配器。
            explainer: 可选的 LLM 解释端口实现（测试注入）；缺省按开关与配置懒创建。
        """
        self._settings = settings
        self._session_factory = session_factory
        self._master_override = master_data
        self._erp_override = erp
        self._explainer_override = explainer
        self._master: object | None = None
        self._erp: object | None = None
        self._explainer: LLMExplanationPort | None = explainer

    @property
    def settings(self) -> Settings:
        """返回应用配置。"""
        return self._settings

    @property
    def session_factory(self) -> sessionmaker[Session]:
        """返回控制面数据库会话工厂。"""
        return self._session_factory

    def _resolve_adapters(self) -> tuple[object, object]:
        """懒加载只读主数据适配器与 ERP 读写适配器（首次调用时创建）。"""
        if self._master is None:
            if self._master_override is not None:
                self._master = self._master_override
            else:
                self._master = ErpReadAdapter(
                    self._settings.erp_base_url,
                    self._settings.erp_app_id,
                    self._settings.erp_app_secret,
                    safety_days=self._settings.erp_safety_days,
                    tls_verify=self._settings.erp_tls_verify,
                )
        if self._erp is None:
            if self._erp_override is not None:
                self._erp = self._erp_override
            elif self._settings.erp_write_enabled:
                self._erp = ErpWriteAdapter(
                    self._settings.erp_base_url,
                    self._settings.erp_app_id,
                    self._settings.erp_app_secret,
                    write_enabled=True,
                    safety_days=self._settings.erp_safety_days,
                    tls_verify=self._settings.erp_tls_verify,
                )
            else:
                # 本地 Fake 写默认启用：按只读主数据解析供应商主数据，避免真实供应商被误拒。
                lookup = getattr(self._master, "list_suppliers", None)
                resolver = (
                    (
                        lambda sku, _lookup=lookup: [
                            quote.supplier_id for quote in _lookup(sku)
                        ]
                    )
                    if callable(lookup)
                    else None
                )
                existing_po_nos: list[str] = []
                if self._session_factory is not None:
                    with self._session_factory() as session:
                        existing_po_nos = [
                            order.po_no
                            for order in SqlPurchaseOrderRepository(session).list()
                            if order.po_no
                        ]
                self._erp = FakeErpWriteAdapter(
                    supplier_resolver=resolver, existing_po_nos=existing_po_nos
                )
        return self._master, self._erp

    def _resolve_explainer(self) -> LLMExplanationPort | None:
        """按配置解析可选 LLM 解释端口：显式注入优先；开启且配置完整时懒创建。"""
        if self._explainer is not None:
            return self._explainer
        cfg = self._settings
        if (
            cfg.supply_chain_llm_explanation_enabled
            and cfg.llm_base_url.strip()
            and cfg.llm_api_key.strip()
            and cfg.llm_model.strip()
        ):
            self._explainer = OpenAICompatibleExplainer(
                cfg.llm_base_url,
                cfg.llm_api_key,
                cfg.llm_model,
                timeout=cfg.llm_timeout_seconds,
                tls_verify=True,
            )
        return self._explainer

    def service(self, session: Session) -> SupplyChainService:
        """构造绑定给定数据库会话的供应链应用服务。

        Args:
            session: 控制面数据库会话。

        Returns:
            注入 SQL 仓储与 ERP 适配器的应用服务。
        """
        master, erp = self._resolve_adapters()
        return SupplyChainService(
            sales=master,  # type: ignore[arg-type]
            inventory=master,  # type: ignore[arg-type]
            in_transit=master,  # type: ignore[arg-type]
            rule=master,  # type: ignore[arg-type]
            supplier=master,  # type: ignore[arg-type]
            replenishment_source=master,  # type: ignore[arg-type]
            scan_data=master,  # type: ignore[arg-type]
            scans=SqlReplenishmentScanRepository(session),
            schedules=SqlReplenishmentScanScheduleRepository(session),
            scan_concurrency=self._settings.replenishment_scan_concurrency,
            scan_default_as_of=self._settings.replenishment_scan_default_as_of,
            scan_timezone=self._settings.replenishment_scan_timezone,
            erp=erp,  # type: ignore[arg-type]
            drafts=SqlDraftRepository(session),
            purchase_orders=SqlPurchaseOrderRepository(session),
            approvals=SqlApprovalRepository(session),
            ledger=SqlActionLedgerRepository(session),
            runs=SqlRunRepository(session),
            idempotency_keys=SqlIdempotencyKeyRepository(session),
            policies=SqlPolicyVersionRepository(session),
            demo_reset=SqlDemoDataResetRepository(session),
            reset_erp_state=(
                erp.reset_state if isinstance(erp, FakeErpWriteAdapter) else None
            ),
            budget=Decimal(str(self._settings.erp_budget_cny)),
            explainer=self._resolve_explainer(),
            llm_explanation_enabled=(
                self._settings.supply_chain_llm_explanation_enabled
            ),
            llm_model=self._settings.llm_model,
            llm_max_calls_per_run=self._settings.llm_max_calls_per_run,
        )


def build_supply_chain_container(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    master_data: object | None = None,
    erp: object | None = None,
    explainer: LLMExplanationPort | None = None,
) -> SupplyChainContainer:
    """构造供应链服务容器。

    Args:
        settings: 应用配置。
        session_factory: 控制面数据库会话工厂。
        master_data: 可选的只读主数据端口实现（测试注入）。
        erp: 可选的 ERP 读写端口实现（测试注入）。

    Returns:
        供应链服务容器。
    """
    return SupplyChainContainer(
        settings,
        session_factory,
        master_data=master_data,
        erp=erp,
        explainer=explainer,
    )


def get_supply_chain(request: Request) -> SupplyChainContainer:
    """取当前应用的供应链容器；未预先注入时按应用配置懒加载。

    Args:
        request: 当前请求（从 app.state 取容器、配置与会话工厂）。

    Returns:
        供应链服务容器。

    Raises:
        InternalError: 应用未初始化配置或会话工厂。
    """
    container = getattr(request.app.state, "supply_chain", None)
    if isinstance(container, SupplyChainContainer):
        return container
    settings = getattr(request.app.state, "settings", None)
    session_factory = getattr(request.app.state, "session_factory", None)
    if not isinstance(settings, Settings) or session_factory is None:
        raise InternalError("供应链服务未初始化")
    container = build_supply_chain_container(settings, session_factory)
    request.app.state.supply_chain = container
    return container


def get_llm_explanation_enabled(
    container: SupplyChainContainer = Depends(get_supply_chain),
) -> bool:
    """返回供应链 LLM 解释开关状态（供运行详情序列化与前端入口可见性）。"""
    return bool(container.settings.supply_chain_llm_explanation_enabled)


def get_service(
    container: SupplyChainContainer = Depends(get_supply_chain),
) -> Iterator[SupplyChainService]:
    """为单次请求提供绑定独立会话的供应链应用服务。

    Args:
        container: 供应链服务容器。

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
        try:
            check_permission(role, permission)
        except PermissionDenied as exc:
            raise ForbiddenError(
                f"角色 {role.value} 无权执行操作 {permission.value}"
            ) from exc
        return role

    return _dependency


@contextmanager
def translate_domain_errors() -> Iterator[None]:
    """把领域/ERP 异常转换为统一的 AppException。

    Raises:
        ForbiddenError: 领域越权异常（PermissionDenied）。
        ConflictError: 非法状态迁移、幂等键冲突或运行停止条件。
        BadRequestError: 业务参数或前置条件不满足（ValueError）。
        InternalError: ERP 适配器异常（不暴露内部细节）。
    """
    try:
        yield
    except PermissionDenied as exc:
        raise ForbiddenError(
            f"角色 {exc.role.value} 无权执行操作 {exc.permission.value}"
        ) from exc
    except (
        IllegalTransitionError,
        IdempotencyConflictError,
        StopConditionError,
        ScanInProgressError,
        ScanRunningError,
        LLMExplanationUnavailableError,
        DemoResetUnavailableError,
    ) as exc:
        raise ConflictError(str(exc)) from exc
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    except DataSourceError as exc:
        raise InternalError("外部 ERP 服务异常") from exc


def cleanup_interrupted_replenishment_scans(
    session_factory: sessionmaker[Session],
) -> int:
    """应用启动时把遗留 running 补货扫描批次标记 failed，返回清理数量。

    Args:
        session_factory: 控制面数据库会话工厂。

    Returns:
        被标记为失败的遗留运行中批次数量。
    """
    with session_factory() as session:
        return SqlReplenishmentScanRepository(session).mark_running_scans_failed(
            "服务重启，扫描被中断"
        )


def build_replenishment_scan_scheduler(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    container: SupplyChainContainer | None = None,
) -> ReplenishmentScanScheduler:
    """构造应用内补货定时扫描调度器（不启动线程、不触网）。

    Args:
        settings: 应用配置（读取时区与调度开关）。
        session_factory: 控制面数据库会话工厂。
        container: 可选已有供应链容器（复用其主数据适配器与写适配器）；缺省按配置新建。

    Returns:
        已注入配置读取与到期执行回调的调度器实例。
    """
    active = container
    if (
        active is None
        or not hasattr(active, "service")
        or not hasattr(active, "session_factory")
    ):
        active = build_supply_chain_container(settings, session_factory)

    def _load_schedule() -> ReplenishmentScanSchedule | None:
        """用独立会话读取定时扫描配置。"""
        with active.session_factory() as session:
            return SqlReplenishmentScanScheduleRepository(session).get_schedule()

    def _run_due() -> None:
        """用独立会话执行一次定时扫描（暂停/冲突时由服务层跳过）。"""
        with active.session_factory() as session:
            active.service(session).run_scheduled_scan()

    return ReplenishmentScanScheduler(
        load_schedule=_load_schedule,
        run_due=_run_due,
        timezone=settings.replenishment_scan_timezone,
    )
