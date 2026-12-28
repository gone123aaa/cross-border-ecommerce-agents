/**
 * 审批中心页展示纯函数测试：状态过滤与分页查询参数、列表行格式化。
 * 仅测试 src/utils/approvals.js 纯函数，不依赖浏览器或真实网络。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  APPROVAL_STATUS_KEYS,
  APPROVAL_STATUS_OPTIONS,
  buildApprovalList,
  buildApprovalQuery
} from '../src/utils/approvals.js'

test('APPROVAL_STATUS_OPTIONS 覆盖全部审批状态与全部选项', () => {
  assert.deepEqual(APPROVAL_STATUS_KEYS, ['draft', 'pending', 'approved', 'rejected', 'executed'])
  assert.deepEqual(
    APPROVAL_STATUS_OPTIONS.map((item) => item.value),
    ['', 'draft', 'pending', 'approved', 'rejected', 'executed']
  )
  assert.deepEqual(
    APPROVAL_STATUS_OPTIONS.map((item) => item.label),
    ['全部状态', '草稿', '待审批', '已通过', '已驳回', '已执行']
  )
  assert.ok(Object.isFrozen(APPROVAL_STATUS_OPTIONS))
  assert.ok(Object.isFrozen(APPROVAL_STATUS_OPTIONS[1]))
})

test('buildApprovalQuery 仅保留合法状态并规范分页参数', () => {
  assert.deepEqual(buildApprovalQuery({ status: 'pending', page: 2, pageSize: 10 }), {
    status: 'pending',
    page: 2,
    pageSize: 10
  })
  assert.deepEqual(buildApprovalQuery({ status: ' approved ', page: '3', pageSize: '50' }), {
    status: 'approved',
    page: 3,
    pageSize: 50
  })
  assert.deepEqual(buildApprovalQuery({ status: 'bogus', page: 0, pageSize: 999 }), {
    page: 1,
    pageSize: 100
  })
  assert.deepEqual(buildApprovalQuery(), { page: 1, pageSize: 20 })
  assert.deepEqual(buildApprovalQuery(null), { page: 1, pageSize: 20 })
})

test('buildApprovalList 格式化列表行并处理缺失、角色与空值回退', () => {
  const data = {
    items: [
      {
        approvalId: 'apr-1',
        poId: 'po-1',
        route: 'approval',
        policyVersion: 'v1',
        status: 'pending',
        requiredApprovers: ['采购经理', '财务'],
        decidedBy: null,
        decidedAt: null,
        createdAt: '2026-12-24T01:02:03Z'
      },
      {
        approvalId: 'apr-2',
        poId: 'po-2',
        route: 'multi_approval',
        policyVersion: 'v2',
        status: 'approved',
        requiredApprovers: ['采购经理'],
        decidedBy: 'planner',
        decidedAt: '2026-12-24T02:03:04Z',
        createdAt: '2026-12-24T01:02:03Z'
      },
      null,
      'bad'
    ],
    total: 4,
    page: 1,
    pageSize: 20
  }
  const result = buildApprovalList(data)
  assert.equal(result.total, 4)
  assert.equal(result.rows.length, 2)
  assert.deepEqual(result.rows[0], {
    approvalId: 'apr-1',
    poId: 'po-1',
    runId: '',
    route: 'approval',
    policyVersion: 'v1',
    status: 'pending',
    requiredApprovers: '采购经理、财务',
    decidedBy: '—',
    decidedAt: '—',
    createdAt: '2026-12-24 09:02:03'
  })
  assert.deepEqual(result.rows[1], {
    approvalId: 'apr-2',
    poId: 'po-2',
    runId: '',
    route: 'multi_approval',
    policyVersion: 'v2',
    status: 'approved',
    requiredApprovers: '采购经理',
    decidedBy: '计划员',
    decidedAt: '2026-12-24 10:03:04',
    createdAt: '2026-12-24 09:02:03'
  })
})

test('buildApprovalList 对空输入、缺失字段、非法审批人与未知角色回退', () => {
  assert.deepEqual(buildApprovalList(null), { rows: [], total: 0 })
  assert.deepEqual(buildApprovalList({ items: 'bad' }), { rows: [], total: 0 })

  const missing = buildApprovalList({ items: [{ approvalId: 'apr-3' }] })
  assert.equal(missing.total, 1)
  assert.deepEqual(missing.rows[0], {
    approvalId: 'apr-3',
    poId: '—',
    runId: '',
    route: '',
    policyVersion: '—',
    status: '',
    requiredApprovers: '—',
    decidedBy: '—',
    decidedAt: '—',
    createdAt: '—'
  })

  const weird = buildApprovalList({
    items: [
      {
        approvalId: 'apr-4',
        route: 'custom_route',
        status: 'weird',
        requiredApprovers: ['', 123, '财务', null],
        decidedBy: 'auditor',
        decidedAt: 'not-a-date',
        createdAt: 'bad-date'
      },
      {
        approvalId: 'apr-5',
        requiredApprovers: 'not-array'
      }
    ],
    total: 'not-number'
  })
  assert.equal(weird.total, 2)
  assert.equal(weird.rows[0].route, 'custom_route')
  assert.equal(weird.rows[0].status, 'weird')
  assert.equal(weird.rows[0].requiredApprovers, '财务')
  assert.equal(weird.rows[0].decidedBy, 'auditor')
  assert.equal(weird.rows[0].decidedAt, '—')
  assert.equal(weird.rows[0].createdAt, '—')
  assert.equal(weird.rows[1].requiredApprovers, '—')
})

test('buildApprovalList 带出 runId，且 canResumeApproval 仅 planner 对已通过审批可用', async () => {
  const { canResumeApproval } = await import('../src/utils/approvals.js')
  const data = buildApprovalList({
    items: [
      { approvalId: 'apr-1', poId: 'po-1', runId: 'run-1', status: 'approved' },
      { approvalId: 'apr-2', poId: 'po-2', runId: 'run-2', status: 'executed' },
      { approvalId: 'apr-3', poId: 'po-3', runId: 'run-3', status: 'pending' },
      { approvalId: 'apr-4', poId: 'po-4', runId: null, status: 'approved' }
    ]
  })
  assert.equal(data.rows[0].runId, 'run-1')
  assert.equal(data.rows[3].runId, '')
  assert.equal(canResumeApproval('planner', data.rows[0]), true)
  for (const role of ['buyer', 'viewer', 'finance', '', null]) {
    assert.equal(canResumeApproval(role, data.rows[0]), false)
  }
  assert.equal(canResumeApproval('planner', data.rows[1]), false)
  assert.equal(canResumeApproval('planner', data.rows[2]), false)
  assert.equal(canResumeApproval('planner', data.rows[3]), false)
  assert.equal(canResumeApproval('planner', null), false)
})
