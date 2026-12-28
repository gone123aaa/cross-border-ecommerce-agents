// 供应链领域展示纯函数测试：枚举中文名与标签色、查询参数构建、决策展示项与操作可见性。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  ACTION_PERMISSIONS,
  ACTION_TYPE_LABELS,
  ACTION_TYPE_TAG_TYPES,
  APPROVAL_ROUTE_LABELS,
  APPROVAL_ROUTE_TAG_TYPES,
  APPROVAL_STATUS_LABELS,
  APPROVAL_STATUS_TAG_TYPES,
  ARRIVAL_STATUS_LABELS,
  ARRIVAL_STATUS_TAG_TYPES,
  AUTONOMY_LEVEL_LABELS,
  AUTONOMY_LEVEL_TAG_TYPES,
  DEFAULT_PAGE,
  DEFAULT_PAGE_SIZE,
  DRAFT_STATUS_LABELS,
  DRAFT_STATUS_TAG_TYPES,
  LEDGER_RESULT_LABELS,
  LEDGER_RESULT_TAG_TYPES,
  PAGE_SIZE_OPTIONS,
  STATUS_TAG_REGISTRY,
  POLICY_DECISION_LABELS,
  POLICY_DECISION_TAG_TYPES,
  PURCHASE_ORDER_STATUS_LABELS,
  PURCHASE_ORDER_STATUS_TAG_TYPES,
  RISK_LEVEL_LABELS,
  RISK_LEVEL_TAG_TYPES,
  RUN_STATUS_LABELS,
  RUN_STATUS_TAG_TYPES,
  STOP_REASON_LABELS,
  STOP_REASON_TAG_TYPES,
  buildDecisionItems,
  buildDemoDecisionQuery,
  buildReplenishmentCandidateQuery,
  buildReplenishmentScanPayload,
  buildReplenishmentScanListQuery,
  buildReplenishmentScanItemsQuery,
  buildReplenishmentScanSchedulePayload,
  buildLedgerQuery,
  CANDIDATE_PAGE_SIZE,
  CANDIDATE_PAGE_SIZE_MAX,
  buildPageQuery,
  validateScanRunForm,
  canCreatePurchaseOrder,
  canDecideApproval,
  canPerformAction,
  canResumeRun,
  canRollbackPolicyVersion,
  canRunDecision,
  labelOf,
  resolveStatusTag,
  tagTypeOf,
  validateRunForm
} from '../src/utils/supplyChain.js'

const TAG_TYPES = ['primary', 'success', 'info', 'warning', 'danger']

// 所有标签映射都应冻结且每个值都有对应的合法标签色。
const LABEL_TAG_PAIRS = [
  ['停止原因', STOP_REASON_LABELS, STOP_REASON_TAG_TYPES],
  ['审批路由', APPROVAL_ROUTE_LABELS, APPROVAL_ROUTE_TAG_TYPES],
  ['风险等级', RISK_LEVEL_LABELS, RISK_LEVEL_TAG_TYPES],
  ['草稿状态', DRAFT_STATUS_LABELS, DRAFT_STATUS_TAG_TYPES],
  ['审批状态', APPROVAL_STATUS_LABELS, APPROVAL_STATUS_TAG_TYPES],
  ['采购单状态', PURCHASE_ORDER_STATUS_LABELS, PURCHASE_ORDER_STATUS_TAG_TYPES],
  ['到货状态', ARRIVAL_STATUS_LABELS, ARRIVAL_STATUS_TAG_TYPES],
  ['动作类型', ACTION_TYPE_LABELS, ACTION_TYPE_TAG_TYPES],
  ['账本结果', LEDGER_RESULT_LABELS, LEDGER_RESULT_TAG_TYPES],
  ['自治档', AUTONOMY_LEVEL_LABELS, AUTONOMY_LEVEL_TAG_TYPES],
  ['运行状态', RUN_STATUS_LABELS, RUN_STATUS_TAG_TYPES],
  ['策略决策', POLICY_DECISION_LABELS, POLICY_DECISION_TAG_TYPES]
]

