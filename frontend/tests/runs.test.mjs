/**
 * 运行记录与检查点页展示纯函数测试：分页查询、列表行格式化、详情摘要、
 * 检查点展示（步骤中文名与载荷文本化）、路由查询清洗与续跑可见性。
 * 仅测试纯函数，不依赖浏览器、本机 .env 或真实网络。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  CHECKPOINT_STEP_KEYS,
  CHECKPOINT_STEP_LABELS,
  buildCheckpointView,
  buildRunList,
  buildRunQuery,
  buildRunSummaryItems,
  formatCheckpointPayload,
  resolveQueryRunId
} from '../src/utils/runs.js'
import { canResumeRun } from '../src/utils/supplyChain.js'

test('CHECKPOINT_STEP_LABELS 覆盖后端已知检查点步骤并冻结', () => {
  assert.deepEqual(CHECKPOINT_STEP_KEYS, [
    'decision_completed',
    'pending_approval',
    'completed',
    'stopped',
    'failed',
    'denied',
    'rejected'
  ])
  assert.ok(Object.isFrozen(CHECKPOINT_STEP_KEYS))
  assert.ok(Object.isFrozen(CHECKPOINT_STEP_LABELS))
  for (const key of CHECKPOINT_STEP_KEYS) {
    assert.equal(typeof CHECKPOINT_STEP_LABELS[key], 'string')
    assert.ok(CHECKPOINT_STEP_LABELS[key].length > 0)
  }
})

test('buildRunQuery 仅规范分页参数且忽略不支持的状态过滤', () => {
  assert.deepEqual(buildRunQuery({ page: 2, pageSize: 10 }), { page: 2, pageSize: 10 })
  assert.deepEqual(buildRunQuery({ status: 'failed', page: '3', pageSize: '50' }), {
    page: 3,
    pageSize: 50
  })
  assert.deepEqual(buildRunQuery({ page: 0, pageSize: 999 }), { page: 1, pageSize: 100 })
  assert.deepEqual(buildRunQuery(), { page: 1, pageSize: 20 })
  assert.deepEqual(buildRunQuery(null), { page: 1, pageSize: 20 })
})

test('buildRunList 格式化列表行并保留枚举原值', () => {
  const data = {
    items: [
      {
        runId: 'run-1',
        sku: 'TEE-RD-S',
        asOf: '2026-12-24',
        idempotencyKey: 'key-1',
        status: 'pending_approval',
        stopReason: null,
        approvalRoute: 'approval',
        explanation: '需要人工审批',
        createdBy: 'planner',
        createdAt: '2026-12-24T01:02:03Z',
        updatedAt: '2026-12-24T02:03:04Z'
      },
      null,
      'bad',
      []
    ],
    total: 4,
    page: 1,
    pageSize: 20
  }
  const result = buildRunList(data)
  assert.equal(result.total, 4)
  assert.equal(result.rows.length, 1)
  assert.deepEqual(result.rows[0], {
    runId: 'run-1',
    sku: 'TEE-RD-S',
    asOf: '2026-12-24',
    status: 'pending_approval',
    stopReason: '',
    approvalRoute: 'approval',
    idempotencyKey: 'key-1',
    createdBy: '计划员',
    createdAt: '2026-12-24 09:02:03',
    updatedAt: '2026-12-24 10:03:04'
  })
})

test('buildRunList 处理缺失字段、未知角色与非法 total', () => {
  assert.deepEqual(buildRunList(null), { rows: [], total: 0 })
  assert.deepEqual(buildRunList({ items: 'bad' }), { rows: [], total: 0 })
  assert.deepEqual(buildRunList({ items: [{ runId: 'run-2' }] }), {
    rows: [
      {
        runId: 'run-2',
        sku: '—',
        asOf: '—',
        status: '',
        stopReason: '',
        approvalRoute: '',
        idempotencyKey: '—',
        createdBy: '—',
        createdAt: '—',
        updatedAt: '—'
      }
    ],
    total: 1
  })
  const unknown = buildRunList({
    items: [
      {
        runId: 'run-3',
        status: ' weird ',
        stopReason: ' budget_conflict ',
        approvalRoute: ' auto ',
        createdBy: 'auditor'
      }
    ],
    total: 'not-number'
  })
  assert.equal(unknown.rows[0].status, 'weird')
  assert.equal(unknown.rows[0].stopReason, 'budget_conflict')
  assert.equal(unknown.rows[0].approvalRoute, 'auto')
  assert.equal(unknown.rows[0].createdBy, 'auditor')
  assert.equal(unknown.total, 1)
})

test('buildRunSummaryItems 构建详情摘要与枚举标签', () => {
  const items = buildRunSummaryItems({
    runId: 'run-1',
    sku: 'TEE-RD-S',
    asOf: '2026-12-24',
    idempotencyKey: 'key-1',
    status: ' pending_approval ',
    stopReason: null,
    approvalRoute: 'approval',
    createdBy: 'planner',
    createdAt: '2026-12-24T01:02:03Z',
    updatedAt: '2026-12-24T02:03:04Z'
  })
  assert.deepEqual(
    items.map((item) => item.key),
    [
      'runId',
      'sku',
      'asOf',
      'status',
      'stopReason',
      'approvalRoute',
      'idempotencyKey',
      'createdBy',
      'createdAt',
      'updatedAt'
    ]
  )
  const byKey = Object.fromEntries(items.map((item) => [item.key, item]))
  assert.equal(byKey.runId.value, 'run-1')
  assert.equal(byKey.sku.value, 'TEE-RD-S')
  assert.equal(byKey.asOf.value, '2026-12-24')
  assert.equal(byKey.status.value, '待审批')
  assert.equal(byKey.status.tagType, 'warning')
  assert.equal(byKey.stopReason.value, '—')
  assert.equal(byKey.stopReason.tagType, undefined)
  assert.equal(byKey.approvalRoute.value, '人工审批')
  assert.equal(byKey.approvalRoute.tagType, 'warning')
  assert.equal(byKey.idempotencyKey.value, 'key-1')
  assert.equal(byKey.createdBy.value, '计划员')
  assert.equal(byKey.createdAt.value, '2026-12-24 09:02:03')
  assert.equal(byKey.updatedAt.value, '2026-12-24 10:03:04')

  const stopped = Object.fromEntries(
    buildRunSummaryItems({
      status: 'stopped',
      stopReason: ' budget_conflict ',
      approvalRoute: 'multi_approval',
      createdBy: 'buyer'
    }).map((item) => [item.key, item])
  )
  assert.equal(stopped.status.value, '已停止')
  assert.equal(stopped.status.tagType, 'info')
  assert.equal(stopped.stopReason.value, '预算冲突')
  assert.equal(stopped.stopReason.tagType, 'warning')
  assert.equal(stopped.approvalRoute.value, '多级审批')
  assert.equal(stopped.approvalRoute.tagType, 'danger')
  assert.equal(stopped.createdBy.value, '采购员')
})

test('buildRunSummaryItems 处理空输入与未知枚举回退', () => {
  assert.deepEqual(buildRunSummaryItems(null), [])
  assert.deepEqual(buildRunSummaryItems({}), [
    { key: 'runId', label: '运行 ID', value: '—' },
    { key: 'sku', label: '商品 SKU', value: '—' },
    { key: 'asOf', label: '决策日期', value: '—' },
    { key: 'status', label: '状态', value: '—' },
    { key: 'stopReason', label: '停止原因', value: '—' },
    { key: 'approvalRoute', label: '审批路由', value: '—' },
    { key: 'idempotencyKey', label: '幂等键', value: '—' },
    { key: 'createdBy', label: '创建人', value: '—' },
    { key: 'createdAt', label: '创建时间', value: '—' },
    { key: 'updatedAt', label: '更新时间', value: '—' }
  ])
  const unknown = Object.fromEntries(
    buildRunSummaryItems({ status: 'weird', createdBy: 'auditor' }).map((item) => [item.key, item])
  )
  assert.equal(unknown.status.value, 'weird')
  assert.equal(unknown.status.tagType, 'info')
  assert.equal(unknown.createdBy.value, 'auditor')
})

test('buildCheckpointView 格式化最新检查点与对象载荷键值', () => {
  const view = buildCheckpointView({
    checkpointId: 'chk-1',
    runId: 'run-1',
    step: ' pending_approval ',
    payload: { approvalId: 'apr-1', route: 'approval', nested: { a: 1 } },
    createdAt: '2026-12-24T01:02:03Z'
  })
  assert.equal(view.hasCheckpoint, true)
  assert.equal(view.checkpointId, 'chk-1')
  assert.equal(view.runId, 'run-1')
  assert.equal(view.step, 'pending_approval')
  assert.equal(view.stepLabel, '待审批')
  assert.equal(view.createdAt, '2026-12-24 09:02:03')
  assert.deepEqual(view.payloadItems, [
    { key: 'approvalId', value: 'apr-1' },
    { key: 'route', value: 'approval' },
    { key: 'nested', value: '{"a":1}' }
  ])
  assert.equal(
    view.payloadText,
    '{\n  "approvalId": "apr-1",\n  "route": "approval",\n  "nested": {\n    "a": 1\n  }\n}'
  )
})

test('buildCheckpointView 处理未知步骤、非对象载荷与空检查点', () => {
  const unknown = buildCheckpointView({ step: 'custom_step', payload: [1, 2] })
  assert.equal(unknown.hasCheckpoint, true)
  assert.equal(unknown.checkpointId, '—')
  assert.equal(unknown.runId, '—')
  assert.equal(unknown.step, 'custom_step')
  assert.equal(unknown.stepLabel, 'custom_step')
  assert.equal(unknown.createdAt, '—')
  assert.deepEqual(unknown.payloadItems, [])
  assert.equal(unknown.payloadText, '[\n  1,\n  2\n]')

  const textPayload = buildCheckpointView({ step: 'completed', payload: '  done  ' })
  assert.equal(textPayload.stepLabel, '已完成')
  assert.deepEqual(textPayload.payloadItems, [])
  assert.equal(textPayload.payloadText, 'done')

  const nullPayload = buildCheckpointView({ step: 'decision_completed', payload: null })
  assert.equal(nullPayload.stepLabel, '决策完成')
  assert.equal(nullPayload.payloadText, '—')
  assert.deepEqual(nullPayload.payloadItems, [])

  assert.deepEqual(buildCheckpointView(null), {
    hasCheckpoint: false,
    checkpointId: '—',
    runId: '—',
    step: '',
    stepLabel: '—',
    createdAt: '—',
    payloadText: '—',
    payloadItems: []
  })
  assert.deepEqual(buildCheckpointView('bad'), buildCheckpointView(null))
  assert.deepEqual(buildCheckpointView([]), buildCheckpointView(null))
})

test('formatCheckpointPayload 安全文本化各类载荷', () => {
  assert.equal(formatCheckpointPayload(null), '—')
  assert.equal(formatCheckpointPayload(undefined), '—')
  assert.equal(formatCheckpointPayload('   '), '—')
  assert.equal(formatCheckpointPayload(' plain '), 'plain')
  assert.equal(formatCheckpointPayload(0), '0')
  assert.equal(formatCheckpointPayload(false), 'false')
  assert.equal(formatCheckpointPayload({ ok: true }), '{\n  "ok": true\n}')
  assert.equal(formatCheckpointPayload([1, 2]), '[\n  1,\n  2\n]')
  const circular = {}
  circular.self = circular
  assert.equal(formatCheckpointPayload(circular), '—')
})

test('resolveQueryRunId 清洗路由查询值', () => {
  assert.equal(resolveQueryRunId(' run-1 '), 'run-1')
  assert.equal(resolveQueryRunId(123), '123')
  assert.equal(resolveQueryRunId(['run-2', 'run-3']), 'run-2')
  assert.equal(resolveQueryRunId('—'), '')
  assert.equal(resolveQueryRunId('   '), '')
  assert.equal(resolveQueryRunId(null), '')
  assert.equal(resolveQueryRunId(undefined), '')
  assert.equal(resolveQueryRunId({ id: 'run-1' }), '')
})

test('canResumeRun 仅在 planner 且运行处于可续跑状态时可见', () => {
  assert.equal(canResumeRun('planner', { status: 'running' }), true)
  assert.equal(canResumeRun('planner', { status: 'pending_approval' }), true)
  assert.equal(canResumeRun('planner', { status: 'completed' }), false)
  assert.equal(canResumeRun('planner', { status: 'stopped' }), false)
  assert.equal(canResumeRun('planner', { status: 'failed' }), false)
  assert.equal(canResumeRun('buyer', { status: 'running' }), false)
  assert.equal(canResumeRun('viewer', { status: 'pending_approval' }), false)
  assert.equal(canResumeRun('planner', null), false)
})
