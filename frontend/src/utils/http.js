/**
 * 统一响应外壳 `{code, message, data, traceId}` 的拆包、401/403 判定与错误消息纯函数。
 * 不依赖 axios / Element Plus，便于用 Node 内置测试运行器直接测试。
 */

/** 成功业务码。 */
export const SUCCESS_CODE = 0

/** 未登录/登录失效业务码。 */
export const UNAUTHORIZED_CODE = 40100

/** 越权业务码。 */
export const FORBIDDEN_CODE = 40300

const DEFAULT_ERROR_MESSAGE = '服务暂时不可用，请稍后重试'

/**
 * 判断响应体是否为统一成功外壳。
 *
 * @param {unknown} body 响应体。
 * @returns {boolean} `code === 0` 返回 true。
 */
export function isSuccessBody(body) {
  return Boolean(body) && typeof body === 'object' && body.code === SUCCESS_CODE
}

/**
 * 拆包统一响应外壳：成功取出 data，失败保留业务码、消息与 traceId。
 *
 * @param {unknown} body 响应体（统一外壳或异常响应）。
 * @returns {{ok: boolean, data?: unknown, code?: number|null, message: string, traceId: string}}
 *   成功时 `{ok: true, data, message, traceId}`；失败时 `{ok: false, code, message, traceId}`。
 */
export function unwrapResponse(body) {
  if (isSuccessBody(body)) {
    return {
      ok: true,
      data: body.data,
      message: body.message || 'success',
      traceId: body.traceId || ''
    }
  }

  // 仅当 body 带有数字业务码时才视为统一错误外壳，其余（HTML、空体等）按未知错误处理。
  const isEnvelope = Boolean(body) && typeof body === 'object' && typeof body.code === 'number'
  if (!isEnvelope) {
    return { ok: false, code: null, message: '请求失败', traceId: '' }
  }
  const message =
    typeof body.message === 'string' && body.message.trim() ? body.message.trim() : '请求失败'
  return {
    ok: false,
    code: body.code,
    message,
    traceId: typeof body.traceId === 'string' ? body.traceId : ''
  }
}

/**
 * 判断是否为未登录/登录失效：HTTP 401 或业务码 40100。
 *
 * @param {number|undefined} status HTTP 状态码。
 * @param {number|null|undefined} code 业务码。
 * @returns {boolean} 命中返回 true。
 */
export function isUnauthorizedStatus(status, code) {
  return status === 401 || code === UNAUTHORIZED_CODE
}

/**
 * 判断是否为越权：HTTP 403 或业务码 40300。
 *
 * @param {number|undefined} status HTTP 状态码。
 * @param {number|null|undefined} code 业务码。
 * @returns {boolean} 命中返回 true。
 */
export function isForbiddenStatus(status, code) {
  return status === 403 || code === FORBIDDEN_CODE
}

/**
 * 判断请求头中是否已显式指定 Authorization（大小写不敏感，兼容 axios AxiosHeaders）。
 *
 * @param {unknown} headers 请求头对象。
 * @returns {boolean} 已指定非空 Authorization 返回 true。
 */
export function hasAuthorizationHeader(headers) {
  if (!headers || typeof headers !== 'object') return false
  if (typeof headers.get === 'function') {
    const value = headers.get('Authorization')
    if (value) return true
  }
  return Boolean(headers.Authorization || headers.authorization)
}

/**
 * 提取错误消息：优先使用后端消息，缺失时按 401/403 或兜底文案回退。
 *
 * @param {{status?: number, code?: number|null, message?: string}} [info] 错误信息。
 * @param {string} [fallback] 兜底消息（默认“服务暂时不可用，请稍后重试”）。
 * @returns {string} 可直接展示的中文错误消息。
 */
export function resolveErrorMessage(info, fallback = DEFAULT_ERROR_MESSAGE) {
  const { status, code, message } = info && typeof info === 'object' ? info : {}
  if (typeof message === 'string' && message.trim()) return message.trim()
  if (isUnauthorizedStatus(status, code)) return '登录已过期，请重新登录'
  if (isForbiddenStatus(status, code)) return '当前角色无权执行该操作'
  return fallback
}
