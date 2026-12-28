"""利润与对账 ERP 只读 HTTP 适配器：令牌缓存、分页限额、字段映射与错误脱敏。"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from contexts.profit_recon.domain.evidence import SalesReturn
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    HistoricalFx,
    OrderEconomics,
    SalesOrder,
)

TOKEN_PATH = "/api/auth-server/oauth/access-token"
TOKEN_REFRESH_MARGIN_SECONDS = 60


class ProfitErpError(RuntimeError):
    """利润 ERP 适配器异常基类。"""


class ProfitErpConfigurationError(ProfitErpError):
    """ERP appId/appSecret 缺失。"""


class ProfitErpResponseError(ProfitErpError):
    """HTTP、业务码或 JSON 结构不符合预期（消息不含凭据）。"""


class ProfitErpLimitError(ProfitErpError):
    """分页超过查询上限，应缩小日期范围或筛选条件。"""


def _to_decimal(value: Any) -> Decimal | None:
    """把金额（字符串或数值）转为有限 Decimal；缺失或非法返回 None，不补零。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _to_minor(value: Any) -> int | None:
    """把分币整数转为 int；字符串整数或整数浮点可接受，其余返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            decimal_value = Decimal(text)
        except InvalidOperation:
            return None
        return (
            int(decimal_value)
            if decimal_value.is_finite() and decimal_value == int(decimal_value)
            else None
        )
    return None


def _to_date(value: Any) -> date | None:
    """解析 ISO 日期/日期时间字符串，失败返回 None。"""
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("/", "-")
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _map_economics(raw: Any) -> OrderEconomics | None:
    """解析 economics；缺任意必需金额字段时返回 None，由领域按缺明细处理。"""
    if not isinstance(raw, Mapping):
        return None
    gross = _to_minor(raw.get("gross_cents"))
    fee = _to_minor(raw.get("fee_cents"))
    refund = _to_minor(raw.get("refund_cents"))
    settlement = _to_minor(raw.get("settlement_cents"))
    if None in (gross, fee, refund, settlement):
        return None
    cogs_raw = raw.get("cogs_cny_cents")
    cogs = None if cogs_raw is None else _to_minor(cogs_raw)
    fx_rate = _to_decimal(raw.get("fx_cny_per_usd"))
    return OrderEconomics(
        gross_minor=int(gross),  # type: ignore[arg-type]
        fee_minor=int(fee),  # type: ignore[arg-type]
        refund_minor=int(refund),  # type: ignore[arg-type]
        settlement_minor=int(settlement),  # type: ignore[arg-type]
        cogs_cny_minor=cogs,
        fx_cny_per_usd=fx_rate,
    )


def _map_order(row: Mapping[str, Any], sku: str | None = None) -> SalesOrder | None:
    """把 ERP 订单行映射为领域 SalesOrder；缺关键日期或币种的行跳过。"""
    record_id = str(row.get("id") or row.get("order_sn") or "").strip()
    order_sn = str(row.get("order_sn") or "").strip()
    currency = str(row.get("currency") or "").strip()
    order_date = _to_date(row.get("order_time"))
    if not record_id or not order_sn or not currency or order_date is None:
        return None
    return SalesOrder(
        record_id=record_id,
        order_sn=order_sn,
        currency=currency,
        order_date=order_date,
        economics=_map_economics(row.get("economics")),
        sku=sku,
    )


def _order_has_sku(row: Mapping[str, Any], sku: str) -> bool:
    """订单 item_list 含目标 SKU 返回 True；列表缺失时信任 q 查询结果。"""
    lines = row.get("item_list")
    if not isinstance(lines, list) or not lines:
        return True
    return any(
        isinstance(line, Mapping) and str(line.get("sku") or "").strip() == sku for line in lines
    )


def _map_receivable(row: Mapping[str, Any]) -> AccountReceivable:
    """把 ERP 应收行映射为领域模型；null/空字段保留 None。"""
    raw_sn = row.get("order_sn")
    order_sn = str(raw_sn).strip() if raw_sn is not None and str(raw_sn).strip() else None
    raw_currency = row.get("currency")
    currency = (
        str(raw_currency).strip()
        if raw_currency is not None and str(raw_currency).strip()
        else None
    )
    vouchers_raw = row.get("voucher_ids")
    voucher_ids = (
        tuple(str(item) for item in vouchers_raw if item is not None)
        if isinstance(vouchers_raw, list)
        else ()
    )
    raw_period = row.get("period")
    period = None
    if isinstance(raw_period, Mapping):
        start = _to_date(raw_period.get("start") or raw_period.get("start_date"))
        end = _to_date(raw_period.get("end") or raw_period.get("end_date"))
        if start is not None and end is not None:
            try:
                period = AccountingPeriod(start, end)
            except ValueError:
                period = None
    return AccountReceivable(
        record_id=str(row.get("id") or row.get("order_sn") or ""),
        order_sn=order_sn,
        currency=currency,
        due_amount=_to_decimal(row.get("due_amount")),
        source_resource=str(row.get("source_resource") or "").strip(),
        transaction_type=str(row.get("transaction_type")).strip()
        if row.get("transaction_type") is not None
        else None,
        period=period,
        recorded_paid=_to_decimal(row.get("recorded_paid")),
        reversed_amount=_to_decimal(row.get("reversed_amount")),
        balance=_to_decimal(row.get("balance")),
        evidence_status=str(row.get("evidence_status")).strip()
        if row.get("evidence_status") is not None
        else None,
        voucher_ids=voucher_ids,
        resolution_due_on=_to_date(row.get("resolution_due_on")),
    )


def _map_fx(row: Mapping[str, Any]) -> HistoricalFx | None:
    """把历史汇率行映射为领域模型；rate 缺失/非法返回 None。"""
    rate = _to_decimal(row.get("rate"))
    if rate is None:
        return None
    fx_date = _to_date(row.get("date") or row.get("fx_date"))
    raw_source = row.get("source") or row.get("fx_source")
    source = str(raw_source).strip() if raw_source is not None else None
    base = str(row.get("base_currency") or "USD").strip().upper()
    quote = str(row.get("quote_currency") or "CNY").strip().upper()
    return HistoricalFx(
        rate=rate, fx_date=fx_date, source=source, base_currency=base, quote_currency=quote
    )


def _text_or_none(value: Any) -> str | None:
    """把原始字段转为去空白文本；缺失、布尔或容器类型返回 None。"""
    if value is None or isinstance(value, bool) or isinstance(value, (Mapping, list, tuple)):
        return None
    text = str(value).strip()
    return text if text else None


def _refund_view_text(value: Any) -> str | None:
    """解析 refund_view 金额：真实接口为 {amount, currency} 对象，也兼容标量。"""
    if isinstance(value, Mapping):
        return _text_or_none(value.get("amount"))
    return _text_or_none(value)


def _map_sales_return(row: Mapping[str, Any]) -> SalesReturn | None:
    """把退货单行映射为领域证据模型；缺退货单号时跳过。"""
    return_no = str(row.get("return_no") or row.get("id") or "").strip()
    if not return_no:
        return None
    refund_view = row.get("refund_view")
    view = refund_view if isinstance(refund_view, Mapping) else {}
    order_ref = (
        _text_or_none(row.get("order_sn"))
        or _text_or_none(view.get("order_sn"))
        or _text_or_none(row.get("order_id"))
    )
    return SalesReturn(
        return_no=return_no,
        order_ref=order_ref,
        reason=_text_or_none(row.get("reason")),
        refund_amount=_to_decimal(row.get("refund_amount")),
        currency=_text_or_none(row.get("currency")),
        state=_text_or_none(row.get("state")),
        requested=_refund_view_text(view.get("requested")),
        authorized=_refund_view_text(view.get("authorized")),
        actual=_refund_view_text(view.get("actual")),
        evidence_status=_text_or_none(view.get("evidence_status")),
    )


class ProfitErpHttpClient:
    """ERP 只读 HTTP 客户端：Bearer 令牌缓存、错误脱敏、limit/offset 分页与页数上限。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        page_size: int = 100,
        timeout_seconds: float = 30.0,
        tls_verify: bool = True,
        max_pages: int | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._app_id = app_id
        self._app_secret = app_secret
        self._client = client or httpx.Client(timeout=timeout_seconds, verify=tls_verify)
        self._owns_client = client is None
        self._clock = clock
        self._page_size = max(int(page_size), 1)
        self._max_pages = max_pages
        self._token: str | None = None
        self._token_expires_at = 0.0

    def close(self) -> None:
        """关闭内部创建的 HTTP 客户端（注入客户端不关闭）。"""
        if self._owns_client:
            self._client.close()

    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    def _decode_json(self, response: httpx.Response, path: str) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise ProfitErpResponseError(f"{path} returned invalid JSON") from exc

    def _raise_for_status(self, response: httpx.Response, path: str) -> None:
        if response.status_code >= 400:
            raise ProfitErpResponseError(f"{path} failed with HTTP {response.status_code}")

    def _get_token(self) -> str:
        """获取并缓存 access_token；缺凭据时先失败，不发起请求。"""
        now = self._clock()
        if self._token is not None and now < self._token_expires_at:
            return self._token
        if not self._app_id.strip() or not self._app_secret.strip():
            raise ProfitErpConfigurationError("ERP appId/appSecret are not configured")
        try:
            response = self._client.post(
                self._url(TOKEN_PATH),
                json={"appId": self._app_id, "appSecret": self._app_secret},
            )
        except httpx.HTTPError as exc:
            raise ProfitErpResponseError(
                f"{TOKEN_PATH} request failed: {exc.__class__.__name__}"
            ) from exc
        self._raise_for_status(response, TOKEN_PATH)
        payload = self._decode_json(response, TOKEN_PATH)
        if not isinstance(payload, Mapping) or payload.get("code") not in (0, "0"):
            raise ProfitErpResponseError(f"{TOKEN_PATH} authentication failed")
        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise ProfitErpResponseError(f"{TOKEN_PATH} response missing data")
        token = data.get("access_token")
        if not token or not str(token).strip():
            raise ProfitErpResponseError(f"{TOKEN_PATH} response missing access_token")
        expires_in = data.get("expires_in")
        try:
            expires_value = int(expires_in) if expires_in is not None else 7200
        except (TypeError, ValueError):
            expires_value = 7200
        margin = (
            TOKEN_REFRESH_MARGIN_SECONDS if expires_value > 2 * TOKEN_REFRESH_MARGIN_SECONDS else 0
        )
        self._token = str(token).strip()
        self._token_expires_at = now + max(expires_value - margin, 0)
        return self._token

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        """携带 Bearer 令牌请求 JSON，校验 HTTP 状态与业务码。"""
        token = self._get_token()
        try:
            response = self._client.request(
                method,
                self._url(path),
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise ProfitErpResponseError(
                f"{path} request failed: {exc.__class__.__name__}"
            ) from exc
        self._raise_for_status(response, path)
        payload = self._decode_json(response, path)
        if (
            isinstance(payload, Mapping)
            and "code" in payload
            and payload.get("code") not in (0, "0")
        ):
            raise ProfitErpResponseError(f"{path} business error code {payload.get('code')}")
        return payload

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """发起认证 GET 请求。"""
        return self.request_json("GET", path, params=params)

    def iter_items(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        page_size: int | None = None,
    ) -> Iterator[Mapping[str, Any]]:
        """按 limit/offset 迭代 items；超过 max_pages 抛 ProfitErpLimitError。

        page_size 为 None 时使用客户端默认分页大小（现行为不变）；
        指定时仅本次调用覆盖 limit，分页协议与 max_pages 保护不变。
        """
        base_params = dict(params or {})
        limit = self._page_size if page_size is None else max(int(page_size), 1)
        offset = 0
        pages_requested = 0
        while True:
            pages_requested += 1
            if self._max_pages is not None and pages_requested > self._max_pages:
                raise ProfitErpLimitError(
                    f"{path} exceeded max pages {self._max_pages}; narrow the query range"
                )
            page_params = {**base_params, "limit": limit, "offset": offset}
            payload = self.get_json(path, page_params)
            if isinstance(payload, Mapping) and isinstance(payload.get("data"), (Mapping, list)):
                inner = payload["data"]
                payload = inner
            if isinstance(payload, Mapping) and isinstance(payload.get("items"), list):
                items = payload["items"]
                meta: Mapping[str, Any] = payload
            elif isinstance(payload, list):
                items = payload
                meta = {}
            else:
                raise ProfitErpResponseError(f"{path} response missing items")
            for item in items:
                if isinstance(item, Mapping):
                    yield item
            if not items:
                return
            offset += len(items)
            total = _to_minor(meta.get("total")) if meta else None
            if total is not None and offset >= total:
                return
            pages = _to_minor(meta.get("pages")) if meta else None
            page_no = _to_minor(meta.get("page")) if meta else None
            if pages is not None and page_no is not None and page_no >= pages:
                return
            if total is None and len(items) < limit:
                return


class ProfitReconErpAdapter:
    """利润与对账 ERP 只读适配器（实现 9 个 GET 接口）。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        page_size: int = 100,
        timeout_seconds: float = 30.0,
        tls_verify: bool = True,
        max_pages: int | None = None,
    ) -> None:
        self._http = ProfitErpHttpClient(
            base_url,
            app_id,
            app_secret,
            client=client,
            clock=clock,
            page_size=page_size,
            timeout_seconds=timeout_seconds,
            tls_verify=tls_verify,
            max_pages=max_pages,
        )

    def close(self) -> None:
        """关闭底层 HTTP 客户端。"""
        self._http.close()

    def fetch_sales_orders(
        self, skus: list[str] | tuple[str, ...], start: date, end: date
    ) -> list[SalesOrder]:
        """按 SKU 与日期区间读取订单（每个 SKU 单独查询并去重）。"""
        unique_skus: list[str] = []
        for sku in skus:
            cleaned = str(sku).strip()
            if cleaned and cleaned not in unique_skus:
                unique_skus.append(cleaned)
        orders: list[SalesOrder] = []
        seen: set[str] = set()
        for sku in unique_skus:
            params = {
                "q": sku,
                "date_from": start.isoformat(),
                "date_to": end.isoformat(),
                "view": "full",
            }
            for row in self._http.iter_items("/api/v1/sales-orders", params):
                if not _order_has_sku(row, sku):
                    continue
                order = _map_order(row, sku)
                if order is None or order.record_id in seen:
                    continue
                seen.add(order.record_id)
                orders.append(order)
        return orders

    def fetch_receivables(
        self, period: AccountingPeriod, order_sn: str | None = None
    ) -> list[AccountReceivable]:
        """读取应收账款记录；真实接口不接受 date_from/date_to，仅按可选订单号过滤。

        未传 order_sn 时分页受客户端最大页数限制保护，超过上限抛 ProfitErpLimitError。
        """
        params: dict[str, Any] = {}
        if order_sn is not None and order_sn.strip():
            params["order_sn"] = order_sn.strip()
        return [
            _map_receivable(row)
            for row in self._http.iter_items("/api/v1/accounts-receivable", params)
        ]

    def fetch_order_fx(self, record_id: str, order_sn: str) -> HistoricalFx | None:
        """读取单据历史汇率；rate 缺失返回 None（由领域阻断）。"""
        params = {"order_sn": order_sn} if order_sn.strip() else {}
        for row in self._http.iter_items("/api/v1/exchange-rates/history", params):
            row_sn = str(row.get("order_sn") or "").strip()
            row_id = str(row.get("order_id") or "").strip()
            if row_sn == order_sn.strip() or row_id == str(record_id).strip():
                fx = _map_fx(row)
                if fx is not None:
                    return fx
        return None

    def fetch_sales_report(
        self,
        kind: str = "profit",
        granularity: str = "month",
        *,
        sku: str | None = None,
        date_from: date | str | None = None,
        date_to: date | str | None = None,
        store_name: str | None = None,
        site: str | None = None,
    ) -> Mapping[str, Any]:
        """读取服务端销售/利润汇总，供报表口径对照。"""
        params: dict[str, Any] = {"kind": kind, "granularity": granularity}
        for key, value in (
            ("sku", sku),
            ("store_name", store_name),
            ("site", site),
            ("date_from", date_from.isoformat() if isinstance(date_from, date) else date_from),
            ("date_to", date_to.isoformat() if isinstance(date_to, date) else date_to),
        ):
            if value is not None and str(value).strip():
                params[key] = value
        payload = self._http.get_json("/api/v1/sales-report", params)
        if isinstance(payload, Mapping) and isinstance(payload.get("data"), Mapping):
            payload = payload["data"]
        if not isinstance(payload, Mapping):
            raise ProfitErpResponseError("/api/v1/sales-report response is not an object")
        return payload

    def _list(
        self,
        path: str,
        filters: Mapping[str, Any] | None = None,
        *,
        page_size: int | None = None,
    ) -> list[dict[str, Any]]:
        params = {
            key: value.isoformat() if isinstance(value, date) else value
            for key, value in (filters or {}).items()
            if value is not None and (not isinstance(value, str) or value.strip())
        }
        return [
            dict(row)
            for row in self._http.iter_items(path, params, page_size=page_size)
        ]

    def fetch_exchange_rates(self, **filters: Any) -> list[dict[str, Any]]:
        """读取未来生效汇率配置（不用于历史订单）。"""
        return self._list("/api/v1/exchange-rates", filters)

    def fetch_commercial_invoices(
        self, *, page_size: int | None = None, **filters: Any
    ) -> list[dict[str, Any]]:
        """读取商业发票记录。

        Args:
            page_size: 可选单次分页大小（None 保持客户端默认；发票总量大时可传 100）。
            **filters: 原样传给 ERP 的查询参数（真实接口仅接受 limit/offset）。
        """
        return self._list("/api/v1/commercial-invoices", filters, page_size=page_size)

    def fetch_payables(self, **filters: Any) -> list[dict[str, Any]]:
        """读取应付账款记录。"""
        return self._list("/api/v1/accounts-payable", filters)

    def fetch_ad_traffic(self, **filters: Any) -> list[dict[str, Any]]:
        """读取店铺/活动级广告日事实。"""
        return self._list("/api/v1/ad-traffic", filters)

    def fetch_sales_returns(self, **filters: Any) -> list[dict[str, Any]]:
        """读取退货单（退款金额/退货类型）。"""
        return self._list("/api/v1/sales-returns", filters)

    def fetch_return_evidence(self, order_ids: Sequence[str]) -> list[SalesReturn]:
        """按订单 ID 逐个读取退货单并映射为退款证据模型（接口不支持日期过滤）。"""
        mapped: list[SalesReturn] = []
        seen_orders: set[str] = set()
        seen_returns: set[str] = set()
        for raw_id in order_ids:
            order_id = str(raw_id).strip()
            if not order_id or order_id in seen_orders:
                continue
            seen_orders.add(order_id)
            for row in self._list("/api/v1/sales-returns", {"order_id": order_id}):
                item = _map_sales_return(row)
                if item is None or item.return_no in seen_returns:
                    continue
                seen_returns.add(item.return_no)
                mapped.append(item)
        return mapped
