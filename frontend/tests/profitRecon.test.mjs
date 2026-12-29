/**
 * 利润与对账 P1 纯函数测试：多 SKU 合计、报表穿透、费用争议证据、
 * 退款成本回转证据与敏感性对比行格式化。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  PROFIT_DEMO_CASES,
  CALIBER_VERSION_LABELS,
  buildAnalysisRows,
  canDeleteAnalysis,
  buildFeeDisputeRows,
  buildRefundCostRows,
  buildReportPenetrationItems,
  buildSensitivityRows,
  buildSkuRows,
  buildSkuTotalItems
} from '../src/utils/profitRecon.js'

test('利润与对账演示案例提供已验证窗口与对账全类型案例', () => {
  assert.equal(PROFIT_DEMO_CASES.length, 6)
  assert.deepEqual(
    PROFIT_DEMO_CASES.map((item) => item.key),
    ['bridge_30d', 'bridge_7d', 'invoice_bridge', 'recon_h1', 'recon_h2', 'recon_all']
  )
  for (const item of PROFIT_DEMO_CASES) {
    assert.ok(['bridge', 'reconciliation'].includes(item.tab))
    assert.match(item.start, /^\d{4}-\d{2}-\d{2}$/)
    assert.match(item.end, /^\d{4}-\d{2}-\d{2}$/)
    assert.ok(item.start <= item.end)
    assert.ok(item.sku.trim())
  }
  assert.ok(Object.isFrozen(PROFIT_DEMO_CASES[0]))
})

test('canDeleteAnalysis 仅 planner 可删除利润分析历史', () => {
  assert.equal(canDeleteAnalysis('planner'), true)
  assert.equal(canDeleteAnalysis('buyer'), false)
  assert.equal(canDeleteAnalysis('viewer'), false)
  assert.equal(canDeleteAnalysis('finance'), false)
  assert.equal(canDeleteAnalysis(null), false)
})

test('buildAnalysisRows 输出类型标签、口径说明与格式化创建时间', () => {
  const rows = buildAnalysisRows([
    {
      id: '4ebfb9d7',
      analysisType: 'profit_bridge',
      caliberVersion: 'real-v1',
      businessDate: '2026-05-02',
      asOfDate: '2026-05-02',
      versionNo: 1,
      createdBy: 'planner',
      createdAt: '2026-12-28T14:26:02.538060Z',
      parentId: null
    },
    {
      id: 'x',
      analysisType: 'reconciliation',
      caliberVersion: 'recon-v1',
      createdAt: '2026-12-26T01:39:28.477182Z'
    }
  ])
  assert.equal(CALIBER_VERSION_LABELS['real-v1'], '真实数据口径 v1')
  assert.equal(CALIBER_VERSION_LABELS['recon-v1'], '对账口径 v1')
  assert.equal(rows[0].analysisTypeLabel, '利润桥')
  assert.equal(rows[0].caliberLabel, '真实数据口径 v1')
  assert.equal(rows[0].createdAt, '2026-12-28 22:26:02')
  assert.equal(rows[1].analysisTypeLabel, '结算对账')
  assert.equal(rows[1].caliberLabel, '对账口径 v1')
  assert.equal(rows[1].createdAt, '2026-12-26 09:39:28')
  assert.equal(rows[0].caliberVersion, 'real-v1')
  assert.equal(buildAnalysisRows(null).length, 0)
})

test('分析类型映射覆盖敏感性分析', () => {
  assert.equal(ANALYSIS_KIND_LABELS.sensitivity, '敏感性分析')
  assert.equal(ANALYSIS_KIND_TAG_TYPES.sensitivity, 'warning')
})

test('buildSkuRows 格式化多 SKU 摘要并处理缺项', () => {
  const rows = buildSkuRows([
    {
      sku: 'SKU-A',
      orderAmount: '20.56',
      netSales: '20.56',
      contributionProfit: '7.48',
      contributionRate: '0.36',
      complete: true,
      issueCodes: []
    },
    { sku: null, netSales: null, complete: false, issueCodes: ['missing_fx', 'missing_cogs'] }
  ])
  assert.equal(rows.length, 2)
  assert.deepEqual(rows[0], {
    sku: 'SKU-A',
    orderAmount: '20.56',
    netSales: '20.56',
    contributionProfit: '7.48',
    contributionRate: '0.36',
    statusLabel: '完整',
    statusTag: 'success',
    issueText: ''
  })
  assert.equal(rows[1].sku, '—')
  assert.equal(rows[1].statusLabel, '不完整')
  assert.equal(rows[1].statusTag, 'warning')
  assert.equal(rows[1].issueText, 'missing_fx, missing_cogs')
  assert.deepEqual(buildSkuRows(null), [])
})

test('buildSkuTotalItems 输出多 SKU 合计指标', () => {
  const items = buildSkuTotalItems({
    skuCount: 2,
    netSales: '120.56',
    contributionProfit: '87.48',
    contributionRate: '0.7256'
  })
  assert.deepEqual(
    items.map((item) => [item.label, item.value]),
    [
      ['SKU 数量', '2'],
      ['合计净销售', '120.56'],
      ['合计贡献利润', '87.48'],
      ['合计贡献率', '0.73']
    ]
  )
  const empty = buildSkuTotalItems({})
  assert.equal(empty[1].value, '—')
})

test('buildReportPenetrationItems 说明口径与缺明细范围', () => {
  const items = buildReportPenetrationItems({
    available: true,
    message: '',
    caliberDifference: '两种口径不能直接对比',
    missingEconomicsCount: 1,
    missingEconomicsRecordIds: ['m1'],
    feeCoverage: [{ key: 'combined_fee', label: '合并费用', status: 'deducted' }],
    requiredOrderScope: { skus: ['SKU-A'], start: '2026-01-01', end: '2026-01-31' },
    report: { sourceCount: 2, metrics: [] }
  })
  const byLabel = Object.fromEntries(items.map((item) => [item.label, item.value]))
  assert.equal(byLabel['报表口径对照'], '可用')
  assert.equal(byLabel['口径差异说明'], '两种口径不能直接对比')
  assert.equal(byLabel['缺经济明细订单数'], '1')
  assert.equal(byLabel['需补齐订单记录'], 'm1')
  assert.equal(byLabel['订单范围'], 'SKU-A / 2026-01-01 ~ 2026-01-31')
  assert.ok(byLabel['费用覆盖范围'].includes('合并费用'))
  const unavailable = buildReportPenetrationItems({ available: false, message: '报表不可用' })
  assert.equal(unavailable[0].value, '不可用（报表不可用）')
})

test('buildFeeDisputeRows 与 buildRefundCostRows 保留待补标记', () => {
  const feeRows = buildFeeDisputeRows({
    items: [
      {
        transactionId: '501',
        orderSn: 'SO-1',
        feeType: '平台费+履约费（合并）',
        date: '2026-01-05',
        amount: '3.08',
        region: '待补',
        productSpec: '待补',
        feeRateVersion: '待补',
        calculatedDifference: '待补',
        attachments: '待补',
        owner: '待补',
        status: '待核对',
        note: '不认定平台多收费'
      }
    ]
  })
  assert.equal(feeRows.length, 1)
  assert.equal(feeRows[0].transactionId, '501')
  assert.equal(feeRows[0].feeRateVersion, '待补')
  assert.equal(feeRows[0].statusLabel, '待核对')

  const refundRows = buildRefundCostRows({
    items: [
      {
        returnNo: 'R-1',
        orderRef: 'SO-1',
        requested: '15.00',
        authorized: '15.00',
        actual: '15.00',
        evidenceStatus: 'matched',
        inspectionRecord: '待补',
        inventoryDisposal: '待补',
        costReversal: '待补证据'
      }
    ]
  })
  assert.equal(refundRows[0].returnNo, 'R-1')
  assert.equal(refundRows[0].costReversal, '待补证据')
  assert.equal(refundRows[0].inspectionRecord, '待补')
  assert.equal(refundRows[0].amount, '—')
})

test('buildSensitivityRows 格式化方向、基准差与责任动作', () => {
  const rows = buildSensitivityRows([
    {
      factor: 'advertising',
      factorLabel: '广告费',
      delta: '50',
      direction: 'increase',
      adjustedProfit: '250',
      profitChange: '-50',
      adjustedRate: '0.2272',
      responsibleAction: '核查广告投放与预算',
      note: ''
    },
    { factor: 'refund', delta: '-20', direction: 'decrease' },
    { factor: 'cost', factorLabel: '商品成本', direction: 'unchanged' }
  ])
  assert.equal(rows[0].directionLabel, '增加')
  assert.equal(rows[0].delta, '50.00')
  assert.equal(rows[0].adjustedProfit, '250.00')
  assert.equal(rows[0].profitChange, '-50.00')
  assert.equal(rows[0].adjustedRate, '0.23')
  assert.equal(rows[0].responsibleAction, '核查广告投放与预算')
  assert.equal(rows[1].factorLabel, 'refund')
  assert.equal(rows[1].directionLabel, '减少')
  assert.equal(rows[1].adjustedProfit, '—')
  assert.equal(rows[1].responsibleAction, '—')
  assert.equal(rows[2].directionLabel, '不变')
  assert.deepEqual(buildSensitivityRows(null), [])
})

test('buildRefreshChangeRows 与 buildRowDiffRows 展示结论变化', async () => {
  const { buildRefreshChangeRows, buildRowDiffRows } = await import(
    '../src/utils/profitRecon.js'
  )
  const comparison = {
    changes: [
      { key: 'contributionProfit', label: '贡献利润', previous: '7.48', current: '9.48', delta: '2.00' },
      { key: 'netSales', label: '净销售', previous: null, current: '20.56', delta: null }
    ],
    rowsAdded: [{ orderSn: 'SO-3', status: 'unmatched_expected', expected: '30.00', actual: null, difference: null }],
    rowsRemoved: [{ orderSn: 'SO-2', status: 'matched', expected: '10.00', actual: '10.00', difference: '0.00' }],
    rowsChanged: [
      {
        orderSn: 'SO-1',
        previousStatus: 'difference',
        currentStatus: 'matched',
        previousDifference: '0.06',
        currentDifference: '0.00'
      }
    ]
  }
  const changeRows = buildRefreshChangeRows(comparison)
  assert.equal(changeRows.length, 2)
  assert.equal(changeRows[0].label, '贡献利润')
  assert.equal(changeRows[0].previous, '7.48')
  assert.equal(changeRows[0].delta, '2.00')
  assert.equal(changeRows[1].previous, '—')
  assert.equal(changeRows[1].delta, '—')
  const diffRows = buildRowDiffRows(comparison)
  assert.deepEqual(diffRows.map((row) => row.type), ['新增', '移除', '变更'])
  assert.ok(diffRows[0].detail.includes('有预期无应收'))
  assert.ok(diffRows[2].detail.includes('差异→已对平'))
  assert.deepEqual(buildRefreshChangeRows(null), [])
  assert.deepEqual(buildRowDiffRows({}), [])
})

test('buildAssumptionRows 与 buildModelBoundaryItems 格式化假设与边界', async () => {
  const { buildAssumptionRows, buildModelBoundaryItems } = await import(
    '../src/utils/profitRecon.js'
  )
  const rows = buildAssumptionRows([
    {
      assumptionKey: 'reconciliation|difference|SO-1|USD|2026-01-01|2026-01-31|501|9001',
      sourceType: 'reconciliation',
      status: 'pending_confirmation',
      hypothesis: '订单毛额与应收金额存在差异，原因待核实',
      nextEvidence: '核对应收明细',
      evidenceComplete: false,
      orderSn: 'SO-1',
      expected: '20.56',
      actual: '20.50',
      difference: '0.06'
    },
    {
      assumptionKey: 'profit_bridge|missing_fx|501',
      sourceType: 'profit_bridge',
      status: 'confirmed',
      hypothesis: '缺少有效单据汇率',
      nextEvidence: '补齐单据历史汇率',
      evidenceComplete: false,
      confirmedCause: null
    },
    {
      assumptionKey: 'profit_bridge|missing_cogs|502',
      sourceType: 'profit_bridge',
      status: 'confirmed_fact',
      hypothesis: '缺少商品成本',
      nextEvidence: '补齐成本',
      evidenceComplete: true,
      confirmedCause: '已由财务核实'
    }
  ])
  assert.equal(rows[0].sourceLabel, '对账差异')
  assert.equal(rows[0].statusLabel, '待确认')
  assert.equal(rows[0].statusTag, 'warning')
  assert.equal(rows[0].confirmable, true)
  assert.equal(rows[0].evidenceCompleteLabel, '否')
  assert.equal(rows[1].sourceLabel, '利润桥问题')
  assert.equal(rows[1].statusLabel, '已确认')
  assert.equal(rows[1].confirmable, false)
  assert.equal(rows[2].statusLabel, '已证实事实')
  assert.equal(rows[2].statusTag, 'success')
  assert.equal(rows[2].evidenceCompleteLabel, '是')
  assert.equal(rows[2].confirmedCause, '已由财务核实')

  const items = buildModelBoundaryItems({
    readOnly: true,
    canInitiateDispute: false,
    canModifyLedger: false,
    canModifyRefund: false,
    statement: '只读分析边界'
  })
  const byLabel = Object.fromEntries(items.map((item) => [item.label, item.value]))
  assert.equal(byLabel['只读分析'], '是')
  assert.equal(byLabel['发起争议'], '禁止')
  assert.equal(byLabel['修改账务'], '禁止')
  assert.equal(byLabel['改变退款'], '禁止')
  assert.equal(byLabel['边界声明'], '只读分析边界')
})

test('buildVersionChainRows 按版本号排序并标记当前版本', async () => {
  const { buildVersionChainRows } = await import('../src/utils/profitRecon.js')
  const rows = buildVersionChainRows(
    [
      { id: 'v2', versionNo: 2, caliberVersion: 'real-v1', businessDate: '2026-01-31', asOfDate: '2026-01-31', createdBy: 'finance', createdAt: '2026-02-01' },
      { id: 'v1', versionNo: 1, caliberVersion: 'real-v1', businessDate: '2026-01-31', asOfDate: '2026-01-31', createdBy: 'finance', createdAt: '2026-01-31' }
    ],
    'v2'
  )
  assert.deepEqual(rows.map((row) => row.versionLabel), ['v1', 'v2'])
  assert.equal(rows[0].current, false)
  assert.equal(rows[1].current, true)
  assert.deepEqual(buildVersionChainRows(null, 'x'), [])
})


test('profitRecon 计算数值展示统一保留 2 位小数', async () => {
  const {
    buildBridgeMetrics,
    buildDeductionRows,
    buildReconRows,
    buildSensitivityBaselineItems
  } = await import('../src/utils/profitRecon.js')
  const metrics = Object.fromEntries(
    buildBridgeMetrics({
      orderAmount: '273.64',
      netSales: '273.640000000001',
      contributionProfit: '175.1299546122839619',
      contributionRate: '0.6400012959080631347714613094',
      settlement: '10.005'
    }).map((item) => [item.key, item.value])
  )
  assert.equal(metrics.orderAmount, '273.64')
  assert.equal(metrics.netSales, '273.64')
  assert.equal(metrics.contributionProfit, '175.13')
  assert.equal(metrics.contributionRate, '0.64')
  assert.equal(metrics.settlement, '10.01')

  assert.equal(buildDeductionRows([{ amount: '3.085' }])[0].amount, '3.09')
  assert.equal(buildDeductionRows([{ amount: null }])[0].amount, '—')
  const recon = buildReconRows([
    { expected: '30.005', actual: '20', difference: '10.005' }
  ])[0]
  assert.equal(recon.expected, '30.01')
  assert.equal(recon.actual, '20.00')
  assert.equal(recon.difference, '10.01')

  assert.deepEqual(
    buildSensitivityBaselineItems({
      orderAmount: '273.64',
      netSales: '273.64',
      contributionProfit: '175.1299546122839619',
      contributionRate: '0.6400012959080631347714613094'
    }).map((item) => [item.label, item.value]),
    [
      ['基准订单额', '273.64'],
      ['基准净销售', '273.64'],
      ['基准贡献利润', '175.13'],
      ['基准贡献率', '0.64']
    ]
  )
})

test('对账差异表不设默认排序，行序保持服务端多键排序结果（B2）', async () => {
  const { readFileSync } = await import('node:fs')
  // 页面不得对差异表配置默认排序（会覆盖服务端 FR-050 多键排序）
  const source = readFileSync(
    new URL('../src/views/profit-recon/ReconciliationResult.vue', import.meta.url),
    'utf8'
  )
  assert.equal(source.includes('default-sort'), false)
  // 差额列仍保留手动排序入口（用户显式点击属自主行为）
  assert.match(source, /prop="difference"[^>]*sortable/)

  // 纯函数层保序：即使差额乱序或为 null，行序 = API 返回顺序
  const { buildReconRows } = await import('../src/utils/profitRecon.js')
  const rows = buildReconRows([
    { key: { orderSn: 'SO-1' }, difference: '1.00' },
    { key: { orderSn: 'SO-2' }, difference: '500.00' },
    { key: { orderSn: 'SO-3' }, difference: null },
    { key: { orderSn: 'SO-4' }, difference: '20.00' }
  ])
  assert.deepEqual(
    rows.map((row) => row.orderSn),
    ['SO-1', 'SO-2', 'SO-3', 'SO-4']
  )
})

test('G5：对账行透传应收证据状态并在差异表展示「证据状态」列', async () => {
  const { buildReconRows } = await import('../src/utils/profitRecon.js')
  const rows = buildReconRows([
    {
      key: { orderSn: 'SO-1' },
      status: 'matched',
      evidenceStatus: 'mismatch',
      hypothesis: '应收证据状态 mismatch，待核实',
      confirmedCause: '订单毛额与应收金额一致（仅口径匹配）；应收证据状态 mismatch，待核实'
    },
    { key: { orderSn: 'SO-2' }, status: 'difference' }
  ])
  assert.equal(rows[0].evidenceStatus, 'mismatch')
  assert.equal(rows[1].evidenceStatus, '—')

  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/profit-recon/ReconciliationResult.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /prop="evidenceStatus"[^>]*label="证据状态"/)
})

test('第198轮：未来生效汇率配置参考视图（缺失/降级不渲染，仅参考不改历史订单）', async () => {
  const { buildFxSettingsView } = await import('../src/utils/profitRecon.js')
  const view = buildFxSettingsView({
    fxSettings: {
      available: true,
      note: '未来生效汇率配置仅作参考，不改变历史订单核算',
      items: [
        {
          baseCurrency: 'USD',
          quoteCurrency: 'CNY',
          rate: '7.35',
          effectiveDate: '2026-02-01',
          version: 'v2',
          reason: 'future configuration'
        }
      ]
    }
  })
  assert.equal(view.available, true)
  assert.match(view.note, /不改变历史订单/)
  assert.equal(view.rows.length, 1)
  assert.equal(view.rows[0].baseCurrency, 'USD')
  assert.equal(view.rows[0].quoteCurrency, 'CNY')
  assert.equal(view.rows[0].rate, '7.35')
  assert.equal(view.rows[0].effectiveDate, '2026-02-01')
  assert.equal(view.rows[0].version, 'v2')
  assert.equal(view.rows[0].reason, 'future configuration')

  const degraded = buildFxSettingsView({
    fxSettings: { available: false, items: [], note: 'x', message: '未来生效汇率配置不可用，已降级' }
  })
  assert.equal(degraded.available, false)
  assert.equal(degraded.rows.length, 0)
  assert.equal(buildFxSettingsView({}), null)
  assert.equal(buildFxSettingsView(null), null)

  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/profit-recon/ProfitBridgeResult.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /buildFxSettingsView/)
  assert.match(source, /未来生效汇率配置（参考）/)
  assert.match(source, /fxSettingsView\.available/)
})

test('第199轮用途2：buildInvoiceEvidenceView 展示有发票/待补/降级/旧快照容忍', async () => {
  const { buildInvoiceEvidenceView } = await import('../src/utils/profitRecon.js')
  const view = buildInvoiceEvidenceView({
    invoiceEvidence: {
      available: true,
      message: '',
      note: '采购发票仅作成本佐证（对照展示），不认定差异原因，不改任何金额',
      droppedInvoiceCount: 2,
      rows: [
        {
          sku: 'SKU-A',
          invoiceAmountTotal: [
            { currency: 'CNY', amount: '150.50' },
            { currency: 'USD', amount: '12.00' }
          ],
          orderCostTotal: { currency: 'CNY', amount: '70.00' },
          status: 'invoiced'
        },
        {
          sku: 'SKU-B',
          invoiceAmountTotal: [],
          orderCostTotal: null,
          status: 'pending_invoice'
        }
      ]
    }
  })
  assert.equal(view.droppedInvoiceCount, 2)
  assert.match(view.note, /不认定差异原因/)
  assert.equal(view.rows.length, 2)
  assert.equal(view.rows[0].sku, 'SKU-A')
  assert.equal(view.rows[0].invoiceAmounts, '150.50 CNY；12.00 USD')
  assert.equal(view.rows[0].orderCost, '70.00 CNY')
  assert.equal(view.rows[0].statusLabel, '有发票')
  assert.equal(view.rows[0].statusTagType, 'success')
  assert.equal(view.rows[1].status, 'pending_invoice')
  assert.equal(view.rows[1].statusLabel, '待补')
  assert.equal(view.rows[1].statusTagType, 'warning')
  assert.equal(view.rows[1].invoiceAmounts, '—')
  assert.equal(view.rows[1].orderCost, '—')

  // 降级 / 旧快照无键 / 空结果 → 不渲染
  assert.equal(buildInvoiceEvidenceView({ invoiceEvidence: { available: false, message: 'x', rows: [] } }), null)
  assert.equal(buildInvoiceEvidenceView({}), null)
  assert.equal(buildInvoiceEvidenceView(null), null)

  const { readFileSync } = await import('node:fs')
  for (const name of ['ProfitBridgeResult.vue', 'ReconciliationResult.vue']) {
    const source = readFileSync(
      new URL(`../src/views/profit-recon/${name}`, import.meta.url),
      'utf8'
    )
    assert.match(source, /buildInvoiceEvidenceView/)
    assert.match(source, /采购发票佐证/)
    assert.match(source, /invoiceEvidenceView/)
  }
})

test('第201轮O200-2：丢弃计数提示注明过滤口径（含非采购/作废/期间外等）', async () => {
  const { readFileSync } = await import('node:fs')
  for (const name of ['ProfitBridgeResult.vue', 'ReconciliationResult.vue']) {
    const source = readFileSync(
      new URL(`../src/views/profit-recon/${name}`, import.meta.url),
      'utf8'
    )
    assert.match(
      source,
      /本地过滤丢弃 \{\{ invoiceEvidenceView\.droppedInvoiceCount \}\} 张无法归属到当前 SKU 的发票（含非采购\/作废\/期间外等）/
    )
  }
})
