"""ERP 只读 HTTP 适配器：token 缓存、分页查询与供应链只读/采购单回读端口映射。

说明：
- 只读接口按 `docs/ERP接口测试记录.xlsx` 记录实现，离线测试通过 httpx.MockTransport 桩验证；
- 不记录、不回显 appSecret 与 access_token；
- ERP 主数据不落库，每次调用实时读取。
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    DataSourceError,
    InTransitItem,
    InventorySnapshot,
    PurchaseOrder,
    PurchaseOrderStatus,
    ReplenishmentReferenceItem,
    ReplenishmentRule,
    ReplenishmentScanContext,
    SupplierQuote,
)

TOKEN_PATH = "/api/auth-server/oauth/access-token"
TOKEN_REFRESH_MARGIN_SECONDS = 60
SALES_WINDOW_DAYS = 30

_CONFIRMED_TRANSFER_STATES = {
    "confirmed",
    "in_transit",
    "in-transit",
    "shipped",
    "已确认",
    "在途",
    "运输中",
    "已发货",
    "调拨中",
}
_RECEIVED_TRANSFER_STATES = {
    "received",
    "completed",
    "已接收",
    "已入库",
    "已完成",
    "已签收",
}
_INACTIVE_QUOTE_STATUSES = {
    "expired",
    "invalid",
    "disabled",
    "void",
    "cancelled",
    "canceled",
    "作废",
    "失效",
    "停用",
    "过期",
}
_INACTIVE_SUPPLIER_KEYWORDS = ("停用", "禁用", "冻结", "注销", "终止")
_INACTIVE_SUPPLIER_EN = ("disabled", "inactive", "suspended", "terminated")


class ErpError(DataSourceError):
    """ERP 适配器异常基类。"""


class ErpConfigurationError(ErpError):
    """ERP 配置缺失或非法（如缺少 appId/appSecret）。"""


class ErpResponseError(ErpError):
    """ERP 响应异常（HTTP 错误、业务码失败或返回结构不符合预期）。"""


def _to_decimal(value: Any, *, field: str = "value", default: Decimal | None = None) -> Decimal:
    """将 ERP 数值（数字或字符串）转为 Decimal。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is not None:
            return default
        raise ErpResponseError(f"missing numeric field: {field}")
    if isinstance(value, bool):
        raise ErpResponseError(f"invalid numeric field: {field}")
    if isinstance(value, Decimal):
        return value
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ErpResponseError(f"invalid numeric field: {field}") from exc
    if not result.is_finite():
        raise ErpResponseError(f"invalid numeric field: {field}")
    return result


def _to_int(value: Any, *, field: str = "value", default: int | None = None) -> int:
    """将 ERP 整数字段（数字或字符串）转为 int。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is not None:
            return default
        raise ErpResponseError(f"missing integer field: {field}")
    if isinstance(value, bool):
        raise ErpResponseError(f"invalid integer field: {field}")
    number = _to_decimal(value, field=field)
    if number != number.to_integral_value():
        raise ErpResponseError(f"invalid integer field: {field}")
    return int(number)


def _optional_int(value: Any) -> int | None:
    """宽松解析分页元数据整数；缺失或非法返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    return int(number)


