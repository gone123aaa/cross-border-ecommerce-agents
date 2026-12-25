// 首页大屏纯函数测试：概览指标、审批路由分布、最近运行行数据与快捷入口过滤。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  HOME_SHORTCUTS,
  buildApprovalRouteRows,
  buildHomeMetrics,
  buildHomeRunRows,
  buildHomeShortcuts
} from '../src/utils/home.js'

test('buildHomeMetrics 汇总概览指标并格式化展示值', () => {
  const metrics = buildHomeMetrics({
    draftCount: 3,
    pendingApprovalCount: 2,
    approvalRouteDistribution: { auto: 1, approval: 2, multi_approval: 1, deny: 0 },
    recentRuns: [{ runId: 'r1' }, { runId: 'r2' }]
  })
  const byKey = Object.fromEntries(metrics.map((item) => [item.key, item]))

  assert.deepEqual(
    metrics.map((item) => item.key),
    ['draftCount', 'pendingApprovalCount', 'approvalRouteTotal', 'recentRunCount']
  )
  assert.equal(byKey.draftCount.label, '补货草稿')
  assert.equal(byKey.draftCount.value, '3')
  assert.equal(byKey.pendingApprovalCount.label, '待审批审批单')
  assert.equal(byKey.pendingApprovalCount.value, '2')
  assert.equal(byKey.approvalRouteTotal.label, '审批路由记录')
  assert.equal(byKey.approvalRouteTotal.value, '4')
  assert.equal(byKey.recentRunCount.label, '最近运行')
  assert.equal(byKey.recentRunCount.value, '2')
  for (const item of metrics) {
    assert.equal(typeof item.hint, 'string')
    assert.ok(item.hint.trim().length > 0)
    assert.ok(['primary', 'success', 'warning', 'danger', 'info'].includes(item.tagType))
  }
})

test('buildHomeMetrics 对缺失或非法概览数据安全回退为 0', () => {
  for (const input of [undefined, null, {}, { draftCount: -1, pendingApprovalCount: 'abc' }]) {
    const metrics = buildHomeMetrics(input)
    assert.deepEqual(
      metrics.map((item) => item.value),
      ['0', '0', '0', '0']
    )
  }
})

test('buildApprovalRouteRows 按固定顺序计算各路由计数、占比与标签色', () => {
  const result = buildApprovalRouteRows({
    approvalRouteDistribution: { auto: 2, approval: 1, multi_approval: 1 }
  })
  assert.equal(result.total, 4)
  assert.deepEqual(
    result.rows.map((row) => row.key),
    ['auto', 'approval', 'multi_approval', 'deny']
  )
  assert.equal(result.rows[0].label, '自动通过')
  assert.equal(result.rows[0].count, 2)
  assert.equal(result.rows[0].percent, 50)
  assert.equal(result.rows[0].tagType, 'success')
  assert.equal(result.rows[1].label, '需审批')
  assert.equal(result.rows[1].percent, 25)
  assert.equal(result.rows[1].tagType, 'warning')
  assert.equal(result.rows[2].label, '需多级审批')
  assert.equal(result.rows[2].tagType, 'danger')
  assert.equal(result.rows[3].label, '拒绝')
  assert.equal(result.rows[3].count, 0)
  assert.equal(result.rows[3].percent, 0)
  assert.equal(result.rows[3].tagType, 'danger')
})

test('buildApprovalRouteRows 对空数据与非法计数回退，并让占比合计不超过 100', () => {
  const empty = buildApprovalRouteRows(null)
  assert.equal(empty.total, 0)
  assert.deepEqual(
    empty.rows.map((row) => row.percent),
    [0, 0, 0, 0]
  )

  const dirty = buildApprovalRouteRows({
    approvalRouteDistribution: { auto: '2', approval: -3, multi_approval: null, deny: 'x', extra: 9 }
  })
  assert.equal(dirty.total, 2)
  assert.equal(dirty.rows[0].count, 2)
  assert.equal(dirty.rows[0].percent, 100)
  assert.equal(dirty.rows[1].count, 0)

  const thirds = buildApprovalRouteRows({
    approvalRouteDistribution: { auto: 1, approval: 1, multi_approval: 1, deny: 0 }
  })
  assert.equal(thirds.total, 3)
  assert.deepEqual(
    thirds.rows.map((row) => row.percent),
    [33, 33, 33, 0]
  )
  const percentSum = thirds.rows.reduce((sum, row) => sum + row.percent, 0)
  assert.ok(percentSum <= 100)
})

