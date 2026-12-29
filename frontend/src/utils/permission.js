/**
 * 角色权限矩阵、路由访问与菜单过滤纯函数（与后端 RBAC 保持一致）。
 * 角色：planner（全部权限）/ buyer（只读 + 运行）/ viewer（只读）/ finance（利润与对账专属）。
 */

/** 角色列表（与后端 Role 枚举值一致）。 */
export const ROLES = Object.freeze(['planner', 'buyer', 'viewer', 'finance'])

/** 已上线的选品调研与供应链模块共用的角色白名单。 */
export const BUSINESS_ROLES = Object.freeze(['planner', 'buyer', 'viewer'])

/** 利润与对账模块可访问角色（含 finance 专属角色）。 */
export const PROFIT_ROLES = Object.freeze(['planner', 'buyer', 'viewer', 'finance'])

/** 操作权限常量（与后端 Permission 枚举值一致）。 */
export const PERMISSIONS = Object.freeze({
  READ: 'read',
  RUN: 'run',
  RESUME: 'resume',
  APPROVE: 'approve',
  REJECT: 'reject',
  ROLLBACK_POLICY: 'rollback_policy',
  CONFIGURE_AUTONOMY: 'configure_autonomy',
  MANAGE_CACHE: 'manage_cache',
  CONFIRM: 'confirm',
  MANAGE_VERSIONS: 'manage_versions',
  MANAGE_SCAN_SCHEDULE: 'manage_scan_schedule',
  DELETE_SCAN: 'delete_scan',
  RESET_DEMO_DATA: 'reset_demo_data',
  DELETE_ANALYSIS: 'delete_analysis'
})

/** 角色权限矩阵：只读冻结，避免运行时被误改。 */
export const ROLE_PERMISSIONS = Object.freeze({
  planner: Object.freeze(Object.values(PERMISSIONS)),
  buyer: Object.freeze([PERMISSIONS.READ, PERMISSIONS.RUN]),
  viewer: Object.freeze([PERMISSIONS.READ]),
  finance: Object.freeze([
    PERMISSIONS.READ,
    PERMISSIONS.RUN,
    PERMISSIONS.CONFIRM,
    PERMISSIONS.MANAGE_VERSIONS
  ])
})

/** 角色中文显示名（顶栏与首页展示用）。 */
export const ROLE_LABELS = Object.freeze({
  planner: '计划员',
  buyer: '采购员',
  viewer: '查看者',
  finance: '财务'
})

/** 权限中文显示名（首页权限说明与操作提示用）。 */
export const PERMISSION_LABELS = Object.freeze({
  [PERMISSIONS.READ]: '查看数据',
  [PERMISSIONS.RUN]: '运行补货决策',
  [PERMISSIONS.RESUME]: '恢复运行',
  [PERMISSIONS.APPROVE]: '审批通过',
  [PERMISSIONS.REJECT]: '审批驳回',
  [PERMISSIONS.ROLLBACK_POLICY]: '回滚策略',
  [PERMISSIONS.CONFIGURE_AUTONOMY]: '配置自治档',
  [PERMISSIONS.MANAGE_CACHE]: '管理调研缓存',
  [PERMISSIONS.CONFIRM]: '财务确认',
  [PERMISSIONS.MANAGE_VERSIONS]: '管理口径版本',
  [PERMISSIONS.MANAGE_SCAN_SCHEDULE]: '配置定时扫描',
  [PERMISSIONS.DELETE_SCAN]: '删除扫描记录',
  [PERMISSIONS.RESET_DEMO_DATA]: '重置演示数据',
  [PERMISSIONS.DELETE_ANALYSIS]: '删除分析记录'
})

/**
 * 判断角色是否拥有指定操作权限。
 *
 * @param {string} role 用户角色。
 * @param {string} permission 操作权限标识。
 * @returns {boolean} 拥有权限返回 true；未知角色或未知权限返回 false。
 */
export function hasPermission(role, permission) {
  const granted = ROLE_PERMISSIONS[role]
  return Boolean(granted && granted.includes(permission))
}

/**
 * 获取角色拥有的权限列表副本。
 *
 * @param {string} role 用户角色。
 * @returns {string[]} 权限标识数组；未知角色返回空数组。
 */
export function getPermissions(role) {
  const granted = ROLE_PERMISSIONS[role]
  return granted ? [...granted] : []
}

/**
 * 判断角色能否访问路由（依据路由 meta 的 roles 与 permission 约束）。
 *
 * @param {string} role 用户角色。
 * @param {object} [meta] 路由 meta；roles 为角色白名单，permission 为单个或数组权限要求。
 * @returns {boolean} 允许访问返回 true；roles 与 permission 同时存在时需同时满足。
 */
export function canAccessRoute(role, meta = {}) {
  const rules = meta && typeof meta === 'object' ? meta : {}
  if (Array.isArray(rules.roles) && rules.roles.length > 0 && !rules.roles.includes(role)) {
    return false
  }
  const raw = rules.permission
  const required = Array.isArray(raw) ? raw : raw ? [raw] : []
  return required.every((permission) => hasPermission(role, permission))
}

/**
 * 从路由列表中过滤出当前角色可见的菜单项（不修改入参）。
 * 规则：必须有 meta.title、未标记 hidden、满足 canAccessRoute；
 * 含 children 的父菜单会递归过滤，子菜单全部不可见时移除父菜单。
 *
 * @param {Array<object>} routes 路由配置数组（通常为主布局的 children）。
 * @param {string} role 用户角色。
 * @returns {Array<object>} 过滤后的菜单路由副本。
 */
export function filterMenuRoutes(routes, role) {
  if (!Array.isArray(routes)) return []
  const result = []
  for (const route of routes) {
    const meta = route?.meta
    if (!meta?.title || meta.hidden) continue
    if (!canAccessRoute(role, meta)) continue
    if (Array.isArray(route.children)) {
      const children = filterMenuRoutes(route.children, role)
      if (children.length === 0) continue
      result.push({ ...route, children })
    } else {
      result.push(route)
    }
  }
  return result
}
