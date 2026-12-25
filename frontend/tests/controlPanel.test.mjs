// 控制面板纯函数测试：动作/选项、表单校验、判定结果展示、阈值表、自治矩阵、账本记录与权限。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  AUTONOMY_MATRIX,
  CONTROL_PANEL_ACTION_LABELS,
  CONTROL_PANEL_ACTION_OPTIONS,
  buildAutonomyMatrixRows,
  buildControlPanelRecordRows,
  buildControlPanelResultItems,
  buildRiskThresholdRows,
  canRouteControlPlane,
  validateControlPanelForm
} from '../src/utils/controlPanel.js'

const VALID_TAG_TYPES = ['primary', 'success', 'warning', 'danger', 'info']

test('CONTROL_PANEL_ACTION_OPTIONS 覆盖 5 类动作并保持固定顺序', () => {
  assert.deepEqual(
    CONTROL_PANEL_ACTION_OPTIONS.map((item) => item.value),
    ['read', 'create_purchase_order', 'submit_purchase_order', 'place_purchase_order', 'payment']
  )
  assert.deepEqual(
    CONTROL_PANEL_ACTION_OPTIONS.map((item) => item.label),
    ['只读查询', '创建采购单', '提交采购单', '下单采购单', '付款']
  )
  assert.equal(CONTROL_PANEL_ACTION_OPTIONS[0], Object.freeze(CONTROL_PANEL_ACTION_OPTIONS[0]))
  assert.equal(CONTROL_PANEL_ACTION_LABELS.payment, '付款')
})

test('validateControlPanelForm 校验并生成 camelCase 载荷', () => {
  const ok = validateControlPanelForm({
    action: 'create_purchase_order',
    amount: ' 4800 ',
    agent: ' procurement_agent ',
    target: ' 白T恤 ',
    autonomyLevel: 'semi_auto'
  })
  assert.equal(ok.valid, true)
  assert.deepEqual(ok.errors, {})
  assert.deepEqual(ok.payload, {
    module: 'supply_chain',
    action: 'create_purchase_order',
    amount: 4800,
    agent: 'procurement_agent',
    target: '白T恤',
    autonomyLevel: 'semi_auto'
  })

  const minimal = validateControlPanelForm({ action: 'read', amount: 0 })
  assert.equal(minimal.valid, true)
  assert.deepEqual(minimal.payload, {
    module: 'supply_chain',
    action: 'read',
    amount: 0,
    agent: 'procurement_agent',
    target: ''
  })

  const fractional = validateControlPanelForm({
    action: 'create_purchase_order',
    amount: '12000.50'
  })
  assert.equal(fractional.valid, true)
  assert.equal(fractional.payload.amount, 12000.5)

  for (const bad of [
    { action: 'create_purchase_order', amount: '' },
    { action: 'create_purchase_order', amount: '   ' },
    { action: 'create_purchase_order', amount: 'abc' },
    { action: 'create_purchase_order', amount: -1 },
    { action: 'create_purchase_order', amount: 'NaN' },
    { action: 'create_purchase_order', amount: Infinity }
  ]) {
    const result = validateControlPanelForm(bad)
    assert.equal(result.valid, false)
    assert.ok(result.errors.amount)
  }

  const badAction = validateControlPanelForm({ action: 'unknown', amount: 100 })
  assert.equal(badAction.valid, false)
  assert.ok(badAction.errors.action)

  const badAutonomy = validateControlPanelForm({
    action: 'read',
    amount: 0,
    autonomyLevel: 'manual'
  })
  assert.equal(badAutonomy.valid, false)
  assert.ok(badAutonomy.errors.autonomyLevel)

  const tooLong = validateControlPanelForm({
    action: 'read',
    amount: 0,
    agent: 'a'.repeat(65),
    target: 'b'.repeat(129)
  })
  assert.equal(tooLong.valid, false)
  assert.ok(tooLong.errors.agent)
  assert.ok(tooLong.errors.target)

  assert.equal(validateControlPanelForm(null).valid, false)
})

