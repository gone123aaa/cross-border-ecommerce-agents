/**
 * 供应链接口封装（对应后端 /api/v1/supply-chain）。
 * 路径与查询/请求体字段严格遵循冻结契约。
 */
import request from './request'
import {
  buildDemoDecisionQuery,
  buildReplenishmentCandidateQuery,
  buildReplenishmentScanItemsQuery,
  buildReplenishmentScanListQuery,
  buildReplenishmentScanPayload,
  buildReplenishmentScanSchedulePayload
} from '@/utils/supplyChain'

const BASE = '/supply-chain'

/**
 * 编码路径参数，避免特殊字符破坏请求路径。
 *
 * @param {string|number} value 路径参数。
 * @returns {string} 编码后的片段。
 */
function encodePath(value) {
  return encodeURIComponent(String(value))
}

/**
 * 只读试算演示 SKU 的补货决策（不落库）。
 *
 * @param {{ sku?: string, asOf?: string, idempotencyKey?: string }} [params] 试算参数（驼峰）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 决策预览（含 stopCondition 等字段）
 * @throws {Error} 请求失败时 reject
 */
export function fetchDemoDecision(params = {}, config = {}) {
  return request.get(`${BASE}/decisions/demo`, {
    ...config,
    params: buildDemoDecisionQuery(params)
  })
}

/**
 * 获取待补货 SKU 推荐：分页读取最近一次成功补货扫描批次中有决策结果的明细（纯数据库查询）。
 *
 * @param {{ status?: string, page?: number, pageSize?: number }} [params] 查询参数（驼峰）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ scan: Record<string, unknown>|null, total: number, page: number, pageSize: number, items: Array<Record<string, unknown>> }>} 最近成功扫描摘要与决策明细
 * @throws {Error} 请求失败时 reject
 */
export function fetchReplenishmentCandidates(params = {}, config = {}) {
  return request.get(`${BASE}/replenishment-candidates`, {
    ...config,
    params: buildReplenishmentCandidateQuery(params)
  })
}

/**
 * 手动触发补货扫描：创建 running 批次并后台异步执行，立即返回批次摘要。
 *
 * @param {{ asOf?: string, limit?: number, skus?: Array<string> }} [payload] 扫描参数（驼峰）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 新建扫描批次摘要（含 scanId 与 status）
 * @throws {Error} 请求失败时 reject（如已有扫描正在执行返回 409）
 */
export function createReplenishmentScan(payload = {}, config = {}) {
  return request.post(
    `${BASE}/replenishment-scans`,
    buildReplenishmentScanPayload(payload),
    config
  )
}

/**
 * 查询补货扫描批次详情（供前端轮询状态与统计）。
 *
 * @param {string} scanId 扫描批次 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 扫描批次摘要
 * @throws {Error} 请求失败时 reject
 */
export function fetchReplenishmentScan(scanId, config = {}) {
  return request.get(`${BASE}/replenishment-scans/${encodePath(scanId)}`, config)
}

/**
 * 分页查询补货扫描批次历史（按开始时间倒序）。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 扫描历史分页结果
 * @throws {Error} 请求失败时 reject
 */
export function fetchReplenishmentScans(params = {}, config = {}) {
  return request.get(`${BASE}/replenishment-scans`, {
    ...config,
    params: buildReplenishmentScanListQuery(params)
  })
}

/**
 * 分页查询指定扫描批次的明细（可按状态筛选）。
 *
 * @param {string} scanId 扫描批次 ID
 * @param {{ page?: number, pageSize?: number, status?: string }} [params] 分页与状态过滤
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 明细分页结果
 * @throws {Error} 请求失败时 reject
 */
export function fetchReplenishmentScanItems(scanId, params = {}, config = {}) {
  return request.get(`${BASE}/replenishment-scans/${encodePath(scanId)}/items`, {
    ...config,
    params: buildReplenishmentScanItemsQuery(params)
  })
}

/**
 * 重试指定扫描批次的失败 SKU：新建 retry 批次并后台异步执行。
 *
 * @param {string} scanId 来源扫描批次 ID
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>} 新建重试批次摘要（status=running）
 * @throws {Error} 请求失败时 reject（无失败项 400、已有扫描 409）
 */
export function retryFailedReplenishmentScan(scanId, config = {}) {
  return request.post(
    `${BASE}/replenishment-scans/${encodePath(scanId)}/retry-failed`,
    null,
    config
  )
}

/**
 * 删除补货扫描批次及其明细（仅 planner）。
 *
 * @param {string} scanId 扫描批次 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方展示错误）
 * @returns {Promise<{ scanId: string, deleted: boolean }>} 删除结果
 * @throws {Error} 请求失败时 reject（不存在 404、运行中 409、越权 403）
 */
