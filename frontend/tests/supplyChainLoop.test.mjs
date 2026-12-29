// 供应链闭环页纯函数测试：运行表单选项、四步时间线与下一步动作。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  LOOP_STEP_STATUS_LABELS,
  LOOP_STEP_STATUS_TAG_TYPES,
  LOOP_TERMINAL_STATUSES,
  RUN_EXPLANATION_DEGRADED_HINT,
  RUN_EXPLANATION_MODE_LABELS,
  buildDemoResetSummary,
  buildLoopFormOptions,
  buildLoopNextActions,
  buildLoopTimeline,
  buildRunExplanationError,
  buildRunExplanationView,
  canGenerateRunExplanation,
  canResetDemoData,
  isLoopRunTerminal,
  resolvePendingApprovalId
} from '../src/utils/supplyChainLoop.js'

test('canResetDemoData 仅 planner 可重置演示数据', () => {
  assert.equal(canResetDemoData('planner'), true)
  assert.equal(canResetDemoData('buyer'), false)
  assert.equal(canResetDemoData('viewer'), false)
  assert.equal(canResetDemoData('finance'), false)
  assert.equal(canResetDemoData(''), false)
  assert.equal(canResetDemoData(null), false)
})

test('buildDemoResetSummary 生成重置成功提示文案', () => {
  assert.equal(
    buildDemoResetSummary({
      cleared: {
        runs: 2,
        runCheckpoints: 6,
        drafts: 2,
        approvals: 2,
        purchaseOrders: 2,
        actionLedger: 12,
        idempotencyKeys: 2
      },
      erpSequenceReset: true
    }),
    '已清空 运行 2、检查点 6、草稿 2、审批单 2、采购单 2、动作账本 12、幂等键 2；Fake ERP 序号已复位'
  )
  assert.equal(
    buildDemoResetSummary({
      cleared: { runs: 0, drafts: 0 },
      erpSequenceReset: true
    }),
    '演示数据已恢复初始状态；Fake ERP 序号已复位'
  )
  assert.equal(buildDemoResetSummary(null), '演示数据已恢复初始状态')
})

test('闭环步骤状态标签冻结且覆盖全部状态', () => {
  for (const [status, label] of Object.entries(LOOP_STEP_STATUS_LABELS)) {
    assert.ok(label.length > 0)
    assert.ok(LOOP_STEP_STATUS_TAG_TYPES[status])
  }
  assert.equal(LOOP_STEP_STATUS_LABELS.done, '已完成')
  assert.equal(LOOP_STEP_STATUS_LABELS.waiting, '待审批')
})

test('buildLoopFormOptions 从推荐接口构建 SKU 选项并带入扫描观察日', () => {
  const form = buildLoopFormOptions({
    scan: { scanId: ' scan-1 ', asOf: '2026-11-19' },
    items: [
      { sku: 'SKU-A', status: 'suggested', suggestedQty: 12 },
      { sku: 'SKU-B', status: 'no_replenishment', suggestedQty: 0 },
      { sku: 'SKU-C', status: 'stopped', stopReason: 'no_compliant_supplier' },
      null
    ]
  })
  assert.equal(form.scanId, 'scan-1')
  assert.equal(form.asOf, '2026-11-19')
  assert.equal(form.asOfLabel, '2026-11-19')
  assert.equal(form.available, true)
  assert.deepEqual(
    form.options.map((item) => [item.value, item.statusLabel]),
    [['SKU-A', '建议补货']]
  )
  // 已生成采购订单（同 SKU + 扫描观察日存在运行）的建议补货 SKU 不再进入下拉
  const afterOrder = buildLoopFormOptions(
    {
      scan: { scanId: 'scan-1', asOf: '2026-11-19' },
      items: [
        { sku: 'SKU-A', status: 'suggested', suggestedQty: 12 },
        { sku: 'SKU-D', status: 'suggested', suggestedQty: 8 }
      ]
    },
    { items: [{ runId: 'run-a', sku: 'SKU-A', asOf: '2026-11-19', status: 'completed' }] }
  )
  assert.deepEqual(afterOrder.options.map((item) => item.value), ['SKU-D'])
  const otherDate = buildLoopFormOptions(
    {
      scan: { scanId: 'scan-1', asOf: '2026-11-19' },
      items: [{ sku: 'SKU-A', status: 'suggested', suggestedQty: 12 }]
    },
    { items: [{ runId: 'run-old', sku: 'SKU-A', asOf: '2026-11-18', status: 'completed' }] }
  )
  assert.deepEqual(otherDate.options.map((item) => item.value), ['SKU-A'])

  assert.deepEqual(buildLoopFormOptions(null), {
    scanId: '',
    asOf: '',
    asOfLabel: '—',
    options: [],
    available: false
  })
  const noScan = buildLoopFormOptions({ scan: null, items: [{ sku: 'SKU-A', status: 'suggested' }] })
  assert.equal(noScan.available, false)
  assert.equal(noScan.options.length, 1)
  const invalidAsOf = buildLoopFormOptions({
    scan: { scanId: 'scan-2', asOf: '—' },
    items: [{ sku: 'SKU-A', status: 'suggested' }]
  })
  assert.equal(invalidAsOf.asOf, '')
  assert.equal(invalidAsOf.asOfLabel, '—')
})

