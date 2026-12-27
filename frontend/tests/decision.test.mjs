// 补货决策页纯函数测试：停止条件提示、策略判定摘要与供应商推荐面板。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  buildCandidateRows,
  buildPolicySummary,
  buildScanSummary,
  buildStopAlert,
  buildSupplierPanel,
  resolveCandidateFill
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
    suggestedQty: '72',
    dailyAvg: '4',
    netGap: '51',
    cargoValue: '¥2,808.00',
    riskLevel: '低',
    approvalRoute: '自动执行',
    recommendedSupplier: 'SUP-B',
    urgency: '高',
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
  assert.equal(rows[1].urgency, '—')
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
