"""阶段 4.5 Step5：OpenAPI 契约测试（与冻结接口表 docs/architecture.md §5 对齐）。"""

from __future__ import annotations

from tests.api.api_support import ApiHarness

AUTH_FREE = {
    ("post", "/api/v1/auth/login"),
    ("get", "/health"),
}

FROZEN_ROUTES = {
    ("get", "/health"),
    ("post", "/api/v1/auth/login"),
    ("post", "/api/v1/auth/logout"),
    ("get", "/api/v1/auth/me"),
    ("post", "/api/v1/auth/switch-identity"),
    ("get", "/api/v1/supply-chain/dashboard/overview"),
    ("post", "/api/v1/supply-chain/control-plane/route"),
    ("post", "/api/v1/supply-chain/demo-data/reset"),
    ("get", "/api/v1/supply-chain/decisions/demo"),
    ("get", "/api/v1/supply-chain/replenishment-candidates"),
    ("get", "/api/v1/supply-chain/replenishment-scans"),
    ("post", "/api/v1/supply-chain/replenishment-scans"),
    ("get", "/api/v1/supply-chain/replenishment-scans/{scanId}"),
    ("delete", "/api/v1/supply-chain/replenishment-scans/{scanId}"),
    ("get", "/api/v1/supply-chain/replenishment-scans/{scanId}/items"),
    ("post", "/api/v1/supply-chain/replenishment-scans/{scanId}/runs"),
    ("post", "/api/v1/supply-chain/replenishment-scans/{scanId}/retry-failed"),
    ("get", "/api/v1/supply-chain/replenishment-scan-schedule"),
    ("put", "/api/v1/supply-chain/replenishment-scan-schedule"),
    ("post", "/api/v1/supply-chain/runs"),
    ("get", "/api/v1/supply-chain/runs"),
    ("get", "/api/v1/supply-chain/runs/{runId}"),
    ("post", "/api/v1/supply-chain/runs/{runId}/explanation"),
    ("post", "/api/v1/supply-chain/runs/{runId}/resume"),
    ("get", "/api/v1/supply-chain/drafts"),
    ("get", "/api/v1/supply-chain/drafts/{draftId}"),
    ("post", "/api/v1/supply-chain/drafts/{draftId}/purchase-orders"),
    ("get", "/api/v1/supply-chain/approvals"),
    ("post", "/api/v1/supply-chain/approvals/{approvalId}/approve"),
    ("post", "/api/v1/supply-chain/approvals/{approvalId}/reject"),
    ("get", "/api/v1/supply-chain/purchase-orders"),
    ("get", "/api/v1/supply-chain/purchase-orders/{poId}"),
    ("get", "/api/v1/supply-chain/ledger"),
    ("get", "/api/v1/supply-chain/policy-versions"),
    ("post", "/api/v1/supply-chain/policy-versions/{version}/rollback"),
    ("post", "/api/v1/product-research/runs"),
    ("get", "/api/v1/product-research/runs"),
    ("get", "/api/v1/product-research/runs/{runId}"),
    ("delete", "/api/v1/product-research/runs/{runId}"),
    ("delete", "/api/v1/product-research/cache"),
    ("get", "/api/v1/product-research/cache/stats"),
    ("post", "/api/v1/profit-recon/analyses"),
    ("get", "/api/v1/profit-recon/analyses"),
    ("get", "/api/v1/profit-recon/analyses/{analysisId}"),
    ("delete", "/api/v1/profit-recon/analyses/{analysisId}"),
    ("post", "/api/v1/profit-recon/analyses/{analysisId}/explain"),
    ("post", "/api/v1/profit-recon/analyses/{analysisId}/confirm"),
    ("post", "/api/v1/profit-recon/analyses/{analysisId}/refresh"),
    ("get", "/api/v1/platform/console/overview"),
    ("post", "/api/v1/platform/control-plane/route"),
    ("get", "/api/v1/platform/control-plane/ledger"),
    ("put", "/api/v1/platform/control-plane/policy"),
    ("get", "/api/v1/platform/control-plane/policy-versions"),
    ("delete", "/api/v1/platform/control-plane/policy-versions/{version}"),
    ("post", "/api/v1/ads-operations/analyses"),
    ("get", "/api/v1/ads-operations/overview"),
    ("get", "/api/v1/ads-operations/campaigns"),
    ("get", "/api/v1/ads-operations/analyses"),
    ("get", "/api/v1/ads-operations/analyses/{analysisId}"),
    ("delete", "/api/v1/ads-operations/analyses/{analysisId}"),
    ("post", "/api/v1/ads-operations/analyses/{analysisId}/drilldown"),
    ("post", "/api/v1/ads-operations/analyses/{analysisId}/decision"),
    ("post", "/api/v1/ads-operations/analyses/{analysisId}/explain"),
    ("post", "/api/v1/ads-operations/experiments"),
    ("get", "/api/v1/ads-operations/experiments"),
    ("get", "/api/v1/ads-operations/experiments/{experimentId}"),
    ("post", "/api/v1/ads-operations/experiments/{experimentId}/approve"),
    ("post", "/api/v1/ads-operations/experiments/{experimentId}/reject"),
    ("post", "/api/v1/ads-operations/experiments/{experimentId}/execute"),
    ("post", "/api/v1/cs-operations/returns/rate"),
    ("post", "/api/v1/cs-operations/after-sales/summary"),
    ("get", "/api/v1/cs-operations/rma"),
    ("get", "/api/v1/cs-operations/rma/{rmaId}"),
    ("post", "/api/v1/cs-operations/knowledge/search"),
    ("get", "/api/v1/cs-operations/knowledge/status"),
    ("post", "/api/v1/cs-operations/drafts"),
    ("post", "/api/v1/cs-operations/c3/triage"),
    ("get", "/api/v1/cs-operations/analyses"),
    ("get", "/api/v1/cs-operations/analyses/{analysisId}"),
    ("delete", "/api/v1/cs-operations/analyses/{analysisId}"),
    ("post", "/api/v1/cs-operations/returns/root-cause"),
    ("post", "/api/v1/cs-operations/sizing/case"),
    ("post", "/api/v1/cs-operations/compliance/precheck"),
    ("get", "/api/v1/cs-operations/metrics"),
    ("get", "/api/v1/cs-operations/model-tests/cases"),
    ("post", "/api/v1/cs-operations/model-tests/runs"),
    ("get", "/api/v1/cs-operations/model-tests/runs"),
    ("get", "/api/v1/cs-operations/model-tests/runs/{runId}"),
    ("post", "/api/v1/cs-operations/model-tests/runs/{runId}/score"),
}

_HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def _operations(spec: dict) -> dict[tuple[str, str], dict]:
    """展开 OpenAPI paths 为 {(method, path): operation}。"""
    result: dict[tuple[str, str], dict] = {}
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method.lower() in _HTTP_METHODS:
                result[(method.lower(), path)] = operation
    return result


def test_openapi_paths_match_frozen_route_table(api: ApiHarness) -> None:
    """生成的路由集合与冻结接口表完全一致（无遗漏、无多余）。"""
    spec = api.app.openapi()
    operations = _operations(spec)
    assert set(operations) == FROZEN_ROUTES


def test_openapi_operation_ids_unique_and_non_empty(api: ApiHarness) -> None:
    """每个操作都有唯一非空 operationId，便于前端生成类型。"""
    operations = _operations(api.app.openapi())
    ids = [operation.get("operationId") for operation in operations.values()]
    assert all(ids)
    assert len(ids) == len(set(ids))


def test_openapi_bearer_security_applied_to_all_non_public_routes(
    api: ApiHarness,
) -> None:
    """除登录与健康检查外，所有操作都声明 HTTP Bearer 鉴权。"""
    spec = api.app.openapi()
    schemes = spec["components"]["securitySchemes"]
    assert schemes == {"HTTPBearer": {"type": "http", "scheme": "bearer"}}
    for (method, path), operation in _operations(spec).items():
        if (method, path) in AUTH_FREE:
            assert not operation.get("security"), f"{method} {path}"
        else:
            assert operation.get("security") == [{"HTTPBearer": []}], f"{method} {path}"


def test_openapi_public_route_served(api: ApiHarness) -> None:
    """通过 HTTP 可获取 OpenAPI 文档。"""
    resp = api.client.get("/openapi.json")
    assert resp.status_code == 200, resp.text
    assert resp.json()["info"]["title"]


