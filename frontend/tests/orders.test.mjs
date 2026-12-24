/**
 * 采购订单与动作账本/审计看板页展示纯函数测试：过滤选项、查询参数、列表行格式化、
 * 详情摘要、ERP 回执、账本详情文本化、聚合看板与日期区间校验。
 * 仅测试 src/utils/orders.js 纯函数，不依赖浏览器或真实网络。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  ACTION_TYPE_OPTIONS,
  LEDGER_RESULT_OPTIONS,
  RISK_LEVEL_OPTIONS,
  buildErpReceiptRows,
  buildLedgerAggregate,
  buildLedgerList,
  buildPurchaseOrderList,
  buildPurchaseOrderQuery,
  buildPurchaseOrderSummaryItems,
  formatLedgerDetail,
  validateLedgerFilters
} from '../src/utils/orders.js'

test('账本过滤下拉选项覆盖全部枚举与全部选项', () => {
  assert.deepEqual(
    ACTION_TYPE_OPTIONS.map((item) => item.value),
    ['', 'read', 'create_purchase_order', 'submit_purchase_order', 'place_purchase_order', 'payment']
  )
  assert.deepEqual(
    ACTION_TYPE_OPTIONS.map((item) => item.label),
    ['全部动作', '读取决策', '创建采购单', '提交采购单', '下单', '付款']
  )
  assert.deepEqual(
    RISK_LEVEL_OPTIONS.map((item) => item.value),
    ['', 'low', 'medium', 'high']
  )
  assert.deepEqual(
    RISK_LEVEL_OPTIONS.map((item) => item.label),
    ['全部风险', '低', '中', '高']
  )
  assert.deepEqual(
    LEDGER_RESULT_OPTIONS.map((item) => item.value),
    ['', 'success', 'denied', 'approved', 'rejected', 'stopped', 'failed']
  )
  assert.deepEqual(
    LEDGER_RESULT_OPTIONS.map((item) => item.label),
    ['全部结果', '成功', '拒绝', '审批通过', '已驳回', '已停止', '失败']
  )
  assert.ok(Object.isFrozen(ACTION_TYPE_OPTIONS))
  assert.ok(Object.isFrozen(ACTION_TYPE_OPTIONS[1]))
  assert.ok(Object.isFrozen(RISK_LEVEL_OPTIONS))
  assert.ok(Object.isFrozen(LEDGER_RESULT_OPTIONS))
})

test('buildPurchaseOrderQuery 仅保留非空 SKU 并规范分页参数', () => {
  assert.deepEqual(buildPurchaseOrderQuery({ sku: ' TEE-RD-S ', page: 2, pageSize: 10 }), {
    sku: 'TEE-RD-S',
    page: 2,
    pageSize: 10
  })
  assert.deepEqual(buildPurchaseOrderQuery({ sku: '   ', page: 0, pageSize: 999 }), {
    page: 1,
    pageSize: 100
  })
  assert.deepEqual(buildPurchaseOrderQuery({ sku: 123, page: '3', pageSize: '50' }), {
    sku: '123',
    page: 3,
    pageSize: 50
  })
  assert.deepEqual(buildPurchaseOrderQuery(), { page: 1, pageSize: 20 })
  assert.deepEqual(buildPurchaseOrderQuery(null), { page: 1, pageSize: 20 })
})

test('buildPurchaseOrderList 格式化采购订单行并保留原始枚举', () => {
  const data = {
    items: [
      {
        poId: 'po-1',
        sku: 'TEE-RD-S',
        supplierId: 'SUP-B',
        quantity: 72,
        unitCost: 39,
        cargoValue: 2808,
        currency: 'CNY',
        approvalRoute: 'approval',
        policyVersion: 'v1',
        idempotencyKey: 'idem-1',
        orderDate: '2026-12-24',
        status: 'confirmed',
        poNo: 'ERP-PO-001',
        reversible: false,
        draftId: 'dr-1',
        erpReceipts: { create: { poNo: 'ERP-PO-001', status: 'confirmed', message: 'ok' } },
        eta: '2027-01-10',
        arrivalStatus: 'scheduled',
        createdAt: '2026-12-24T01:02:03Z',
        updatedAt: '2026-12-24T02:03:04Z'
      },
      {
        poId: 'po-2',
        sku: 'MUG-BL-L',
        quantity: 12,
        unitCost: 5.5,
        cargoValue: 66,
        currency: 'USD',
        approvalRoute: 'auto',
        status: 'pending_approval',
        poNo: null,
        reversible: true,
        eta: null,
        arrivalStatus: null,
        createdAt: '2026-12-23T10:00:00Z'
      },
      null,
      'bad'
    ],
    total: 4,
    page: 1,
    pageSize: 20
  }
  const result = buildPurchaseOrderList(data)
  assert.equal(result.total, 4)
  assert.equal(result.rows.length, 2)
  assert.deepEqual(result.rows[0], {
    poId: 'po-1',
    sku: 'TEE-RD-S',
    supplierId: 'SUP-B',
    quantity: '72',
    unitCost: '¥39.00',
    cargoValue: '¥2,808.00',
    currency: 'CNY',
    approvalRoute: 'approval',
    policyVersion: 'v1',
    status: 'confirmed',
    poNo: 'ERP-PO-001',
    reversible: '否',
    draftId: 'dr-1',
    eta: '2027-01-10',
    arrivalStatus: 'scheduled',
    orderDate: '2026-12-24',
    createdAt: '2026-12-24 09:02:03',
    updatedAt: '2026-12-24 10:03:04'
  })
  assert.deepEqual(result.rows[1], {
    poId: 'po-2',
    sku: 'MUG-BL-L',
    supplierId: '—',
    quantity: '12',
    unitCost: '$5.50',
    cargoValue: '$66.00',
    currency: 'USD',
    approvalRoute: 'auto',
    policyVersion: '—',
    status: 'pending_approval',
    poNo: '—',
    reversible: '是',
    draftId: '—',
    eta: '—',
    arrivalStatus: '',
    orderDate: '—',
    createdAt: '2026-12-23 18:00:00',
    updatedAt: '—'
  })
})

test('buildPurchaseOrderList 对空输入与缺失字段回退', () => {
  assert.deepEqual(buildPurchaseOrderList(null), { rows: [], total: 0 })
  assert.deepEqual(buildPurchaseOrderList({ items: 'bad' }), { rows: [], total: 0 })

  const missing = buildPurchaseOrderList({ items: [{ poId: 'po-3' }] })
  assert.equal(missing.total, 1)
  assert.deepEqual(missing.rows[0], {
    poId: 'po-3',
    sku: '—',
    supplierId: '—',
    quantity: '—',
    unitCost: '—',
    cargoValue: '—',
    currency: '—',
    approvalRoute: '',
    policyVersion: '—',
    status: '',
    poNo: '—',
    reversible: '—',
    draftId: '—',
    eta: '—',
    arrivalStatus: '',
    orderDate: '—',
    createdAt: '—',
    updatedAt: '—'
  })

  const weird = buildPurchaseOrderList({
    items: [{ poId: 'po-4', reversible: 'yes', eta: 'bad-date', createdAt: 'bad-date' }],
    total: 'not-number'
  })
  assert.equal(weird.total, 1)
  assert.equal(weird.rows[0].reversible, '—')
  assert.equal(weird.rows[0].eta, '—')
  assert.equal(weird.rows[0].createdAt, '—')
})

test('buildPurchaseOrderSummaryItems 输出订单摘要与标签类型', () => {
  const detail = {
    poId: 'po-1',
    sku: 'TEE-RD-S',
    supplierId: 'SUP-B',
    quantity: 72,
    unitCost: 39,
    cargoValue: 2808,
    currency: 'CNY',
    approvalRoute: 'approval',
    policyVersion: 'v1',
    idempotencyKey: 'idem-1',
    orderDate: '2026-12-24',
    status: 'confirmed',
    poNo: 'ERP-PO-001',
    reversible: false,
    draftId: 'dr-1',
    eta: '2027-01-10',
    arrivalStatus: 'scheduled',
    createdAt: '2026-12-24T01:02:03Z',
    updatedAt: '2026-12-24T02:03:04Z'
  }
  const items = buildPurchaseOrderSummaryItems(detail)
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))
  assert.equal(byKey.poId.value, 'po-1')
  assert.equal(byKey.poNo.value, 'ERP-PO-001')
  assert.equal(byKey.quantity.value, '72')
  assert.equal(byKey.unitCost.value, '¥39.00')
  assert.equal(byKey.cargoValue.value, '¥2,808.00')
  assert.deepEqual(byKey.approvalRoute, {
    key: 'approvalRoute',
    label: '审批路由',
    value: '人工审批',
    tagType: 'warning'
  })
  assert.deepEqual(byKey.status, {
    key: 'status',
    label: '订单状态',
    value: '已确认',
    tagType: 'success'
  })
  assert.deepEqual(byKey.arrivalStatus, {
    key: 'arrivalStatus',
    label: '到货状态',
    value: '在途',
    tagType: 'info'
  })
  assert.equal(byKey.reversible.value, '否')
  assert.equal(byKey.orderDate.value, '2026-12-24')
  assert.equal(byKey.eta.value, '2027-01-10')
  assert.equal(byKey.createdAt.value, '2026-12-24 09:02:03')
  assert.equal(byKey.updatedAt.value, '2026-12-24 10:03:04')
})

test('buildPurchaseOrderSummaryItems 对空详情、缺失与未知取值回退', () => {
  assert.deepEqual(buildPurchaseOrderSummaryItems(null), [])
  assert.deepEqual(buildPurchaseOrderSummaryItems('bad'), [])

  const missing = buildPurchaseOrderSummaryItems({ poId: 'po-2' })
  const missingMap = Object.fromEntries(missing.map((item) => [item.key, item]))
  assert.equal(missingMap.poNo.value, '—')
  assert.equal(missingMap.approvalRoute.value, '—')
  assert.equal(missingMap.approvalRoute.tagType, undefined)
  assert.equal(missingMap.status.value, '—')
  assert.equal(missingMap.status.tagType, undefined)
  assert.equal(missingMap.arrivalStatus.value, '—')
  assert.equal(missingMap.arrivalStatus.tagType, undefined)
  assert.equal(missingMap.reversible.value, '—')
  assert.equal(missingMap.eta.value, '—')

  const unknown = buildPurchaseOrderSummaryItems({
    poId: 'po-3',
    approvalRoute: 'custom',
    status: 'weird',
    arrivalStatus: 'weird',
    reversible: 'yes',
    currency: 'EUR',
    unitCost: 10,
    cargoValue: 20
  })
  const unknownMap = Object.fromEntries(unknown.map((item) => [item.key, item]))
  assert.equal(unknownMap.approvalRoute.value, 'custom')
  assert.equal(unknownMap.approvalRoute.tagType, 'info')
  assert.equal(unknownMap.status.value, 'weird')
  assert.equal(unknownMap.status.tagType, 'info')
  assert.equal(unknownMap.arrivalStatus.value, 'weird')
  assert.equal(unknownMap.arrivalStatus.tagType, 'info')
  assert.equal(unknownMap.reversible.value, '—')
  assert.equal(unknownMap.unitCost.value, '€10.00')
})

test('buildErpReceiptRows 按固定阶段顺序输出回执并兼容未知阶段', () => {
  const rows = buildErpReceiptRows({
    place: { poNo: 'ERP-PO-001', status: 'placed', message: '已下单' },
    create: { poNo: 'ERP-PO-001', status: 'confirmed', message: '创建成功' },
    submit: { poNo: null, status: 'submitted', message: null },
    custom: { poNo: null, status: 'raw', message: '未知阶段' }
  })
  assert.deepEqual(rows, [
    {
      stage: 'create',
      stageLabel: '创建采购单',
      poNo: 'ERP-PO-001',
      status: 'confirmed',
      message: '创建成功'
    },
    {
      stage: 'submit',
      stageLabel: '提交采购单',
      poNo: '—',
      status: 'submitted',
      message: '—'
    },
    {
      stage: 'place',
      stageLabel: '下单',
      poNo: 'ERP-PO-001',
      status: 'placed',
      message: '已下单'
    },
    {
      stage: 'custom',
      stageLabel: 'custom',
      poNo: '—',
      status: 'raw',
      message: '未知阶段'
    }
  ])
})

test('buildErpReceiptRows 对空值与非对象回执回退', () => {
  assert.deepEqual(buildErpReceiptRows(null), [])
  assert.deepEqual(buildErpReceiptRows(undefined), [])
  assert.deepEqual(buildErpReceiptRows([]), [])
  assert.deepEqual(buildErpReceiptRows('bad'), [])
  assert.deepEqual(buildErpReceiptRows({ create: 'confirmed' }), [
    {
      stage: 'create',
      stageLabel: '创建采购单',
      poNo: '—',
      status: 'confirmed',
      message: '—'
    }
  ])
})

test('buildLedgerList 格式化账本记录并文本化详情', () => {
  const data = {
    items: [
      {
        recordId: 'led-1',
        actionType: 'place_purchase_order',
        objectType: 'purchase_order',
        objectId: 'po-1',
        result: 'success',
        riskLevel: 'medium',
        approvalId: 'apr-1',
        idempotencyKey: 'idem-1',
        policyVersion: 'v1',
        detail: { stage: 'erp_place', message: 'ok' },
        createdAt: '2026-12-24T01:02:03Z'
      },
      {
        recordId: 'led-2',
        actionType: 'read',
        objectType: 'run',
        objectId: 'run-1',
        result: 'denied',
        riskLevel: null,
        detail: 'plain text',
        createdAt: '2026-12-24T02:03:04Z'
      },
      null,
      'bad'
    ],
    total: 4
  }
  const result = buildLedgerList(data)
  assert.equal(result.total, 4)
  assert.equal(result.rows.length, 2)
  assert.deepEqual(result.rows[0], {
    recordId: 'led-1',
    actionType: 'place_purchase_order',
    objectType: 'purchase_order',
    objectId: 'po-1',
    result: 'success',
    riskLevel: 'medium',
    approvalId: 'apr-1',
    idempotencyKey: 'idem-1',
    policyVersion: 'v1',
    detail: '{"stage":"erp_place","message":"ok"}',
    createdAt: '2026-12-24 09:02:03'
  })
  assert.deepEqual(result.rows[1], {
    recordId: 'led-2',
    actionType: 'read',
    objectType: 'run',
    objectId: 'run-1',
    result: 'denied',
    riskLevel: '',
    approvalId: '—',
    idempotencyKey: '—',
    policyVersion: '—',
    detail: 'plain text',
    createdAt: '2026-12-24 10:03:04'
  })
})

test('buildLedgerList 对空输入与缺失字段回退', () => {
  assert.deepEqual(buildLedgerList(null), { rows: [], total: 0 })
  assert.deepEqual(buildLedgerList({ items: 'bad' }), { rows: [], total: 0 })

  const missing = buildLedgerList({ items: [{ recordId: 'led-3' }] })
  assert.equal(missing.total, 1)
  assert.deepEqual(missing.rows[0], {
    recordId: 'led-3',
    actionType: '',
    objectType: '—',
    objectId: '—',
    result: '',
    riskLevel: '',
    approvalId: '—',
    idempotencyKey: '—',
    policyVersion: '—',
    detail: '—',
    createdAt: '—'
  })
})

test('formatLedgerDetail 处理空值、字符串、基础值与对象', () => {
  assert.equal(formatLedgerDetail(null), '—')
  assert.equal(formatLedgerDetail(undefined), '—')
  assert.equal(formatLedgerDetail('  '), '—')
  assert.equal(formatLedgerDetail('  hi  '), 'hi')
  assert.equal(formatLedgerDetail(0), '0')
  assert.equal(formatLedgerDetail(false), 'false')
  assert.equal(formatLedgerDetail([1, 2]), '[1,2]')
  assert.equal(formatLedgerDetail({ a: 1 }), '{"a":1}')
})

test('buildLedgerAggregate 固定已知键顺序并补齐零值与未知键', () => {
  const aggregate = buildLedgerAggregate({
    total: 5,
    byResult: { success: 3, denied: 1, custom: 1 },
    byRisk: { low: 2, high: 2, extreme: 1 }
  })
  assert.equal(aggregate.total, 5)
  assert.deepEqual(
    aggregate.byResult.map((item) => [item.key, item.label, item.value, item.tagType]),
    [
      ['success', '成功', 3, 'success'],
      ['denied', '拒绝', 1, 'danger'],
      ['approved', '审批通过', 0, 'success'],
      ['rejected', '已驳回', 0, 'danger'],
      ['stopped', '已停止', 0, 'warning'],
      ['failed', '失败', 0, 'danger'],
      ['custom', 'custom', 1, 'info']
    ]
  )
  assert.deepEqual(
    aggregate.byRisk.map((item) => [item.key, item.label, item.value, item.tagType]),
    [
      ['low', '低', 2, 'success'],
      ['medium', '中', 0, 'warning'],
      ['high', '高', 2, 'danger'],
      ['extreme', 'extreme', 1, 'info']
    ]
  )
})

test('buildLedgerAggregate 对空输入与非法计数回退', () => {
  const empty = buildLedgerAggregate(null)
  assert.equal(empty.total, 0)
  assert.equal(empty.byResult.length, 6)
  assert.ok(empty.byResult.every((item) => item.value === 0))
  assert.equal(empty.byRisk.length, 3)
  assert.ok(empty.byRisk.every((item) => item.value === 0))

  const invalid = buildLedgerAggregate({
    total: -3,
    byResult: { success: -1, failed: 'bad', denied: 2.8 },
    byRisk: 'bad'
  })
  assert.equal(invalid.total, 0)
  assert.equal(invalid.byResult.find((item) => item.key === 'success').value, 0)
  assert.equal(invalid.byResult.find((item) => item.key === 'failed').value, 0)
  assert.equal(invalid.byResult.find((item) => item.key === 'denied').value, 2)
  assert.ok(invalid.byRisk.every((item) => item.value === 0))
})

test('validateLedgerFilters 校验日期格式与开始不晚于结束', () => {
  assert.deepEqual(validateLedgerFilters({}), { valid: true, errors: {} })
  assert.deepEqual(validateLedgerFilters(null), { valid: true, errors: {} })
  assert.deepEqual(
    validateLedgerFilters({ from: '2026-12-01', to: '2026-12-01' }),
    { valid: true, errors: {} }
  )
  assert.deepEqual(validateLedgerFilters({ from: '2026-12-01' }), { valid: true, errors: {} })
  assert.deepEqual(validateLedgerFilters({ to: '2026-12-31' }), { valid: true, errors: {} })

  assert.deepEqual(validateLedgerFilters({ from: '2026-02-30' }), {
    valid: false,
    errors: { from: '开始日期格式应为 YYYY-MM-DD' }
  })
  assert.deepEqual(validateLedgerFilters({ to: 'bad' }), {
    valid: false,
    errors: { to: '结束日期格式应为 YYYY-MM-DD' }
  })
  assert.deepEqual(validateLedgerFilters({ from: '2026-12-31', to: '2026-12-01' }), {
    valid: false,
    errors: { range: '开始日期不能晚于结束日期' }
  })
})
