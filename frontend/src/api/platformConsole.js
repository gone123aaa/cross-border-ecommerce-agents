/**
 * 平台控制台接口封装（对应后端 /api/v1/platform，仅 planner 可用）。
 * 接口：总览、路由判定、策略保存、策略版本列表/删除、全局动作账本。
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

/**
 * 列出供应链计划策略版本（新版本在前，含创建时间与操作人）。
 *
 * @param {Record<string, unknown>} [config] 请求配置
 * @returns {Promise<{ activeVersion: string|null, items: Array<Record<string, unknown>> }>} 策略版本列表
 * @throws {Error} 请求失败时 reject
 */
export function fetchPlatformPolicyVersions(config = {}) {
  return request.get(`${BASE}/control-plane/policy-versions`, config)
}

/**
 * 删除未生效且未被历史记录引用的策略版本（仅 planner）。
 *
 * @param {string} version 策略版本号
 * @param {Record<string, unknown>} [config] 请求配置（如 `{ silent: true }` 由调用方展示错误）
 * @returns {Promise<{ version: string, deleted: boolean }>} 删除结果
 * @throws {Error} 请求失败时 reject（不存在 404、生效或被引用 409）
 */
export function deletePlatformPolicyVersion(version, config = {}) {
  return request.delete(
    `${BASE}/control-plane/policy-versions/${encodeURIComponent(String(version))}`,
    config
  )
}