def test_write_request_schemas_use_camel_case_fields(api: ApiHarness) -> None:
    """写操作请求体字段为 camelCase：供应链运行与选品调研发起。"""
    schemas = api.app.openapi()["components"]["schemas"]
    run_schema = schemas["RunCreateRequest"]
    assert set(run_schema["properties"]) == {
        "sku",
        "asOf",
        "idempotencyKey",
        "autonomyLevel",
    }
    assert set(run_schema["required"]) == {"sku", "asOf", "idempotencyKey"}
    resume_schema = schemas["ResumeRequest"]
    assert set(resume_schema["properties"]) == {"asOf"}
    assert "required" not in resume_schema or not resume_schema["required"]
    research_schema = schemas["ResearchRunCreateRequest"]
    assert set(research_schema["properties"]) == {
        "query",
        "marketplace",
        "language",
        "forceRefresh",
        "dataSource",
        "steps",
        "overseasSources",
        "additionalParams",
    }
    assert set(research_schema["required"]) == {"query"}
    platform_route_schema = schemas["RouteRequest"]
    assert set(platform_route_schema["properties"]) == {
        "module",
        "action",
        "amount",
        "agent",
        "target",
        "autonomyLevel",
    }
    assert set(platform_route_schema["required"]) == {"module", "action", "amount"}
    policy_schema = schemas["PolicyUpdateRequest"]
    assert set(policy_schema["properties"]) == {"autoLimit", "approvalLimit", "autonomyLevel"}
    assert set(policy_schema["required"]) == {"autoLimit", "approvalLimit", "autonomyLevel"}
    control_schema = schemas["ControlPlaneRouteRequest"]
    assert set(control_schema["properties"]) == {
        "module",
        "action",
        "amount",
        "agent",
        "target",
        "autonomyLevel",
    }
    assert set(control_schema["required"]) == {"action", "amount"}
    scan_schema = schemas["ReplenishmentScanCreateRequest"]
    assert set(scan_schema["properties"]) == {"asOf", "limit", "skus"}
    assert "required" not in scan_schema or not scan_schema["required"]
    schedule_schema = schemas["ReplenishmentScanScheduleUpdateRequest"]
    assert set(schedule_schema["properties"]) == {"enabled", "dailyTime", "asOf"}
    assert set(schedule_schema["required"]) == {"enabled", "dailyTime"}
    ads_schema = schemas["AnalysisCreateRequest"]
    assert set(ads_schema["properties"]) == {
        "dimension",
        "dateFrom",
        "dateTo",
        "storeId",
        "campaignId",
        "sku",
        "currency",
        "attributionWindowDays",
        "demoData",
    }
    assert "required" not in ads_schema or not ads_schema["required"]
    experiment_schema = schemas["ExperimentCreateRequest"]
    assert set(experiment_schema["properties"]) == {
        "objectType",
        "objectKey",
        "campaignId",
        "currentState",
        "changeFactor",
        "primaryChange",
        "primaryMetric",
        "guardrailMetrics",
        "budgetCapCents",
        "stopLine",
        "owner",
        "rollbackAction",
        "reason",
        "observationWindow",
        "interferenceNotes",
        "observationLimits",
    }
    assert set(experiment_schema["required"]) == {
        "objectType",
        "objectKey",
        "currentState",
        "changeFactor",
        "primaryChange",
        "primaryMetric",
        "guardrailMetrics",
        "budgetCapCents",
        "stopLine",
        "owner",
        "rollbackAction",
        "reason",
        "observationWindow",
    }


def test_supply_chain_operations_tagged(api: ApiHarness) -> None:
    """各业务路由带有对应标签：supply-chain、product-research 与 auth。"""
    operations = _operations(api.app.openapi())
    for (method, path), operation in operations.items():
        if path.startswith("/api/v1/supply-chain"):
            assert operation.get("tags") == ["supply-chain"], f"{method} {path}"
        elif path.startswith("/api/v1/product-research"):
            assert operation.get("tags") == ["product-research"], f"{method} {path}"
        elif path.startswith("/api/v1/auth"):
            assert operation.get("tags") == ["auth"], f"{method} {path}"
        elif path.startswith("/api/v1/platform"):
            assert operation.get("tags") == ["平台控制台"], f"{method} {path}"
        elif path.startswith("/api/v1/ads-operations"):
            assert operation.get("tags") == ["ads-operations"], f"{method} {path}"
