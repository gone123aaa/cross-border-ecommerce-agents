/**
 * 平台控制台接口封装（对应后端 /api/v1/platform，仅 planner 可用）。
 * 5 个接口：总览、路由判定、策略修改、全局动作账本、账号只读列表。
 */
import request from './request'

const BASE = '/platform'

/**
 * 读取平台总览（模块注册、生效策略、账本统计与系统只读开关）。
 *
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }`）
 * @returns {Promise<Record<string, unknown>>} 总览数据
 * @throws {Error} 请求失败时 reject
 */
export function fetchConsoleOverview(config = {}) {
  return request.get(`${BASE}/console/overview`, config)
}

/**
 * 执行平台控制面路由判定并写入平台账本。
 *
 * @param {{ module: string, action: string, amount: number, agent?: string, target?: string, autonomyLevel?: string }} payload 判定载荷（camelCase）
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>} 判定结果
 * @throws {Error} 请求失败时 reject
 */
export function routePlatformControlPlane(payload, config = {}) {
  return request.post(`${BASE}/control-plane/route`, payload, config)
}

/**
 * 分页查询全局动作账本（合并平台账本与供应链历史控制面记录）。
 *
 * @param {Record<string, string|number>} [params] 查询参数（module/action/start/end/page/pageSize）
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ items: Array<Record<string, unknown>>, total: number, page: number, pageSize: number }>}
 * @throws {Error} 请求失败时 reject
 */
export function fetchPlatformLedger(params = {}, config = {}) {
  return request.get(`${BASE}/control-plane/ledger`, { ...config, params })
}

/**
 * 读取平台账号只读列表（用户名、角色、显示名）。
 *
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ items: Array<Record<string, unknown>> }>} 账号列表
 * @throws {Error} 请求失败时 reject
 */
export function fetchPlatformUsers(config = {}) {
  return request.get(`${BASE}/users`, config)
}


/**
 * 原地修改供应链计划模块生效策略（风险阈值与自治档），并同步供应链策略。
 *
 * @param {{ autoLimit: number, approvalLimit: number, autonomyLevel: string }} payload 策略载荷（camelCase）
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<Record<string, unknown>>} 更新后的生效策略
 * @throws {Error} 请求失败时 reject
 */
export function updatePlatformPolicy(payload, config = {}) {
  return request.put(`${BASE}/control-plane/policy`, payload, config)
}
