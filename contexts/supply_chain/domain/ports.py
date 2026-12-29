"""供应链领域端口定义（Protocol）：只读数据、ERP 读写与控制面仓储端口，仅依赖标准库与领域模型。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Protocol, runtime_checkable

from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    Approval,
    AutonomyLevel,
    Draft,
    ERPReceipt,
    IdempotencyRecord,
    InTransitItem,
    InventorySnapshot,
    LedgerAggregate,
    LedgerFilter,
    PolicyVersion,
    PurchaseOrder,
    PurchaseOrderRequest,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
    ReplenishmentRule,
    ReplenishmentScan,
    ReplenishmentScanContext,
    ReplenishmentScanItem,
    ReplenishmentScanSchedule,
    Role,
    Run,
    RunCheckpoint,
    SupplierQuote,
    User,
)


@runtime_checkable
class SalesRepository(Protocol):
    """销量数据端口：按 SKU 与观察日返回日均销量，缺失返回 None。"""

    def daily_avg(self, sku: str, as_of: date) -> Decimal | None:
        """返回日均销量；数据缺失时返回 None（触发 missing_sales）。"""
        ...


@runtime_checkable
class InventoryRepository(Protocol):
    """库存数据端口：返回库存快照。"""

    def get_inventory(self, sku: str) -> InventorySnapshot:
        """返回 SKU 的库存快照（现状、FBA、预留、不可用）。"""
        ...


@runtime_checkable
class InTransitRepository(Protocol):
    """在途货件端口：返回调拨在途列表。"""

    def list_transfers(self, sku: str) -> list[InTransitItem]:
        """返回 SKU 的在途货件（货件号、状态、预计可售日、数量）。"""
        ...


@runtime_checkable
class RuleRepository(Protocol):
    """补货规则端口：返回 SKU 的交期、安全天数、MOQ、箱规与成本。"""

    def get_rule(self, sku: str) -> ReplenishmentRule:
        """返回 SKU 的补货规则参数。"""
        ...


@runtime_checkable
class SupplierRepository(Protocol):
    """供应商端口：返回 SKU 的候选供应商报价。"""

    def list_suppliers(self, sku: str) -> list[SupplierQuote]:
        """返回 SKU 的候选供应商报价列表（含合规状态）。"""
        ...


@runtime_checkable
class ReplenishmentRecommendationRepository(Protocol):
    """补货参考清单端口：列出 ERP 建议补货量大于 0 的待补货 SKU 条目。"""

    def list_replenishment_items(
        self, limit: int | None = None
    ) -> list[ReplenishmentReferenceItem]:
        """返回去重后的待补货 SKU 条目；limit 非空时最多返回 limit 个。"""
        ...


@runtime_checkable
class ReplenishmentScanContextRepository(Protocol):
    """补货扫描批量数据端口：一次预读补货清单与商品/库存/在途/供应商主数据快照。"""

    def load_scan_context(self) -> ReplenishmentScanContext:
        """返回当前扫描所需的批量主数据快照（不逐 SKU 重复读取全表接口）。"""
        ...


@runtime_checkable
class ReplenishmentScanRepository(Protocol):
    """补货扫描批次与明细仓储端口。"""

    def get_scan(self, scan_id: str) -> ReplenishmentScan | None:
        """按扫描 ID 查询批次，不存在返回 None。"""
        ...

    def get_latest_completed_scan(self) -> ReplenishmentScan | None:
        """返回最近一次成功（completed）的扫描批次，不存在返回 None。"""
        ...

    def get_running_scan(self) -> ReplenishmentScan | None:
        """返回当前运行中（running）的扫描批次，不存在返回 None。"""
        ...

    def save_scan(self, scan: ReplenishmentScan) -> ReplenishmentScan:
        """新增或覆盖保存扫描批次并返回持久化结果。"""
        ...

    def list_scans(
        self, *, limit: int, offset: int = 0
    ) -> list[ReplenishmentScan]:
        """按开始时间与 ID 倒序分页列出扫描批次。"""
        ...

    def count_scans(self) -> int:
        """返回扫描批次总数。"""
        ...

    def save_items(self, items: Sequence[ReplenishmentScanItem]) -> None:
        """批量保存扫描明细；同一批次 SKU 重复时抛 ValueError。"""
        ...

    def get_item(self, scan_id: str, sku: str) -> ReplenishmentScanItem | None:
        """按批次与 SKU 查询单条明细，不存在返回 None。"""
        ...

    def list_items(
        self,
        scan_id: str,
        *,
        status: ReplenishmentItemStatus | None = None,
        has_decision: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[ReplenishmentScanItem]:
        """按批次列出明细（保持写入顺序），可按状态/是否有决策结果过滤并分页。"""
        ...

    def count_items(
        self,
        scan_id: str,
        *,
        status: ReplenishmentItemStatus | None = None,
        has_decision: bool = False,
    ) -> int:
        """统计批次明细数量，可按状态/是否有决策结果过滤。"""
        ...

    def delete_scan(self, scan_id: str) -> bool:
        """删除批次及其全部明细；批次不存在返回 False。"""
        ...

    def mark_running_scans_failed(self, message: str) -> int:
        """把遗留运行中批次标记为失败并记录原因，返回受影响批次数。"""
        ...


@runtime_checkable
class ReplenishmentScanScheduleRepository(Protocol):
    """补货定时扫描配置仓储端口（单行配置）。"""

    def get_schedule(self) -> ReplenishmentScanSchedule | None:
        """返回定时扫描配置；不存在返回 None。"""
        ...

    def save_schedule(self, schedule: ReplenishmentScanSchedule) -> ReplenishmentScanSchedule:
        """新增或覆盖保存定时扫描配置并返回持久化结果。"""
        ...


@runtime_checkable
class ERPPort(Protocol):
    """ERP 读写端口：采购单回读与写入（写入实现默认不触网，真实写入受开关保护）。"""

    def get_purchase_order(self, po_no: str) -> PurchaseOrder | None:
        """按 ERP PO 号回读采购单，不存在返回 None。"""
        ...

    def list_purchase_orders(self, sku: str) -> list[PurchaseOrder]:
        """列出 SKU 在 ERP 中的采购单。"""
        ...

    def create_purchase_order(self, request: PurchaseOrderRequest) -> ERPReceipt:
        """创建采购单；ERP 做主数据与数量权威校验并返回回执。"""
        ...

    def submit_purchase_order(self, po_no: str) -> ERPReceipt:
        """提交采购单审批/确认并返回回执。"""
        ...

    def place_purchase_order(self, po_no: str) -> ERPReceipt:
        """下单；同幂等键只生成一次 PO 号，重复调用返回同一回执。"""
        ...


@runtime_checkable
class UserRepository(Protocol):
    """用户仓储端口：按用户名查询、新增与列出演示账号。"""

    def get_by_username(self, username: str) -> User | None:
        """按用户名查询用户，不存在返回 None。"""
        ...

    def insert(self, user: User) -> User:
        """新增用户并返回带主键的持久化结果；用户名重复时抛 ValueError。"""
        ...

    def list(self) -> list[User]:
        """列出全部用户。"""
        ...


@runtime_checkable
class DraftRepository(Protocol):
    """补货草稿仓储端口：按 ID、列表、保存与按幂等键查询。"""

    def get(self, draft_id: str) -> Draft | None:
        """按草稿 ID 查询，不存在返回 None。"""
        ...

    def list(self) -> list[Draft]:
        """列出全部草稿。"""
        ...

    def save(self, draft: Draft) -> Draft:
        """新增或覆盖保存草稿并返回持久化结果。"""
        ...

    def find_by_idempotency_key(self, key: str) -> Draft | None:
        """按幂等键查询草稿，不存在返回 None。"""
        ...


@runtime_checkable
class PurchaseOrderRepository(Protocol):
    """采购订单仓储端口：按 ID、列表、保存与按 ERP PO 号查询。"""

    def get(self, po_id: str) -> PurchaseOrder | None:
        """按订单 ID 查询，不存在返回 None。"""
        ...

    def list(self, *, sku: str | None = None) -> list[PurchaseOrder]:
        """列出采购订单，可按 SKU 过滤。"""
        ...

    def save(self, order: PurchaseOrder) -> PurchaseOrder:
        """新增或覆盖保存采购订单并返回持久化结果。"""
        ...

    def find_by_po_no(self, po_no: str) -> PurchaseOrder | None:
        """按 ERP PO 号查询采购订单，不存在返回 None。"""
        ...


@runtime_checkable
class ApprovalRepository(Protocol):
    """审批仓储端口：按 ID、列表、保存与按订单查询。"""

    def get(self, approval_id: str) -> Approval | None:
        """按审批单 ID 查询，不存在返回 None。"""
        ...

    def list(self) -> list[Approval]:
        """列出全部审批单。"""
        ...

    def save(self, approval: Approval) -> Approval:
        """新增或覆盖保存审批单并返回持久化结果。"""
        ...

    def find_by_po(self, po_id: str) -> list[Approval]:
        """查询某采购订单关联的全部审批单。"""
        ...


@runtime_checkable
class ActionLedgerRepository(Protocol):
    """动作账本仓储端口：追加记录、按条件查询与聚合。"""

    def append(self, entry: ActionLedgerEntry) -> ActionLedgerEntry:
        """追加一条动作账本记录并返回带记录 ID 的结果。"""
        ...

    def query(self, filters: LedgerFilter) -> list[ActionLedgerEntry]:
        """按过滤条件查询账本记录（时间过滤仅作用于 created_at）。"""
        ...

    def aggregate(self, filters: LedgerFilter) -> LedgerAggregate:
        """按过滤条件聚合总数、按结果计数与按风险计数。"""
        ...


@runtime_checkable
class RunRepository(Protocol):
    """运行记录仓储端口：运行记录与检查点的保存与读取。"""

    def get(self, run_id: str) -> Run | None:
        """按运行 ID 查询，不存在返回 None。"""
        ...

    def list(self) -> list[Run]:
        """列出全部运行记录。"""
        ...

    def save(self, run: Run) -> Run:
        """新增或覆盖保存运行记录并返回持久化结果。"""
        ...

    def save_checkpoint(self, checkpoint: RunCheckpoint) -> RunCheckpoint:
        """保存运行检查点并返回持久化结果。"""
        ...

    def get_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """取运行的最新检查点，不存在返回 None。"""
        ...


@runtime_checkable
class DemoDataResetRepository(Protocol):
    """演示数据重置仓储端口：清空供应链运行链路数据（单事务）。"""

    def clear_run_pipeline_data(self) -> dict[str, int]:
        """清空运行/检查点/草稿/审批/采购单/动作账本/幂等键并返回各表删除数。"""
        ...


@runtime_checkable
class LLMExplanationPort(Protocol):
    """可选 LLM 解释端口：只改写确定性解释文本，不修改任何数字与结论。"""

    def explain(self, *, system_prompt: str, user_prompt: str) -> str:
        """调用解释模型并返回文本；失败抛出具体异常由应用层降级处理。"""
        ...


@runtime_checkable
class IdempotencyKeyRepository(Protocol):
    """幂等键仓储端口：查询与登记。"""

    def get(self, key: str) -> IdempotencyRecord | None:
        """按幂等键查询记录，不存在返回 None。"""
        ...

    def insert(self, record: IdempotencyRecord) -> IdempotencyRecord:
        """登记幂等键；同键同载荷返回已有记录，同键异载荷抛 IdempotencyConflictError。"""
        ...


@runtime_checkable
class PolicyVersionRepository(Protocol):
    """策略版本仓储端口：当前版本读取、列表、登记、激活、回滚与实时切换自治档。"""

    def get_active(self) -> PolicyVersion:
        """返回当前生效的策略版本。"""
        ...

    def list(self) -> list[PolicyVersion]:
        """列出全部策略版本。"""
        ...

    def register(self, version: PolicyVersion) -> PolicyVersion:
        """登记新策略版本（不自动激活）。"""
        ...

    def activate(self, version: str, *, role: Role) -> PolicyVersion:
        """激活指定已登记版本（要求 planner 权限）。"""
        ...

    def rollback(self, version: str, *, role: Role) -> PolicyVersion:
        """回滚到指定已登记版本（要求 planner 权限）。"""
        ...

    def set_autonomy(self, level: AutonomyLevel, *, role: Role) -> PolicyVersion:
        """实时切换当前生效版本的全局默认自治档并持久化。"""
        ...