test('buildHomeRunRows 格式化最近运行摘要并保留枚举原值', () => {
  const rows = buildHomeRunRows([
    {
      runId: 'run-001',
      sku: 'TEE-RD-S',
      asOf: '2026-03-31T00:00:00+00:00',
      status: 'pending_approval',
      approvalRoute: 'approval',
      stopReason: null,
      createdBy: 'planner',
      createdAt: '2026-03-31T01:02:03+00:00'
    },
    { runId: '', sku: null, status: 'stopped', stopReason: 'missing_sales' }
  ])
  assert.equal(rows.length, 2)
  assert.equal(rows[0].runId, 'run-001')
  assert.equal(rows[0].sku, 'TEE-RD-S')
  assert.equal(rows[0].asOf, '2026-03-31')
  assert.equal(rows[0].status, 'pending_approval')
  assert.equal(rows[0].statusLabel, '待审批')
  assert.equal(rows[0].approvalRoute, 'approval')
  assert.equal(rows[0].approvalRouteLabel, '人工审批')
  assert.equal(rows[0].stopReasonLabel, '—')
  assert.equal(rows[0].createdAt, '2026-03-31 09:02:03')
  assert.equal(rows[0].createdBy, 'planner')

  assert.equal(rows[1].runId, '—')
  assert.equal(rows[1].sku, '—')
  assert.equal(rows[1].statusLabel, '已停止')
  assert.equal(rows[1].approvalRouteLabel, '—')
  assert.equal(rows[1].stopReason, 'missing_sales')
  assert.equal(rows[1].stopReasonLabel, '缺少销量数据')
  assert.equal(rows[1].asOf, '—')
  assert.equal(rows[1].createdAt, '—')

  assert.deepEqual(buildHomeRunRows(null), [])
  assert.deepEqual(buildHomeRunRows(undefined), [])
})

test('buildHomeShortcuts 返回完整的八个业务页面入口并按权限过滤', () => {
  assert.ok(Object.isFrozen(HOME_SHORTCUTS))
  assert.deepEqual(
    HOME_SHORTCUTS.map((item) => item.path),
    [
      '/product-research',
      '/product-research?lookup=1',
      '/dashboard',
      '/decision',
      '/drafts',
      '/approvals',
      '/orders',
      '/runs'
    ]
  )
  for (const item of HOME_SHORTCUTS) {
    assert.ok(Object.isFrozen(item))
    assert.ok(item.title.trim().length > 0)
    assert.ok(item.description.trim().length > 0)
    assert.equal(item.permission, 'read')
    assert.deepEqual([...item.roles], ['planner', 'buyer', 'viewer'])
  }

  for (const role of ['planner', 'buyer', 'viewer']) {
    const shortcuts = buildHomeShortcuts(role)
    assert.equal(shortcuts.length, 8)
    assert.equal(shortcuts[0].title, '选品调研发起')
    assert.equal(shortcuts[1].title, '选品调研结果')
    assert.equal(shortcuts[2].title, '供应链计划看板')
    assert.notEqual(shortcuts[0], HOME_SHORTCUTS[0], '返回副本，避免修改冻结源')
  }
  // finance 为利润与对账专属角色：在利润页面接入前不展示其他模块快捷入口
  assert.deepEqual(buildHomeShortcuts('finance'), [])
  assert.deepEqual(buildHomeShortcuts('unknown-role'), [])
  assert.deepEqual(buildHomeShortcuts(null), [])
})