def _parse_date(value: Any, *, field: str = "date", strict: bool = True) -> date | None:
    """解析 ISO 日期/时间字符串为 date；strict=False 时非法值返回 None。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip().replace("/", "-")
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        if not strict:
            return None
        raise ErpResponseError(f"invalid {field}") from exc


def _extract_items(payload: Any, path: str) -> list[Any]:
    """兼容顶层 {items}、{code,data:{items}} 与直接数组三种返回结构。"""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping):
        items = payload.get("items")
        if isinstance(items, list):
            return items
        data = payload.get("data")
        if isinstance(data, Mapping) and isinstance(data.get("items"), list):
            return data["items"]
        if isinstance(data, list):
            return data
    raise ErpResponseError(f"{path} response has no items list")


def _check_business_code(payload: Any, path: str) -> None:
    """若响应包含业务码 envelope（code 字段），非 0 视为失败。"""
    if isinstance(payload, Mapping) and "code" in payload:
        code = payload.get("code")
        if code not in (0, "0"):
            message = str(payload.get("message") or "").strip()
            raise ErpResponseError(f"{path} returned business code {code}: {message}")


def _pagination_meta(payload: Any) -> Mapping[str, Any]:
    """取顶层或 data 内的分页元数据。"""
    if not isinstance(payload, Mapping):
        return {}
    data = payload.get("data")
    if isinstance(data, Mapping):
        return data
    return payload


def _item_list(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """读取订单/调拨明细列表；兼容 JSON 字符串与空值。"""
    raw = row.get("item_list")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, Mapping)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, Mapping)]
    return []


def _line_sku(line: Mapping[str, Any]) -> str:
    """从明细行取 SKU（兼容常见别名字段）。"""
    for key in ("sku", "product_sku", "seller_sku"):
        value = line.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _line_quantity(line: Mapping[str, Any], *, prefer_in_transit: bool = False) -> int:
    """从明细行取数量；调拨场景优先取在途数量。"""
    keys = ("in_transit_quantity", "quantity") if prefer_in_transit else ("quantity", "qty")
    for key in keys:
        if key in line and line.get(key) is not None:
            return _to_int(line.get(key), field=key, default=0)
    return 0


def _is_cancelled_order(order: Mapping[str, Any]) -> bool:
    """识别取消订单（状态文本/状态码包含取消或 cancel）。"""
    for key in ("status_text", "status", "order_status"):
        value = order.get(key)
        if isinstance(value, str):
            text = value.strip()
            if "取消" in text or "cancel" in text.lower():
                return True
    return False


def _normalize_transfer_status(raw: str) -> str:
    """将 ERP 调拨状态归一为领域可识别状态（confirmed/received/cancelled）。"""
    text = raw.strip()
    low = text.lower()
    if low in _CONFIRMED_TRANSFER_STATES:
        return "confirmed"
    if low in _RECEIVED_TRANSFER_STATES:
        return "received"
    if "取消" in text or "cancel" in low:
        return "cancelled"
    if any(keyword in text for keyword in ("签收", "入库", "接收", "完成")):
        return "received"
    if any(keyword in text for keyword in ("在途", "运输", "发货", "确认")):
        return "confirmed"
    return low


def _quote_enabled(row: Mapping[str, Any]) -> bool:
    """解析报价 enabled 标记；缺失时视为启用。"""
    if "enabled" not in row or row.get("enabled") is None:
        return True
    value = row.get("enabled")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, Decimal)):
        return bool(value)
    text = str(value).strip().lower()
    return text in {"true", "1", "yes", "y", "enabled", "生效", "有效"}


def _supplier_compliance(status: str | None) -> str:
    """供应商主数据状态映射为合规标记：仅正常状态返回 ok。"""
    if status is None:
        return "unverified"
    text = str(status).strip()
    low = text.lower()
    if any(keyword in text for keyword in _INACTIVE_SUPPLIER_KEYWORDS):
        return "inactive"
    if any(keyword in low for keyword in _INACTIVE_SUPPLIER_EN):
        return "inactive"
    return "ok"


def _parse_replenishment_reference_row(
    row: Mapping[str, Any],
) -> ReplenishmentReferenceItem | None:
    """解析补货参考清单行；SKU 为空或建议补货量缺失/非法/非正时返回 None。"""
    sku = str(row.get("sku") or "").strip()
    if not sku:
        return None
    raw_qty = row.get("suggested_qty")
    if raw_qty is None or isinstance(raw_qty, bool):
        return None
    try:
        suggested = Decimal(str(raw_qty).strip())
    except (InvalidOperation, ValueError):
        return None
    if not suggested.is_finite() or suggested <= 0:
        return None
    daily_sales: Decimal | None = None
    raw_daily = row.get("daily_sales")
    if raw_daily is not None and not isinstance(raw_daily, bool):
        try:
            parsed_daily = Decimal(str(raw_daily).strip())
        except (InvalidOperation, ValueError):
            parsed_daily = None
        if parsed_daily is not None and parsed_daily.is_finite():
            daily_sales = parsed_daily
    return ReplenishmentReferenceItem(
        sku=sku,
        suggested_qty=suggested,
        daily_sales=daily_sales,
        urgency=str(row.get("urgency") or "").strip(),
        status_text=str(row.get("status_text") or "").strip(),
        suggested_purchase_date=_parse_date(
            row.get("suggested_purchase_date"),
            field="suggested_purchase_date",
            strict=False,
        ),
        safety_days=_optional_int(row.get("safety_days")),
    )


def _map_purchase_order_status(raw_status: str) -> PurchaseOrderStatus:
    """ERP 采购单状态文本映射为领域采购单状态。"""
    text = raw_status.strip()
    low = text.lower()
    if not text:
        return PurchaseOrderStatus.PENDING_APPROVAL
    if any(keyword in text for keyword in ("拒绝", "驳回")) or "reject" in low:
        return PurchaseOrderStatus.REJECTED
    if (
        any(keyword in text for keyword in ("取消", "作废", "失败"))
        or any(keyword in low for keyword in ("cancel", "void", "fail"))
    ):
        return PurchaseOrderStatus.FAILED
    if any(
        keyword in text for keyword in ("已确认", "已下单", "已完成", "已审核", "已通过", "已采购")
    ) or any(
        keyword in low for keyword in ("confirmed", "placed", "completed", "approved", "ordered")
    ):
        return PurchaseOrderStatus.CONFIRMED
    if any(
        keyword in text for keyword in ("待提交", "待审批", "审批中", "待审核", "草稿", "已提交")
    ) or any(keyword in low for keyword in ("pending", "draft", "submitted", "submitting")):
        return PurchaseOrderStatus.PENDING_APPROVAL
    return PurchaseOrderStatus.FAILED


def _purchase_order_from_row(
    row: Mapping[str, Any], preferred_sku: str | None = None
) -> PurchaseOrder:
    """将 ERP 采购单查询行映射为领域 PurchaseOrder（回读/幂等校验用）。"""
    po_no = str(row.get("order_sn") or row.get("po_no") or "").strip()
    if not po_no:
        raise ErpResponseError("purchase order missing order_sn")
    lines = _item_list(row)
    if preferred_sku:
        sku = preferred_sku.strip()
    elif lines:
        sku = next((_line_sku(line) for line in lines if _line_sku(line)), "")
    else:
        sku = str(row.get("sku") or "").strip()
    if not sku:
        raise ErpResponseError(f"purchase order {po_no} missing sku")

    matching_lines = [line for line in lines if _line_sku(line) == sku]
    if matching_lines:
        quantity = sum(_line_quantity(line) for line in matching_lines)
    else:
        quantity = _to_int(row.get("quantity"), field="quantity", default=0)
    if quantity <= 0:
        raise ErpResponseError(f"purchase order {po_no} quantity must be positive")

    amount_raw = row.get("amount")
    amount = (
        _to_decimal(amount_raw, field="amount")
        if amount_raw is not None and str(amount_raw).strip()
        else None
    )
    line_cost: Decimal | None = None
    for line in matching_lines:
        for key in ("unit_price", "unit_cost", "price"):
            if line.get(key) is not None:
                line_cost = _to_decimal(line.get(key), field=key)
                break
        if line_cost is not None:
            break
    if line_cost is None:
        for key in ("unit_cost", "unit_price"):
            if row.get(key) is not None:
                line_cost = _to_decimal(row.get(key), field=key)
                break
    if line_cost is not None:
        unit_cost = line_cost
    elif amount is not None:
        unit_cost = amount / Decimal(quantity)
    else:
        unit_cost = Decimal("0")
    cargo_value = amount if amount is not None else unit_cost * Decimal(quantity)

    supplier_id = str(
        row.get("supplier_id") or row.get("supplier_code") or row.get("supplier_name") or ""
    ).strip()
    if not supplier_id:
        raise ErpResponseError(f"purchase order {po_no} missing supplier")
    currency = str(row.get("purchase_currency") or row.get("currency") or "CNY").strip() or "CNY"
    order_date = _parse_date(
        row.get("order_time") or row.get("created_at"), field="order_time"
    )
    if order_date is None:
        raise ErpResponseError(f"purchase order {po_no} missing order_time")
    eta = _parse_date(row.get("planned_arrival"), field="planned_arrival", strict=False)
    idempotency_key = str(row.get("custom_order_sn") or row.get("idempotency_key") or po_no)
    po_id = str(row.get("id") or po_no).strip()
    status = _map_purchase_order_status(str(row.get("status_text") or row.get("status") or ""))
    return PurchaseOrder(
        po_id=po_id,
        sku=sku,
        supplier_id=supplier_id,
        quantity=quantity,
        unit_cost=unit_cost,
        cargo_value=cargo_value,
        currency=currency,
        approval_route=ApprovalRoute.AUTO,
        policy_version="v1",
        idempotency_key=idempotency_key,
        order_date=order_date,
        status=status,
        po_no=po_no,
        eta=eta,
    )


class ErpHttpClient:
    """ERP HTTP 客户端：token 缓存、统一错误处理与 limit/offset 分页迭代。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        page_size: int = 100,
        timeout: float = 10.0,
        tls_verify: bool = True,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._app_id = app_id
        self._app_secret = app_secret
        self._client = client or httpx.Client(timeout=timeout, verify=tls_verify)
        self._owns_client = client is None
        self._clock = clock
        self._page_size = max(int(page_size), 1)
        self._token: str | None = None
        self._token_expires_at = 0.0
        # 批量扫描可并发调用销量查询，token 刷新需要互斥避免重复取令牌。
        self._token_lock = threading.Lock()

    def close(self) -> None:
        """关闭内部创建的 httpx 客户端。"""
        if self._owns_client:
            self._client.close()

    def _url(self, path: str) -> str:
        """拼接完整 URL。"""
        return f"{self._base_url}{path}"

    def _decode_json(self, response: httpx.Response, path: str) -> Any:
        """解析 JSON 响应；非法 JSON 统一转为适配器异常。"""
        try:
            return response.json()
        except ValueError as exc:
            raise ErpResponseError(f"{path} returned invalid JSON") from exc

    def _raise_for_status(self, response: httpx.Response, path: str) -> None:
        """HTTP 状态码 >=400 时抛出不含凭据的异常。"""
        if response.status_code >= 400:
            raise ErpResponseError(f"{path} failed with HTTP {response.status_code}")

    def _get_token(self) -> str:
        """获取并缓存 access_token，过期前按余量刷新（并发调用加锁互斥）。"""
        with self._token_lock:
            now = self._clock()
            if self._token is not None and now < self._token_expires_at:
                return self._token
            if not self._app_id.strip() or not self._app_secret.strip():
                raise ErpConfigurationError("ERP appId/appSecret are not configured")
            try:
                response = self._client.post(
                    self._url(TOKEN_PATH),
                    json={"appId": self._app_id, "appSecret": self._app_secret},
                )
            except httpx.HTTPError as exc:
                raise ErpResponseError(
                    f"{TOKEN_PATH} request failed: {exc.__class__.__name__}"
                ) from exc
            self._raise_for_status(response, TOKEN_PATH)
            payload = self._decode_json(response, TOKEN_PATH)
            if not isinstance(payload, Mapping) or payload.get("code") not in (0, "0"):
                raise ErpResponseError(f"{TOKEN_PATH} authentication failed")
            data = payload.get("data")
            if not isinstance(data, Mapping):
                raise ErpResponseError(f"{TOKEN_PATH} response missing data")
            token = data.get("access_token")
            if not token or not str(token).strip():
                raise ErpResponseError(f"{TOKEN_PATH} response missing access_token")
            expires_in = _optional_int(data.get("expires_in")) or 7200
            margin = (
                TOKEN_REFRESH_MARGIN_SECONDS
                if expires_in > 2 * TOKEN_REFRESH_MARGIN_SECONDS
                else 0
            )
            self._token = str(token)
            self._token_expires_at = now + max(expires_in - margin, 0)
            return self._token

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        """携带 Bearer token 发起 HTTP 请求并返回 JSON；检查 HTTP 状态与业务码。"""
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
            raise ErpResponseError(f"{path} request failed: {exc.__class__.__name__}") from exc
        self._raise_for_status(response, path)
        payload = self._decode_json(response, path)
        _check_business_code(payload, path)
        return payload

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """发起认证 GET 请求。"""
        return self.request_json("GET", path, params=params)

    def post_json(
        self, path: str, json_body: Mapping[str, Any] | None = None
    ) -> Any:
        """发起认证 POST 请求。"""
        return self.request_json("POST", path, json_body=json_body or {})

    def iter_items(
        self, path: str, params: Mapping[str, Any] | None = None
    ) -> Iterator[Mapping[str, Any]]:
        """按 limit/offset 翻页迭代 items，直到 total/pages 耗尽或返回空页。"""
        base_params = dict(params or {})
        offset = 0
        while True:
            page_params = {**base_params, "limit": self._page_size, "offset": offset}
            payload = self.get_json(path, page_params)
            items = _extract_items(payload, path)
            for item in items:
                if isinstance(item, Mapping):
                    yield item
            if not items:
                return
            offset += len(items)
            meta = _pagination_meta(payload)
            total = _optional_int(meta.get("total"))
            if total is not None and offset >= total:
                return
            pages = _optional_int(meta.get("pages"))
            page_no = _optional_int(meta.get("page"))
            if pages is not None and page_no is not None and page_no >= pages:
                return
            if total is None and len(items) < self._page_size:
                return


