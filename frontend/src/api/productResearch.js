/**
 * 选品调研接口封装（对应后端 /api/v1/product-research）。
 * 6 个接口：发起调研、分页查询运行记录、查询运行详情、删除运行记录、清理缓存与查询缓存统计；
 * 路径与请求体字段遵循冻结契约。
 */
import request from './request'

const BASE = '/product-research'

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
 * 发起一次选品调研（第 188 轮异步语义：缓存命中同步返回 completed；
 * 未命中返回 running 记录，由调用方轮询 GET /product-research/runs/{runId} 获取进度与终态）。
 *
 * @param {{ query: string, marketplace?: string, language?: string }} payload 请求体（camelCase）
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 运行详情（缓存命中为 completed；否则为 running，含 runId 与 intentResult 等）
 * @throws {Error} 请求失败时 reject
 */
export function createResearchRun(payload, config = {}) {
  return request.post(`${BASE}/runs`, payload, config)
}

/**
 * 分页查询选品调研运行记录（按创建时间倒序）。
 *
 * @param {{ page?: number, pageSize?: number }} [params] 分页参数
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>} 分页运行摘要
 * @throws {Error} 请求失败时 reject
 */
export function fetchResearchRuns(params = {}, config = {}) {
  return request.get(`${BASE}/runs`, { ...config, params })
}

/**
 * 按运行 ID 查询选品调研运行详情。
 *
 * @param {string} runId 运行 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<Record<string, unknown>>} 运行详情
 * @throws {Error} 请求失败时 reject
 */
export function fetchResearchRunDetail(runId, config = {}) {
  return request.get(`${BASE}/runs/${encodePath(runId)}`, config)
}

/**
 * 删除指定选品调研运行记录及其步骤快照（仅 planner）。
 *
 * @param {string} runId 运行 ID
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }`）
 * @returns {Promise<{ runId: string, deleted: boolean }>} 删除结果
 * @throws {Error} 请求失败时 reject
 */
export function deleteResearchRun(runId, config = {}) {
  return request.delete(`${BASE}/runs/${encodePath(runId)}`, config)
}

/**
 * 清空选品调研内存缓存（仅 planner / manage_cache 权限）。
 *
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ cleared: number }>} 清除条数
 * @throws {Error} 请求失败时 reject
 */
export function clearResearchCache(config = {}) {
  return request.delete(`${BASE}/cache`, config)
}

/**
 * 查询选品调研内存缓存统计（登录用户可读）。
 *
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方内联展示错误）
 * @returns {Promise<{ entries: number, hits: number, misses: number, ttlHours: number }>} 缓存统计
 * @throws {Error} 请求失败时 reject
 */
export function fetchResearchCacheStats(config = {}) {
  return request.get(`${BASE}/cache/stats`, config)
}