export function deleteReplenishmentScan(scanId, config = {}) {
  return request.delete(`${BASE}/replenishment-scans/${encodePath(scanId)}`, config)
}

/**
 * 按扫描批次明细快照创建补货运行（不重新读取 ERP）。
 *
 * @param {string} scanId 扫描批次 ID
 * @param {{ sku: string, idempotencyKey: string }} payload 运行参数（驼峰）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方展示错误）
 * @returns {Promise<Record<string, unknown>>} 运行详情
 * @throws {Error} 请求失败时 reject（批次/明细不存在 404、无决策结果或批次未完成 400）
 */
export function createRunFromScan(scanId, payload, config = {}) {
  return request.post(
    `${BASE}/replenishment-scans/${encodePath(scanId)}/runs`,
    payload,
    config
  )
}

/**
 * 读取应用内定时扫描配置与下次执行时间。
 *
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ enabled: boolean, dailyTime: string, asOf: string|null, updatedBy: string, updatedAt: string, nextRunAt: string|null }>} 定时配置
 * @throws {Error} 请求失败时 reject
 */
export function fetchReplenishmentScanSchedule(config = {}) {
  return request.get(`${BASE}/replenishment-scan-schedule`, config)
}

/**
 * 更新应用内定时扫描配置（仅 planner）。
 *
 * @param {{ enabled?: boolean, dailyTime?: string, asOf?: string|null }} [payload] 定时配置载荷（驼峰）
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ enabled: boolean, dailyTime: string, asOf: string|null, updatedBy: string, updatedAt: string, nextRunAt: string|null }>} 更新后的定时配置
 * @throws {Error} 请求失败时 reject
 */
export function updateReplenishmentScanSchedule(payload = {}, config = {}) {
  return request.put(
    `${BASE}/replenishment-scan-schedule`,
    buildReplenishmentScanSchedulePayload(payload),
    config
  )
}

/**
 * 获取供应链计划看板概览。
 *
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ draftCount: number, approvalRouteDistribution: Record<string, number>, pendingApprovalCount: number, recentRuns: Array<Record<string, unknown>> }>} 看板概览
 * @throws {Error} 请求失败时 reject
 */
export function fetchDashboardOverview(config = {}) {
  return request.get(`${BASE}/dashboard/overview`, config)
}

/**
 * 分页查询运行历史（按创建时间倒序）。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 分页运行摘要
 * @throws {Error} 请求失败时 reject
 */
export function fetchRuns(params = {}, config = {}) {
  return request.get(`${BASE}/runs`, { ...config, params })
}

/**
 * 获取运行详情（决策、供应商推荐与最新检查点）。
 *
 * @param {string} runId 运行 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 运行详情
 * @throws {Error} 请求失败时 reject
 */
export function fetchRunDetail(runId, config = {}) {
  return request.get(`${BASE}/runs/${encodePath(runId)}`, config)
}

/**
 * 为终态运行生成并保存可选 LLM 解释（未开启或非终态返回 409）。
 *
 * @param {string} runId 运行 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 解释结果（mode/text/guarded/replacedClaims/degraded/savedAt 等）
 * @throws {Error} 请求失败时 reject
 */
export function generateRunExplanation(runId, config = {}) {
  return request.post(`${BASE}/runs/${encodePath(runId)}/explanation`, null, config)
}

/**
 * 分页查询补货草稿（可按状态过滤）。
 *
 * @param {{ status?: string, page?: number, pageSize?: number }} [params] 过滤与分页参数
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 分页草稿列表
 * @throws {Error} 请求失败时 reject
 */
export function fetchDrafts(params = {}, config = {}) {
  return request.get(`${BASE}/drafts`, { ...config, params })
}

/**
 * 获取补货草稿详情（含关联运行的决策与解释）。
 *
 * @param {string} draftId 草稿 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 草稿详情
 * @throws {Error} 请求失败时 reject
 */
export function fetchDraftDetail(draftId, config = {}) {
  return request.get(`${BASE}/drafts/${encodePath(draftId)}`, config)
}

/**
 * 分页查询审批单（可按状态过滤）。
 *
 * @param {{ status?: string, page?: number, pageSize?: number }} [params] 过滤与分页参数
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 分页审批单列表
 * @throws {Error} 请求失败时 reject
 */
export function fetchApprovals(params = {}, config = {}) {
  return request.get(`${BASE}/approvals`, { ...config, params })
}

/**
 * 分页查询采购订单（可按 SKU 过滤）。
 *
 * @param {{ sku?: string, page?: number, pageSize?: number }} [params] 过滤与分页参数
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 分页采购订单列表
 * @throws {Error} 请求失败时 reject
 */
