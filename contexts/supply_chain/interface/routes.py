"""供应链 HTTP 路由：只读查询与写操作（运行、草稿转采购单、审批、续跑、回滚）。

所有路由挂在 `/api/v1/supply-chain` 前缀下，登录后按 RBAC 角色校验权限，
返回统一 `ok(...)` 响应结构；领域异常经 `translate_domain_errors()` 转为统一错误。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from typing import Any, TypeVar

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request

from contexts.supply_chain.application.services import SupplyChainService
from contexts.supply_chain.domain.models import (
    ActionType,
    ApprovalStatus,
    DraftStatus,
    LedgerFilter,
    Permission,
    ReplenishmentItemStatus,
    RiskLevel,
    Role,
    ScanTrigger,
)
from contexts.supply_chain.interface.dependencies import (
    SupplyChainContainer,
    get_llm_explanation_enabled,
    get_service,
    get_supply_chain,
    require_permission,
    translate_domain_errors,
)
from contexts.supply_chain.interface.schemas import (
    ControlPlaneRouteRequest,
    ReplenishmentScanCreateRequest,
    ReplenishmentScanRunRequest,
    ReplenishmentScanScheduleUpdateRequest,
    ResumeRequest,
    RunCreateRequest,
    paginate,
    serialize_approval,
    serialize_control_plane_route,
    serialize_dashboard,
    serialize_draft,
    serialize_draft_detail,
    serialize_ledger_entry,
    serialize_llm_explanation,
    serialize_policy_version,
    serialize_policy_versions,
    serialize_preview,
    serialize_purchase_order,
    serialize_replenishment_candidates,
    serialize_replenishment_scan,
    serialize_replenishment_scan_item,
    serialize_replenishment_scan_schedule,
    serialize_run_detail,
    serialize_run_summary,
)
from shared.common.exception.base import BadRequestError, NotFoundError
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/supply-chain", tags=["supply-chain"])

# 缺失创建时间的记录在倒序排序时排到最后。
_MIN_DT = datetime.min.replace(tzinfo=UTC)
_T = TypeVar("_T")

# 仅按对象类型过滤账本时允许传入的简写值。
_OBJECT_TYPE_ALIASES = {"run", "draft", "purchase_order", "approval"}

# RBAC 权限依赖：只读三角色均可；写权限按角色映射校验。
_READ = Depends(require_permission(Permission.READ))
_RUN = Depends(require_permission(Permission.RUN))
_APPROVE = Depends(require_permission(Permission.APPROVE))
_REJECT = Depends(require_permission(Permission.REJECT))
_RESUME = Depends(require_permission(Permission.RESUME))
_ROLLBACK = Depends(require_permission(Permission.ROLLBACK_POLICY))
_MANAGE_SCAN_SCHEDULE = Depends(require_permission(Permission.MANAGE_SCAN_SCHEDULE))
_DELETE_SCAN = Depends(require_permission(Permission.DELETE_SCAN))
_RESET_DEMO_DATA = Depends(require_permission(Permission.RESET_DEMO_DATA))


def _pagination(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
) -> tuple[int, int]:
    """解析通用分页参数。

    Args:
        page: 页码（从 1 开始）。
        page_size: 每页条数（1~100）。

    Returns:
        (页码, 每页条数) 元组。
    """
    return page, page_size


def _scan_item_pagination(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=200, alias="pageSize"),
) -> tuple[int, int]:
    """解析补货扫描明细分页参数（每页默认 100、最多 200）。"""
    return page, page_size


def _candidate_pagination(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200, alias="pageSize"),
) -> tuple[int, int]:
    """解析待补货推荐分页参数（每页默认 50、最多 200）。"""
    return page, page_size


def _queue_replenishment_scan(
    background_tasks: BackgroundTasks,
    container: SupplyChainContainer,
    scan_id: str,
) -> None:
    """把扫描批次加入 FastAPI 后台任务，用独立会话同步执行。"""

    def _execute_scan() -> None:
        """后台任务：使用独立会话执行扫描并把结果落库。"""
        with container.session_factory() as session:
            try:
                container.service(session).execute_replenishment_scan(scan_id)
            except ValueError:
                # 批次已被清理或不存在时忽略后台错误，响应已返回。
                return

    background_tasks.add_task(_execute_scan)


def _newest_first(
    items: Iterable[_T],
    created_at: Callable[[_T], datetime | None],
    tie_breaker: Callable[[_T], Any],
) -> list[_T]:
    """按创建时间倒序排序（时间相同按 tie_breaker 倒序，缺失时间排最后）。"""
    return sorted(
        items,
        key=lambda item: (created_at(item) or _MIN_DT, tie_breaker(item)),
        reverse=True,
    )


def _parse_object_filter(value: str | None) -> tuple[str | None, str | None]:
    """解析账本对象过滤参数。

    支持 `type:id`、纯对象类型（run/draft/purchase_order/approval）或纯对象 ID。

    Args:
        value: 原始 `object` 查询参数。

    Returns:
        (object_type, object_id) 元组；未传时均为 None。
    """
    if value is None or not value.strip():
        return None, None
    text = value.strip()
    if ":" in text:
        object_type, _, object_id = text.partition(":")
        return object_type or None, object_id or None
    if text in _OBJECT_TYPE_ALIASES:
        return text, None
    return None, text


@router.get("/decisions/demo")
def preview_decision(
    request: Request,
    sku: str | None = Query(default=None),
    as_of: date | None = Query(default=None),
    idempotency_key: str | None = Query(default=None),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """只读试算演示 SKU 的补货决策与供应商推荐（不落库）。

    Args:
        request: 当前请求（用于读取默认演示 SKU 与日期）。
        sku: SKU；缺省取配置的演示 SKU。
        as_of: 决策日期；缺省取配置的演示日期。
        idempotency_key: 可选幂等键（仅用于预览幂等/冲突判定）。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的决策预览（`stopCondition` 等字段始终存在）。
    """
    settings = request.app.state.settings
    default_sku = sku or settings.erp_demo_sku
    default_as_of = as_of or date.fromisoformat(settings.erp_demo_as_of)
    with translate_domain_errors():
        preview = service.preview_decision(
            sku=default_sku,
            as_of=default_as_of,
            idempotency_key=idempotency_key,
        )
    return ok(serialize_preview(preview))


@router.get("/replenishment-candidates")
def list_replenishment_candidates(
    status: ReplenishmentItemStatus | None = Query(default=None),
    pagination: tuple[int, int] = Depends(_candidate_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """分页读取最近一次成功补货扫描批次中有决策结果的明细（纯数据库查询，不调用 ERP）。

    Args:
        status: 可选明细状态过滤（suggested/no_replenishment/stopped/failed）。
        pagination: 分页参数（page、pageSize 默认 1/50、最大 200）。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的待补货推荐（`scan` 批次摘要、`total/page/pageSize` 与 `items`）。

    Raises:
        BadRequestError: 状态或分页参数非法。
    """
    page, page_size = pagination
    with translate_domain_errors():
        scan = service.list_replenishment_candidates(
            status=status, page=page, page_size=page_size
        )
    return ok(serialize_replenishment_candidates(scan))


@router.post("/replenishment-scans")
def create_replenishment_scan(
    background_tasks: BackgroundTasks,
    body: ReplenishmentScanCreateRequest | None = None,
    role: Role = _RUN,
    container: SupplyChainContainer = Depends(get_supply_chain),
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """手动触发补货扫描：创建 running 批次并后台异步执行，立即返回批次摘要。

    Args:
        background_tasks: FastAPI 后台任务集合。
        body: 可选扫描参数 `{asOf?, limit?, skus?}`。
        role: 通过 run 权限校验的角色（planner/buyer）。
        container: 供应链容器（后台任务用独立会话执行扫描）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的新建扫描批次摘要（`status=running`）。

    Raises:
        BadRequestError: 参数非法。
        ConflictError: 已有扫描正在执行。
        InternalError: 未预期异常。
    """
    request_body = body or ReplenishmentScanCreateRequest()
    with translate_domain_errors():
        scan = service.start_replenishment_scan(
            as_of=request_body.as_of,
            limit=request_body.limit,
            skus=request_body.skus,
            role=role,
            trigger=ScanTrigger.MANUAL,
            triggered_by=role.value,
        )
    scan_id = scan.scan_id
    _queue_replenishment_scan(background_tasks, container, scan_id)
    return ok(serialize_replenishment_scan(scan))


@router.get("/replenishment-scans")
def list_replenishment_scans(
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """分页返回补货扫描批次历史（按开始时间倒序）。

    Args:
        pagination: 分页参数（page、pageSize 1~100）。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的分页扫描批次摘要列表。
    """
    page, page_size = pagination
    with translate_domain_errors():
        result = service.list_replenishment_scans(page=page, page_size=page_size)
    return ok(
        {
            "items": [
                serialize_replenishment_scan(scan) for scan in result["items"]
            ],
            "total": result["total"],
            "page": result["page"],
            "pageSize": result["pageSize"],
        }
    )


@router.get("/replenishment-scans/{scanId}")
def get_replenishment_scan(
    scanId: str,
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """查询补货扫描批次详情（供前端轮询状态与统计）。

    Args:
        scanId: 扫描批次 ID。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的扫描批次摘要。

    Raises:
        NotFoundError: 扫描批次不存在。
    """
    scan = service.get_replenishment_scan(scanId)
    if scan is None:
        raise NotFoundError("扫描批次不存在")
    return ok(serialize_replenishment_scan(scan))


@router.post("/demo-data/reset")
def reset_supply_chain_demo_data(
    role: Role = _RESET_DEMO_DATA,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """一键重置供应链演示数据（仅 planner）。

    清空运行、检查点、草稿、审批单、采购单、动作账本与幂等键，并复位本地 Fake ERP
    序号（下一单重新从 PO-2026-0001 开始）；保留补货扫描批次、策略版本、定时配置与
    平台控制台账本等其他数据。

    Args:
        role: 通过 reset_demo_data 权限校验的角色（仅 planner）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的重置结果（`cleared` 各表删除数、`erpSequenceReset` 与 `total`）。

    Raises:
        ConflictError: 存在运行中的补货扫描批次，或当前使用真实 ERP 写适配器。
    """
    with translate_domain_errors():
        counts = service.reset_demo_data(role=role)
    cleared = {
        "runs": counts.get("runs", 0),
        "runCheckpoints": counts.get("run_checkpoints", 0),
        "drafts": counts.get("drafts", 0),
        "approvals": counts.get("approvals", 0),
        "purchaseOrders": counts.get("purchase_orders", 0),
        "actionLedger": counts.get("action_ledger", 0),
        "idempotencyKeys": counts.get("idempotency_keys", 0),
    }
    return ok(
        {
            "cleared": cleared,
            "erpSequenceReset": True,
            "total": sum(cleared.values()),
        }
    )


@router.delete("/replenishment-scans/{scanId}")
def delete_replenishment_scan(
    scanId: str,
    role: Role = _DELETE_SCAN,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """删除补货扫描批次及其明细（仅 planner）。

    Args:
        scanId: 扫描批次 ID。
        role: 通过 delete_scan 权限校验的角色（仅 planner）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的删除结果（`scanId` 与 `deleted=true`）。

    Raises:
        NotFoundError: 扫描批次不存在。
        ConflictError: 扫描批次正在运行中，无法删除。
    """
    with translate_domain_errors():
        deleted = service.delete_replenishment_scan(scanId, role=role)
    if not deleted:
        raise NotFoundError("扫描批次不存在")
    return ok({"scanId": scanId, "deleted": True})


@router.get("/replenishment-scans/{scanId}/items")
def list_replenishment_scan_items(
    scanId: str,
    status: ReplenishmentItemStatus | None = Query(default=None),
    pagination: tuple[int, int] = Depends(_scan_item_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """分页返回指定扫描批次的明细（可按状态筛选）。

    Args:
        scanId: 扫描批次 ID。
        status: 可选明细状态过滤。
        pagination: 明细分页参数（page、pageSize 默认 100、最大 200）。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的明细分页结果。

    Raises:
        NotFoundError: 扫描批次不存在。
    """
    page, page_size = pagination
    with translate_domain_errors():
        result = service.list_replenishment_scan_items(
            scanId, status=status, page=page, page_size=page_size
        )
    if result is None:
        raise NotFoundError("扫描批次不存在")
    return ok(
        {
            "items": [
                serialize_replenishment_scan_item(item) for item in result["items"]
            ],
            "total": result["total"],
            "page": result["page"],
            "pageSize": result["pageSize"],
        }
    )


@router.post("/replenishment-scans/{scanId}/runs")
def create_run_from_scan(
    scanId: str,
    body: ReplenishmentScanRunRequest,
    role: Role = _RUN,
    service: SupplyChainService = Depends(get_service),
    llm_explanation_enabled: bool = Depends(get_llm_explanation_enabled),
) -> dict[str, Any]:
    """按指定扫描批次的明细快照创建补货运行（不重新调用 ERP 只读端口）。

    Args:
        scanId: 扫描批次 ID。
        body: `{sku, idempotencyKey}`（拒绝未知字段）。
        role: 通过 run 权限校验的角色（planner/buyer）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的运行详情（含决策、供应商推荐、检查点与状态）。

    Raises:
        NotFoundError: 扫描批次或明细不存在。
        BadRequestError: 批次未完成、SKU 无决策结果或请求参数非法。
    """
    with translate_domain_errors():
        run = service.run_replenishment_from_scan(
            scanId,
            body.sku,
            body.idempotency_key,
            role=role,
        )
        if run is None:
            raise NotFoundError("扫描批次或明细不存在")
        checkpoint = service.get_run_checkpoint(run.run_id)
    return ok(
        serialize_run_detail(
            run, checkpoint, llm_explanation_enabled=llm_explanation_enabled
        )
    )


@router.post("/replenishment-scans/{scanId}/retry-failed")
def retry_failed_replenishment_scan(
    scanId: str,
    background_tasks: BackgroundTasks,
    role: Role = _RUN,
    container: SupplyChainContainer = Depends(get_supply_chain),
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """以指定批次的失败 SKU 新建重试扫描批次并后台异步执行。

    Args:
        scanId: 来源扫描批次 ID。
        background_tasks: FastAPI 后台任务集合。
        role: 通过 run 权限校验的角色（planner/buyer）。
        container: 供应链容器（后台任务用独立会话执行扫描）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的新建重试批次摘要（`status=running`、`trigger=retry`）。

    Raises:
        NotFoundError: 来源扫描批次不存在。
        BadRequestError: 来源批次没有失败 SKU 或失败 SKU 超过 500 个。
        ConflictError: 已有扫描正在执行。
    """
    with translate_domain_errors():
        scan = service.retry_failed_scan(scanId, role=role)
    if scan is None:
        raise NotFoundError("扫描批次不存在")
    _queue_replenishment_scan(background_tasks, container, scan.scan_id)
    return ok(serialize_replenishment_scan(scan))


@router.get("/replenishment-scan-schedule")
def get_replenishment_scan_schedule(
    role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """读取应用内定时扫描配置与下次执行时间（只读权限）。

    Args:
        role: 通过只读权限校验的角色。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的定时配置（enabled/dailyTime/asOf/updatedBy/updatedAt/nextRunAt）。
    """
    with translate_domain_errors():
        view = service.get_replenishment_scan_schedule(role=role)
    return ok(serialize_replenishment_scan_schedule(view))


@router.put("/replenishment-scan-schedule")
def update_replenishment_scan_schedule(
    body: ReplenishmentScanScheduleUpdateRequest,
    role: Role = _MANAGE_SCAN_SCHEDULE,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """更新应用内定时扫描配置（仅 planner）：启用/暂停、每日时间与观察日。

    Args:
        body: `{enabled, dailyTime, asOf?}`（拒绝未知字段）。
        role: 通过 manage_scan_schedule 权限校验的角色（仅 planner）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的更新后定时配置（含下次执行时间）。

    Raises:
        BadRequestError: 每日时间格式非法等校验失败。
    """
    with translate_domain_errors():
        view = service.update_replenishment_scan_schedule(
            enabled=body.enabled,
            daily_time=body.daily_time,
            as_of=body.as_of,
            role=role,
        )
    return ok(serialize_replenishment_scan_schedule(view))


@router.get("/dashboard/overview")
def dashboard_overview(
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回供应链计划看板概览（建议数、审批路由分布、待审批数、最近运行）。

    Returns:
        统一响应包装的看板概览。
    """
    with translate_domain_errors():
        overview = service.dashboard_overview()
    return ok(serialize_dashboard(overview))


