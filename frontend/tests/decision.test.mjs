// 补货决策页纯函数测试：停止条件提示、策略判定摘要与供应商推荐面板。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  CANDIDATE_STATUS_OPTIONS,
  SCAN_ITEM_STATUS_OPTIONS,
  SCAN_TRIGGER_LABELS,
  buildCandidateRows,
  buildPolicySummary,
  applyCandidateDecisionState,
  buildScanHistoryRows,
  buildScanItemRows,
  buildScanScheduleView,
  buildScanSummary,
  buildStopAlert,
  buildSupplierPanel,
  canDeleteScan,
  canManageScanSchedule,
  canRetryFailedScan,
  resolveCandidateFill,
  validateScanScheduleForm
} from '../src/utils/decision.js'

test('buildStopAlert 识别停止条件并映射中文名与标签色', () => {
  assert.deepEqual(buildStopAlert(null), {
    stopped: false,
    stopReason: '',
    label: '',
    tagType: 'info'
  })
  assert.equal(buildStopAlert('').stopped, false)
  assert.equal(buildStopAlert('   ').stopped, false)
  assert.equal(buildStopAlert(123).stopped, false)

  const missing = buildStopAlert('missing_sales')
  assert.equal(missing.stopped, true)
  assert.equal(missing.stopReason, 'missing_sales')
  assert.equal(missing.label, '缺少销量数据')
  assert.equal(missing.tagType, 'warning')

  const noSupplier = buildStopAlert('no_compliant_supplier')
  assert.equal(noSupplier.label, '无合规供应商')
  assert.equal(noSupplier.tagType, 'danger')

  // 未知停止原因保留原始值，标签色回退 info
  const unknown = buildStopAlert('future_reason')
  assert.equal(unknown.stopped, true)
  assert.equal(unknown.label, 'future_reason')
  assert.equal(unknown.tagType, 'info')
})

test('buildPolicySummary 格式化策略判定、自治档与幂等键', () => {
  const summary = buildPolicySummary({
    policyDecision: 'auto',
    autonomyLevel: 'semi_auto',
    policyVersion: 'v2',
    idempotencyKey: 'preview-key'
  })
  assert.equal(summary.policyDecision, 'auto')
  assert.equal(summary.policyDecisionLabel, '自动通过')
  assert.equal(summary.policyDecisionTagType, 'success')
  assert.equal(summary.autonomyLevel, 'semi_auto')
  assert.equal(summary.autonomyLevelLabel, '半自动')
  assert.equal(summary.autonomyLevelTagType, 'warning')
  assert.equal(summary.policyVersion, 'v2')
  assert.equal(summary.idempotencyKey, 'preview-key')

  // 停止预览时策略判定尚未发生：全部安全回退
  for (const input of [undefined, null, {}, { policyDecision: 'unknown', autonomyLevel: 5 }]) {
    const empty = buildPolicySummary(input)
    assert.equal(empty.policyDecisionLabel, '—')
    assert.equal(empty.policyDecisionTagType, 'info')
    assert.equal(empty.autonomyLevelLabel, '—')
    assert.equal(empty.autonomyLevelTagType, 'info')
    assert.equal(empty.policyVersion, '—')
    assert.equal(empty.idempotencyKey, '—')
  }
})

test('buildSupplierPanel 兼容预览扁平字段（推荐供应商与理由）', () => {
  const panel = buildSupplierPanel({
    recommendedSupplier: 'SUP-B',
    supplierReason: '  价格与交期均衡，推荐 SUP-B  ',
    currency: 'CNY'
  })
  assert.equal(panel.recommended, 'SUP-B')
  assert.equal(panel.hasRecommended, true)
  assert.equal(panel.reason, '价格与交期均衡，推荐 SUP-B')
  assert.equal(panel.hasRanked, false)
  assert.deepEqual(panel.ranked, [])

  // 停止或缺少推荐时安全回退
  for (const input of [undefined, null, {}, { recommendedSupplier: null, supplierReason: '' }]) {
    const empty = buildSupplierPanel(input)
    assert.equal(empty.recommended, '—')
    assert.equal(empty.hasRecommended, false)
    assert.equal(empty.reason, '—')
    assert.equal(empty.hasRanked, false)
    assert.deepEqual(empty.ranked, [])
  }
})