test('buildLoopTimeline 建议补货自动执行完成：四步全部完成', () => {
  const timeline = buildLoopTimeline({
    status: 'completed',
    approvalRoute: 'auto',
    decision: { suggestedQty: 30 },
    supplier: { recommended: 'SUP-A' },
    checkpoint: {
      step: 'completed',
      payload: {
        po_id: 'po-1',
        po_no: 'PO-2026-0001',
        eta: '2026-04-18',
        arrival_status: 'scheduled'
      }
    }
  })
  assert.equal(timeline.hasDetail, true)
  assert.deepEqual(
    timeline.steps.map((step) => [step.key, step.status, step.detail]),
    [
      ['decision', 'done', '建议补货 30 件'],
      ['plan', 'done', '推荐供应商 SUP-A'],
      ['execute', 'done', '采购单 PO-2026-0001'],
      ['arrival', 'done', '预计到货 2026-04-18（在途）']
    ]
  )
  assert.equal(timeline.steps[0].statusLabel, '已完成')
})

test('buildLoopTimeline 待审批与无需补货/停止分支', () => {
  const pending = buildLoopTimeline({
    status: 'pending_approval',
    approvalRoute: 'approval',
    decision: { suggestedQty: 16 },
    supplier: { recommended: 'SUP-B' },
    checkpoint: {
      step: 'pending_approval',
      payload: { po_id: 'po-2', approval_id: 'apr-1' }
    }
  })
  assert.deepEqual(
    pending.steps.map((step) => [step.key, step.status, step.detail]),
    [
      ['decision', 'done', '建议补货 16 件'],
      ['plan', 'done', '推荐供应商 SUP-B'],
      ['execute', 'waiting', '待审批（人工审批）'],
      ['arrival', 'pending', '待采购执行完成后生成']
    ]
  )

  const noNeed = buildLoopTimeline({
    status: 'completed',
    decision: { suggestedQty: 0 },
    checkpoint: { step: 'completed', payload: { suggested_qty: 0 } }
  })
  assert.deepEqual(
    noNeed.steps.map((step) => [step.status, step.detail]),
    [
      ['done', '无需补货（建议补货量 0）'],
      ['skipped', '无需创建采购计划'],
      ['skipped', '无需采购执行'],
      ['skipped', '无需采购执行']
    ]
  )

  const noSales = buildLoopTimeline({
    status: 'stopped',
    stopReason: 'missing_sales',
    decision: null,
    supplier: null,
    checkpoint: { step: 'stopped', payload: { stop_reason: 'missing_sales' } }
  })
  assert.deepEqual(
    noSales.steps.map((step) => [step.status, step.detail]),
    [
      ['stopped', '缺少销量数据'],
      ['skipped', '等待补货决策'],
      ['skipped', '无需采购执行'],
      ['skipped', '无需采购执行']
    ]
  )

  const noSupplier = buildLoopTimeline({
    status: 'stopped',
    stopReason: 'no_compliant_supplier',
    decision: { suggestedQty: 72 },
    supplier: null,
    checkpoint: { step: 'stopped', payload: { stop_reason: 'no_compliant_supplier' } }
  })
  assert.deepEqual(
    noSupplier.steps.map((step) => [step.status, step.detail]),
    [
      ['done', '建议补货 72 件'],
      ['stopped', '采购计划未生成（无合规供应商）'],
      ['stopped', '采购执行已停止'],
      ['skipped', '尚未进入采购执行']
    ]
  )

  const rejected = buildLoopTimeline({
    status: 'stopped',
    decision: { suggestedQty: 10 },
    supplier: { recommended: 'SUP-B' },
    checkpoint: { step: 'rejected', payload: { approval_id: 'apr-1' } }
  })
  assert.deepEqual(
    rejected.steps.map((step) => [step.status, step.detail]),
    [
      ['done', '建议补货 10 件'],
      ['done', '推荐供应商 SUP-B'],
      ['stopped', '审批驳回，运行终止'],
      ['skipped', '尚未进入采购执行']
    ]
  )

  const failed = buildLoopTimeline({
    status: 'failed',
    stopReason: null,
    decision: null,
    supplier: null,
    checkpoint: { step: 'failed', payload: { message: 'ERP 异常' } }
  })
  assert.equal(failed.steps[0].status, 'failed')

  assert.deepEqual(buildLoopTimeline(null), { hasDetail: false, steps: [] })
  assert.deepEqual(buildLoopTimeline('bad'), { hasDetail: false, steps: [] })
})

