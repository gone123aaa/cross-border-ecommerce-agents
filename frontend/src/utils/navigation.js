/**
 * 六模块侧边栏导航纯函数：模块配置、按角色与路由权限构建菜单分组、当前高亮菜单解析。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 * 菜单权限以路由 meta 为唯一来源，本文件只描述模块分组与展示顺序。
 */
import { canAccessRoute } from './permission.js'

/**
 * 冻结菜单项配置（含可选的查询约束与前缀匹配规则）。
 *
 * @param {Array<Record<string, unknown>>} items 原始菜单项配置。
 * @returns {Array<Record<string, unknown>>} 冻结后的菜单项副本数组。
 */
function freezeItems(items) {
  return Object.freeze(
    items.map((item) => {
      const copy = {
        key: item.key,
        title: item.title,
        routeName: item.routeName,
        path: item.path
      }
      if (item.query && typeof item.query === 'object') {
        copy.query = Object.freeze({ ...item.query })
      }
      if (Array.isArray(item.activePrefixes)) {
        copy.activePrefixes = Object.freeze([...item.activePrefixes])
      }
      return Object.freeze(copy)
    })
  )
}

/**
 * 六个一级模块导航配置（按需求文档模块顺序：
 * 平台通用、选品调研、供应链计划、利润与对账、广告与经营、客服退货与合规知识）。
 * 未实现的三个业务模块仅标记 planning，不配置入口、不建空白页；
 * 「结果详情」通过 /product-research?lookup=1 进入按运行 ID 查询，详情路由 /product-research/runs/:runId 高亮该项。
 */
export const NAV_MODULES = Object.freeze(
  [
    {
      key: 'general',
      title: '平台通用',
      items: [
        { key: 'home', title: '首页', routeName: 'Home', path: '/home' },
        {
          key: 'platform-console',
          title: '控制台',
          routeName: 'PlatformConsole',
          path: '/console'
        }
      ]
    },
    {
      key: 'product-research',
      title: '选品调研',
      items: [
        {
          key: 'product-research-run',
          title: '调研发起',
          routeName: 'ProductResearch',
          path: '/product-research'
        },
        {
          key: 'product-research-history',
          title: '历史记录',
          routeName: 'ProductResearchHistory',
          path: '/product-research/history'
        },
        {
          key: 'product-research-detail',
          title: '结果详情',
          routeName: 'ProductResearchRunDetail',
          path: '/product-research',
          query: { lookup: '1' },
          activePrefixes: ['/product-research/runs/']
        }
      ]
    },
    {
      key: 'supply-chain',
      title: '供应链计划',
      items: [
        {
          key: 'supply-chain-dashboard',
          title: '供应链计划看板',
          routeName: 'Dashboard',
          path: '/dashboard'
        },
        {
          key: 'supply-chain-decision',
          title: '演示 SKU 决策结果',
          routeName: 'Decision',
          path: '/decision'
        },
        {
          key: 'supply-chain-drafts',
          title: '补货建议与草稿',
          routeName: 'Drafts',
          path: '/drafts'
        },
        {
          key: 'supply-chain-approvals',
          title: '审批中心',
          routeName: 'Approvals',
          path: '/approvals'
        },
        {
          key: 'supply-chain-orders',
          title: '采购订单与审计',
          routeName: 'Orders',
          path: '/orders'
        },
        {
          key: 'supply-chain-runs',
          title: '运行记录与检查点',
          routeName: 'Runs',
          path: '/runs'
        }
      ]
    },
    {
      key: 'profit',
      title: '利润与对账',
      items: [
        {
          key: 'profit-analyses',
          title: '利润分析',
          routeName: 'ProfitRecon',
          path: '/profit-recon'
        }
      ]
    },
    { key: 'advertising', title: '广告与经营', planning: true, items: [] },
    { key: 'service', title: '客服退货与合规知识', planning: true, items: [] }
  ].map((mod) =>
    Object.freeze({
      key: mod.key,
      title: mod.title,
      planning: Boolean(mod.planning),
      items: freezeItems(mod.items || [])
    })
  )
)

/**
 * 生成菜单项唯一索引（同时作为 el-menu 的 index 与路由跳转目标）。
 * 带查询约束的入口拼成 path?k=v 形式。
 *
 * @param {Record<string, unknown>} item 菜单项配置。
 * @returns {string} 菜单索引。
 */
function buildMenuIndex(item) {
  const path = typeof item?.path === 'string' ? item.path : ''
  const entries =
    item?.query && typeof item.query === 'object' ? Object.entries(item.query) : []
  const search = entries
    .filter(([, value]) => value !== undefined && value !== null && value !== '')
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
    .join('&')
  return search ? `${path}?${search}` : path
}

/**
 * 解析菜单索引为路径与查询参数对象（用于查询约束与当前路由匹配）。
 *
 * @param {unknown} index 菜单索引字符串。
 * @returns {{ pathname: string, query: Record<string, string> }} 路径与查询参数。
 */
