"""ERP 广告只读适配器：读取 ad-traffic 维度事实与 ad-report 汇总。

说明：
- 仅使用 ERP 已验证的参数：dimension、limit、offset、date_from/date_to、store_id、campaign_id、sku；
- currency 与 attribution_window_days 不是 ERP 合法查询参数（会返回 400），在拉取后本地过滤；
- ERP 响应不返回 fact_id/business_date/store_id/store_name/sku/listing_id，
  相关字段保留 None 不伪造；
- 不提供任何广告写操作；凭据与 token 不出现在异常或日志中。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from contexts.ads_operations.domain.models import (
    AdCampaign,
    AdDimension,
    AdReportSummary,
    AdsDataSourceError,
    AdTrafficFetchResult,
    AdTrafficQuery,
    AdTrafficRow,
)

TOKEN_PATH = "/api/auth-server/oauth/access-token"
TRAFFIC_PATH = "/api/v1/ad-traffic"
REPORT_PATH = "/api/v1/ad-report"
TOKEN_REFRESH_MARGIN_SECONDS = 60


class AdErpError(AdsDataSourceError):
    """ERP 广告数据适配器异常基类。"""


class AdErpConfigurationError(AdErpError):
    """ERP 凭据缺失。"""


class AdErpResponseError(AdErpError):
    """ERP HTTP 失败、业务码非 0 或响应结构不符合预期。"""


def _optional_int(value: Any) -> int | None:
    """宽松解析整数；缺失、布尔或非法值返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    return number


def _int_or_zero(value: Any) -> int:
    """解析整数指标；缺失或非法返回 0。"""
    parsed = _optional_int(value)
    return parsed if parsed is not None else 0


