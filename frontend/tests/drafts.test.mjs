/**
 * 补货草稿页展示纯函数测试：状态过滤与分页查询、列表行格式化、详情摘要。
 * 仅测试 src/utils/drafts.js 纯函数，不依赖浏览器或真实网络。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  DRAFT_STATUS_KEYS,
  DRAFT_STATUS_OPTIONS,
  buildDraftList,
  buildDraftQuery,
  buildDraftSummaryItems
} from '../src/utils/drafts.js'

test('DRAFT_STATUS_OPTIONS 覆盖全部草稿状态与全部选项', () => {
  assert.deepEqual(DRAFT_STATUS_KEYS, ['draft', 'po_created', 'discarded'])
  assert.deepEqual(
    DRAFT_STATUS_OPTIONS.map((item) => item.value),
    ['', 'draft', 'po_created', 'discarded']
  )
  assert.deepEqual(
    DRAFT_STATUS_OPTIONS.map((item) => item.label),
    ['全部状态', '草稿', '已生成采购单', '已废弃']
  )
})

test('buildDraftQuery 仅保留合法状态并规范分页参数', () => {
  assert.deepEqual(buildDraftQuery({ status: 'draft', page: 2, pageSize: 10 }), {
    status: 'draft',
    page: 2,
    pageSize: 10
  })
  assert.deepEqual(buildDraftQuery({ status: ' po_created ', page: '3', pageSize: '50' }), {
    status: 'po_created',
    page: 3,
    pageSize: 50
  })
  assert.deepEqual(buildDraftQuery({ status: 'bogus', page: 0, pageSize: 999 }), {
    page: 1,
    pageSize: 100
  })
  assert.deepEqual(buildDraftQuery(), { page: 1, pageSize: 20 })
  assert.deepEqual(buildDraftQuery(null), { page: 1, pageSize: 20 })
})

test('buildDraftList 格式化列表行并处理缺失与非法回退', () => {
  const data = {
    items: [
      {
        draftId: 'drf-1',
        sku: 'TEE-RD-S',
        supplierId: 'SUP-B',
        quantity: 72,
        unitCost: 39,
        cargoValue: 2808,
        currency: 'CNY',
        status: 'po_created',
        idempotencyKey: 'run-key-1',
        createdBy: 'planner',
        runId: 'run-1',
        createdAt: '2026-12-24T01:02:03Z'
      },
      null,
      'bad'
    ],
    total: 3,
    page: 1,
    pageSize: 20
  }
  const result = buildDraftList(data)
  assert.equal(result.total, 3)
  assert.equal(result.rows.length, 1)
  assert.deepEqual(result.rows[0], {
    draftId: 'drf-1',
    sku: 'TEE-RD-S',
    supplierId: 'SUP-B',
    quantity: '72',
    unitCost: '¥39.00',
    cargoValue: '¥2,808.00',
    status: 'po_created',
    idempotencyKey: 'run-key-1',
    createdBy: '计划员',
    runId: 'run-1',
    createdAt: '2026-12-24 09:02:03'
  })

  assert.deepEqual(buildDraftList(null), { rows: [], total: 0 })
  assert.deepEqual(buildDraftList({ items: 'bad' }), { rows: [], total: 0 })
  assert.deepEqual(buildDraftList({ items: [{ draftId: 'drf-2' }] }), {
    rows: [
      {
        draftId: 'drf-2',
        sku: '—',
        supplierId: '—',
        quantity: '—',
        unitCost: '—',
        cargoValue: '—',
        status: '',
        idempotencyKey: '—',
        createdBy: '—',
        runId: '—',
        createdAt: '—'
      }
    ],
    total: 1
  })
  const unknown = buildDraftList({
    items: [{ draftId: 'drf-3', currency: 'USD', unitCost: 12.5, createdBy: 'auditor', status: 'weird' }],
    total: 'not-number'
  })
  assert.equal(unknown.rows[0].unitCost, '$12.50')
  assert.equal(unknown.rows[0].createdBy, 'auditor')
  assert.equal(unknown.rows[0].status, 'weird')
  assert.equal(unknown.total, 1)
})

test('buildDraftSummaryItems 格式化详情摘要与状态标签并处理空输入', () => {
  const items = buildDraftSummaryItems({
    draftId: 'drf-1',
    sku: 'TEE-RD-S',
    supplierId: 'SUP-B',
    quantity: 72,
    unitCost: 39,
    cargoValue: 2808,
    currency: 'USD',
    status: 'draft',
    idempotencyKey: 'run-key-1',
    createdBy: 'buyer',
    runId: 'run-1',
    createdAt: '2026-12-24T01:02:03Z'
  })
  assert.deepEqual(
    items.map((item) => item.key),
    [
      'draftId',
      'sku',
      'supplierId',
      'quantity',
      'unitCost',
      'cargoValue',
      'status',
      'idempotencyKey',
      'createdBy',
      'runId',
      'createdAt'
    ]
  )
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))
  assert.equal(byKey.unitCost.value, '$39.00')
  assert.equal(byKey.cargoValue.value, '$2,808.00')
  assert.equal(byKey.status.value, '草稿')
  assert.equal(byKey.status.tagType, 'info')
  assert.equal(byKey.createdBy.value, '采购员')
  assert.equal(byKey.createdAt.value, '2026-12-24 09:02:03')
  assert.equal(byKey.idempotencyKey.value, 'run-key-1')

  assert.deepEqual(buildDraftSummaryItems(null), [])
  assert.deepEqual(buildDraftSummaryItems({}), [
    { key: 'draftId', label: '草稿 ID', value: '—' },
    { key: 'sku', label: '商品 SKU', value: '—' },
    { key: 'supplierId', label: '供应商', value: '—' },
    { key: 'quantity', label: '补货数量', value: '—' },
    { key: 'unitCost', label: '采购单价', value: '—' },
    { key: 'cargoValue', label: '货值', value: '—' },
    { key: 'status', label: '状态', value: '—' },
    { key: 'idempotencyKey', label: '幂等键', value: '—' },
    { key: 'createdBy', label: '创建人', value: '—' },
    { key: 'runId', label: '关联运行', value: '—' },
    { key: 'createdAt', label: '创建时间', value: '—' }
  ])
})