test('枚举中文名与标签色覆盖全部后端枚举值', () => {
  assert.deepEqual(Object.keys(STOP_REASON_LABELS).sort(), [
    'budget_conflict',
    'idempotency_conflict',
    'invalid_carton',
    'missing_sales',
    'negative_inventory',
    'no_compliant_supplier'
  ])
  assert.deepEqual(Object.keys(APPROVAL_ROUTE_LABELS).sort(), [
    'approval',
    'auto',
    'deny',
    'multi_approval'
  ])
  assert.deepEqual(Object.keys(RISK_LEVEL_LABELS).sort(), ['high', 'low', 'medium'])
  assert.deepEqual(Object.keys(DRAFT_STATUS_LABELS).sort(), ['discarded', 'draft', 'po_created'])
  assert.deepEqual(Object.keys(APPROVAL_STATUS_LABELS).sort(), [
    'approved',
    'draft',
    'executed',
    'pending',
    'rejected'
  ])
  assert.deepEqual(Object.keys(PURCHASE_ORDER_STATUS_LABELS).sort(), [
    'confirmed',
    'failed',
    'pending_approval',
    'rejected'
  ])
  assert.deepEqual(Object.keys(ARRIVAL_STATUS_LABELS).sort(), ['arrived', 'scheduled'])
  assert.deepEqual(Object.keys(ACTION_TYPE_LABELS).sort(), [
    'create_purchase_order',
    'payment',
    'place_purchase_order',
    'read',
    'submit_purchase_order'
  ])
  assert.deepEqual(Object.keys(AUTONOMY_LEVEL_LABELS).sort(), ['assisted', 'auto', 'semi_auto'])
  assert.deepEqual(Object.keys(RUN_STATUS_LABELS).sort(), [
    'completed',
    'failed',
    'pending_approval',
    'running',
    'stopped'
  ])
  assert.deepEqual(Object.keys(POLICY_DECISION_LABELS).sort(), [
    'approval',
    'auto',
    'deny',
    'multi_approval'
  ])

  for (const [name, labels, tagTypes] of LABEL_TAG_PAIRS) {
    assert.ok(Object.isFrozen(labels), `${name} 标签映射应冻结`)
    assert.ok(Object.isFrozen(tagTypes), `${name} 标签色映射应冻结`)
    assert.deepEqual(
      Object.keys(tagTypes).sort(),
      Object.keys(labels).sort(),
      `${name} 标签色需与中文名一一对应`
    )
    for (const [value, text] of Object.entries(labels)) {
      assert.equal(typeof text, 'string', `${name}.${value} 应为字符串`)
      assert.ok(text.trim().length > 0, `${name}.${value} 不应为空`)
      assert.ok(TAG_TYPES.includes(tagTypes[value]), `${name}.${value} 标签色非法`)
    }
  }
})

test('关键枚举中文名与需求一致', () => {
  assert.equal(STOP_REASON_LABELS.missing_sales, '缺少销量数据')
  assert.equal(STOP_REASON_LABELS.no_compliant_supplier, '无合规供应商')
  assert.equal(APPROVAL_ROUTE_LABELS.auto, '自动执行')
  assert.equal(APPROVAL_ROUTE_LABELS.approval, '人工审批')
  assert.equal(APPROVAL_ROUTE_LABELS.multi_approval, '多级审批')
  assert.equal(RISK_LEVEL_LABELS.low, '低')
  assert.equal(RISK_LEVEL_LABELS.high, '高')
  assert.equal(DRAFT_STATUS_LABELS.po_created, '已生成采购单')
  assert.equal(APPROVAL_STATUS_LABELS.pending, '待审批')
  assert.equal(APPROVAL_STATUS_LABELS.executed, '已执行')
  assert.equal(PURCHASE_ORDER_STATUS_LABELS.pending_approval, '待审批')
  assert.equal(ARRIVAL_STATUS_LABELS.scheduled, '在途')
  assert.equal(ARRIVAL_STATUS_LABELS.arrived, '已到货')
  assert.equal(ACTION_TYPE_LABELS.create_purchase_order, '创建采购单')
  assert.equal(AUTONOMY_LEVEL_LABELS.semi_auto, '半自动')
  assert.equal(RUN_STATUS_LABELS.pending_approval, '待审批')
  assert.equal(POLICY_DECISION_LABELS.auto, '自动通过')
  assert.equal(LEDGER_RESULT_LABELS.success, '成功')
  assert.equal(LEDGER_RESULT_LABELS.denied, '拒绝')
})

