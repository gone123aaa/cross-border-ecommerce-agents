/**
 * 利润与对账 P1 纯函数测试：多 SKU 合计、报表穿透、费用争议证据、
 * 退款成本回转证据与敏感性对比行格式化。
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  buildFeeDisputeRows,
  buildRefundCostRows,
  buildReportPenetrationItems,
  buildSensitivityRows,
  buildSkuRows,
  buildSkuTotalItems
} from '../src/utils/profitRecon.js'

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
      ['合计贡献率', '0.7256']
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
  assert.equal(rows[0].adjustedProfit, '250')
  assert.equal(rows[0].profitChange, '-50')
  assert.equal(rows[0].responsibleAction, '核查广告投放与预算')
  assert.equal(rows[1].factorLabel, 'refund')
  assert.equal(rows[1].directionLabel, '减少')
  assert.equal(rows[1].adjustedProfit, '—')
  assert.equal(rows[1].responsibleAction, '—')
  assert.equal(rows[2].directionLabel, '不变')
  assert.deepEqual(buildSensitivityRows(null), [])
})
