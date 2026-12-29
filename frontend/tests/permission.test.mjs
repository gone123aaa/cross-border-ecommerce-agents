// 角色权限矩阵、路由访问与菜单过滤纯函数测试（与后端 RBAC 一致）。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  PERMISSIONS,
  PERMISSION_LABELS,
  ROLES,
  ROLE_LABELS,
  ROLE_PERMISSIONS,
  canAccessRoute,
  filterMenuRoutes,
  getPermissions,
  hasPermission
} from '../src/utils/permission.js'

test('角色矩阵与后端 RBAC 一致：planner 全部、buyer 只读+运行、viewer 只读、finance 利润专属', () => {
  assert.deepEqual([...ROLES], ['planner', 'buyer', 'viewer', 'finance'])
  assert.deepEqual(
    [...getPermissions('planner')].sort(),
    Object.values(PERMISSIONS).sort()
  )
  assert.deepEqual(
    [...getPermissions('buyer')].sort(),
    [PERMISSIONS.READ, PERMISSIONS.RUN].sort()
  )
  assert.deepEqual(getPermissions('viewer'), [PERMISSIONS.READ])
  assert.deepEqual(
    [...getPermissions('finance')].sort(),
    [PERMISSIONS.READ, PERMISSIONS.RUN, PERMISSIONS.CONFIRM, PERMISSIONS.MANAGE_VERSIONS].sort()
  )
  assert.equal(PERMISSIONS.ROLLBACK_POLICY, 'rollback_policy')
  assert.equal(PERMISSIONS.CONFIGURE_AUTONOMY, 'configure_autonomy')
  assert.equal(PERMISSIONS.MANAGE_CACHE, 'manage_cache')
  assert.equal(PERMISSIONS.CONFIRM, 'confirm')
  assert.equal(PERMISSIONS.MANAGE_VERSIONS, 'manage_versions')
  assert.equal(PERMISSIONS.MANAGE_SCAN_SCHEDULE, 'manage_scan_schedule')
  assert.equal(PERMISSIONS.DELETE_SCAN, 'delete_scan')
  assert.equal(hasPermission('planner', PERMISSIONS.MANAGE_SCAN_SCHEDULE), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.MANAGE_SCAN_SCHEDULE), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.MANAGE_SCAN_SCHEDULE), false)
  assert.equal(hasPermission('finance', PERMISSIONS.MANAGE_SCAN_SCHEDULE), false)
  assert.equal(hasPermission('planner', PERMISSIONS.DELETE_SCAN), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.DELETE_SCAN), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.DELETE_SCAN), false)
  assert.equal(hasPermission('finance', PERMISSIONS.DELETE_SCAN), false)
  assert.equal(PERMISSION_LABELS[PERMISSIONS.DELETE_SCAN], '删除扫描记录')
  assert.equal(PERMISSIONS.RESET_DEMO_DATA, 'reset_demo_data')
  assert.equal(hasPermission('planner', PERMISSIONS.RESET_DEMO_DATA), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.RESET_DEMO_DATA), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.RESET_DEMO_DATA), false)
  assert.equal(hasPermission('finance', PERMISSIONS.RESET_DEMO_DATA), false)
  assert.equal(PERMISSION_LABELS[PERMISSIONS.RESET_DEMO_DATA], '重置演示数据')
  assert.equal(PERMISSIONS.DELETE_ANALYSIS, 'delete_analysis')
  assert.equal(hasPermission('planner', PERMISSIONS.DELETE_ANALYSIS), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.DELETE_ANALYSIS), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.DELETE_ANALYSIS), false)
  assert.equal(hasPermission('finance', PERMISSIONS.DELETE_ANALYSIS), false)
  assert.equal(PERMISSION_LABELS[PERMISSIONS.DELETE_ANALYSIS], '删除分析记录')
  assert.equal(hasPermission('planner', PERMISSIONS.MANAGE_CACHE), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.CONFIRM), false)
  assert.equal(hasPermission('buyer', PERMISSIONS.MANAGE_VERSIONS), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.CONFIRM), false)
  assert.equal(hasPermission('finance', PERMISSIONS.CONFIRM), true)
  assert.equal(hasPermission('finance', PERMISSIONS.MANAGE_VERSIONS), true)
  assert.equal(PERMISSION_LABELS[PERMISSIONS.CONFIRM], '财务确认')
  assert.equal(PERMISSION_LABELS[PERMISSIONS.MANAGE_VERSIONS], '管理口径版本')
  assert.equal(hasPermission('buyer', PERMISSIONS.MANAGE_CACHE), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.MANAGE_CACHE), false)
  assert.equal(PERMISSION_LABELS[PERMISSIONS.MANAGE_CACHE], '管理调研缓存')
})