test('labelOf 与 tagTypeOf 正常取值并对未知值回退', () => {
  assert.equal(labelOf(RUN_STATUS_LABELS, 'completed'), '已完成')
  assert.equal(labelOf(RUN_STATUS_LABELS, 'unknown'), '未知')
  assert.equal(labelOf(RUN_STATUS_LABELS, null), '未知')
  assert.equal(labelOf(RUN_STATUS_LABELS, ''), '未知')
  assert.equal(labelOf(RUN_STATUS_LABELS, 'unknown', '—'), '—')
  assert.equal(labelOf(RUN_STATUS_LABELS, 'toString'), '未知')
  assert.equal(tagTypeOf(RUN_STATUS_TAG_TYPES, 'failed'), 'danger')
  assert.equal(tagTypeOf(RUN_STATUS_TAG_TYPES, 'unknown'), 'info')
  assert.equal(tagTypeOf(RUN_STATUS_TAG_TYPES, 'unknown', 'warning'), 'warning')
  assert.equal(tagTypeOf(RUN_STATUS_TAG_TYPES, null), 'info')
})

test('buildDemoDecisionQuery 将驼峰参数映射为后端查询键并忽略空值', () => {
  assert.deepEqual(
    buildDemoDecisionQuery({
      sku: ' TEE-RD-S ',
      asOf: '2026-03-31',
      idempotencyKey: ' key-1 '
    }),
    { sku: 'TEE-RD-S', as_of: '2026-03-31', idempotency_key: 'key-1' }
  )
  assert.deepEqual(buildDemoDecisionQuery({ sku: 'TEE-RD-S', asOf: '', idempotencyKey: '   ' }), {
    sku: 'TEE-RD-S'
  })
  assert.deepEqual(buildDemoDecisionQuery(), {})
  assert.deepEqual(buildDemoDecisionQuery(null), {})
})

test('buildReplenishmentCandidateQuery 规范化待补货分页与状态过滤', () => {
  assert.equal(CANDIDATE_PAGE_SIZE, 10)
  assert.equal(CANDIDATE_PAGE_SIZE_MAX, 200)
  assert.deepEqual(buildReplenishmentCandidateQuery(), { page: 1, pageSize: 10 })
  assert.deepEqual(buildReplenishmentCandidateQuery({ page: 2, pageSize: 20 }), {
    page: 2,
    pageSize: 20
  })
  assert.deepEqual(buildReplenishmentCandidateQuery({ pageSize: 999 }), {
    page: 1,
    pageSize: 200
  })
  assert.deepEqual(buildReplenishmentCandidateQuery({ page: 0, pageSize: 'bad' }), {
    page: 1,
    pageSize: 10
  })
  assert.deepEqual(buildReplenishmentCandidateQuery({ status: ' suggested ' }), {
    page: 1,
    pageSize: 10,
    status: 'suggested'
  })
  assert.deepEqual(buildReplenishmentCandidateQuery({ status: 'bogus' }), {
    page: 1,
    pageSize: 10
  })
})

test('validateScanRunForm 校验快照运行表单并生成载荷', () => {
  const ok = validateScanRunForm({ sku: ' TEE-RD-S ', idempotencyKey: ' key-1 ' })
  assert.equal(ok.valid, true)
  assert.deepEqual(ok.errors, {})
  assert.deepEqual(ok.payload, { sku: 'TEE-RD-S', idempotencyKey: 'key-1' })
  const bad = validateScanRunForm({ sku: '  ', idempotencyKey: '' })
  assert.equal(bad.valid, false)
  assert.ok(bad.errors.sku)
  assert.ok(bad.errors.idempotencyKey)
  const weird = validateScanRunForm(null)
  assert.equal(weird.valid, false)
  assert.ok(weird.errors.sku)
})

