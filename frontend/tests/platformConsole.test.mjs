// 平台控制台纯函数测试：权限、模块/动作选项、路由与策略表单、结果展示、矩阵、账本与总览。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  AUTONOMY_MATRIX,
  PLATFORM_ACTION_KIND_LABELS,
  PLATFORM_LEDGER_SOURCE_LABELS,
  PLATFORM_MODULE_STATUS_LABELS,
  PLATFORM_MODULE_STATUS_TAG_TYPES,
  PLATFORM_RISK_LABELS,
  actionOptionsFor,
  buildAutonomyMatrixRows,
  buildLedgerQuery,
  buildLedgerRows,
  buildModuleOptions,
  buildOverviewSummary,
  buildPolicyForm,
  buildRiskThresholdRows,
  buildRouteResultItems,
  canAccessPlatformConsole,
  validatePlatformRouteForm,
  validatePolicyForm
} from '../src/utils/platformConsole.js'

const MODULES = [
  {
    key: 'supply_chain',
    name: '供应链计划',
    status: 'online',
    description: '补货决策',
    sortOrder: 1,
    actions: [
      { key: 'read', label: '只读查询', description: '只读', kind: 'read' },
      { key: 'create_purchase_order', label: '创建采购单', description: '下单', kind: 'write' },
      { key: 'payment', label: '付款', description: '付款', kind: 'payment' }
    ],
    policy: {
      moduleKey: 'supply_chain',
      version: 'v1',
      autoLimit: '10000',
      approvalLimit: '500000',
      autonomyLevel: 'auto',
      isActive: true
    }
  },
]

test('平台控制台常量与权限：仅 planner 可访问', () => {
  assert.equal(canAccessPlatformConsole('planner'), true)
  for (const role of ['buyer', 'viewer', 'finance', '', null, undefined]) {
    assert.equal(canAccessPlatformConsole(role), false)
  }
  assert.deepEqual(PLATFORM_MODULE_STATUS_LABELS, { online: '已上线', planning: '规划中' })
  assert.deepEqual(PLATFORM_MODULE_STATUS_TAG_TYPES, { online: 'success', planning: 'info' })
  assert.deepEqual(PLATFORM_ACTION_KIND_LABELS, {
    read: '只读',
    write: '写操作',
    payment: '付款'
  })
  assert.deepEqual(PLATFORM_RISK_LABELS, {
    low: '低风险',
    medium: '中风险',
    high: '高风险'
  })
  assert.deepEqual(PLATFORM_LEDGER_SOURCE_LABELS, {
    platform: '平台账本',
    legacy: '供应链历史'
  })
  assert.deepEqual(AUTONOMY_MATRIX.auto, {
    low: 'auto',
    medium: 'approval',
    high: 'multi_approval'
  })
})

test('buildModuleOptions 与 actionOptionsFor 保留状态与动作目录', () => {
  const options = buildModuleOptions(MODULES)
  assert.deepEqual(
    options.map((item) => [item.value, item.label, item.statusLabel, item.disabled]),
    [['supply_chain', '供应链计划', '已上线', false]]
  )
  assert.deepEqual(actionOptionsFor(MODULES, 'profit_recon'), [])
  assert.deepEqual(actionOptionsFor(MODULES, 'supply_chain')[1], {
    value: 'create_purchase_order',
    label: '创建采购单',
    description: '下单',
    kind: 'write',
    kindLabel: '写操作'
  })
  assert.deepEqual(actionOptionsFor(MODULES, 'advertising'), [])
  assert.deepEqual(actionOptionsFor(MODULES, 'unknown'), [])
  assert.deepEqual(buildModuleOptions(null), [])
  assert.deepEqual(actionOptionsFor(null, 'supply_chain'), [])
})