test('buildLoopTimeline 待执行中间态', () => {
  const running = buildLoopTimeline({
    status: 'running',
    decision: { suggestedQty: 8 },
    supplier: { recommended: 'SUP-B' },
    checkpoint: { step: 'decision_completed', payload: {} }
  })
  assert.deepEqual(
    running.steps.map((step) => step.status),
    ['done', 'done', 'in_progress', 'pending']
  )
  const pending = buildLoopTimeline({ status: 'pending' })
  assert.deepEqual(
    pending.steps.map((step) => step.status),
    ['pending', 'skipped', 'skipped', 'skipped']
  )
})

test('buildLoopNextActions 按角色与状态生成下一步', () => {
  const pendingDetail = {
    status: 'pending_approval',
    decision: { suggestedQty: 10 },
    checkpoint: {
      step: 'pending_approval',
      payload: { po_id: 'po-1', approval_id: 'apr-1' }
    }
  }
  assert.deepEqual(buildLoopNextActions(pendingDetail, 'planner'), [
    {
      key: 'approve_and_resume',
      label: '审批通过并续跑（写 ERP/到货跟踪）',
      type: 'primary'
    }
  ])
  // 已通过但未续跑（检查点仍带审批单 ID）同样支持一步审批并续跑；无审批单 ID 时退回续跑按钮
  const pendingNoApproval = {
    status: 'pending_approval',
    decision: { suggestedQty: 10 },
    checkpoint: { step: 'pending_approval', payload: { po_id: 'po-1' } }
  }
  assert.deepEqual(
    buildLoopNextActions(pendingNoApproval, 'planner').map((item) => item.key),
    ['resume', 'approvals']
  )
  assert.deepEqual(
    buildLoopNextActions(pendingDetail, 'buyer').map((item) => item.key),
    ['approvals']
  )
  assert.deepEqual(buildLoopNextActions(pendingDetail, 'viewer'), [
    { key: 'approvals', label: '去审批中心', type: 'warning' }
  ])
  assert.deepEqual(buildLoopNextActions(pendingDetail, 'finance'), [])

  const completedDetail = {
    status: 'completed',
    decision: { suggestedQty: 10 },
    checkpoint: { step: 'completed', payload: { po_id: 'po-9' } }
  }
  assert.deepEqual(buildLoopNextActions(completedDetail, 'planner'), [
    { key: 'orders', label: '查看采购订单与到货', type: 'success', poId: 'po-9' }
  ])
  assert.deepEqual(buildLoopNextActions(completedDetail, 'viewer'), [
    { key: 'orders', label: '查看采购订单与到货', type: 'success', poId: 'po-9' }
  ])
  const noNeedDetail = {
    status: 'completed',
    decision: { suggestedQty: 0 },
    checkpoint: { step: 'completed', payload: { suggested_qty: 0 } }
  }
  assert.deepEqual(buildLoopNextActions(noNeedDetail, 'planner'), [])
  assert.deepEqual(buildLoopNextActions(null, 'planner'), [])
  assert.deepEqual(buildLoopNextActions([], 'planner'), [])
})


