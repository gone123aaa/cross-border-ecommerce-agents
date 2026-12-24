/**
 * 统一 axios 实例：注入 Bearer 令牌、统一响应外壳拆包与错误处理。
 * 约定：成功时 Promise resolve 为响应外壳中的 data；失败时 reject Error（message 为可展示文案）。
 */
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { getToken, removeAdminToken, removeToken } from '@/utils/auth'
import {
  hasAuthorizationHeader,
  isUnauthorizedStatus,
  resolveErrorMessage,
  unwrapResponse
} from '@/utils/http'

const service = axios.create({
  baseURL: '/api/v1',
  timeout: 30000
})

// 请求拦截：有令牌时注入 Authorization 头（登录接口无令牌则不携带）；
// 调用方已显式指定 Authorization（如管理员切换身份携带原始令牌）时不覆盖
service.interceptors.request.use((config) => {
  const token = getToken()
  if (token && !hasAuthorizationHeader(config.headers)) {
    config.headers = config.headers || {}
    if (typeof config.headers.set === 'function') {
      config.headers.set('Authorization', `Bearer ${token}`)
    } else {
      config.headers.Authorization = `Bearer ${token}`
    }
  }
  return config
})

/**
 * 未登录处理：清除本地令牌并跳转登录页，携带当前地址作为 redirect。
 * 已在登录页时不重复跳转，避免登录失败时把 redirect 指向 /login。
 */
function redirectToLogin() {
  removeToken()
  removeAdminToken()
  const hash = window.location.hash || ''
  const currentPath = hash.startsWith('#') ? hash.slice(1) : ''
  if (currentPath.startsWith('/login')) return
  const redirect = currentPath ? `?redirect=${encodeURIComponent(currentPath)}` : ''
  window.location.hash = `#/login${redirect}`
}

/**
 * 统一失败处理：401 清令牌并跳登录；非 silent 时弹出错误提示。
 * @param {{ status?: number, code?: number|null, message?: string, silent?: boolean }} failure 失败信息
 * @returns {Promise<never>} 总是以带可展示 message 的 Error reject
 */
function rejectWithMessage({ status, code, message, silent }) {
  const resolved = resolveErrorMessage({ status, code, message })
  if (isUnauthorizedStatus(status, code)) {
    redirectToLogin()
  }
  if (!silent) {
    ElMessage.error(resolved)
  }
  return Promise.reject(new Error(resolved))
}

// 响应拦截：HTTP 2xx 中拆包；code !== 0 或 HTTP 非 2xx 统一按失败处理
service.interceptors.response.use(
  (response) => {
    const result = unwrapResponse(response.data)
    if (result.ok) return result.data
    const body = response.data
    const message = body && typeof body.message === 'string' ? body.message : ''
    return rejectWithMessage({
      status: response.status,
      code: result.code,
      message,
      silent: Boolean(response.config?.silent)
    })
  },
  (error) => {
    const response = error?.response
    const body = response?.data
    const code = body && typeof body.code === 'number' ? body.code : null
    const message = body && typeof body.message === 'string' ? body.message : ''
    return rejectWithMessage({
      status: response?.status,
      code,
      message,
      silent: Boolean(error?.config?.silent)
    })
  }
)

export default service