class ErpReadAdapter:
    """ERP 只读适配器：实现 5 个只读端口与 ERPPort 的采购单回读方法。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        safety_days: int = 14,
        page_size: int = 100,
        timeout: float = 10.0,
        tls_verify: bool = True,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        http: ErpHttpClient | None = None,
    ) -> None:
        self._http = http or ErpHttpClient(
            base_url,
            app_id,
            app_secret,
            client=client,
            clock=clock,
            page_size=page_size,
            timeout=timeout,
            tls_verify=tls_verify,
        )
        self._safety_days = int(safety_days)

    def close(self) -> None:
        """释放底层 HTTP 客户端。"""
        self._http.close()

    def daily_avg(self, sku: str, as_of: date) -> Decimal | None:
        """汇总观察日前 30 天（含观察日）非取消订单的 SKU 销量并除以 30。"""
        start = as_of - timedelta(days=SALES_WINDOW_DAYS - 1)
        params = {
            "q": sku,
            "date_from": start.isoformat(),
            "date_to": as_of.isoformat(),
        }
        total = 0
        found = False
        for order in self._http.iter_items("/api/v1/sales-orders", params):
            if _is_cancelled_order(order):
                continue
            order_date = _parse_date(order.get("order_time"), field="order_time", strict=False)
            if order_date is not None and not (start <= order_date <= as_of):
                continue
            for line in _item_list(order):
                if _line_sku(line) != sku:
                    continue
                quantity = _line_quantity(line)
                if quantity < 0:
                    raise ErpResponseError("sales order line quantity must not be negative")
                found = True
                total += quantity
        if not found:
            return None
        return Decimal(total) / Decimal(SALES_WINDOW_DAYS)

    def _scope_available_and_reserved(self, sku: str, scope: str) -> tuple[int, int]:
        """读取指定库存 scope 的可用数量与预留数量（quantity-available）。"""
        available_total = 0
        reserved_total = 0
        params = {"inventory_scope": scope, "sku": sku}
        for row in self._http.iter_items("/api/v1/inventory", params):
            if str(row.get("sku") or "").strip() != sku:
                continue
            quantity = _to_int(row.get("quantity"), field="quantity", default=0)
            if row.get("available") is not None:
                available = _to_int(row.get("available"), field="available", default=quantity)
            else:
                available = quantity
            available_total += available
            reserved_total += quantity - available
        return available_total, reserved_total

    def get_inventory(self, sku: str) -> InventorySnapshot:
        """聚合本地/FBA 可售、预留与批次不可用库存。"""
        local_available, local_reserved = self._scope_available_and_reserved(sku, "local")
        fba_available, fba_reserved = self._scope_available_and_reserved(sku, "fba")
        unavailable = 0
        for row in self._http.iter_items("/api/v1/stock/balances"):
            if str(row.get("sku") or "").strip() != sku:
                continue
            defective = _to_int(row.get("defective"), field="defective", default=0)
            unavailable_other = _to_int(
                row.get("unavailable_other"), field="unavailable_other", default=0
            )
            unavailable += defective + unavailable_other
        return InventorySnapshot(
            on_hand_available=local_available,
            fba_available=fba_available,
            reserved=local_reserved + fba_reserved,
            unavailable=unavailable,
        )

    def _transfer_quantity_for_sku(self, row: Mapping[str, Any], sku: str) -> int | None:
        """从调拨记录取匹配 SKU 的在途数量；无匹配返回 None。"""
        lines = _item_list(row)
        if lines:
            matched = False
            total = 0
            for line in lines:
                if _line_sku(line) == sku:
                    matched = True
                    total += _line_quantity(line, prefer_in_transit=True)
            return total if matched else None
        if str(row.get("sku") or "").strip() == sku:
            return _line_quantity(row, prefer_in_transit=True)
        return None

    def _shipment_eta_map(self) -> dict[str, date]:
        """读取货件预计到达日，建立 shipment_id → ETA 映射。"""
        result: dict[str, date] = {}
        for row in self._http.iter_items("/api/v1/shipments"):
            shipment_id = str(row.get("shipment_id") or "").strip()
            if not shipment_id:
                continue
            eta = _parse_date(
                row.get("expected_arrival_date"),
                field="expected_arrival_date",
                strict=False,
            )
            if eta is not None:
                result[shipment_id] = eta
        return result

    def _transfer_eta(
        self, row: Mapping[str, Any], shipment_no: str, shipment_etas: Mapping[str, date]
    ) -> date:
        """确定调拨在途 ETA：优先调拨行字段，其次货件映射，缺失取 date.max。"""
        for key in ("expected_arrival_date", "eta", "estimated_arrival_date"):
            eta = _parse_date(row.get(key), field=key, strict=False)
            if eta is not None:
                return eta
        eta = shipment_etas.get(shipment_no)
        if eta is not None:
            return eta
        return date.max

    def list_transfers(self, sku: str) -> list[InTransitItem]:
        """读取调拨在途并关联货件 ETA，映射为 InTransitItem 列表。"""
        matched: list[tuple[Mapping[str, Any], int]] = []
        for row in self._http.iter_items("/api/v1/stock/transfers"):
            quantity = self._transfer_quantity_for_sku(row, sku)
            if quantity is not None:
                matched.append((row, quantity))
        if not matched:
            return []
        shipment_etas = self._shipment_eta_map()
        items: list[InTransitItem] = []
        for row, quantity in matched:
            shipment_no = str(
                row.get("order_sn") or row.get("shipment_id") or row.get("record_id") or ""
            ).strip()
            if not shipment_no:
                continue
            raw_state = str(row.get("state") or row.get("status") or "")
            items.append(
                InTransitItem(
                    shipment_no=shipment_no,
                    status=_normalize_transfer_status(raw_state),
                    eta=self._transfer_eta(row, shipment_no, shipment_etas),
                    quantity=quantity,
                )
            )
        return items

    def _lookup_safety_days(self, sku: str) -> int:
        """从 ERP 补货参考接口取安全天数，缺失回退配置值。"""
        for row in self._http.iter_items("/api/v1/replenishment", {"sku": sku}):
            if str(row.get("sku") or "").strip() != sku:
                continue
            if row.get("safety_days") is not None:
                return _to_int(row.get("safety_days"), field="safety_days")
        return self._safety_days

    def list_replenishment_items(
        self, limit: int | None = None
    ) -> list[ReplenishmentReferenceItem]:
        """列出 ERP 补货参考清单中建议补货量 > 0 的去重条目（保持接口顺序）。

        仅读取 ``/api/v1/replenishment``；``suggested_qty`` 缺失、非法或 <= 0 的行跳过。
        ``limit`` 非空时收集到足够数量立即停止翻页。
        """
        if limit is not None and limit <= 0:
            return []
        result: list[ReplenishmentReferenceItem] = []
        seen: set[str] = set()
        for row in self._http.iter_items("/api/v1/replenishment"):
            item = _parse_replenishment_reference_row(row)
            if item is None or item.sku in seen:
                continue
            seen.add(item.sku)
            result.append(item)
            if limit is not None and len(result) >= limit:
                break
        return result

    def load_scan_context(self) -> ReplenishmentScanContext:
        """一次分页预读补货清单与商品/库存/在途/供应商主数据，按 SKU 组装扫描快照。

        供补货扫描批量预读使用：每个整表接口只读取一次，避免逐 SKU 重复分页；
        补货清单需完整读取以收集所有行的 safety_days，再筛出 suggested_qty > 0 条目。
        """
        reference_items: list[ReplenishmentReferenceItem] = []
        seen: set[str] = set()
        safety_days_by_sku: dict[str, int] = {}
        for row in self._http.iter_items("/api/v1/replenishment"):
            sku = str(row.get("sku") or "").strip()
            if not sku:
                continue
            parsed_safety = _optional_int(row.get("safety_days"))
            if parsed_safety is not None and sku not in safety_days_by_sku:
                safety_days_by_sku[sku] = parsed_safety
            item = _parse_replenishment_reference_row(row)
            if item is None or item.sku in seen:
                continue
            seen.add(item.sku)
            reference_items.append(item)

        # 商品主数据 → 补货规则；非法或缺字段的行跳过（扫描时按规则缺失计为失败）。
        rules: dict[str, ReplenishmentRule] = {}
        for row in self._http.iter_items("/api/v1/products"):
            sku = str(row.get("sku") or "").strip()
            if not sku or sku in rules:
                continue
            try:
                lead_time_days = _to_int(
                    row.get("procurement_lead_days"), field="procurement_lead_days"
                )
                moq = _to_int(row.get("moq"), field="moq")
                carton_qty = _to_int(row.get("default_carton_qty"), field="default_carton_qty")
                unit_cost = _to_decimal(row.get("cost"), field="cost")
            except ErpResponseError:
                continue
            rules[sku] = ReplenishmentRule(
                lead_time_days=lead_time_days,
                safety_days=safety_days_by_sku.get(sku, self._safety_days),
                moq=moq,
                carton_qty=carton_qty,
                unit_cost=unit_cost,
            )

        # 库存：ERP 库存行本身不含 inventory_scope 字段，需分别按 local/fba scope 请求；
        # 每次请求汇总该 scope 下所有行的可用与预留，批次不可用单独累加。
        available_by: dict[tuple[str, str], int] = {}
        reserved_by: dict[tuple[str, str], int] = {}
        inventory_skus: set[str] = set()
        for scope in ("local", "fba"):
            for row in self._http.iter_items("/api/v1/inventory", {"inventory_scope": scope}):
                sku = str(row.get("sku") or "").strip()
                if not sku:
                    continue
                inventory_skus.add(sku)
                quantity = _to_int(row.get("quantity"), field="quantity", default=0)
                if row.get("available") is not None:
                    available = _to_int(row.get("available"), field="available", default=quantity)
                else:
                    available = quantity
                key = (sku, scope)
                available_by[key] = available_by.get(key, 0) + available
                reserved_by[key] = reserved_by.get(key, 0) + (quantity - available)
        unavailable_by: dict[str, int] = {}
        for row in self._http.iter_items("/api/v1/stock/balances"):
            sku = str(row.get("sku") or "").strip()
            if not sku:
                continue
            inventory_skus.add(sku)
            defective = _to_int(row.get("defective"), field="defective", default=0)
            unavailable_other = _to_int(
                row.get("unavailable_other"), field="unavailable_other", default=0
            )
            unavailable_by[sku] = unavailable_by.get(sku, 0) + defective + unavailable_other
        inventories = {
            sku: InventorySnapshot(
                on_hand_available=available_by.get((sku, "local"), 0),
                fba_available=available_by.get((sku, "fba"), 0),
                reserved=reserved_by.get((sku, "local"), 0)
                + reserved_by.get((sku, "fba"), 0),
                unavailable=unavailable_by.get(sku, 0),
            )
            for sku in inventory_skus
        }

        # 在途：按明细/行 SKU 分组，复用货件 ETA 与状态归一规则。
        matched_transfers: dict[str, list[tuple[Mapping[str, Any], int]]] = {}
        for row in self._http.iter_items("/api/v1/stock/transfers"):
            lines = _item_list(row)
            if lines:
                per_sku: dict[str, int] = {}
                for line in lines:
                    sku = _line_sku(line)
                    if not sku:
                        continue
                    per_sku[sku] = per_sku.get(sku, 0) + _line_quantity(
                        line, prefer_in_transit=True
                    )
                for sku, quantity in per_sku.items():
                    matched_transfers.setdefault(sku, []).append((row, quantity))
            else:
                sku = str(row.get("sku") or "").strip()
                if not sku:
                    continue
                quantity = _line_quantity(row, prefer_in_transit=True)
                matched_transfers.setdefault(sku, []).append((row, quantity))
        transfers: dict[str, list[InTransitItem]] = {}
        if matched_transfers:
            shipment_etas = self._shipment_eta_map()
            for sku, rows in matched_transfers.items():
                items: list[InTransitItem] = []
                for row, quantity in rows:
                    shipment_no = str(
                        row.get("order_sn")
                        or row.get("shipment_id")
                        or row.get("record_id")
                        or ""
                    ).strip()
                    if not shipment_no:
                        continue
                    raw_state = str(row.get("state") or row.get("status") or "")
                    items.append(
                        InTransitItem(
                            shipment_no=shipment_no,
                            status=_normalize_transfer_status(raw_state),
                            eta=self._transfer_eta(row, shipment_no, shipment_etas),
                            quantity=quantity,
                        )
                    )
                transfers[sku] = items

        # 供应商报价：按 SKU 分组，每个供应商取最新 enabled 版本并映射合规状态。
        latest_by_sku: dict[str, dict[str, tuple[int, Mapping[str, Any]]]] = {}
        for row in self._http.iter_items("/api/v1/supplier-quotes"):
            sku = str(row.get("sku") or "").strip()
            if not sku or not _quote_enabled(row):
                continue
            quote_status = str(row.get("status") or "").strip().lower()
            if quote_status in _INACTIVE_QUOTE_STATUSES:
                continue
            supplier_id = str(row.get("supplier_code") or row.get("supplier_id") or "").strip()
            if not supplier_id:
                continue
            version = _to_int(row.get("version"), field="version", default=0)
            by_supplier = latest_by_sku.setdefault(sku, {})
            existing = by_supplier.get(supplier_id)
            if existing is None or version > existing[0]:
                by_supplier[supplier_id] = (version, row)
        suppliers_by_sku: dict[str, list[SupplierQuote]] = {}
        if latest_by_sku:
            supplier_status = self._supplier_status_map()
            for sku, latest in latest_by_sku.items():
                quotes: list[SupplierQuote] = []
                for supplier_id in sorted(latest):
                    _version, row = latest[supplier_id]
                    quotes.append(
                        SupplierQuote(
                            supplier_id=supplier_id,
                            compliance=_supplier_compliance(supplier_status.get(supplier_id)),
                            unit_price=_to_decimal(row.get("unit_price"), field="unit_price"),
                            lead_time_days=_to_int(row.get("lead_days"), field="lead_days"),
                            quality_note=None,
                            moq=_to_int(row.get("minimum_quantity"), field="minimum_quantity"),
                        )
                    )
                suppliers_by_sku[sku] = quotes

        return ReplenishmentScanContext(
            reference_items=reference_items,
            rules=rules,
            inventories=inventories,
            transfers=transfers,
            suppliers=suppliers_by_sku,
        )

    def get_rule(self, sku: str) -> ReplenishmentRule:
        """读取产品主数据的交期/MOQ/箱规/成本，并结合安全天数生成规则。"""
        product: Mapping[str, Any] | None = None
        for row in self._http.iter_items("/api/v1/products", {"sku": sku}):
            if str(row.get("sku") or "").strip() == sku:
                product = row
                break
        if product is None:
            raise ErpResponseError(f"product not found for sku: {sku}")
        lead_time_days = _to_int(
            product.get("procurement_lead_days"), field="procurement_lead_days"
        )
        moq = _to_int(product.get("moq"), field="moq")
        carton_qty = _to_int(product.get("default_carton_qty"), field="default_carton_qty")
        unit_cost = _to_decimal(product.get("cost"), field="cost")
        return ReplenishmentRule(
            lead_time_days=lead_time_days,
            safety_days=self._lookup_safety_days(sku),
            moq=moq,
            carton_qty=carton_qty,
            unit_cost=unit_cost,
        )

    def _supplier_status_map(self) -> dict[str, str]:
        """读取供应商主数据，建立 supplier_code → 状态文本映射。"""
        result: dict[str, str] = {}
        for row in self._http.iter_items("/api/v1/suppliers"):
            supplier_code = str(row.get("supplier_code") or row.get("id") or "").strip()
            if not supplier_code:
                continue
            status = str(row.get("status_text") or row.get("status") or "").strip()
            result[supplier_code] = status
        return result

    def list_suppliers(self, sku: str) -> list[SupplierQuote]:
        """读取 SKU 报价（每个供应商取最新 enabled 版本）并结合主数据判定合规状态。"""
        latest: dict[str, tuple[int, Mapping[str, Any]]] = {}
        for row in self._http.iter_items("/api/v1/supplier-quotes", {"sku": sku}):
            if str(row.get("sku") or "").strip() != sku:
                continue
            if not _quote_enabled(row):
                continue
            quote_status = str(row.get("status") or "").strip().lower()
            if quote_status in _INACTIVE_QUOTE_STATUSES:
                continue
            supplier_id = str(row.get("supplier_code") or row.get("supplier_id") or "").strip()
            if not supplier_id:
                continue
            version = _to_int(row.get("version"), field="version", default=0)
            existing = latest.get(supplier_id)
            if existing is None or version > existing[0]:
                latest[supplier_id] = (version, row)
        if not latest:
            return []
        supplier_status = self._supplier_status_map()
        result: list[SupplierQuote] = []
        for supplier_id in sorted(latest):
            _version, row = latest[supplier_id]
            result.append(
                SupplierQuote(
                    supplier_id=supplier_id,
                    compliance=_supplier_compliance(supplier_status.get(supplier_id)),
                    unit_price=_to_decimal(row.get("unit_price"), field="unit_price"),
                    lead_time_days=_to_int(row.get("lead_days"), field="lead_days"),
                    quality_note=None,
                    moq=_to_int(row.get("minimum_quantity"), field="minimum_quantity"),
                )
            )
        return result

    def get_purchase_order(self, po_no: str) -> PurchaseOrder | None:
        """按 ERP 采购单号回读并映射为领域 PurchaseOrder；不存在返回 None。"""
        for row in self._http.iter_items("/api/v1/purchase-orders", {"order_sn": po_no}):
            if str(row.get("order_sn") or "").strip() == po_no:
                return _purchase_order_from_row(row)
        return None

    def list_purchase_orders(self, sku: str) -> list[PurchaseOrder]:
        """列出包含指定 SKU 的 ERP 采购单（服务端 q + 本地明细精确过滤）。"""
        result: list[PurchaseOrder] = []
        for row in self._http.iter_items("/api/v1/purchase-orders", {"q": sku}):
            lines = _item_list(row)
            if lines:
                if not any(_line_sku(line) == sku for line in lines):
                    continue
            elif str(row.get("sku") or "").strip() != sku:
                continue
            result.append(_purchase_order_from_row(row, preferred_sku=sku))
        return result