test('buildReplenishmentScanPayload 只保留非空扫描参数并规范化', () => {
  assert.deepEqual(buildReplenishmentScanPayload(), {})
  assert.deepEqual(buildReplenishmentScanPayload(null), {})
  assert.deepEqual(buildReplenishmentScanPayload({ asOf: ' 2026-01-31 ', limit: 25 }), {
    asOf: '2026-01-31',
    limit: 25
  })
  assert.deepEqual(buildReplenishmentScanPayload({ asOf: '', limit: 'bad', skus: [] }), {})
  assert.deepEqual(buildReplenishmentScanPayload({ limit: 999, skus: ['A', ' A ', 'B', ''] }), {
    limit: 500,
    skus: ['A', 'B']
  })
})

test('buildPageQuery 规范化分页参数并限制最大每页条数', () => {
  assert.equal(DEFAULT_PAGE, 1)
  assert.equal(DEFAULT_PAGE_SIZE, 20)
  assert.deepEqual([...PAGE_SIZE_OPTIONS], [10, 20, 50, 100])
  assert.deepEqual(buildPageQuery(), { page: 1, pageSize: 20 })
  assert.deepEqual(buildPageQuery({ page: '3', pageSize: '50' }), { page: 3, pageSize: 50 })
  assert.deepEqual(buildPageQuery({ page: 0, pageSize: -5 }), { page: 1, pageSize: 20 })
  assert.deepEqual(buildPageQuery({ page: 2.9, pageSize: 1000 }), { page: 2, pageSize: 100 })
  assert.deepEqual(buildPageQuery({ page: 'abc', pageSize: 'xyz' }), { page: 1, pageSize: 20 })
})

test('buildLedgerQuery 去除空过滤条件并合并分页参数', () => {
  assert.deepEqual(
    buildLedgerQuery({
      actionType: 'create_purchase_order',
      risk: 'high',
      result: 'success',
      object: ' purchase_order:PO-1 ',
      from: '2026-03-01',
      to: '2026-03-31',
      page: 2,
      pageSize: 50
    }),
    {
      actionType: 'create_purchase_order',
      risk: 'high',
      result: 'success',
      object: 'purchase_order:PO-1',
      from: '2026-03-01',
      to: '2026-03-31',
      page: 2,
      pageSize: 50
    }
  )
  assert.deepEqual(
    buildLedgerQuery({ actionType: '', risk: '  ', result: null, object: undefined, from: '', to: '' }),
    { page: 1, pageSize: 20 }
  )
  assert.deepEqual(buildLedgerQuery(), { page: 1, pageSize: 20 })
})