test('buildSupplierPanel 格式化运行详情中的候选供应商评分表', () => {
  const panel = buildSupplierPanel({
    currency: 'USD',
    supplier: {
      recommended: 'SUP-A',
      reason: '综合得分最高',
      ranked: [
        {
          supplierId: 'SUP-A',
          quote: {
            unitPrice: 39,
            leadTimeDays: 20,
            qualityNote: '优质',
            moq: 24
          },
          priceScore: 86.5,
          leadTimeScore: 90,
          qualityScore: 95.25,
          moqScore: 80,
          totalScore: 88.75
        },
        null,
        { supplierId: 'SUP-B', quote: null, totalScore: 70 }
      ]
    }
  })
  assert.equal(panel.recommended, 'SUP-A')
  assert.equal(panel.hasRecommended, true)
  assert.equal(panel.reason, '综合得分最高')
  assert.equal(panel.hasRanked, true)
  assert.equal(panel.ranked.length, 2)

  const [first, second] = panel.ranked
  assert.deepEqual(first, {
    supplierId: 'SUP-A',
    isRecommended: true,
    unitPrice: '$39.00',
    leadTimeDays: '20 天',
    qualityNote: '优质',
    moq: '24',
    priceScore: '86.5',
    leadTimeScore: '90',
    qualityScore: '95.25',
    moqScore: '80',
    totalScore: '88.75'
  })
  assert.equal(second.supplierId, 'SUP-B')
  assert.equal(second.isRecommended, false)
  assert.equal(second.unitPrice, '—')
  assert.equal(second.leadTimeDays, '—')
  assert.equal(second.qualityNote, '—')
  assert.equal(second.moq, '—')
  assert.equal(second.totalScore, '70')
})

test('buildCandidateRows 格式化扫描建议行并安全回退', () => {
  const rows = buildCandidateRows({
    items: [
      {
        sku: 'TEE-RD-S',
        suggestedQty: 72,
        dailyAvg: 4,
        netGap: 51,
        cargoValue: 2808,
        currency: 'CNY',
        riskLevel: 'low',
        approvalRoute: 'auto',
        recommendedSupplier: 'SUP-B',
        urgency: '高',
        statusText: '待处理',
        suggestedPurchaseDate: '2026-01-31'
      },
      null,
      { sku: '  ' },
      {
        sku: 'ODD-SKU',
        suggestedQty: 'x',
        dailyAvg: 'bad',
        riskLevel: 'future',
        approvalRoute: 'unknown'
      }
    ]
  })
  assert.equal(rows.length, 2)
  assert.deepEqual(rows[0], {
    sku: 'TEE-RD-S',
    status: '',
    statusLabel: '—',
    statusTagType: 'info',
    stopReason: '',
    reasonText: '—',
    suggestedQty: '72',
    dailyAvg: '4',
    netGap: '51',
    cargoValue: '¥2,808.00',
    riskLevel: '低',
    approvalRoute: '自动执行',
    recommendedSupplier: 'SUP-B',
    statusText: '待处理',
    suggestedPurchaseDate: '2026-01-31'
  })
  assert.equal(rows[1].sku, 'ODD-SKU')
  assert.equal(rows[1].suggestedQty, '—')
  assert.equal(rows[1].dailyAvg, '—')
  assert.equal(rows[1].netGap, '—')
  assert.equal(rows[1].cargoValue, '—')
  assert.equal(rows[1].riskLevel, '—')
  assert.equal(rows[1].approvalRoute, '—')
  assert.equal(rows[1].recommendedSupplier, '—')
  assert.equal(rows[1].statusText, '—')
  assert.equal(rows[1].suggestedPurchaseDate, '—')

  assert.deepEqual(buildCandidateRows(null), [])
  assert.deepEqual(buildCandidateRows({ items: 'bad' }), [])
})

