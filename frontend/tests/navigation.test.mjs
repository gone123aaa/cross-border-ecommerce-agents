// 六模块侧边栏导航纯函数测试：模块配置、按角色与路由权限构建菜单、当前菜单高亮解析。
import assert from 'node:assert/strict'
import test from 'node:test'
import { NAV_MODULES, buildMenuModules, resolveActiveMenu } from '../src/utils/navigation.js'
import { PROFIT_ROLES } from '../src/utils/permission.js'

// 测试用路由记录桩：与 router/index.js 的 name / meta.permission / meta.roles 对应
const BUSINESS_ROLES = ['planner', 'buyer', 'viewer']
const ROUTE_RECORDS = {
  Home: { meta: { title: '首页' } },
  ProductResearch: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  ProductResearchHistory: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  ProductResearchRunDetail: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  PlatformConsole: { meta: { roles: ['planner'] } },
  Dashboard: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  Decision: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  Drafts: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  Approvals: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  Orders: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  Runs: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  PurchaseExecution: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  SupplyChainLoop: { meta: { permission: 'read', roles: BUSINESS_ROLES } },
  ProfitRecon: { meta: { permission: 'read', roles: PROFIT_ROLES } },
  ProfitReconDetail: { meta: { permission: 'read', roles: BUSINESS_ROLES, hidden: true } },
  AdsOperations: { meta: { permission: 'read', roles: BUSINESS_ROLES } }
}

/**
 * 按路由名解析桩记录。
 * @param {string} name 路由名。
 * @returns {{ meta: Record<string, unknown> } | null} 路由记录桩。
 */
function resolveRoute(name) {
  return ROUTE_RECORDS[name] || null
}

test('NAV_MODULES 固定六个一级模块并保持需求顺序', () => {
  assert.ok(Object.isFrozen(NAV_MODULES))
  assert.deepEqual(
    NAV_MODULES.map((mod) => mod.key),
    ['general', 'product-research', 'supply-chain', 'profit', 'advertising', 'service']
  )
  assert.deepEqual(
    NAV_MODULES.map((mod) => mod.title),
    ['平台通用', '选品调研', '供应链计划', '利润与对账', '广告与经营', '客服退货与合规知识']
  )
  for (const mod of NAV_MODULES) {
    assert.ok(Object.isFrozen(mod))
    assert.ok(Array.isArray(mod.items))
    assert.ok(Object.isFrozen(mod.items))
    for (const item of mod.items) {
      assert.ok(Object.isFrozen(item))
      assert.ok(item.key.trim().length > 0)
      assert.ok(item.title.trim().length > 0)
      assert.ok(item.routeName.trim().length > 0)
      assert.ok(item.path.startsWith('/'))
    }
  }
  assert.deepEqual(
    NAV_MODULES.slice(0, 5).map((mod) => Boolean(mod.planning)),
    [false, false, false, false, false]
  )
  assert.deepEqual(
    NAV_MODULES.slice(5).map((mod) => Boolean(mod.planning)),
    [true]
  )
  for (const mod of NAV_MODULES.slice(5)) {
    assert.equal(mod.items.length, 0, '规划中模块不得配置可点击入口')
  }
  assert.deepEqual(
    NAV_MODULES[4].items.map((item) => item.routeName),
    ['AdsOperations']
  )
  assert.deepEqual(
    NAV_MODULES[4].items.map((item) => item.path),
    ['/ads-operations']
  )
  assert.deepEqual(
    NAV_MODULES[3].items.map((item) => item.routeName),
    ['ProfitRecon']
  )
  assert.deepEqual(
    NAV_MODULES[3].items.map((item) => item.path),
    ['/profit-recon']
  )
  assert.deepEqual(
    NAV_MODULES[1].items.map((item) => item.title),
    ['调研发起', '历史记录']
  )
  assert.deepEqual(
    NAV_MODULES[0].items.map((item) => item.routeName),
    ['Home', 'PlatformConsole']
  )
  assert.deepEqual(
    NAV_MODULES[0].items.map((item) => item.path),
    ['/home', '/console']
  )
  assert.deepEqual(
    NAV_MODULES[2].items.map((item) => item.routeName),
    ['Dashboard', 'Decision', 'Drafts', 'PurchaseExecution', 'SupplyChainLoop']
  )
  assert.deepEqual(
    NAV_MODULES[2].items.map((item) => item.path),
    ['/dashboard', '/decision', '/drafts', '/purchase-execution', '/supply-chain-loop']
  )
  assert.deepEqual(
    NAV_MODULES[2].items.map((item) => item.title),
    ['供应链计划看板', '补货决策', '采购计划', '采购执行', '供应链闭环']
  )
})

test('buildMenuModules 按角色与路由权限构建启用模块：控制台仅 planner 可见', () => {
  for (const role of ['planner', 'buyer', 'viewer']) {
    const menu = buildMenuModules(NAV_MODULES, role, resolveRoute)
    assert.deepEqual(
      menu.map((mod) => mod.key),
      ['general', 'product-research', 'supply-chain', 'profit', 'advertising', 'service']
    )
    assert.deepEqual(
      menu.slice(0, 4).map((mod) => mod.items.length),
      role === 'planner' ? [2, 2, 5, 1] : [1, 2, 5, 1]
    )
    for (const mod of menu.slice(0, 3)) {
      assert.equal(mod.planning, false)
      assert.equal(mod.disabled, false)
      for (const item of mod.items) {
        assert.equal(item.disabled, false)
        assert.ok(item.title.trim().length > 0)
      }
    }
    assert.deepEqual(
      menu[0].items.map((item) => item.index),
      role === 'planner' ? ['/home', '/console'] : ['/home']
    )
    assert.deepEqual(
      menu[1].items.map((item) => item.index),
      ['/product-research', '/product-research/history']
    )
    assert.deepEqual(
      menu[2].items.map((item) => item.index),
      ['/dashboard', '/decision', '/drafts', '/purchase-execution', '/supply-chain-loop']
    )
    assert.deepEqual(menu[3].items.map((item) => item.index), ['/profit-recon'])
    assert.equal(menu[4].planning, false)
    assert.equal(menu[4].disabled, false)
    assert.deepEqual(menu[4].items.map((item) => item.index), ['/ads-operations'])
    assert.deepEqual(menu[1].items[0].activePrefixes, ['/product-research/runs/'])
    for (const mod of menu.slice(5)) {
      assert.equal(mod.planning, true)
      assert.equal(mod.disabled, true)
      assert.deepEqual(mod.items, [])
    }
  }
})