test('角色操作可见性：按权限与业务状态联合判定', () => {
  assert.equal(canRunDecision('planner'), true)
  assert.equal(canRunDecision('buyer'), true)
  assert.equal(canRunDecision('viewer'), false)
  assert.equal(canRunDecision(null), false)

  assert.equal(ACTION_PERMISSIONS.createPurchaseOrder, 'run')
  assert.equal(ACTION_PERMISSIONS.approve, 'approve')
  assert.equal(canPerformAction('planner', 'rollbackPolicy'), true)
  assert.equal(canPerformAction('buyer', 'approve'), false)
  assert.equal(canPerformAction('viewer', 'runDecision'), false)
  assert.equal(canPerformAction('planner', 'unknownAction'), false)
  assert.equal(canPerformAction('planner', 'toString'), false)

  // 草稿转采购单：需 run 权限且草稿状态为 draft；策略拒绝的关联决策不允许生成
  assert.equal(canCreatePurchaseOrder('buyer', { status: 'draft' }), true)
  assert.equal(canCreatePurchaseOrder('planner', { status: 'draft' }), true)
  assert.equal(
    canCreatePurchaseOrder('planner', { status: 'draft', decision: { approvalRoute: 'auto' } }),
    true
  )
  assert.equal(
    canCreatePurchaseOrder('planner', { status: 'draft', decision: { approvalRoute: 'deny' } }),
    false
  )
  assert.equal(canCreatePurchaseOrder('buyer', { status: 'po_created' }), false)
  assert.equal(canCreatePurchaseOrder('viewer', { status: 'draft' }), false)
  assert.equal(canCreatePurchaseOrder('planner', null), false)

  // 审批：仅 planner 且审批单为 pending
  assert.equal(canDecideApproval('planner', { status: 'pending' }, 'approve'), true)
  assert.equal(canDecideApproval('planner', { status: 'pending' }, 'reject'), true)
  assert.equal(canDecideApproval('planner', { status: 'approved' }, 'approve'), false)
  assert.equal(canDecideApproval('planner', { status: 'pending' }, 'other'), false)
  assert.equal(canDecideApproval('buyer', { status: 'pending' }, 'approve'), false)
  assert.equal(canDecideApproval('viewer', { status: 'pending' }, 'reject'), false)
  assert.equal(canDecideApproval('planner', null, 'approve'), false)

  // 续跑：仅 planner 且运行处于运行中/待审批
  assert.equal(canResumeRun('planner', { status: 'pending_approval' }), true)
  assert.equal(canResumeRun('planner', { status: 'running' }), true)
  assert.equal(canResumeRun('planner', { status: 'completed' }), false)
  assert.equal(canResumeRun('planner', { status: 'stopped' }), false)
  assert.equal(canResumeRun('planner', { status: 'failed' }), false)
  assert.equal(canResumeRun('buyer', { status: 'pending_approval' }), false)
  assert.equal(canResumeRun('planner', null), false)

  // 策略回滚：仅 planner 且目标版本非当前生效版本
  assert.equal(canRollbackPolicyVersion('planner', { version: 'v1', active: false }), true)
  assert.equal(canRollbackPolicyVersion('planner', { version: 'v2', active: true }), false)
  assert.equal(canRollbackPolicyVersion('buyer', { version: 'v1', active: false }), false)
  assert.equal(canRollbackPolicyVersion('planner', null), false)
})

test('buildDecisionItems 生成决策指标展示项并完成格式化与标签映射', () => {
  const decision = {
    sku: 'TEE-RD-S',
    asOf: '2026-03-31T00:00:00+00:00',
    dailyAvg: '12.5',
    leadTimeDays: 7,
    safetyDays: 14,
    targetArrivalDate: '2026-04-21',
    targetQty: 350,
    onHand: 120,
    fba: 30,
    effectiveInTransit: '50',
    netGap: 200,
    moq: 100,
    cartonQty: 20,
    suggestedQty: 200,
    unitCost: '35.5',
    cargoValue: '7100.00',
    currency: 'CNY',
    approvalRoute: 'approval',
    riskLevel: 'medium',
    policyVersion: 'v2'
  }
  const items = buildDecisionItems(decision)
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))

  assert.deepEqual(
    items.map((item) => item.key),
    [
      'sku',
      'asOf',
      'dailyAvg',
      'leadTimeDays',
      'safetyDays',
      'targetArrivalDate',
      'targetQty',
      'onHand',
      'fba',
      'effectiveInTransit',
      'netGap',
      'moq',
      'cartonQty',
      'suggestedQty',
      'unitCost',
      'cargoValue',
      'approvalRoute',
      'riskLevel',
      'policyVersion'
    ]
  )
  assert.equal(byKey.sku.label, '商品 SKU')
  assert.equal(byKey.sku.value, 'TEE-RD-S')
  assert.equal(byKey.asOf.label, '观察日')
  assert.equal(byKey.asOf.value, '2026-03-31')
  assert.equal(byKey.dailyAvg.label, '日均销量')
  assert.equal(byKey.dailyAvg.value, '12.5')
  assert.equal(byKey.leadTimeDays.value, '7 天')
  assert.equal(byKey.safetyDays.value, '14 天')
  assert.equal(byKey.targetArrivalDate.label, '目标到货日期')
  assert.equal(byKey.targetArrivalDate.value, '2026-04-21')
  assert.equal(byKey.targetQty.label, '目标库存')
  assert.equal(byKey.targetQty.value, '350')
  assert.equal(byKey.onHand.label, '在库库存')
  assert.equal(byKey.onHand.value, '120')
  assert.equal(byKey.fba.label, 'FBA 库存')
  assert.equal(byKey.fba.value, '30')
  assert.equal(byKey.effectiveInTransit.label, '有效在途')
  assert.equal(byKey.effectiveInTransit.value, '50')
  assert.equal(byKey.netGap.label, '净缺口')
  assert.equal(byKey.netGap.value, '200')
  assert.equal(byKey.moq.label, '起订量')
  assert.equal(byKey.moq.value, '100')
  assert.equal(byKey.cartonQty.label, '箱规')
  assert.equal(byKey.cartonQty.value, '20')
  assert.equal(byKey.suggestedQty.label, '建议补货量')
  assert.equal(byKey.suggestedQty.value, '200')
  assert.equal(byKey.suggestedQty.highlight, true)
  assert.equal(byKey.unitCost.label, '采购单价')
  assert.equal(byKey.unitCost.value, '¥35.50')
  assert.equal(byKey.cargoValue.label, '货值')
  assert.equal(byKey.cargoValue.value, '¥7,100.00')
  assert.equal(byKey.approvalRoute.label, '审批路由')
  assert.equal(byKey.approvalRoute.value, '人工审批')
  assert.equal(byKey.approvalRoute.tagType, 'warning')
  assert.equal(byKey.riskLevel.label, '风险等级')
  assert.equal(byKey.riskLevel.value, '中')
  assert.equal(byKey.riskLevel.tagType, 'warning')
  assert.equal(byKey.policyVersion.label, '策略版本')
  assert.equal(byKey.policyVersion.value, 'v2')
})

