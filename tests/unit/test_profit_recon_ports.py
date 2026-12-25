"""利润与对账领域端口契约测试（离线）。"""

import inspect
from datetime import date

from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    HistoricalFx,
    SalesOrder,
)
from contexts.profit_recon.domain.ports import ProfitErpReadPort


def test_profit_erp_read_port_exposes_expected_methods() -> None:
    """ERP 只读端口均为 Protocol，并公开订单、应收、历史汇率方法。"""
    assert getattr(ProfitErpReadPort, "_is_protocol", False)
    assert list(inspect.signature(ProfitErpReadPort.fetch_sales_orders).parameters) == [
        "self",
        "skus",
        "start",
        "end",
    ]
    assert list(inspect.signature(ProfitErpReadPort.fetch_receivables).parameters) == [
        "self",
        "period",
        "order_sn",
    ]
    assert list(inspect.signature(ProfitErpReadPort.fetch_order_fx).parameters) == [
        "self",
        "record_id",
        "order_sn",
    ]


def test_structural_fake_satisfies_profit_read_port() -> None:
    """测试替身无需继承即可满足端口，用于离线应用层测试。"""

    class FakeProfitErp:
        def fetch_sales_orders(self, skus, start, end):
            return [SalesOrder("o1", "SO-1", "USD", date(2026, 1, 3))]

        def fetch_receivables(self, period, order_sn=None):
            return [AccountReceivable("ar1", "SO-1", "USD", None)]

        def fetch_order_fx(self, record_id, order_sn):
            return HistoricalFx(None, None, None)

    port: ProfitErpReadPort = FakeProfitErp()
    assert isinstance(port, ProfitErpReadPort)
    period = AccountingPeriod(date(2026, 1, 1), date(2026, 1, 31))
    assert port.fetch_sales_orders(["SKU"], period.start, period.end)[0].order_sn == "SO-1"
    assert port.fetch_receivables(period)[0].record_id == "ar1"
    assert port.fetch_order_fx("o1", "SO-1").fx_date is None