test('isLoopRunTerminal 与 resolvePendingApprovalId 纯函数', () => {
  assert.deepEqual([...LOOP_TERMINAL_STATUSES], ['completed', 'stopped', 'failed'])
  assert.equal(isLoopRunTerminal({ status: 'completed' }), true)
  assert.equal(isLoopRunTerminal({ status: 'stopped' }), true)
  assert.equal(isLoopRunTerminal({ status: 'failed' }), true)
  assert.equal(isLoopRunTerminal({ status: 'pending_approval' }), false)
  assert.equal(isLoopRunTerminal({ status: 'running' }), false)
  assert.equal(isLoopRunTerminal('completed'), true)
  assert.equal(isLoopRunTerminal(null), false)

  assert.equal(
    resolvePendingApprovalId({
      checkpoint: { payload: { approval_id: ' apr-1 ' } }
    }),
    'apr-1'
  )
  assert.equal(
    resolvePendingApprovalId({ checkpoint: { payload: { approvalId: 'apr-2' } } }),
    'apr-2'
  )
  assert.equal(resolvePendingApprovalId({ checkpoint: { payload: {} } }), '')
  assert.equal(resolvePendingApprovalId(null), '')
})


test('canGenerateRunExplanation 校验开关、终态与 run 权限', () => {
  const base = { status: 'completed', llmExplanationEnabled: true }
  assert.equal(canGenerateRunExplanation(base, 'planner'), true)
  assert.equal(canGenerateRunExplanation(base, 'buyer'), true)
  assert.equal(canGenerateRunExplanation(base, 'viewer'), false)
  assert.equal(canGenerateRunExplanation(base, 'finance'), false)
  assert.equal(canGenerateRunExplanation(base, 'unknown'), false)
  assert.equal(canGenerateRunExplanation(base, null), false)

  assert.equal(
    canGenerateRunExplanation({ ...base, llmExplanationEnabled: false }, 'planner'),
    false
  )
  assert.equal(canGenerateRunExplanation({ status: 'completed' }, 'planner'), false)
  assert.equal(
    canGenerateRunExplanation({ ...base, status: 'running' }, 'planner'),
    false
  )
  assert.equal(
    canGenerateRunExplanation({ ...base, status: 'pending_approval' }, 'planner'),
    false
  )
  assert.equal(
    canGenerateRunExplanation({ ...base, status: 'stopped' }, 'planner'),
    true
  )
  assert.equal(
    canGenerateRunExplanation({ ...base, status: 'failed' }, 'planner'),
    true
  )
  assert.equal(canGenerateRunExplanation(null, 'planner'), false)
  assert.equal(canGenerateRunExplanation([], 'planner'), false)
})

test('buildRunExplanationView 标注模式、守卫与降级文案', () => {
  assert.deepEqual(RUN_EXPLANATION_MODE_LABELS, {
    llm: 'LLM 解释',
    deterministic: '确定性模板'
  })
  assert.ok(RUN_EXPLANATION_DEGRADED_HINT.includes('降级'))

  const llm = buildRunExplanationView({
    mode: 'llm',
    text: ' 建议补货 72 件，货值 2808 CNY ',
    guarded: true,
    replacedClaims: ['已证实', '导致'],
    degraded: false,
    message: '',
    model: 'gpt-test',
    savedAt: '2026-12-28T00:00:00+00:00',
    requestedBy: 'planner'
  })
  assert.equal(llm.modeLabel, 'LLM 解释')
  assert.equal(llm.text, '建议补货 72 件，货值 2808 CNY')
  assert.equal(llm.guarded, true)
  assert.ok(llm.guardedLabel.includes('已证实'))
  assert.equal(llm.degradedHint, '')
  assert.equal(llm.model, 'gpt-test')
  assert.equal(llm.requestedBy, 'planner')

  const degraded = buildRunExplanationView({
    mode: 'deterministic',
    text: '确定性解释',
    degraded: true,
    message: 'LLM 解释失败，已降级为确定性模板'
  })
  assert.equal(degraded.modeLabel, '确定性模板')
  assert.equal(degraded.degraded, true)
  assert.ok(degraded.degradedHint.includes('降级'))
  assert.equal(degraded.guardedLabel, '')
  assert.ok(degraded.message.includes('已降级'))

  assert.equal(buildRunExplanationView(null), null)
  assert.equal(buildRunExplanationView('bad'), null)
  assert.equal(buildRunExplanationView([]), null)
})

test('buildRunExplanationError 保留 409 明确文案并提供兜底', () => {
  assert.equal(
    buildRunExplanationError({ message: '未启用供应链 LLM 解释' }),
    '未启用供应链 LLM 解释'
  )
  assert.equal(
    buildRunExplanationError({ status: 409, message: '仅终态运行可生成 LLM 解释' }),
    '仅终态运行可生成 LLM 解释'
  )
  assert.ok(buildRunExplanationError({ status: 409 }).includes('无法生成'))
  assert.ok(buildRunExplanationError(null).includes('失败'))
  assert.ok(buildRunExplanationError('  ').includes('失败'))
})