test('buildScanSummary 整理最近成功扫描摘要并安全回退', () => {
  assert.equal(buildScanSummary(null), null)
  assert.equal(buildScanSummary(undefined), null)
  assert.equal(buildScanSummary('bad'), null)

  const summary = buildScanSummary({
    scanId: 'scan-1',
    status: 'completed',
    asOf: '2026-01-31',
    finishedAt: '2026-12-26T08:00:00+00:00',
    scannedCount: 50,
    suggestedCount: 4,
    noReplenishmentCount: 6,
    stoppedCount: 38,
    failedCount: 2,
    errorMessage: null
  })
  assert.equal(summary.scanId, 'scan-1')
  assert.equal(summary.status, 'completed')
  assert.equal(summary.statusLabel, '已完成')
  assert.equal(summary.asOf, '2026-01-31')
  assert.equal(summary.finishedAt, '2026-12-26 16:00:00')
  assert.equal(summary.scannedCount, 50)
  assert.equal(summary.suggestedCount, 4)
  assert.equal(summary.noReplenishmentCount, 6)
  assert.equal(summary.stoppedCount, 38)
  assert.equal(summary.failedCount, 2)
  assert.equal(summary.errorMessage, '')

  const failed = buildScanSummary({
    scanId: 'scan-2',
    status: 'failed',
    startedAt: '2026-12-26T08:00:00+00:00',
    scannedCount: 'bad',
    errorMessage: '外部 ERP 数据读取失败'
  })
  assert.equal(failed.statusLabel, '失败')
  assert.equal(failed.finishedAt, '2026-12-26 16:00:00')
  assert.equal(failed.scannedCount, 0)
  assert.equal(failed.errorMessage, '外部 ERP 数据读取失败')
})

test('resolveCandidateFill 填入扫描批次观察日而不是 ERP 建议补货日期', () => {
  // 回归：UAT-LAX-20261116-A 无建议补货日期，不能残留旧日期；观察日取扫描批次观察日
  assert.deepEqual(
    resolveCandidateFill(
      { sku: 'UAT-LAX-20261116-A', suggestedPurchaseDate: '—' },
      { asOf: '2026-11-19' }
    ),
    { sku: 'UAT-LAX-20261116-A', asOf: '2026-11-19' }
  )
  // ERP 建议补货日期与扫描观察日不同时，仍填扫描观察日
  assert.deepEqual(
    resolveCandidateFill(
      { sku: 'RA10-20261113-01-TEE-BK-XS', suggestedPurchaseDate: '2026-11-08' },
      { asOf: '2026-11-19' }
    ),
    { sku: 'RA10-20261113-01-TEE-BK-XS', asOf: '2026-11-19' }
  )
  // 扫描缺少或非法观察日时只填 SKU
  assert.deepEqual(
    resolveCandidateFill({ sku: 'SKU-1' }, { asOf: '—' }),
    { sku: 'SKU-1', asOf: '' }
  )
  assert.deepEqual(resolveCandidateFill({ sku: 'SKU-1' }, null), {
    sku: 'SKU-1',
    asOf: ''
  })
  assert.deepEqual(resolveCandidateFill({ sku: '  ' }, { asOf: '2026-11-19' }), {
    sku: '',
    asOf: '2026-11-19'
  })
  assert.deepEqual(resolveCandidateFill(null, undefined), { sku: '', asOf: '' })
})