def _text_or_none(value: Any) -> str | None:
    """去除空白文本；空值返回 None（自动投放关键词缺失时保持 None，不填活动名）。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


class AdErpHttpClient:
    """ERP HTTP 客户端：token 缓存、错误脱敏与统一 GET JSON。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = 30.0,
        tls_verify: bool = True,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._app_id = app_id
        self._app_secret = app_secret
        self._client = client or httpx.Client(timeout=timeout, verify=tls_verify)
        self._owns_client = client is None
        self._clock = clock
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = threading.Lock()

    def close(self) -> None:
        """关闭内部创建的 httpx 客户端。"""
        if self._owns_client:
            self._client.close()

    def _url(self, path: str) -> str:
        """拼接完整请求 URL。"""
        return f"{self._base_url}{path}"

    def _get_token(self) -> str:
        """获取并缓存 access_token（过期前按余量刷新）。"""
        with self._token_lock:
            now = self._clock()
            if self._token is not None and now < self._token_expires_at:
                return self._token
            if not self._app_id.strip() or not self._app_secret.strip():
                raise AdErpConfigurationError("ERP appId/appSecret are not configured")
            try:
                response = self._client.post(
                    self._url(TOKEN_PATH),
                    json={"appId": self._app_id, "appSecret": self._app_secret},
                )
            except httpx.HTTPError as exc:
                raise AdErpResponseError(
                    f"{TOKEN_PATH} request failed: {exc.__class__.__name__}"
                ) from exc
            if response.status_code >= 400:
                raise AdErpResponseError(f"{TOKEN_PATH} failed with HTTP {response.status_code}")
            try:
                payload = response.json()
            except ValueError as exc:
                raise AdErpResponseError(f"{TOKEN_PATH} returned invalid JSON") from exc
            if not isinstance(payload, Mapping) or payload.get("code") not in (0, "0"):
                raise AdErpResponseError(f"{TOKEN_PATH} authentication failed")
            data = payload.get("data")
            if not isinstance(data, Mapping):
                raise AdErpResponseError(f"{TOKEN_PATH} response missing data")
            token = data.get("access_token")
            if not token or not str(token).strip():
                raise AdErpResponseError(f"{TOKEN_PATH} response missing access_token")
            expires_in = _optional_int(data.get("expires_in")) or 7200
            margin = (
                TOKEN_REFRESH_MARGIN_SECONDS
                if expires_in > 2 * TOKEN_REFRESH_MARGIN_SECONDS
                else 0
            )
            self._token = str(token)
            self._token_expires_at = now + max(expires_in - margin, 0)
            return self._token

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """发起只读 GET 并返回 JSON；HTTP/业务错误转为脱敏异常。"""
        token = self._get_token()
        try:
            response = self._client.get(
                self._url(path),
                params=dict(params or {}),
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise AdErpResponseError(f"{path} request failed: {exc.__class__.__name__}") from exc
        if response.status_code >= 400:
            raise AdErpResponseError(f"{path} failed with HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise AdErpResponseError(f"{path} returned invalid JSON") from exc
        if isinstance(payload, Mapping) and "code" in payload:
            code = payload.get("code")
            if code not in (0, "0"):
                message = str(payload.get("message") or "").strip()
                raise AdErpResponseError(f"{path} returned business code {code}: {message}")
        return payload


class ErpAdTrafficAdapter:
    """ERP 广告只读端口实现：ad-traffic 分页读取 + ad-report 汇总。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        page_size: int = 100,
        max_pages: int = 20,
        timeout: float = 30.0,
        tls_verify: bool = True,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = AdErpHttpClient(
            base_url,
            app_id,
            app_secret,
            client=client,
            clock=clock,
            timeout=timeout,
            tls_verify=tls_verify,
        )
        self._page_size = max(1, min(int(page_size), 100))
        self._max_pages = max(1, int(max_pages))

    def close(self) -> None:
        """释放底层 HTTP 客户端。"""
        self._http.close()

    @staticmethod
    def _parse_row(item: Mapping[str, Any], dimension: AdDimension) -> AdTrafficRow:
        """把 ERP ad-traffic 条目解析为领域行（缺失字段不伪造）。"""
        return AdTrafficRow(
            dimension=dimension.value,
            campaign_id=_int_or_zero(item.get("campaign_id")),
            campaign_name=str(item.get("campaign_name") or "").strip(),
            keyword_text=_text_or_none(item.get("keyword_text")),
            match_type=_text_or_none(item.get("match_type")),
            search_term=_text_or_none(item.get("search_term")),
            placement=_text_or_none(item.get("placement")),
            currency=_text_or_none(item.get("currency")),
            attribution_window_days=_optional_int(item.get("attribution_window_days")),
            impressions=_int_or_zero(item.get("impressions")),
            clicks=_int_or_zero(item.get("clicks")),
            attributed_orders=_int_or_zero(item.get("attributed_orders")),
            spend_cents=_int_or_zero(item.get("spend_cents")),
            attributed_sales_cents=_int_or_zero(item.get("attributed_sales_cents")),
            fact_count=_int_or_zero(item.get("fact_count")),
        )

    def fetch_traffic(self, query: AdTrafficQuery) -> AdTrafficFetchResult:
        """分页读取 ad-traffic，并按本地 currency / attribution_window_days 过滤。

        Args:
            query: 广告查询条件。

        Returns:
            解析后的行、ERP total、拉取行数与是否因最大页数截断。

        Raises:
            AdErpResponseError: ERP 请求失败或返回结构非法。
            AdErpConfigurationError: 缺少 ERP 凭据。
        """
        params: dict[str, Any] = {
            "dimension": query.dimension.value,
            "limit": self._page_size,
        }
        if query.date_from is not None and query.date_to is not None:
            params["date_from"] = query.date_from.isoformat()
            params["date_to"] = query.date_to.isoformat()
        if query.store_id and query.store_id.strip():
            params["store_id"] = query.store_id.strip()
        if query.campaign_id and str(query.campaign_id).strip():
            params["campaign_id"] = str(query.campaign_id).strip()
        if query.sku and query.sku.strip():
            params["sku"] = query.sku.strip()
        expected_currency = (query.currency or "").strip().upper() or None
        expected_window = query.attribution_window_days

        rows: list[AdTrafficRow] = []
        offset = 0
        total: int | None = None
        raw_fetched = 0
        truncated = False
        dropped_by_currency = 0
        dropped_by_window = 0
        for page in range(self._max_pages):
            page_params = {**params, "offset": offset}
            payload = self._http.get_json(TRAFFIC_PATH, page_params)
            if not isinstance(payload, Mapping):
                raise AdErpResponseError(f"{TRAFFIC_PATH} response is not an object")
            items = payload.get("items")
            if not isinstance(items, list):
                raise AdErpResponseError(f"{TRAFFIC_PATH} response missing items list")
            total = _optional_int(payload.get("total"))
            raw_fetched += len(items)
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                row = self._parse_row(item, query.dimension)
                # 币种行值规范化后再比较，避免小写/空白币种行被静默丢弃（与分组层 upper 口径一致）
                row_currency = (row.currency or "").strip().upper()
                if expected_currency is not None and row_currency != expected_currency:
                    dropped_by_currency += 1
                    continue
                if expected_window is not None and row.attribution_window_days != expected_window:
                    dropped_by_window += 1
                    continue
                rows.append(row)
            offset += len(items)
            if not items:
                break
            if total is not None:
                if offset >= total:
                    break
            elif len(items) < self._page_size:
                break
            if page == self._max_pages - 1:
                if total is None or offset < total:
                    truncated = True
        if total is not None and offset < total:
            truncated = True
        return AdTrafficFetchResult(
            rows=rows,
            total=total,
            fetched=raw_fetched,
            truncated=truncated,
            dropped_by_currency=dropped_by_currency,
            dropped_by_window=dropped_by_window,
        )

    def fetch_report(self, granularity: str = "month") -> AdReportSummary:
        """读取 ad-report 汇总报表；仅支持 granularity=month/day。"""
        if granularity not in ("month", "day"):
            raise ValueError("granularity must be month or day")
        payload = self._http.get_json(REPORT_PATH, {"granularity": granularity})
        if not isinstance(payload, Mapping):
            raise AdErpResponseError(f"{REPORT_PATH} response is not an object")
        summary = payload.get("summary")
        summary_map = summary if isinstance(summary, Mapping) else {}
        raw_rows = summary_map.get("rows")
        rows: list[list[Any]] = []
        if isinstance(raw_rows, list):
            for item in raw_rows:
                if isinstance(item, list):
                    rows.append(list(item))
        raw_metrics = payload.get("metrics")
        metrics = list(raw_metrics) if isinstance(raw_metrics, list) else []
        raw_headers = summary_map.get("headers")
        headers = [str(item) for item in raw_headers] if isinstance(raw_headers, list) else []
        return AdReportSummary(
            granularity=granularity,
            source_count=_int_or_zero(payload.get("source_count")),
            metrics=metrics,
            headers=headers,
            rows=rows,
        )

    def count_traffic_records(self) -> int:
        """读取 ad-traffic 总记录数：只请求 limit=1 首页并取 total，不拉取全部行。"""
        payload = self._http.get_json(
            TRAFFIC_PATH,
            {"dimension": AdDimension.KEYWORDS.value, "limit": 1, "offset": 0},
        )
        if not isinstance(payload, Mapping):
            raise AdErpResponseError(f"{TRAFFIC_PATH} response is not an object")
        total = _optional_int(payload.get("total"))
        if total is None:
            raise AdErpResponseError(f"{TRAFFIC_PATH} response missing total")
        return total

    def fetch_campaigns(self, limit: int = 100) -> list[AdCampaign]:
        """读取 ad-traffic 第一页并按 campaign_id 去重保序返回活动列表。"""
        clamped = max(1, min(int(limit), 100))
        payload = self._http.get_json(
            TRAFFIC_PATH,
            {
                "dimension": AdDimension.KEYWORDS.value,
                "limit": clamped,
                "offset": 0,
            },
        )
        if not isinstance(payload, Mapping):
            raise AdErpResponseError(f"{TRAFFIC_PATH} response is not an object")
        items = payload.get("items")
        if not isinstance(items, list):
            raise AdErpResponseError(f"{TRAFFIC_PATH} response missing items list")
        seen: set[int] = set()
        campaigns: list[AdCampaign] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            campaign_id = _optional_int(item.get("campaign_id"))
            if campaign_id is None or campaign_id <= 0 or campaign_id in seen:
                continue
            seen.add(campaign_id)
            campaigns.append(
                AdCampaign(
                    campaign_id=campaign_id,
                    campaign_name=str(item.get("campaign_name") or "").strip(),
                )
            )
        return campaigns