function parseMenuIndex(index) {
  const value = typeof index === 'string' ? index : ''
  const pos = value.indexOf('?')
  if (pos < 0) return { pathname: value, query: {} }
  const query = {}
  for (const pair of value.slice(pos + 1).split('&')) {
    if (!pair) continue
    const eq = pair.indexOf('=')
    const rawKey = eq < 0 ? pair : pair.slice(0, eq)
    const rawValue = eq < 0 ? '' : pair.slice(eq + 1)
    try {
      query[decodeURIComponent(rawKey)] = decodeURIComponent(rawValue)
    } catch {
      query[rawKey] = rawValue
    }
  }
  return { pathname: value.slice(0, pos), query }
}

/**
 * 判断路由查询参数是否满足菜单项的查询约束（按字符串比较，兼容数字与字符串）。
 *
 * @param {Record<string, string>} constraints 菜单项查询约束。
 * @param {Record<string, unknown>} routeQuery 当前路由 query。
 * @returns {boolean} 全部约束匹配返回 true。
 */
function queryMatches(constraints, routeQuery) {
  const source = routeQuery && typeof routeQuery === 'object' ? routeQuery : {}
  return Object.entries(constraints).every(([key, expected]) => {
    const actual = source[key]
    if (actual === undefined || actual === null) return false
    if (Array.isArray(actual)) {
      return actual.length > 0 && String(actual[0]) === String(expected)
    }
    return String(actual) === String(expected)
  })
}

/**
 * 按角色权限与路由记录构建侧边栏菜单分组。
 * 规则：规划中模块始终保留并标记 disabled；普通模块的菜单项需路由存在且满足路由 meta 权限；
 * 模块内无可见菜单项时移除该模块（规划中模块除外）。
 *
 * @param {Array<object>|null|undefined} modules 模块配置（通常为 NAV_MODULES）。
 * @param {string} role 当前角色。
 * @param {(name: string) => { meta?: Record<string, unknown> } | null | undefined} resolveRoute 按路由名解析路由记录。
 * @returns {Array<object>} 菜单分组副本数组。
 */
export function buildMenuModules(modules, role, resolveRoute) {
  if (!Array.isArray(modules)) return []
  const resolve = typeof resolveRoute === 'function' ? resolveRoute : () => null
  const result = []
  for (const mod of modules) {
    if (!mod || typeof mod !== 'object') continue
    if (mod.planning) {
      result.push({
        key: mod.key,
        title: mod.title,
        planning: true,
        disabled: true,
        items: []
      })
      continue
    }
    const items = []
    const rawItems = Array.isArray(mod.items) ? mod.items : []
    for (const item of rawItems) {
      if (!item || typeof item !== 'object') continue
      const record = resolve(item.routeName)
      if (!record) continue
      if (!canAccessRoute(role, record.meta)) continue
      items.push({
        key: item.key,
        title: item.title,
        index: buildMenuIndex(item),
        path: item.path,
        routeName: item.routeName,
        disabled: false,
        activePrefixes: Array.isArray(item.activePrefixes) ? [...item.activePrefixes] : []
      })
    }
    if (items.length === 0) continue
    result.push({
      key: mod.key,
      title: mod.title,
      planning: false,
      disabled: false,
      items
    })
  }
  return result
}

/**
 * 计算当前路由应高亮的菜单索引。
 * 匹配优先级：前缀匹配（如结果详情 /product-research/runs/:runId）→ 带查询约束的入口 → 纯路径精确匹配。
 *
 * @param {Array<object>|null|undefined} menuModules 已构建的菜单分组。
 * @param {{ path?: string, query?: Record<string, unknown> }|null|undefined} route 当前路由。
 * @returns {string} 命中的菜单索引；未命中返回空字符串。
 */
export function resolveActiveMenu(menuModules, route) {
  if (!Array.isArray(menuModules)) return ''
  const pathname = typeof route?.path === 'string' ? route.path : ''
  if (!pathname) return ''
  const query = route?.query && typeof route.query === 'object' ? route.query : {}
  const items = menuModules.flatMap((mod) => (Array.isArray(mod?.items) ? mod.items : []))

  // 1. 前缀匹配：详情路由 /product-research/runs/:runId 高亮「结果详情」
  for (const item of items) {
    const prefixes = Array.isArray(item?.activePrefixes) ? item.activePrefixes : []
    if (
      prefixes.some(
        (prefix) => typeof prefix === 'string' && prefix && pathname.startsWith(prefix)
      )
    ) {
      return item.index
    }
  }
  // 2. 带查询约束的入口：如 /product-research?lookup=1
  for (const item of items) {
    const parsed = parseMenuIndex(item?.index)
    if (
      Object.keys(parsed.query).length > 0 &&
      parsed.pathname === pathname &&
      queryMatches(parsed.query, query)
    ) {
      return item.index
    }
  }
  // 3. 纯路径精确匹配
  for (const item of items) {
    const parsed = parseMenuIndex(item?.index)
    if (Object.keys(parsed.query).length === 0 && parsed.pathname === pathname) {
      return item.index
    }
  }
  return ''
}
