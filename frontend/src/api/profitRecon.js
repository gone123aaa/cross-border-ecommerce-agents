/**
 * 利润与对账接口封装（对应后端 /api/v1/profit-recon/analyses）。
 * 6 个接口：发起分析、分页查询历史、查询详情、生成解释、财务确认、月末回刷。
 * 请求体使用 camelCase，由后端统一转蛇形后落库。
 */
import request from './request'

const BASE = '/profit-recon/analyses'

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
 * 发起利润桥或结算对账分析（后端同步执行并保存快照）。
 *
 * @param {{ analysisType: string, skus: string[], start?: string, end?: string }} payload 请求体
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }`）
 * @returns {Promise<Record<string, unknown>>} 新建快照
 * @throws {Error} 请求失败时 reject
 */
export function createAnalysis(payload, config = {}) {
  return request.post(BASE, payload, config)
}

/**
 * 分页查询分析历史（按创建时间倒序）。
 *
 * @param {{ analysisType?: string, page?: number, pageSize?: number }} [params] 查询参数
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>}
 */
export function fetchAnalyses(params = {}, config = {}) {
  return request.get(BASE, { ...config, params })
}

/**
 * 按 ID 查询分析详情（含版本信息）。
 *
 * @param {string} id 快照 ID
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>}
 */
export function fetchAnalysis(id, config = {}) {
  return request.get(`${BASE}/${encodePath(id)}`, config)
}

/**
 * 生成并保存证据化解释；模型不可用时降级为确定性结果。
 *
 * @param {string} id 快照 ID
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>}
 */
export function explainAnalysis(id, config = {}) {
  return request.post(`${BASE}/${encodePath(id)}/explain`, {}, config)
}

/**
 * 财务确认（不重算、不改账）。
 *
 * @param {string} id 快照 ID
 * @param {{ note?: string }} [payload] 可选确认备注
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>}
 */
export function confirmAnalysis(id, payload = {}, config = {}) {
  return request.post(`${BASE}/${encodePath(id)}/confirm`, payload, config)
}

/**
 * 月末回刷（按原参数重算，生成新版本快照）。
 *
 * @param {string} id 快照 ID
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>}
 */
export function refreshAnalysis(id, config = {}) {
  return request.post(`${BASE}/${encodePath(id)}/refresh`, {}, config)
}

/**
 * 删除分析历史记录及其整条回刷版本链（仅 planner）。
 *
 * @param {string} id 快照 ID
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ analysisId: string, deleted: boolean, deletedIds: string[], deletedCount: number }>}
 */
export function deleteAnalysis(id, config = {}) {
  return request.delete(`${BASE}/${encodePath(id)}`, config)
}