test('validatePlatformRouteForm 校验模块动作金额并生成 camelCase 载荷', () => {
  const minimal = validatePlatformRouteForm(
    { module: 'supply_chain', action: 'read', amount: '0' },
    MODULES
  )
  assert.equal(minimal.valid, true)
  assert.deepEqual(minimal.errors, {})
  assert.deepEqual(minimal.payload, {
    module: 'supply_chain',
    action: 'read',
    amount: 0,
    agent: 'platform_console',
    target: ''
  })

  const full = validatePlatformRouteForm(
    {
      module: ' supply_chain ',
      action: 'create_purchase_order',
      amount: ' 4800.5 ',
      agent: ' finance_agent ',
      target: ' 账期 2026-01 ',
      autonomyLevel: 'semi_auto'
    },
    MODULES
  )
  assert.equal(full.valid, true)
  assert.deepEqual(full.payload, {
    module: 'supply_chain',
    action: 'create_purchase_order',
    amount: 4800.5,
    agent: 'finance_agent',
    target: '账期 2026-01',
    autonomyLevel: 'semi_auto'
  })

  const missing = validatePlatformRouteForm({}, MODULES)
  assert.equal(missing.valid, false)
  assert.ok(missing.errors.module)
  assert.ok(missing.errors.action)
  assert.ok(missing.errors.amount)

  const bad = validatePlatformRouteForm(
    {
      module: 'advertising',
      action: 'read',
      amount: '-1',
      agent: 'a'.repeat(65),
      target: 'b'.repeat(129),
      autonomyLevel: 'bad'
    },
    MODULES
  )
  assert.equal(bad.valid, false)
  assert.ok(bad.errors.action)
  assert.ok(bad.errors.amount)
  assert.ok(bad.errors.agent)
  assert.ok(bad.errors.target)
  assert.ok(bad.errors.autonomyLevel)

  const nan = validatePlatformRouteForm(
    { module: 'supply_chain', action: 'read', amount: 'abc' },
    MODULES
  )
  assert.equal(nan.valid, false)
  assert.ok(nan.errors.amount)
})

test('buildRouteResultItems 输出可展示的判定字段', () => {
  const items = buildRouteResultItems({
    module: 'profit_recon',
    action: 'confirm_analysis',
    actionLabel: '财务确认',
    amount: '800000',
    agent: 'platform_console',
    target: '',
    riskLevel: 'high',
    decision: 'multi_approval',
    approvalRequired: true,
    requiredApprovers: ['采购经理', '财务', '负责人'],
    autonomyLevel: 'semi_auto',
    policyAutonomyLevel: 'auto',
    autonomyOverridden: true,
    policyVersion: 'v1',
    explanation: '写操作在 semi_auto 自治档与 high 风险下判定为 multi_approval',
    ledgerRecordId: 12,
    ledgerObjectId: 'platform-12'
  })
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))
  assert.equal(byKey.decision.value, '需多级审批')
  assert.equal(byKey.decision.tagType, 'danger')
  assert.equal(byKey.riskLevel.value, '高风险')
  assert.equal(byKey.riskLevel.tagType, 'danger')
  assert.equal(byKey.approvalRequired.value, '需要审批')
  assert.equal(byKey.requiredApprovers.value, '采购经理、财务、负责人')
  assert.equal(byKey.autonomyLevel.value, '半自动')
  assert.equal(byKey.policyAutonomyLevel.value, '全自动')
  assert.equal(byKey.autonomyOverridden.value, '是（本次模拟）')
  assert.equal(byKey.policyVersion.value, 'v1')
  assert.equal(byKey.amount.value, '800,000')
  assert.equal(byKey.ledgerRecordId.value, '12')
  assert.deepEqual(buildRouteResultItems(null), [])
})