test('hasPermission 按角色判定操作权限', () => {
  for (const permission of Object.values(PERMISSIONS)) {
    assert.equal(hasPermission('planner', permission), true)
  }
  assert.equal(hasPermission('buyer', PERMISSIONS.READ), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.RUN), true)
  assert.equal(hasPermission('buyer', PERMISSIONS.RESUME), false)
  assert.equal(hasPermission('buyer', PERMISSIONS.APPROVE), false)
  assert.equal(hasPermission('buyer', PERMISSIONS.REJECT), false)
  assert.equal(hasPermission('buyer', PERMISSIONS.ROLLBACK_POLICY), false)
  assert.equal(hasPermission('buyer', PERMISSIONS.CONFIGURE_AUTONOMY), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.READ), true)
  assert.equal(hasPermission('viewer', PERMISSIONS.RUN), false)
  assert.equal(hasPermission('viewer', PERMISSIONS.RESUME), false)
})

test('未知角色或未知权限一律拒绝', () => {
  assert.equal(hasPermission('admin', PERMISSIONS.READ), false)
  assert.equal(hasPermission('', PERMISSIONS.READ), false)
  assert.equal(hasPermission(null, PERMISSIONS.READ), false)
  assert.equal(hasPermission(undefined, PERMISSIONS.READ), false)
  assert.equal(hasPermission('planner', 'delete_all'), false)
  assert.equal(hasPermission('planner', undefined), false)
  assert.deepEqual(getPermissions('admin'), [])
  assert.equal(canAccessRoute('admin', { permission: PERMISSIONS.READ }), false)
})

test('权限矩阵只读，getPermissions 返回副本', () => {
  const permissions = getPermissions('viewer')
  permissions.push(PERMISSIONS.RUN)
  assert.deepEqual(getPermissions('viewer'), [PERMISSIONS.READ])
  assert.deepEqual(ROLE_PERMISSIONS.viewer, [PERMISSIONS.READ])
  assert.ok(Object.isFrozen(ROLE_PERMISSIONS))
  assert.ok(Object.isFrozen(ROLE_PERMISSIONS.viewer))
  assert.equal(ROLE_LABELS.planner, '计划员')
  assert.equal(ROLE_LABELS.buyer, '采购员')
  assert.equal(ROLE_LABELS.viewer, '查看者')
  assert.equal(ROLE_LABELS.finance, '财务')
})

test('PERMISSION_LABELS 覆盖全部权限并提供中文展示名', () => {
  for (const permission of Object.values(PERMISSIONS)) {
    assert.equal(typeof PERMISSION_LABELS[permission], 'string')
    assert.ok(PERMISSION_LABELS[permission].trim().length > 0)
  }
  assert.equal(PERMISSION_LABELS[PERMISSIONS.READ], '查看数据')
  assert.equal(PERMISSION_LABELS[PERMISSIONS.RUN], '运行补货决策')
  assert.equal(PERMISSION_LABELS[PERMISSIONS.APPROVE], '审批通过')
  assert.equal(PERMISSION_LABELS[PERMISSIONS.ROLLBACK_POLICY], '回滚策略')
  assert.ok(Object.isFrozen(PERMISSION_LABELS))
})