test('扫描历史、明细与定时配置展示纯函数', () => {
  assert.deepEqual(SCAN_TRIGGER_LABELS, {
    manual: '手动',
    script: '脚本',
    schedule: '定时',
    retry: '失败重试'
  })
  assert.deepEqual(
    SCAN_ITEM_STATUS_OPTIONS.map((item) => item.value),
    ['', 'suggested', 'no_replenishment', 'stopped', 'failed']
  )

  const historyRows = buildScanHistoryRows({
    items: [
      {
        scanId: 'scan-2',
        status: 'failed',
        trigger: 'retry',
        asOf: '2026-11-19',
        startedAt: '2026-12-27T01:00:00+00:00',
        scannedCount: 5,
        suggestedCount: 0,
        noReplenishmentCount: 0,
        stoppedCount: 0,
        failedCount: 5,
        errorMessage: 'HTTP 503'
      },
      null,
      'bad'
    ]
  })
  assert.equal(historyRows.length, 1)
  assert.equal(historyRows[0].scanId, 'scan-2')
  assert.equal(historyRows[0].statusLabel, '失败')
  assert.equal(historyRows[0].statusTagType, 'danger')
  assert.equal(historyRows[0].triggerLabel, '失败重试')
  assert.equal(historyRows[0].finishedAt, '2026-12-27 09:00:00')
  assert.equal(historyRows[0].failedCount, 5)
  assert.deepEqual(buildScanHistoryRows(null), [])

  const itemRows = buildScanItemRows({
    items: [
      {
        sku: 'SKU-FAIL',
        status: 'failed',
        errorMessage: 'HTTP 503',
        suggestedQty: null
      },
      {
        sku: 'SKU-OK',
        status: 'suggested',
        suggestedQty: 8,
        dailyAvg: 1.5,
        netGap: 2,
        cargoValue: 16,
        currency: 'CNY',
        riskLevel: 'low',
        approvalRoute: 'auto',
        recommendedSupplier: 'SUP-A'
      },
      {
        sku: 'SKU-STOP',
        status: 'stopped',
        stopReason: 'missing_sales'
      },
      { sku: 'SKU-NONE', status: 'no_replenishment', suggestedQty: 0 },
      null
    ]
  })
  assert.equal(itemRows.length, 4)
  assert.equal(itemRows[0].statusLabel, '失败')
  assert.equal(itemRows[0].statusTagType, 'danger')
  assert.equal(itemRows[0].reasonText, 'HTTP 503')
  assert.equal(itemRows[0].suggestedQty, '—')
  assert.equal(itemRows[1].statusLabel, '建议补货')
  assert.equal(itemRows[1].statusTagType, 'success')
  assert.equal(itemRows[1].suggestedQty, '8')
  assert.equal(itemRows[1].cargoValue, '¥16.00')
  assert.equal(itemRows[1].reasonText, '—')
  assert.equal(itemRows[2].statusLabel, '已停止')
  assert.equal(itemRows[2].reasonText, '缺少销量数据')
  assert.equal(itemRows[3].statusLabel, '无需补货')
  assert.equal(itemRows[3].statusTagType, 'info')
  assert.deepEqual(buildScanItemRows(null), [])

  const enabled = buildScanScheduleView({
    enabled: true,
    dailyTime: '09:30',
    asOf: '2026-11-19',
    updatedBy: 'planner',
    updatedAt: '2026-12-27T01:00:00+00:00',
    nextRunAt: '2026-12-27T01:30:00+00:00'
  })
  assert.equal(enabled.enabled, true)
  assert.equal(enabled.statusLabel, '已启用')
  assert.equal(enabled.statusTagType, 'success')
  assert.equal(enabled.dailyTime, '09:30')
  assert.equal(enabled.asOfLabel, '2026-11-19')
  assert.equal(enabled.nextRunAtLabel, '2026-12-27 09:30:00')
  assert.equal(enabled.updatedBy, 'planner')

  const paused = buildScanScheduleView({
    enabled: false,
    dailyTime: '08:00',
    asOf: null,
    updatedBy: 'system',
    updatedAt: '2026-12-27T00:00:00+00:00',
    nextRunAt: null
  })
  assert.equal(paused.statusLabel, '已暂停')
  assert.equal(paused.statusTagType, 'info')
  assert.equal(paused.asOfLabel, '跟随默认观察日')
  assert.equal(paused.nextRunAtLabel, '—')
  assert.equal(buildScanScheduleView(null), null)
  assert.equal(buildScanScheduleView('bad'), null)
})