@router.post("/control-plane/route")
def route_control_plane(
    body: ControlPlaneRouteRequest,
    role: Role = _RUN,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """控制面路由判定（Tab0 控制面板）：风险分级 → 策略矩阵 → 写动作账本。

    Raises:
        BadRequestError: 金额/动作/模块非法或没有生效策略版本。
    """
    with translate_domain_errors():
        result = service.route_control_plane_action(
            module=body.module,
            action=body.action,
            amount=body.amount,
            agent=body.agent,
            target=body.target,
            autonomy_level=body.autonomy_level,
        )
    return ok(serialize_control_plane_route(result))


@router.get("/runs")
def list_runs(
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回运行历史（按创建时间倒序分页）。

    Returns:
        统一响应包装的分页运行摘要列表。
    """
    page, page_size = pagination
    with translate_domain_errors():
        runs = service.list_runs()
    ordered = _newest_first(
        runs, lambda run: run.created_at, lambda run: run.run_id or ""
    )
    return ok(
        paginate(
            [serialize_run_summary(run) for run in ordered],
            page=page,
            page_size=page_size,
        )
    )


@router.get("/runs/{runId}")
def get_run(
    runId: str,
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
    llm_explanation_enabled: bool = Depends(get_llm_explanation_enabled),
) -> dict[str, Any]:
    """返回运行详情：摘要 + 决策 + 供应商推荐 + 最新检查点。

    Raises:
        NotFoundError: 运行记录不存在。
    """
    with translate_domain_errors():
        run = service.get_run(runId)
        if run is None:
            raise NotFoundError("运行记录不存在")
        checkpoint = service.get_run_checkpoint(runId)
    return ok(
        serialize_run_detail(
            run, checkpoint, llm_explanation_enabled=llm_explanation_enabled
        )
    )


@router.get("/drafts")
def list_drafts(
    status: DraftStatus | None = Query(default=None),
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回补货草稿列表（可按状态过滤，按创建时间倒序分页）。

    Args:
        status: 草稿状态过滤条件。
        pagination: 分页参数。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的分页草稿列表。
    """
    page, page_size = pagination
    with translate_domain_errors():
        drafts = service.list_drafts()
    if status is not None:
        drafts = [draft for draft in drafts if draft.status == status]
    ordered = _newest_first(
        drafts, lambda draft: draft.created_at, lambda draft: draft.draft_id or ""
    )
    return ok(
        paginate(
            [serialize_draft(draft) for draft in ordered], page=page, page_size=page_size
        )
    )


@router.get("/drafts/{draftId}")
def get_draft(
    draftId: str,
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回草稿详情（含关联运行的决策明细、推荐理由与解释文本）。

    Raises:
        NotFoundError: 补货草稿不存在。
    """
    with translate_domain_errors():
        draft = service.get_draft(draftId)
        if draft is None:
            raise NotFoundError("补货草稿不存在")
        run = service.get_run(draft.run_id) if draft.run_id else None
    return ok(serialize_draft_detail(draft, run))


@router.get("/approvals")
def list_approvals(
    status: ApprovalStatus | None = Query(default=None),
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回审批列表（可按状态过滤，按创建时间倒序分页）。

    Returns:
        统一响应包装的分页审批单列表。
    """
    page, page_size = pagination
    with translate_domain_errors():
        approvals = service.list_approvals()
    if status is not None:
        approvals = [item for item in approvals if item.status == status]
    ordered = _newest_first(
        approvals,
        lambda item: item.created_at,
        lambda item: item.approval_id or "",
    )
    return ok(
        paginate(
            [
                serialize_approval(
                    item, run_id=service.find_run_id_for_approval(item)
                )
                for item in ordered
            ],
            page=page,
            page_size=page_size,
        )
    )


@router.get("/purchase-orders")
def list_purchase_orders(
    sku: str | None = Query(default=None),
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回采购订单列表（可按 SKU 过滤，按创建时间倒序分页）。

    Returns:
        统一响应包装的分页采购订单列表。
    """
    page, page_size = pagination
    with translate_domain_errors():
        orders = service.list_purchase_orders(sku=sku)
    ordered = _newest_first(
        orders, lambda po: po.created_at, lambda po: po.po_id or ""
    )
    return ok(
        paginate(
            [serialize_purchase_order(po) for po in ordered],
            page=page,
            page_size=page_size,
        )
    )


@router.get("/purchase-orders/{poId}")
def get_purchase_order(
    poId: str,
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回采购订单详情（状态、ERP 回执、PO 号、到货跟踪 ETA/状态）。

    Raises:
        NotFoundError: 采购订单不存在。
    """
    with translate_domain_errors():
        order = service.get_purchase_order(poId)
        if order is None:
            raise NotFoundError("采购订单不存在")
    return ok(serialize_purchase_order(order))


@router.get("/ledger")
def list_ledger(
    actionType: ActionType | None = Query(default=None),
    risk: RiskLevel | None = Query(default=None),
    result: str | None = Query(default=None),
    object_filter: str | None = Query(default=None, alias="object"),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """查询动作账本：支持过滤、分页，并返回同过滤条件下的聚合计数。

    Raises:
        BadRequestError: 开始日期晚于结束日期。
    """
    page, page_size = pagination
    if date_from is not None and date_to is not None and date_from > date_to:
        raise BadRequestError("开始日期不能晚于结束日期")
    object_type, object_id = _parse_object_filter(object_filter)
    filters = LedgerFilter(
        action_type=actionType,
        risk_level=risk,
        result=result,
        object_type=object_type,
        object_id=object_id,
        start_date=date_from,
        end_date=date_to,
    )
    with translate_domain_errors():
        queried = service.query_ledger(filters)
    ordered = _newest_first(
        queried.entries,
        lambda entry: entry.created_at,
        lambda entry: entry.record_id or 0,
    )
    payload = paginate(
        [serialize_ledger_entry(entry) for entry in ordered],
        page=page,
        page_size=page_size,
    )
    payload["aggregate"] = {
        "total": queried.aggregate.total,
        "byResult": dict(queried.aggregate.by_result),
        "byRisk": dict(queried.aggregate.by_risk),
    }
    return ok(payload)


@router.get("/policy-versions")
def list_policy_versions(
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """返回策略版本列表与当前生效版本（分页）。

    Returns:
        统一响应包装的分页策略版本，附带 `activeVersion`。
    """
    page, page_size = pagination
    with translate_domain_errors():
        view = service.list_policy_versions()
    serialized = serialize_policy_versions(view)
    payload = paginate(serialized["items"], page=page, page_size=page_size)
    payload["activeVersion"] = serialized["activeVersion"]
    return ok(payload)


@router.post("/runs")
def create_run(
    body: RunCreateRequest,
    role: Role = _RUN,
    service: SupplyChainService = Depends(get_service),
    llm_explanation_enabled: bool = Depends(get_llm_explanation_enabled),
) -> dict[str, Any]:
    """运行一次补货决策（FR-019～FR-038、FR-041）。

    Args:
        body: 运行参数（sku、asOf、idempotencyKey、可选 autonomyLevel）。
        role: 通过 run 权限校验的角色（planner/buyer）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的运行详情（含决策、状态、停止原因、推荐供应商与检查点）。
    """
    with translate_domain_errors():
        run = service.run_replenishment(
            sku=body.sku,
            as_of=body.as_of,
            idempotency_key=body.idempotency_key,
            role=role,
            autonomy_level=body.autonomy_level,
        )
        checkpoint = service.get_run_checkpoint(run.run_id)
    return ok(
        serialize_run_detail(
            run, checkpoint, llm_explanation_enabled=llm_explanation_enabled
        )
    )


@router.post("/drafts/{draftId}/purchase-orders")
def create_purchase_order_from_draft(
    draftId: str,
    role: Role = _RUN,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """由补货草稿生成采购订单（含审批单，幂等，FR-027/029/032）。

    Raises:
        NotFoundError: 补货草稿不存在。
    """
    with translate_domain_errors():
        if service.get_draft(draftId) is None:
            raise NotFoundError("补货草稿不存在")
        order = service.create_purchase_order_from_draft(draftId, role=role)
    return ok(serialize_purchase_order(order))


@router.post("/approvals/{approvalId}/approve")
def approve_approval(
    approvalId: str,
    role: Role = _APPROVE,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """批准待审批审批单（仅 planner，FR-029/032/036）。

    Raises:
        NotFoundError: 审批单不存在。
    """
    with translate_domain_errors():
        if service.get_approval(approvalId) is None:
            raise NotFoundError("审批单不存在")
        approval = service.approve_approval(approvalId, role=role)
        run_id = service.find_run_id_for_approval(approval)
    return ok(serialize_approval(approval, run_id=run_id))


@router.post("/approvals/{approvalId}/reject")
def reject_approval(
    approvalId: str,
    role: Role = _REJECT,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """驳回待审批审批单（仅 planner，并终止关联运行，FR-032/036）。

    Raises:
        NotFoundError: 审批单不存在。
    """
    with translate_domain_errors():
        if service.get_approval(approvalId) is None:
            raise NotFoundError("审批单不存在")
        approval = service.reject_approval(approvalId, role=role)
        run_id = service.find_run_id_for_approval(approval)
    return ok(serialize_approval(approval, run_id=run_id))


@router.post("/runs/{runId}/explanation")
def generate_run_explanation(
    runId: str,
    role: Role = _RUN,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """为终态运行生成并保存可选 LLM 解释（planner/buyer）。

    Args:
        runId: 运行记录 ID。
        role: 通过 run 权限校验的角色（planner/buyer）。
        service: 请求级供应链应用服务。

    Returns:
        统一响应包装的解释结果（runId/mode/text/guarded/replacedClaims/degraded/
        message/model/savedAt/requestedBy）。

    Raises:
        NotFoundError: 运行记录不存在。
        ConflictError: 开关未开启或运行非终态（409/40900）。
    """
    with translate_domain_errors():
        if service.get_run(runId) is None:
            raise NotFoundError("运行记录不存在")
        explanation = service.generate_run_llm_explanation(runId, role=role)
    return ok(serialize_llm_explanation(explanation))


@router.post("/runs/{runId}/resume")
def resume_run(
    runId: str,
    body: ResumeRequest | None = None,
    role: Role = _RESUME,
    service: SupplyChainService = Depends(get_service),
    llm_explanation_enabled: bool = Depends(get_llm_explanation_enabled),
) -> dict[str, Any]:
    """审批通过后续跑运行：写 ERP 并生成到货跟踪（仅 planner，FR-035/037）。

    Args:
        runId: 运行记录 ID。
        body: 可选请求体，`asOf` 缺省取服务器当天日期。
        role: 通过 resume 权限校验的角色（仅 planner）。
        service: 请求级供应链应用服务。

    Raises:
        NotFoundError: 运行记录不存在。
    """
    as_of = body.as_of if body is not None and body.as_of is not None else date.today()
    with translate_domain_errors():
        if service.get_run(runId) is None:
            raise NotFoundError("运行记录不存在")
        run = service.resume_run(runId, as_of, role=role)
        checkpoint = service.get_run_checkpoint(run.run_id)
    return ok(
        serialize_run_detail(
            run, checkpoint, llm_explanation_enabled=llm_explanation_enabled
        )
    )


@router.post("/policy-versions/{version}/rollback")
def rollback_policy_version(
    version: str,
    role: Role = _ROLLBACK,
    service: SupplyChainService = Depends(get_service),
) -> dict[str, Any]:
    """回滚到指定已登记策略版本（仅 planner，FR-039）。

    Raises:
        NotFoundError: 策略版本不存在。
    """
    with translate_domain_errors():
        versions = service.list_policy_versions().versions
        if not any(item.version == version for item in versions):
            raise NotFoundError("策略版本不存在")
        policy = service.rollback_policy_version(version, role=role)
    return ok(serialize_policy_version(policy, active=True))