export function fetchPurchaseOrders(params = {}, config = {}) {
  return request.get(`${BASE}/purchase-orders`, { ...config, params })
}

/**
 * 获取采购订单详情（含 ERP 回执与到货跟踪）。
 *
 * @param {string} poId 采购订单 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 采购订单详情
 * @throws {Error} 请求失败时 reject
 */
export function fetchPurchaseOrderDetail(poId, config = {}) {
  return request.get(`${BASE}/purchase-orders/${encodePath(poId)}`, config)
}

/**
 * 查询动作账本（支持过滤与分页，返回同条件聚合计数）。
 *
 * @param {Record<string, string|number>} [params] 已构建的查询参数（见 buildLedgerQuery）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 账本分页结果与 aggregate
 * @throws {Error} 请求失败时 reject
 */
export function fetchLedger(params = {}, config = {}) {
  return request.get(`${BASE}/ledger`, { ...config, params })
}

/**
 * 控制面路由判定（Tab0 控制面板）：风险分级 → 策略矩阵 → 写动作账本。
 *
 * @param {{ module?: string, action: string, amount: number, agent?: string, target?: string, autonomyLevel?: string }} payload 路由判定载荷（驼峰）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 判定结果（含决策、风险、审批人、策略版本与账本 ID）
 * @throws {Error} 请求失败时 reject
 */
export function routeControlPlane(payload, config = {}) {
  return request.post(`${BASE}/control-plane/route`, payload, config)
}

/**
 * 分页查询策略版本列表（附带 activeVersion）。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 分页策略版本与 activeVersion
 * @throws {Error} 请求失败时 reject
 */
export function fetchPolicyVersions(params = {}, config = {}) {
  return request.get(`${BASE}/policy-versions`, { ...config, params })
}

/**
 * 运行一次补货决策。
 *
 * @param {{ sku: string, asOf: string, idempotencyKey: string, autonomyLevel?: string }} payload 运行参数（驼峰）
 * @returns {Promise<Record<string, unknown>>} 运行详情
 * @throws {Error} 请求失败时 reject
 */
export function createRun(payload) {
  return request.post(`${BASE}/runs`, payload)
}

/**
 * 由补货草稿生成采购订单（含审批单，幂等）。
 *
 * @param {string} draftId 草稿 ID
 * @returns {Promise<Record<string, unknown>>} 采购订单
 * @throws {Error} 请求失败时 reject
 */
export function createPurchaseOrderFromDraft(draftId) {
  return request.post(`${BASE}/drafts/${encodePath(draftId)}/purchase-orders`, null)
}

/**
 * 审批通过待审批审批单（仅 planner）。
 *
 * @param {string} approvalId 审批单 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方展示错误）
 * @returns {Promise<Record<string, unknown>>} 更新后的审批单
 * @throws {Error} 请求失败时 reject
 */
export function approveApproval(approvalId, config = {}) {
  return request.post(`${BASE}/approvals/${encodePath(approvalId)}/approve`, null, config)
}

/**
 * 驳回待审批审批单（仅 planner，并终止关联运行）。
 *
 * @param {string} approvalId 审批单 ID
 * @returns {Promise<Record<string, unknown>>} 更新后的审批单
 * @throws {Error} 请求失败时 reject
 */
export function rejectApproval(approvalId) {
  return request.post(`${BASE}/approvals/${encodePath(approvalId)}/reject`, null)
}

/**
 * 续跑运行（仅 planner；可选传 asOf）。
 *
 * @param {string} runId 运行 ID
 * @param {{ asOf?: string }} [payload] 可选续跑日期
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方自行提示错误）
 * @returns {Promise<Record<string, unknown>>} 更新后的运行详情
 * @throws {Error} 请求失败时 reject
 */
export function resumeRun(runId, payload = {}, config = {}) {
  return request.post(`${BASE}/runs/${encodePath(runId)}/resume`, payload || {}, config)
}

/**
 * 一键重置供应链演示数据（仅 planner）：清空运行链路数据并复位本地 Fake ERP 序号。
 *
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ cleared: Record<string, number>, erpSequenceReset: boolean, total: number }>} 重置结果
 * @throws {Error} 请求失败时 reject（如存在运行中扫描返回 409）
 */
export function resetSupplyChainDemoData(config = {}) {
  return request.post(`${BASE}/demo-data/reset`, null, config)
}

/**
 * 回滚策略到指定已登记版本（仅 planner）。
 *
 * @param {string} version 目标策略版本号
 * @returns {Promise<Record<string, unknown>>} 回滚后成为生效版本的策略版本
 * @throws {Error} 请求失败时 reject
 */
export function rollbackPolicyVersion(version) {
  return request.post(`${BASE}/policy-versions/${encodePath(version)}/rollback`, null)
}