test('阈值与自治矩阵行按平台策略结构构造', () => {
  const rows = buildRiskThresholdRows({ autoLimit: '10000', approvalLimit: '500000' })
  assert.deepEqual(
    rows.map((row) => [row.riskLevel, row.label, row.tagType]),
    [
      ['low', '低风险', 'success'],
      ['medium', '中风险', 'warning'],
      ['high', '高风险', 'danger']
    ]
  )
  assert.match(rows[0].range, /10,000/)
  assert.match(rows[2].range, /500,000/)
  const matrix = buildAutonomyMatrixRows()
  assert.deepEqual(
    matrix.map((row) => row.autonomyLevel),
    ['assisted', 'semi_auto', 'auto']
  )
  assert.equal(matrix[2].cells[0].label, '自动通过')
  assert.equal(matrix[2].cells[2].label, '需多级审批')
})

test('buildLedgerQuery 清理空筛选并保留分页', () => {
  assert.deepEqual(
    buildLedgerQuery({
      module: ' supply_chain ',
      action: '',
      start: '',
      end: '2026-12-26',
      page: 2,
      pageSize: 20
    }),
    {
      module: 'supply_chain',
      end: '2026-12-26',
      page: 2,
      pageSize: 20
    }
  )
  assert.deepEqual(buildLedgerQuery({}), { page: 1, pageSize: 20 })
  assert.deepEqual(buildLedgerQuery(null), { page: 1, pageSize: 20 })
})

test('buildLedgerRows 映射模块动作中文名、来源与标签色', () => {
  const rows = buildLedgerRows(
    [
      {
        recordId: 3,
        objectId: 'platform-3',
        source: 'platform',
        module: 'supply_chain',
        action: 'create_purchase_order',
        amount: '4800',
        agent: 'platform_console',
        target: '账期',
        riskLevel: 'low',
        decision: 'auto',
        approvalRequired: false,
        requiredApprovers: [],
        autonomyLevel: 'auto',
        policyAutonomyLevel: 'auto',
        autonomyOverridden: false,
        policyVersion: 'v1',
        explanation: '说明',
        createdAt: '2026-12-26T08:00:00+00:00'
      },
      {
        recordId: 1,
        objectId: 'legacy-1',
        source: 'legacy',
        module: 'supply_chain',
        action: 'create_purchase_order',
        amount: '100',
        agent: 'procurement_agent',
        target: '',
        riskLevel: 'medium',
        decision: 'approval',
        approvalRequired: true,
        requiredApprovers: ['采购经理'],
        autonomyLevel: 'semi_auto',
        policyAutonomyLevel: 'auto',
        autonomyOverridden: true,
        policyVersion: 'v1',
        explanation: '',
        createdAt: '2026-12-25T02:00:00+00:00'
      }
    ],
    MODULES
  )
  assert.equal(rows.length, 2)
  assert.equal(rows[0].moduleLabel, '供应链计划')
  assert.equal(rows[0].actionLabel, '创建采购单')
  assert.equal(rows[0].sourceLabel, '平台账本')
  assert.equal(rows[0].decisionLabel, '自动通过')
  assert.equal(rows[0].decisionTagType, 'success')
  assert.equal(rows[0].riskLabel, '低风险')
  assert.equal(rows[0].amount, '¥4,800.00')
  assert.equal(rows[0].createdAt, '2026-12-26 16:00:00')
  assert.equal(rows[1].moduleLabel, '供应链计划')
  assert.equal(rows[1].actionLabel, '创建采购单')
  assert.equal(rows[1].sourceLabel, '供应链历史')
  assert.equal(rows[1].decisionLabel, '需审批')
  assert.equal(rows[1].riskTagType, 'warning')
  assert.deepEqual(buildLedgerRows(null, MODULES), [])
})