test('定时配置表单校验与权限判断', () => {
  const valid = validateScanScheduleForm({
    enabled: true,
    dailyTime: ' 09:30 ',
    asOf: '2026-11-19'
  })
  assert.equal(valid.valid, true)
  assert.deepEqual(valid.payload, {
    enabled: true,
    dailyTime: '09:30',
    asOf: '2026-11-19'
  })

  const cleared = validateScanScheduleForm({ enabled: false, dailyTime: '08:00', asOf: '' })
  assert.equal(cleared.valid, true)
  assert.deepEqual(cleared.payload, { enabled: false, dailyTime: '08:00', asOf: null })

  const invalid = validateScanScheduleForm({ enabled: true, dailyTime: '25:00', asOf: 'bad' })
  assert.equal(invalid.valid, false)
  assert.ok(invalid.errors.dailyTime)
  assert.ok(invalid.errors.asOf)
  const missingTime = validateScanScheduleForm({ enabled: true, dailyTime: '', asOf: '' })
  assert.equal(missingTime.valid, false)
  assert.ok(missingTime.errors.dailyTime)

  assert.equal(canManageScanSchedule('planner'), true)
  assert.equal(canManageScanSchedule('buyer'), false)
  assert.equal(canManageScanSchedule('viewer'), false)
  assert.equal(canManageScanSchedule('finance'), false)

  assert.equal(canRetryFailedScan('planner', { failedCount: 2 }), true)
  assert.equal(canRetryFailedScan('buyer', { failedCount: 1 }), true)
  assert.equal(canRetryFailedScan('viewer', { failedCount: 2 }), false)
  assert.equal(canRetryFailedScan('planner', { failedCount: 0 }), false)
  assert.equal(canRetryFailedScan('planner', null), false)
})

test('buildCandidateRows 展示决策结果状态与停止/失败原因', () => {
  assert.deepEqual(
    CANDIDATE_STATUS_OPTIONS.map((item) => item.value),
    ['', 'suggested', 'no_replenishment', 'stopped']
  )
  const rows = buildCandidateRows({
    items: [
      {
        sku: 'SKU-OK',
        status: 'suggested',
        suggestedQty: 10,
        recommendedSupplier: 'SUP-A'
      },
      { sku: 'SKU-NO', status: 'no_replenishment', suggestedQty: 0 },
      {
        sku: 'SKU-STOP',
        status: 'stopped',
        stopReason: 'no_compliant_supplier',
        suggestedQty: 72
      }
    ]
  })
  assert.equal(rows.length, 3)
  assert.equal(rows[0].statusLabel, '建议补货')
  assert.equal(rows[0].statusTagType, 'success')
  assert.equal(rows[0].reasonText, '—')
  assert.equal(rows[1].statusLabel, '无需补货')
  assert.equal(rows[1].statusTagType, 'info')
  assert.equal(rows[2].statusLabel, '已停止')
  assert.equal(rows[2].statusTagType, 'warning')
  assert.equal(rows[2].stopReason, 'no_compliant_supplier')
  assert.equal(rows[2].reasonText, '无合规供应商')
})

test('canDeleteScan 仅 planner 具备删除扫描权限', () => {
  assert.equal(canDeleteScan('planner'), true)
  for (const role of ['buyer', 'viewer', 'finance', '', null, undefined]) {
    assert.equal(canDeleteScan(role), false)
  }
})

