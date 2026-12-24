/**
 * 登录令牌 cookie 存取工具（js-cookie）。
 * sc_token 为当前身份令牌；sc_admin_token 保存管理员（planner）登录时的原始令牌，供切换身份使用。
 */
import Cookies from 'js-cookie'

/** 令牌 cookie 名称（独立命名，避免与其他应用冲突）。 */
export const TOKEN_COOKIE_KEY = 'sc_token'

/** 管理员原始令牌 cookie 名称（仅 planner 登录时写入，用于切换演示身份）。 */
export const ADMIN_TOKEN_COOKIE_KEY = 'sc_admin_token'

const COOKIE_OPTIONS = { expires: 1, path: '/' }

/**
 * 读取登录令牌。
 *
 * @returns {string} 令牌字符串；不存在时返回空字符串。
 */
export function getToken() {
  return Cookies.get(TOKEN_COOKIE_KEY) || ''
}

/**
 * 写入登录令牌；空值不写入，避免覆盖已有令牌。
 *
 * @param {string} token JWT 访问令牌。
 * @returns {void}
 */
export function setToken(token) {
  if (!token) return
  Cookies.set(TOKEN_COOKIE_KEY, token, COOKIE_OPTIONS)
}

/**
 * 清除登录令牌。
 *
 * @returns {void}
 */
export function removeToken() {
  Cookies.remove(TOKEN_COOKIE_KEY, { path: '/' })
}

/**
 * 读取管理员原始令牌。
 *
 * @returns {string} 令牌字符串；不存在时返回空字符串。
 */
export function getAdminToken() {
  return Cookies.get(ADMIN_TOKEN_COOKIE_KEY) || ''
}

/**
 * 写入管理员原始令牌；空值不写入，避免覆盖已有令牌。
 *
 * @param {string} token JWT 访问令牌。
 * @returns {void}
 */
export function setAdminToken(token) {
  if (!token) return
  Cookies.set(ADMIN_TOKEN_COOKIE_KEY, token, COOKIE_OPTIONS)
}

/**
 * 清除管理员原始令牌。
 *
 * @returns {void}
 */
export function removeAdminToken() {
  Cookies.remove(ADMIN_TOKEN_COOKIE_KEY, { path: '/' })
}
