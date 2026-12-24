/**
 * 用户登录态 Pinia store：令牌、当前用户信息、登录/获取用户/登出与权限判断。
 * 令牌以 cookie（sc_token）为持久来源；用户信息存于内存，缺失时由路由守卫调用 fetchMe 恢复。
 */
import { defineStore } from 'pinia'
import {
  fetchMe as fetchMeApi,
  login as loginApi,
  logout as logoutApi,
  switchIdentity as switchIdentityApi
} from '@/api/auth'
import {
  getAdminToken,
  getToken,
  removeAdminToken,
  removeToken,
  setAdminToken,
  setToken
} from '@/utils/auth'
import { ROLE_LABELS, getPermissions, hasPermission } from '@/utils/permission'

export const useUserStore = defineStore('user', {
  state: () => ({
    token: getToken(),
    adminToken: getAdminToken(),
    user: null
  }),
  getters: {
    /** 是否已登录：cookie 中仍有令牌且已加载用户信息（避免 401 清除 cookie 后内存状态残留） */
    isLoggedIn: (state) => Boolean(getToken() && state.token && state.user),
    /** 当前用户角色编码（planner / buyer / viewer） */
    role: (state) => state.user?.role || '',
    /** 当前用户名 */
    username: (state) => state.user?.username || '',
    /** 当前用户展示名 */
    displayName: (state) => state.user?.displayName || state.user?.username || '',
    /** 当前角色中文名 */
    roleLabel: (state) => ROLE_LABELS[state.user?.role] || state.user?.role || '',
    /** 当前角色权限列表（副本） */
    permissions: (state) => getPermissions(state.user?.role),
    /** 返回判断当前用户是否具备指定权限的函数 */
    can: (state) => (permission) => hasPermission(state.user?.role, permission),
    /** 是否可切换演示身份：仅管理员（planner 登录时保存了原始令牌）可见 */
    canSwitchIdentity: (state) => Boolean(getAdminToken() && state.adminToken && state.user)
  },
  actions: {
    /**
     * 调用登录接口并保存令牌与用户信息。
     * @param {{ username: string, password: string }} credentials 登录凭据
     * @returns {Promise<object>} 登录用户信息
     * @throws {Error} 登录失败或响应缺少令牌时 reject
     */
    async login(credentials) {
      const data = await loginApi(credentials)
      if (!data?.token) {
        throw new Error('登录响应缺少访问令牌')
      }
      setToken(data.token)
      this.token = data.token
      this.user = data.user || null
      // 管理员（planner）登录时保留原始令牌用于切换身份；其他角色登录不保留
      if (data.user?.role === 'planner') {
        setAdminToken(data.token)
        this.adminToken = data.token
      } else {
        removeAdminToken()
        this.adminToken = ''
      }
      return this.user
    },
    /**
     * 管理员切换演示身份：用管理员原始令牌换取目标角色令牌并替换当前登录态。
     * @param {string} role 目标角色（planner / buyer / viewer）
     * @returns {Promise<object>} 目标身份用户信息
     * @throws {Error} 无管理员令牌、切换失败或响应缺少令牌时 reject
     */
    async switchIdentity(role) {
      const adminToken = getAdminToken() || this.adminToken
      if (!adminToken) {
        throw new Error('当前账号无身份切换权限')
      }
      const data = await switchIdentityApi(role, adminToken)
      if (!data?.token) {
        throw new Error('切换身份响应缺少访问令牌')
      }
      setToken(data.token)
      this.token = data.token
      this.user = data.user || null
      return this.user
    },
    /**
     * 获取当前登录用户信息并同步内存令牌。
     * @returns {Promise<object>} 当前用户信息
     * @throws {Error} 未登录或请求失败时 reject
     */
    async fetchMe() {
      const data = await fetchMeApi()
      this.user = data || null
      this.token = getToken()
      this.adminToken = getAdminToken()
      return this.user
    },
    /** 清理本地登录态（令牌与用户信息）。 */
    reset() {
      removeToken()
      removeAdminToken()
      this.token = ''
      this.adminToken = ''
      this.user = null
    },
    /**
     * 退出登录：尽力调用后端接口，无论成功与否都清理本地登录态。
     * @returns {Promise<void>} 无返回值
     */
    async logout() {
      try {
        await logoutApi()
      } catch {
        // 后端登出无状态：即使接口失败（如令牌已过期）也要清理本地登录态
      } finally {
        this.reset()
      }
    }
  }
})