test('buildCandidateRows 将 deny 策略判定展示为拒绝执行', () => {
  const rows = buildCandidateRows({
    items: [
      { sku: 'SKU-DENY', status: 'suggested', approvalRoute: 'deny', riskLevel: 'low' },
      { sku: 'SKU-APPROVAL', status: 'suggested', approvalRoute: 'approval', riskLevel: 'low' }
    ]
  })
  assert.equal(rows[0].approvalRoute, '拒绝执行')
  assert.equal(rows[1].approvalRoute, '人工审批')
})

test('applyCandidateDecisionState 按 SKU+观察日区分已生成与未生成补货决策', () => {
  assert.equal(CANDIDATE_STATUS_OPTIONS.find((item) => item.value === 'suggested').label, '建议补货')
  const rows = buildCandidateRows({
    items: [
      { sku: 'RA10-TEE', status: 'suggested', suggestedQty: 30 },
      { sku: 'SIM-CABLE', status: 'suggested', suggestedQty: 8 },
      { sku: 'SKU-NO', status: 'no_replenishment', suggestedQty: 0 }
    ]
  })
  const marked = applyCandidateDecisionState(
    rows,
    {
      items: [
        {
          runId: 'run-existing',
          sku: 'RA10-TEE',
          asOf: '2026-11-19',
          status: 'completed'
        },
        // 同一 SKU 其他观察日的运行不应命中
        { runId: 'run-other-date', sku: 'SIM-CABLE', asOf: '2026-11-18', status: 'completed' }
      ]
    },
    { asOf: '2026-11-19' }
  )
  assert.deepEqual(
    marked.map((row) => [row.sku, row.decisionLabel, row.decisionTagType, row.generatedRunId]),
    [
      ['RA10-TEE', '已生成', 'success', 'run-existing'],
      ['SIM-CABLE', '未生成', 'info', ''],
      ['SKU-NO', '未生成', 'info', '']
    ]
  )
  assert.equal(marked[0].generatedRunStatus, 'completed')
  // 缺少扫描观察日或输入异常时全部视为未生成
  for (const [runs, scan] of [
    [null, { asOf: '2026-11-19' }],
    [{ items: [{ runId: 'r1', sku: 'RA10-TEE', asOf: '2026-11-19' }] }, null],
    [{ items: [{ runId: 'r1', sku: 'RA10-TEE', asOf: '2026-11-19' }] }, { asOf: '—' }]
  ]) {
    const result = applyCandidateDecisionState(rows, runs, scan)
    assert.ok(result.every((row) => row.decisionGenerated === false))
  }
  assert.deepEqual(applyCandidateDecisionState(null, null, null), [])
})

test('applyCandidateDecisionState 已生成行展示运行实际审批路由，未生成行保留当前策略重算值', () => {
  const rows = buildCandidateRows({
    items: [
      { sku: 'AUTO', status: 'suggested', approvalRoute: 'deny' },
      { sku: 'APPROVAL', status: 'suggested', approvalRoute: 'deny' },
      { sku: 'DENIED', status: 'suggested', approvalRoute: 'approval' },
      { sku: 'UNGEN', status: 'suggested', approvalRoute: 'approval' }
    ]
  })
  const marked = applyCandidateDecisionState(
    rows,
    {
      items: [
        {
          runId: 'run-auto',
          sku: 'AUTO',
          asOf: '2026-11-19',
          status: 'completed',
          approvalRoute: 'auto'
        },
        {
          runId: 'run-approval',
          sku: 'APPROVAL',
          asOf: '2026-11-19',
          status: 'pending_approval',
          approvalRoute: 'approval'
        },
        {
          runId: 'run-denied',
          sku: 'DENIED',
          asOf: '2026-11-19',
          status: 'stopped',
          approvalRoute: null,
          stopReason: null
        }
      ]
    },
    { asOf: '2026-11-19' }
  )
  assert.deepEqual(
    marked.map((row) => [row.sku, row.approvalRoute]),
    [
      ['AUTO', '自动执行'],
      ['APPROVAL', '人工审批'],
      ['DENIED', '拒绝执行'],
      ['UNGEN', '人工审批']
    ]
  )
})