test('canAccessRoute 支持无限制、角色白名单与权限要求', () => {
  assert.equal(canAccessRoute('viewer', undefined), true)
  assert.equal(canAccessRoute('viewer', {}), true)
  assert.equal(canAccessRoute('viewer', { permission: PERMISSIONS.READ }), true)
  assert.equal(canAccessRoute('viewer', { permission: PERMISSIONS.RUN }), false)
  assert.equal(canAccessRoute('buyer', { permission: PERMISSIONS.RUN }), true)
  assert.equal(
    canAccessRoute('planner', { permission: [PERMISSIONS.READ, PERMISSIONS.APPROVE] }),
    true
  )
  assert.equal(
    canAccessRoute('buyer', { permission: [PERMISSIONS.READ, PERMISSIONS.APPROVE] }),
    false
  )
  assert.equal(canAccessRoute('buyer', { roles: ['planner'] }), false)
  assert.equal(canAccessRoute('planner', { roles: ['planner', 'buyer'] }), true)
  // finance 仅有利润模块权限：带现有业务模块角色白名单的路由一律拒绝
  assert.equal(canAccessRoute('finance', { permission: PERMISSIONS.READ }), true)
  assert.equal(
    canAccessRoute('finance', {
      roles: ['planner', 'buyer', 'viewer'],
      permission: PERMISSIONS.READ
    }),
    false
  )
  // roles 与 permission 同时存在时需同时满足
  assert.equal(
    canAccessRoute('buyer', { roles: ['planner', 'buyer'], permission: PERMISSIONS.APPROVE }),
    false
  )
})

test('filterMenuRoutes 按角色过滤菜单且不修改原数组', () => {
  const source = [
    { path: '/home', name: 'home', meta: { title: '首页' } },
    { path: '/dashboard', name: 'dashboard', meta: { title: '看板', permission: 'read' } },
    { path: '/config', name: 'config', meta: { title: '策略配置', permission: 'configure_autonomy' } },
    { path: '/hidden', name: 'hidden', meta: { title: '隐藏页', hidden: true } },
    { path: '/shared', name: 'shared', meta: { title: '公告', roles: ['planner', 'buyer'] } },
    { name: 'noTitle', meta: {} }
  ]

  const plannerMenu = filterMenuRoutes(source, 'planner')
  assert.deepEqual(
    plannerMenu.map((route) => route.path),
    ['/home', '/dashboard', '/config', '/shared']
  )

  const buyerMenu = filterMenuRoutes(source, 'buyer')
  assert.deepEqual(
    buyerMenu.map((route) => route.path),
    ['/home', '/dashboard', '/shared']
  )

  const viewerMenu = filterMenuRoutes(source, 'viewer')
  assert.deepEqual(viewerMenu.map((route) => route.path), ['/home', '/dashboard'])

  assert.equal(source.length, 6)
  assert.deepEqual(source[0], { path: '/home', name: 'home', meta: { title: '首页' } })
})

test('filterMenuRoutes 递归过滤子菜单并在子菜单全隐藏时移除父菜单', () => {
  const source = [
    {
      path: '/system',
      name: 'system',
      meta: { title: '系统' },
      children: [
        { path: '/system/users', name: 'users', meta: { title: '用户', permission: 'read' } },
        {
          path: '/system/autonomy',
          name: 'autonomy',
          meta: { title: '自治配置', permission: 'configure_autonomy' }
        }
      ]
    },
    {
      path: '/admin-only',
      name: 'adminOnly',
      meta: { title: '仅计划员' },
      children: [
        { path: '/admin-only/policy', name: 'policy', meta: { title: '策略', roles: ['planner'] } }
      ]
    }
  ]

  const viewerMenu = filterMenuRoutes(source, 'viewer')
  assert.deepEqual(viewerMenu.map((route) => route.path), ['/system'])
  assert.deepEqual(
    viewerMenu[0].children.map((route) => route.path),
    ['/system/users']
  )

  const plannerMenu = filterMenuRoutes(source, 'planner')
  assert.deepEqual(plannerMenu.map((route) => route.path), ['/system', '/admin-only'])
  assert.deepEqual(
    plannerMenu[0].children.map((route) => route.path),
    ['/system/users', '/system/autonomy']
  )
  // 原对象未被改动
  assert.equal(source[0].children.length, 2)
})