test('buildDecisionItems 将策略拒绝路由展示为拒绝执行', () => {
  const items = buildDecisionItems({
    sku: 'TEE-RD-S',
    asOf: '2026-03-31',
    approvalRoute: 'deny',
    riskLevel: 'low',
    policyVersion: 'v3'
  })
  const route = items.find((item) => item.key === 'approvalRoute')
  assert.equal(route.value, '拒绝执行')
  assert.equal(route.tagType, 'danger')
})

test('buildDecisionItems 对缺失字段与停止预览的空调度返回占位符', () => {
  const items = buildDecisionItems({
    sku: 'TEE-RD-S',
    asOf: '2026-03-31',
    currency: 'USD',
    approvalRoute: null,
    riskLevel: 'high'
  })
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))
  assert.equal(byKey.dailyAvg.value, '—')
  assert.equal(byKey.leadTimeDays.value, '—')
  assert.equal(byKey.suggestedQty.value, '—')
  assert.equal(byKey.unitCost.value, '—')
  assert.equal(byKey.approvalRoute.value, '—')
  assert.equal(byKey.approvalRoute.tagType, 'info')
  assert.equal(byKey.riskLevel.value, '高')
  assert.equal(byKey.riskLevel.tagType, 'danger')
  assert.equal(byKey.policyVersion.value, '—')

  assert.deepEqual(buildDecisionItems(null), [])
  assert.deepEqual(buildDecisionItems(undefined), [])
})

test('STATUS_TAG_REGISTRY 覆盖全部枚举组，resolveStatusTag 返回中文名与标签色', () => {
  assert.deepEqual(Object.keys(STATUS_TAG_REGISTRY).sort(), [
    'actionType',
    'approvalRoute',
    'approvalStatus',
    'arrivalStatus',
    'autonomyLevel',
    'draftStatus',
    'ledgerResult',
    'policyDecision',
    'purchaseOrderStatus',
    'riskLevel',
    'runStatus',
    'stopReason'
  ])
  assert.ok(Object.isFrozen(STATUS_TAG_REGISTRY))
  assert.deepEqual(resolveStatusTag('runStatus', 'pending_approval'), {
    label: '待审批',
    tagType: 'warning'
  })
  assert.deepEqual(resolveStatusTag('approvalRoute', 'auto'), {
    label: '自动执行',
    tagType: 'success'
  })
  assert.deepEqual(resolveStatusTag('runStatus', 'unknown'), { label: '未知', tagType: 'info' })
  assert.deepEqual(resolveStatusTag('runStatus', '', '—'), { label: '—', tagType: 'info' })
  assert.deepEqual(resolveStatusTag('unknownKind', 'x'), { label: '未知', tagType: 'info' })
  assert.deepEqual(resolveStatusTag('toString', 'x'), { label: '未知', tagType: 'info' })
})

