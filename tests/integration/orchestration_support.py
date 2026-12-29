"""阶段 4.4 编排集成测试支撑：临时 SQLite、可控假主数据与 Fake ERP 写适配器。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.supply_chain.application.services import SupplyChainService
from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    InTransitItem,
    InventorySnapshot,
    LedgerFilter,
    ReplenishmentReferenceItem,
    ReplenishmentRule,
    ReplenishmentScanContext,
    SupplierQuote,
)
from contexts.supply_chain.infrastructure.fake_erp_write import FakeErpWriteAdapter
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
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]
SKU = "TEE-RD-S"
AS_OF = date(2026, 3, 31)
BUDGET = Decimal("10000")


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def tee_rule() -> ReplenishmentRule:
    """TEE-RD-S 金样规则：交期 20、安全 14、MOQ 24、箱规 24、单价 39。"""
    return ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=24,
        unit_cost=Decimal("39"),
    )


def default_suppliers() -> list[SupplierQuote]:
    """默认供应商报价：SUP-B 合规。"""
    return [
        SupplierQuote(
            supplier_id="SUP-B",
            compliance="ok",
            unit_price=Decimal("39"),
            lead_time_days=18,
            quality_note=None,
            moq=24,
        )
    ]


class FakeMasterData:
    """同时实现 5 个主数据读取端口的内存假数据，可注入异常。"""

    def __init__(self) -> None:
        self.sales: dict[tuple[str, date], Decimal | None] = {(SKU, AS_OF): Decimal("4")}
        self.inventory: dict[str, InventorySnapshot] = {
            SKU: InventorySnapshot(
                on_hand_available=15,
                fba_available=70,
                reserved=90,
                unavailable=114,
            )
        }
        self.transfers: dict[str, list[InTransitItem]] = {SKU: []}
        self.rules: dict[str, ReplenishmentRule] = {SKU: tee_rule()}
        self.suppliers: dict[str, list[SupplierQuote]] = {SKU: default_suppliers()}
        self.replenishment_items: list[ReplenishmentReferenceItem] = [
            ReplenishmentReferenceItem(
                sku=SKU,
                suggested_qty=Decimal("72"),
                daily_sales=Decimal("4"),
                urgency="中",
                status_text="待处理",
                suggested_purchase_date=AS_OF,
            )
        ]
        self.errors: dict[str, Exception] = {}
        self.sku_errors: dict[tuple[str, str], Exception] = {}
        self.scan_context_calls = 0

    def _maybe_raise(self, name: str) -> None:
        if name in self.errors:
            raise self.errors[name]

    def daily_avg(self, sku: str, as_of: date) -> Decimal | None:
        """返回预设日均销量，可按方法或 (方法, SKU) 注入异常。"""
        if ("daily_avg", sku) in self.sku_errors:
            raise self.sku_errors[("daily_avg", sku)]
        self._maybe_raise("daily_avg")
        return self.sales.get((sku, as_of))

    def get_inventory(self, sku: str) -> InventorySnapshot:
        """返回预设库存快照，可注入异常。"""
        self._maybe_raise("get_inventory")
        return self.inventory[sku]

    def list_transfers(self, sku: str) -> Sequence[InTransitItem]:
        """返回预设在途列表，可注入异常。"""
        self._maybe_raise("list_transfers")
        return list(self.transfers.get(sku, []))

    def get_rule(self, sku: str) -> ReplenishmentRule:
        """返回预设补货规则，可注入异常。"""
        self._maybe_raise("get_rule")
        return self.rules[sku]

    def list_suppliers(self, sku: str) -> Sequence[SupplierQuote]:
        """返回预设供应商报价，可注入异常。"""
        self._maybe_raise("list_suppliers")
        return list(self.suppliers.get(sku, []))

    def list_replenishment_items(
        self, limit: int | None = None
    ) -> list[ReplenishmentReferenceItem]:
        """返回预设补货参考条目（去重、建议补货量必须为正），可按 limit 截断。"""
        self._maybe_raise("list_replenishment_items")
        result: list[ReplenishmentReferenceItem] = []
        seen: set[str] = set()
        for item in self.replenishment_items:
            sku = str(item.sku or "").strip()
            if not sku or sku in seen or item.suggested_qty <= 0:
                continue
            seen.add(sku)
            result.append(item)
            if limit is not None and len(result) >= max(0, limit):
                break
        return result

    def load_scan_context(self) -> ReplenishmentScanContext:
        """返回由预设数据组装的扫描批量主数据快照（可注入异常）。"""
        self.scan_context_calls += 1
        self._maybe_raise("load_scan_context")
        reference_items: list[ReplenishmentReferenceItem] = []
        seen: set[str] = set()
        for item in self.replenishment_items:
            sku = str(item.sku or "").strip()
            if not sku or sku in seen or item.suggested_qty <= 0:
                continue
            seen.add(sku)
            reference_items.append(item)
        return ReplenishmentScanContext(
            reference_items=reference_items,
            rules=dict(self.rules),
            inventories=dict(self.inventory),
            transfers=dict(self.transfers),
            suppliers=dict(self.suppliers),
        )


class Harness:
    """一次集成测试的数据库、主数据、ERP 与可按需新建的服务实例。"""

    def __init__(
        self,
        tmp_path: Path,
        *,
        master: FakeMasterData | None = None,
        erp: FakeErpWriteAdapter | None = None,
        budget: Decimal = BUDGET,
    ) -> None:
        self.db_url = f"sqlite:///{tmp_path / 'orchestration.db'}"
        command.upgrade(_alembic_config(self.db_url), "head")
        self.engine = create_db_engine(self.db_url)
        self.session_factory: sessionmaker[Session] = create_session_factory(self.engine)
        self.master = master or FakeMasterData()
        self.erp = erp or FakeErpWriteAdapter()
        self.budget = budget
        self._sessions: list[Session] = []

    def new_session(self) -> Session:
        """创建并登记一个测试会话，close 时统一关闭。"""
        session = self.session_factory()
        self._sessions.append(session)
        return session

    def service(self) -> SupplyChainService:
        """用全新会话组装应用服务（仓储各自共享该会话）。"""
        session = self.new_session()
        return SupplyChainService(
            sales=self.master,
            inventory=self.master,
            in_transit=self.master,
            rule=self.master,
            supplier=self.master,
            replenishment_source=self.master,
            scan_data=self.master,
            scans=SqlReplenishmentScanRepository(session),
            schedules=SqlReplenishmentScanScheduleRepository(session),
            scan_concurrency=1,
            scan_default_as_of=AS_OF,
            scan_timezone="Asia/Shanghai",
            erp=self.erp,
            drafts=SqlDraftRepository(session),
            purchase_orders=SqlPurchaseOrderRepository(session),
            approvals=SqlApprovalRepository(session),
            ledger=SqlActionLedgerRepository(session),
            runs=SqlRunRepository(session),
            idempotency_keys=SqlIdempotencyKeyRepository(session),
            policies=SqlPolicyVersionRepository(session),
            demo_reset=SqlDemoDataResetRepository(session),
            reset_erp_state=getattr(self.erp, "reset_state", None),
            budget=self.budget,
        )

    def session(self) -> Session:
        """供断言直接读取数据库的独立会话。"""
        return self.new_session()

    def close(self) -> None:
        """关闭全部测试会话与数据库引擎。"""
        for session in self._sessions:
            session.close()
        self.engine.dispose()

    def run_repo(self) -> SqlRunRepository:
        return SqlRunRepository(self.session())

    def draft_repo(self) -> SqlDraftRepository:
        return SqlDraftRepository(self.session())

    def po_repo(self) -> SqlPurchaseOrderRepository:
        return SqlPurchaseOrderRepository(self.session())

    def approval_repo(self) -> SqlApprovalRepository:
        return SqlApprovalRepository(self.session())

    def ledger_repo(self) -> SqlActionLedgerRepository:
        return SqlActionLedgerRepository(self.session())

    def ledger_entries(self) -> list[ActionLedgerEntry]:
        """按时间顺序返回账本全部记录。"""
        return self.ledger_repo().query(LedgerFilter())

    def idempotency_repo(self) -> SqlIdempotencyKeyRepository:
        return SqlIdempotencyKeyRepository(self.session())

    def policy_repo(self) -> SqlPolicyVersionRepository:
        return SqlPolicyVersionRepository(self.session())

    def scan_repo(self) -> SqlReplenishmentScanRepository:
        """返回绑定独立测试会话的补货扫描仓储。"""
        return SqlReplenishmentScanRepository(self.session())
