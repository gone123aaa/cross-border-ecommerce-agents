/**
 * 广告与经营接口封装（对应后端 /api/v1/ads-operations）。
 */
import request from './request'
import { buildAdsAnalysisListQuery, buildExperimentQuery } from '@/utils/adsOperations'

const BASE = '/ads-operations'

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
 * 发起广告分析并保存快照（实时读取 ERP 广告数据）。
 *
 * @param {Record<string, unknown>} [payload] 分析请求参数（camelCase）。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分析结果快照。
 * @throws {Error} 请求失败时 reject。
 */
export function createAdAnalysis(payload = {}, config = {}) {
  return request.post(`${BASE}/analyses`, payload, config)
}

/**
 * 获取广告经营总览（ERP 全局汇总：来源记录数、曝光量、点击量、整体 CTR）。
 *
 * @param {{ demoData?: boolean }} [params] 可选数据源覆盖。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 总览结果。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchAdOverview(params = {}, config = {}) {
  return request.get(`${BASE}/overview`, { ...config, params })
}

/**
 * 获取 ERP 广告活动列表（ad-traffic 第一页去重）。
 *
 * @param {{ limit?: number, demoData?: boolean }} [params] 查询参数。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number }>} 活动列表。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchAdCampaigns(params = {}, config = {}) {
  return request.get(`${BASE}/campaigns`, { ...config, params })
}

/**
 * 分页查询广告分析历史。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分页结果。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchAdAnalyses(params = {}, config = {}) {
  return request.get(`${BASE}/analyses`, {
    ...config,
    params: buildAdsAnalysisListQuery(params)
  })
}

/**
 * 获取广告分析/决策快照详情。
 *
 * @param {string} analysisId 分析 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分析详情。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchAdAnalysis(analysisId, config = {}) {
  return request.get(`${BASE}/analyses/${encodePath(analysisId)}`, config)
}

/**
 * 删除广告分析历史记录及其下钻/决策子记录（仅 planner）。
 *
 * @param {string} analysisId 分析/下钻/决策快照 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<{ analysisId: string, deleted: boolean, deletedIds: string[], deletedCount: number }>} 删除结果。
 * @throws {Error} 请求失败时 reject。
 */
export function deleteAdAnalysis(analysisId, config = {}) {
  return request.delete(`${BASE}/analyses/${encodePath(analysisId)}`, config)
}


/**
 * 保持筛选下钻到目标维度并保存新的下钻快照。
 *
 * @param {string} analysisId 来源分析 ID。
 * @param {{ dimension: string }} payload 目标维度。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 下钻分析快照。
 * @throws {Error} 请求失败时 reject。
 */
export function drilldownAdAnalysis(analysisId, payload = {}, config = {}) {
  return request.post(
    `${BASE}/analyses/${encodePath(analysisId)}/drilldown`,
    payload,
    config
  )
}

/**
 * 基于分析快照生成诊断方向与经营模式决策。
 *
 * @param {string} analysisId 来源分析 ID。
 * @param {Record<string, unknown>} [payload] 决策参数。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 决策快照。
 * @throws {Error} 请求失败时 reject。
 */
export function createAdDecision(analysisId, payload = {}, config = {}) {
  return request.post(
    `${BASE}/analyses/${encodePath(analysisId)}/decision`,
    payload,
    config
  )
}

/**
 * 生成并保存解释（未启用 LLM 时返回确定性模板）。
 *
 * @param {string} analysisId 分析/决策快照 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 解释结果。
 * @throws {Error} 请求失败时 reject。
 */
export function explainAdAnalysis(analysisId, config = {}) {
  return request.post(`${BASE}/analyses/${encodePath(analysisId)}/explain`, null, config)
}

/**
 * 创建广告实验单（单变量，pending_approval）。
 *
 * @param {Record<string, unknown>} payload 实验单载荷。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 实验单详情。
 * @throws {Error} 请求失败时 reject。
 */
export function createAdExperiment(payload = {}, config = {}) {
  return request.post(`${BASE}/experiments`, payload, config)
}

/**
 * 分页查询广告实验单。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 分页结果。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchAdExperiments(params = {}, config = {}) {
  return request.get(`${BASE}/experiments`, {
    ...config,
    params: buildExperimentQuery(params)
  })
}

/**
 * 获取广告实验单详情。
 *
 * @param {string} experimentId 实验单 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 实验单详情。
 * @throws {Error} 请求失败时 reject。
 */
export function fetchAdExperiment(experimentId, config = {}) {
  return request.get(`${BASE}/experiments/${encodePath(experimentId)}`, config)
}

/**
 * planner 审批通过实验单。
 *
 * @param {string} experimentId 实验单 ID。
 * @param {string} [note] 审批备注。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 更新后的实验单。
 * @throws {Error} 请求失败时 reject。
 */
export function approveAdExperiment(experimentId, note = '', config = {}) {
  const body = note ? { note } : {}
  return request.post(`${BASE}/experiments/${encodePath(experimentId)}/approve`, body, config)
}

/**
 * planner 驳回实验单。
 *
 * @param {string} experimentId 实验单 ID。
 * @param {string} [note] 驳回备注。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 更新后的实验单。
 * @throws {Error} 请求失败时 reject。
 */
export function rejectAdExperiment(experimentId, note = '', config = {}) {
  const body = note ? { note } : {}
  return request.post(`${BASE}/experiments/${encodePath(experimentId)}/reject`, body, config)
}

/**
 * 尝试执行实验单（平台一律拒绝，用于展示审批/外部执行边界）。
 *
 * @param {string} experimentId 实验单 ID。
 * @param {Record<string, unknown>} [config] 请求配置。
 * @returns {Promise<Record<string, unknown>>} 始终 reject（409）。
 * @throws {Error} 请求失败时 reject。
 */
export function executeAdExperiment(experimentId, config = {}) {
  return request.post(`${BASE}/experiments/${encodePath(experimentId)}/execute`, null, config)
}