test('validateRunForm 校验运行决策表单并生成 camelCase 请求载荷', () => {
  const ok = validateRunForm({
    sku: ' TEE-RD-S ',
    asOf: '2026-03-31',
    idempotencyKey: ' key-1 ',
    autonomyLevel: 'semi_auto'
  })
  assert.equal(ok.valid, true)
  assert.deepEqual(ok.errors, {})
  assert.deepEqual(ok.payload, {
    sku: 'TEE-RD-S',
    asOf: '2026-03-31',
    idempotencyKey: 'key-1',
    autonomyLevel: 'semi_auto'
  })

  const noAuto = validateRunForm({ sku: 'SKU-1', asOf: '2026-02-28', idempotencyKey: 'k' })
  assert.equal(noAuto.valid, true)
  assert.deepEqual(noAuto.payload, {
    sku: 'SKU-1',
    asOf: '2026-02-28',
    idempotencyKey: 'k'
  })

  const empty = validateRunForm({})
  assert.equal(empty.valid, false)
  assert.equal(empty.errors.sku, '请输入商品 SKU')
  assert.equal(empty.errors.asOf, '请选择观察日')
  assert.equal(empty.errors.idempotencyKey, '请输入幂等键')
  assert.equal(empty.errors.autonomyLevel, undefined)

  const bad = validateRunForm({
    sku: 'A',
    asOf: '2026-02-30',
    idempotencyKey: 'k',
    autonomyLevel: 'turbo'
  })
  assert.equal(bad.valid, false)
  assert.equal(bad.errors.asOf, '观察日格式应为 YYYY-MM-DD')
  assert.equal(bad.errors.autonomyLevel, '自治档取值不合法')

  const weird = validateRunForm(null)
  assert.equal(weird.valid, false)
  assert.ok(weird.errors.sku)
})

test('扫描历史/明细查询与定时配置载荷构建规范化', () => {
  assert.deepEqual(buildReplenishmentScanListQuery(), { page: 1, pageSize: 10 })
  assert.deepEqual(buildReplenishmentScanListQuery({ page: 2, pageSize: 999 }), {
    page: 2,
    pageSize: 100
  })
  assert.deepEqual(buildReplenishmentScanListQuery({ page: 0, pageSize: 'bad' }), {
    page: 1,
    pageSize: 10
  })

  assert.deepEqual(buildReplenishmentScanItemsQuery(), { page: 1, pageSize: 100 })
  assert.deepEqual(
    buildReplenishmentScanItemsQuery({ page: 2, pageSize: 500, status: 'failed' }),
    { page: 2, pageSize: 200, status: 'failed' }
  )
  assert.deepEqual(buildReplenishmentScanItemsQuery({ status: 'bogus' }), {
    page: 1,
    pageSize: 100
  })
  assert.deepEqual(buildReplenishmentScanItemsQuery({ status: ' stopped ' }), {
    page: 1,
    pageSize: 100,
    status: 'stopped'
  })

  assert.deepEqual(
    buildReplenishmentScanSchedulePayload({
      enabled: true,
      dailyTime: ' 09:30 ',
      asOf: ' 2026-11-19 '
    }),
    { enabled: true, dailyTime: '09:30', asOf: '2026-11-19' }
  )
  assert.deepEqual(
    buildReplenishmentScanSchedulePayload({ enabled: false, dailyTime: '', asOf: '' }),
    { enabled: false, dailyTime: '08:00', asOf: null }
  )
  assert.deepEqual(buildReplenishmentScanSchedulePayload(null), {
    enabled: false,
    dailyTime: '08:00',
    asOf: null
  })
})