test('finance 角色显示利润与对账菜单，不显示选品调研与供应链计划', () => {
  const menu = buildMenuModules(NAV_MODULES, 'finance', resolveRoute)
  assert.deepEqual(
    menu.map((mod) => mod.key),
    ['general', 'profit', 'service']
  )
  assert.deepEqual(menu[0].items.map((item) => item.index), ['/home'])
  assert.equal(menu[1].planning, false)
  assert.deepEqual(menu[1].items.map((item) => item.index), ['/profit-recon'])
  for (const mod of menu.slice(2)) {
    assert.equal(mod.planning, true)
    assert.equal(mod.disabled, true)
    assert.deepEqual(mod.items, [])
  }
})

test('buildMenuModules 按路由权限过滤入口并在模块无可视入口时移除模块', () => {
  const modules = [
    {
      key: 'm1',
      title: '模块一',
      items: [
        { key: 'a', title: 'A', routeName: 'RunOnly', path: '/run-only' },
        { key: 'b', title: 'B', routeName: 'Missing', path: '/missing' }
      ]
    },
    {
      key: 'm2',
      title: '模块二',
      items: [{ key: 'c', title: 'C', routeName: 'RunOnly', path: '/run-only-c' }]
    },
    { key: 'm3', title: '规划模块', planning: true, items: [] }
  ]
  const stub = (name) => {
    if (name === 'RunOnly') return { meta: { title: '仅可运行', permission: 'run' } }
    return null
  }

  const plannerMenu = buildMenuModules(modules, 'planner', stub)
  assert.deepEqual(plannerMenu.map((mod) => mod.key), ['m1', 'm2', 'm3'])
  assert.deepEqual(
    plannerMenu[0].items.map((item) => item.key),
    ['a']
  )
  assert.notEqual(plannerMenu[0], modules[0])
  assert.notEqual(plannerMenu[0].items[0], modules[0].items[0])

  const viewerMenu = buildMenuModules(modules, 'viewer', stub)
  assert.deepEqual(viewerMenu.map((mod) => mod.key), ['m3'])
  assert.deepEqual(viewerMenu[0], {
    key: 'm3',
    title: '规划模块',
    planning: true,
    disabled: true,
    items: []
  })
  // 原始配置未被修改
  assert.equal(modules[0].items.length, 2)
  assert.equal(modules[1].items.length, 1)

  assert.deepEqual(buildMenuModules(null, 'planner', stub), [])
  assert.deepEqual(buildMenuModules(modules, 'planner', null), [
    { key: 'm3', title: '规划模块', planning: true, disabled: true, items: [] }
  ])
})

test('buildMenuModules 对无权限约束的首页保留给任意角色，规划中模块始终展示', () => {
  const menu = buildMenuModules(NAV_MODULES, 'unknown-role', resolveRoute)
  // 利润模块已启用且有 PROFIT_ROLES 白名单，未知角色无法访问
  assert.deepEqual(
    menu.map((mod) => mod.key),
    ['general', 'service']
  )
  assert.deepEqual(
    menu[0].items.map((item) => item.index),
    ['/home']
  )
  // 规划中模块始终展示（即使角色未知）
  for (const mod of menu.slice(1)) {
    assert.equal(mod.planning, true)
    assert.equal(mod.disabled, true)
  }
})

test('resolveActiveMenu 按路径、查询参数与前缀匹配当前高亮菜单项', () => {
  const menu = buildMenuModules(NAV_MODULES, 'planner', resolveRoute)

  assert.equal(resolveActiveMenu(menu, { path: '/home' }), '/home')
  assert.equal(resolveActiveMenu(menu, { path: '/product-research' }), '/product-research')
  assert.equal(
    resolveActiveMenu(menu, { path: '/product-research/history' }),
    '/product-research/history'
  )
  assert.equal(
    resolveActiveMenu(menu, { path: '/product-research', query: { lookup: '1' } }),
    '/product-research'
  )
  assert.equal(
    resolveActiveMenu(menu, { path: '/product-research', query: { lookup: 1 } }),
    '/product-research'
  )
  assert.equal(
    resolveActiveMenu(menu, { path: '/product-research', query: { lookup: '0' } }),
    '/product-research'
  )
  assert.equal(
    resolveActiveMenu(menu, { path: '/product-research/runs/run-001' }),
    '/product-research'
  )
  assert.equal(
    resolveActiveMenu(menu, { path: '/product-research/runs/run-001', query: {} }),
    '/product-research'
  )
  assert.equal(resolveActiveMenu(menu, { path: '/dashboard' }), '/dashboard')
  assert.equal(
    resolveActiveMenu(menu, { path: '/dashboard', query: { foo: 'bar' } }),
    '/dashboard'
  )
  assert.equal(resolveActiveMenu(menu, { path: '/unknown' }), '')
  assert.equal(resolveActiveMenu(menu, null), '')
  assert.equal(resolveActiveMenu(null, { path: '/home' }), '')
})
