/**
 * 认证接口封装（对应后端 /api/v1/auth）。
 */
import request from './request'

/**
 * 账号密码登录。
 * @param {{ username: string, password: string }} payload 登录凭据
 * @returns {Promise<{ token: string, tokenType: string, expiresIn: number, user: { username: string, role: string, displayName: string } }>} 登录结果
 * @throws {Error} 登录失败时 reject（message 为后端返回的可展示文案）
 */
export function login(payload) {
  // 登录失败由登录页内联展示，不弹全局错误提示
  return request.post('/auth/login', payload, { silent: true })
}

/**
 * 退出登录（后端无状态，前端需同时清理本地令牌）。
 * @returns {Promise<null>} 空数据
 * @throws {Error} 请求失败时 reject
 */
export function logout() {
  // 令牌已失效时不弹全局提示，由调用方清理本地状态并跳转
  return request.post('/auth/logout', null, { silent: true })
}

/**
 * 获取当前登录用户信息。
 * @returns {Promise<{ username: string, role: string, displayName: string }>} 当前用户信息
 * @throws {Error} 未登录或请求失败时 reject
 */
export function fetchMe() {
  return request.get('/auth/me')
}

/**
 * 管理员切换演示身份：使用管理员原始令牌调用切换接口，返回目标角色账号的登录结果。
 * @param {string} role 目标角色（planner / buyer / viewer）
 * @param {string} adminToken 管理员原始令牌（显式携带，不被当前令牌覆盖）
 * @returns {Promise<{ token: string, tokenType: string, expiresIn: number, user: { username: string, role: string, displayName: string } }>} 目标身份登录结果
 * @throws {Error} 切换失败时 reject（message 为后端返回的可展示文案）
 */
export function switchIdentity(role, adminToken) {
  // 错误由调用方（身份切换器）统一提示，避免重复弹出全局提示
  return request.post(
    '/auth/switch-identity',
    { role },
    { headers: { Authorization: `Bearer ${adminToken}` }, silent: true }
  )
}