test('buildOverviewSummary 汇总展示数据', () => {
  const summary = buildOverviewSummary({
    modules: MODULES,
    ledgerStats: { total: 5, platform: 3, legacy: 2 },
    systemFlags: { erpWriteEnabled: false, llmConfigured: true }
  })
  assert.deepEqual(
    summary.stats.map((item) => [item.key, item.value]),
    [
      ['total', '5'],
      ['platform', '3'],
      ['legacy', '2']
    ]
  )
  assert.deepEqual(
    summary.flags.map((item) => [item.key, item.valueLabel, item.tagType]),
    [
      ['erpWriteEnabled', '已关闭', 'info'],
      ['llmConfigured', '已配置', 'success']
    ]
  )
  assert.equal(Object.prototype.hasOwnProperty.call(summary, 'moduleRows'), false)
})

test('buildPolicyForm 与 validatePolicyForm 校验并生成策略修改载荷', () => {
  assert.deepEqual(buildPolicyForm(null), {
    autoLimit: '10000',
    approvalLimit: '500000',
    autonomyLevel: 'auto'
  })
  assert.deepEqual(
    buildPolicyForm({ autoLimit: '20000', approvalLimit: '800000', autonomyLevel: 'semi_auto' }),
    { autoLimit: '20000', approvalLimit: '800000', autonomyLevel: 'semi_auto' }
  )
  const ok = validatePolicyForm({
    autoLimit: ' 20000 ',
    approvalLimit: '800000',
    autonomyLevel: 'semi_auto'
  })
  assert.equal(ok.valid, true)
  assert.deepEqual(ok.errors, {})
  assert.deepEqual(ok.payload, {
    autoLimit: 20000,
    approvalLimit: 800000,
    autonomyLevel: 'semi_auto'
  })
  const bad = validatePolicyForm({
    autoLimit: '-1',
    approvalLimit: '-5',
    autonomyLevel: 'bad'
  })
  assert.equal(bad.valid, false)
  assert.ok(bad.errors.autoLimit)
  assert.ok(bad.errors.approvalLimit)
  assert.ok(bad.errors.autonomyLevel)
  const order = validatePolicyForm({
    autoLimit: '20000',
    approvalLimit: '10000',
    autonomyLevel: 'auto'
  })
  assert.equal(order.valid, false)
  assert.ok(order.errors.approvalLimit)
  const missing = validatePolicyForm({})
  assert.equal(missing.valid, false)
  assert.ok(missing.errors.autoLimit)
  assert.ok(missing.errors.approvalLimit)
  assert.ok(missing.errors.autonomyLevel)
})

test('buildPolicyVersionRows 展示策略版本记录与操作可见性', async () => {
  const { buildPolicyVersionRows } = await import('../src/utils/platformConsole.js')
  const rows = buildPolicyVersionRows({
    activeVersion: 'v2',
    items: [
      {
        version: 'v2',
        autoLimit: '5000',
        approvalLimit: '100000',
        autonomyLevel: 'semi_auto',
        isActive: true,
        createdAt: '2026-12-27T01:02:03Z',
        createdBy: 'planner'
      },
      {
        version: 'v1',
        autoLimit: '10000',
        approvalLimit: '500000',
        autonomyLevel: 'auto',
        isActive: false,
        createdAt: '2026-12-23T12:33:02Z',
        createdBy: 'system'
      },
      null
    ]
  })
  assert.equal(rows.length, 2)
  assert.deepEqual(rows[0], {
    version: 'v2',
    autoLimit: '5,000',
    approvalLimit: '100,000',
    autonomyLevel: 'semi_auto',
    autonomyLabel: '半自动',
    isActive: true,
    statusLabel: '生效中',
    statusTagType: 'success',
    createdAt: '2026-12-27 09:02:03',
    createdBy: 'planner',
    canActivate: false,
    canDelete: false
  })
  assert.equal(rows[1].statusLabel, '历史版本')
  assert.equal(rows[1].statusTagType, 'info')
  assert.equal(rows[1].canActivate, true)
  assert.equal(rows[1].canDelete, true)
  assert.equal(rows[1].autonomyLabel, '全自动')
  assert.deepEqual(buildPolicyVersionRows(null), [])
  assert.deepEqual(buildPolicyVersionRows({ items: 'bad' }), [])
})
