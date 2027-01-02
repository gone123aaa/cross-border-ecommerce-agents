/**
 * 客服、退货与合规知识接口封装（对应后端 /api/v1/cs-operations，模块五 P0）。
 */
import request from './request'

const BASE = '/cs-operations'

/**
 * 编码路径参数。
 *
 * @param {string|number} value 路径参数。
 * @returns {string} 编码后的片段。
 */
function encodePath(value) {
  return encodeURIComponent(String(value))
}

/**
 * 计算数量退货率并保存快照（FR-076）。
 *
 * @param {Record<string, unknown>} payload 请求载荷（camelCase）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 退货率结果。
 * @throws {Error} 请求失败时 reject。
 */
export function computeReturnRate(payload = {}, config = {}) {
  return request.post(`${BASE}/returns/rate`, payload, config)
}

/**
 * 售后四数字汇总并保存快照（FR-074）。
 *
 * @param {Record<string, unknown>} [payload] 自定义来源事实；空对象使用演示种子。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 四数字结果。
 * @throws {Error} 请求失败时 reject。
 */
export function summarizeAfterSales(payload = {}, config = {}) {
  return request.post(`${BASE}/after-sales/summary`, payload, config)
}

/**
 * 查询 RMA 退货记录列表（FR-073）。
 *
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<{ items: Array<Record<string, unknown>> }>} RMA 列表。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchRmaRecords(config = {}) {
  return request.get(`${BASE}/rma`, config)
}

/**
 * 查询单条 RMA 退货记录详情。
 *
 * @param {string} rmaId RMA 记录 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} RMA 详情。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchRmaDetail(rmaId, config = {}) {
  return request.get(`${BASE}/rma/${encodePath(rmaId)}`, config)
}

/**
 * 本地确定性知识检索（FR-080 / FR-079）。
 *
 * @param {Record<string, unknown>} payload 检索请求载荷（query/region/category/asOf/limit）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 命中、校验结论与冲突。
 * @throws {Error} 请求失败时 reject。
 */
export function searchKnowledge(payload = {}, config = {}) {
  return request.post(`${BASE}/knowledge/search`, payload, config)
}

/**
 * 获取本地知识库状态（来源数/切片数/状态分布/角色切片）。
 *
 * @param {{ asOf?: string }} [params] 可选业务日期。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 知识库状态。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchKnowledgeStatus(params = {}, config = {}) {
  return request.get(`${BASE}/knowledge/status`, { ...config, params })
}

/**
 * 生成客服草稿并做引用/承诺/注入/脱敏核验（FR-083/081/082/084/086/088）。
 *
 * @param {Record<string, unknown>} payload 草稿请求载荷。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 草稿与核验结果。
 * @throws {Error} 请求失败时 reject。
 */
export function createDraft(payload = {}, config = {}) {
  return request.post(`${BASE}/drafts`, payload, config)
}

/**
 * 3C 客诉分流（FR-086）。
 *
 * @param {Record<string, unknown>} payload 分流请求载荷。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分流结论。
 * @throws {Error} 请求失败时 reject。
 */
export function createC3Triage(payload = {}, config = {}) {
  return request.post(`${BASE}/c3/triage`, payload, config)
}

/**
 * 分页查询模块五分析快照历史。
 *
 * @param {{ page?: number, pageSize?: number, kind?: string }} [params] 查询参数。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分页结果。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchCsAnalyses(params = {}, config = {}) {
  return request.get(`${BASE}/analyses`, { ...config, params })
}

/**
 * 查询单条分析快照详情。
 *
 * @param {string} analysisId 快照 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 快照详情。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchCsAnalysisDetail(analysisId, config = {}) {
  return request.get(`${BASE}/analyses/${encodePath(analysisId)}`, config)
}

/**
 * 删除分析快照（仅 planner）。
 *
 * @param {string} analysisId 快照 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<{ deleted: string[] }>} 删除结果。
 * @throws {Error} 请求失败时 reject。
 */
export function deleteCsAnalysis(analysisId, config = {}) {
  return request.delete(`${BASE}/analyses/${encodePath(analysisId)}`, config)
}

/**
 * 退货根因切分（FR-075：款式/尺码/批次/站点切分 + 评论与检验证据链）。
 *
 * @param {Record<string, unknown>} payload 请求载荷（camelCase）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 根因切分结果。
 * @throws {Error} 请求失败时 reject。
 */
export function analyzeReturnRootCause(payload = {}, config = {}) {
  return request.post(`${BASE}/returns/root-cause`, payload, config)
}

/**
 * 服装尺码案例处理（FR-085：版本一致性核对、取证卡与答复草稿）。
 *
 * @param {Record<string, unknown>} payload 请求载荷（camelCase）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 尺码案例结果。
 * @throws {Error} 请求失败时 reject。
 */
export function analyzeSizingCase(payload = {}, config = {}) {
  return request.post(`${BASE}/sizing/case`, payload, config)
}

/**
 * 合规预审（FR-087：材料清单、缺失/冲突/过期标注与确认人时限）。
 *
 * @param {Record<string, unknown>} payload 请求载荷（camelCase）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 合规预审结果。
 * @throws {Error} 请求失败时 reject。
 */
export function runCompliancePrecheck(payload = {}, config = {}) {
  return request.post(`${BASE}/compliance/precheck`, payload, config)
}

/**
 * 获取内置 18 题模型测试台题库（只读，不调用模型）。
 *
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 题库与题目列表。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchModelTestCases(config = {}) {
  return request.get(`${BASE}/model-tests/cases`, config)
}

/**
 * 运行模型测试台（lora/base，每题独立会话；未启用本地模型服务返回 409）。
 *
 * @param {Record<string, unknown>} payload 请求载荷（modelMode/caseIds）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 运行记录（逐题回答与汇总）。
 * @throws {Error} 请求失败时 reject。
 */
export function createModelTestRun(payload = {}, config = {}) {
  return request.post(`${BASE}/model-tests/runs`, payload, config)
}

/**
 * 分页查询模型测试台运行历史。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分页结果。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchModelTestRuns(params = {}, config = {}) {
  return request.get(`${BASE}/model-tests/runs`, { ...config, params })
}

/**
 * 查询单次模型测试台运行详情。
 *
 * @param {string} runId 运行 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 运行详情。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchModelTestRunDetail(runId, config = {}) {
  return request.get(`${BASE}/model-tests/runs/${encodePath(runId)}`, config)
}

/**
 * 逐题录入模型测试台得分与备注。
 *
 * @param {string} runId 运行 ID。
 * @param {{ items: Array<{caseId: string, score: number, notes?: string}> }} payload 评分载荷。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 更新后的运行详情。
 * @throws {Error} 请求失败时 reject。
 */
export function scoreModelTestRun(runId, payload, config = {}) {
  return request.post(`${BASE}/model-tests/runs/${encodePath(runId)}/score`, payload, config)
}

/**
 * 获取效果度量（FR-091：引用通过率、转人工率、越权承诺拦截与敏感泄露复扫）。
 *
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 效果指标。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchEffectMetrics(config = {}) {
  return request.get(`${BASE}/metrics`, config)
}