test('buildControlPanelResultItems 格式化判定结果与标签', () => {
  const items = buildControlPanelResultItems({
    module: 'supply_chain',
    action: 'create_purchase_order',
    amount: 200000,
    agent: 'procurement_agent',
    target: '白T恤',
    riskLevel: 'medium',
    decision: 'approval',
    approvalRequired: true,
    requiredApprovers: ['采购经理'],
    policyVersion: 'v1',
    autonomyLevel: 'semi_auto',
    policyAutonomyLevel: 'auto',
    autonomyOverridden: true,
    ledgerRecordId: 12,
    ledgerObjectId: 'route-abc',
    thresholds: { autoLimit: 10000, approvalLimit: 500000 },
    explanation: '写操作在 semi_auto 自治档与 medium 风险下判定为 approval'
  })
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))
  assert.equal(byKey.decision.value, '需审批')
  assert.equal(byKey.decision.tagType, 'warning')
  assert.equal(byKey.riskLevel.value, '中风险')
  assert.equal(byKey.riskLevel.tagType, 'warning')
  assert.equal(byKey.approvalRequired.value, '需要审批')
  assert.equal(byKey.requiredApprovers.value, '采购经理')
  assert.equal(byKey.autonomyLevel.value, '半自动')
  assert.equal(byKey.policyVersion.value, 'v1')
  assert.equal(byKey.amount.value, '200,000')
  assert.equal(byKey.agent.value, 'procurement_agent')
  assert.equal(byKey.target.value, '白T恤')
  assert.equal(byKey.ledgerRecordId.value, '12')
  for (const item of items) {
    if (item.tagType) assert.ok(VALID_TAG_TYPES.includes(item.tagType))
  }

  const empty = buildControlPanelResultItems(null)
  assert.deepEqual(empty, [])
})

test('buildRiskThresholdRows 按策略阈值生成三档说明', () => {
  const rows = buildRiskThresholdRows({ autoLimit: 10000, approvalLimit: 500000 })
  assert.deepEqual(
    rows.map((row) => row.riskLevel),
    ['low', 'medium', 'high']
  )
  assert.equal(rows[0].label, '低风险')
  assert.equal(rows[0].range, '0 ≤ 金额 < ¥10,000.00')
  assert.equal(rows[1].range, '¥10,000.00 ≤ 金额 ≤ ¥500,000.00')
  assert.equal(rows[2].range, '金额 > ¥500,000.00')
  for (const row of rows) assert.ok(VALID_TAG_TYPES.includes(row.tagType))

  const fallback = buildRiskThresholdRows(null)
  assert.equal(fallback.length, 3)
  assert.ok(fallback[0].range.includes('10,000'))
})

test('buildAutonomyMatrixRows 生成三级自治×风险矩阵', () => {
  assert.deepEqual(Object.keys(AUTONOMY_MATRIX), ['assisted', 'semi_auto', 'auto'])
  const rows = buildAutonomyMatrixRows()
  assert.deepEqual(
    rows.map((row) => row.autonomyLevel),
    ['assisted', 'semi_auto', 'auto']
  )
  const assisted = rows[0]
  assert.equal(assisted.label, '辅助模式')
  assert.deepEqual(
    assisted.cells.map((cell) => cell.decision),
    ['deny', 'deny', 'deny']
  )
  const semi = rows[1]
  assert.deepEqual(
    semi.cells.map((cell) => cell.decision),
    ['approval', 'approval', 'multi_approval']
  )
  const auto = rows[2]
  assert.deepEqual(
    auto.cells.map((cell) => cell.decision),
    ['auto', 'approval', 'multi_approval']
  )
  assert.equal(auto.cells[0].label, '自动通过')
  assert.equal(auto.cells[2].tagType, 'danger')
})

test('buildControlPanelRecordRows 过滤并格式化控制面路由账本记录', () => {
  const rows = buildControlPanelRecordRows([
    {
      recordId: 1,
      actionType: 'create_purchase_order',
      objectType: 'control_plane',
      objectId: 'route-1',
      result: 'approval',
      riskLevel: 'medium',
      policyVersion: 'v1',
      detail: {
        module: 'supply_chain',
        amount: '200000',
        agent: 'procurement_agent',
        target: '白T恤',
        autonomyLevel: 'semi_auto'
      },
      createdAt: '2026-12-25T02:03:04+00:00'
    },
    {
      recordId: 2,
      actionType: 'create_purchase_order',
      objectType: 'purchase_order',
      objectId: 'po-1',
      result: 'success',
      createdAt: '2026-12-25T02:00:00+00:00'
    },
    null,
    'bad'
  ])
  assert.equal(rows.length, 1)
  assert.deepEqual(rows[0], {
    recordId: '1',
    createdAt: '2026-12-25 10:03:04',
    actionType: 'create_purchase_order',
    actionLabel: '创建采购单',
    riskLevel: 'medium',
    riskLabel: '中风险',
    riskTagType: 'warning',
    decision: 'approval',
    decisionLabel: '需审批',
    decisionTagType: 'warning',
    amount: '200,000',
    agent: 'procurement_agent',
    target: '白T恤',
    autonomyLabel: '半自动',
    policyVersion: 'v1',
    objectId: 'route-1'
  })

  assert.deepEqual(buildControlPanelRecordRows(null), [])
})

test('canRouteControlPlane 仅 planner/buyer 可执行路由判定', () => {
  assert.equal(canRouteControlPlane('planner'), true)
  assert.equal(canRouteControlPlane('buyer'), true)
  assert.equal(canRouteControlPlane('viewer'), false)
  assert.equal(canRouteControlPlane('unknown'), false)
})
