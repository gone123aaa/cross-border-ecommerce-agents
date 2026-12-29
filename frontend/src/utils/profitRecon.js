/**
 * 利润与对账纯函数：枚举标签、金额展示、扣费状态与结果摘要格式化。
 * 不依赖 Vue / Element Plus / ECharts，便于用 Node 内置测试运行器直接测试。
 */
import { EMPTY_TEXT, formatDateTime, formatDecimal, formatText } from './format.js'
import { PERMISSIONS, hasPermission } from './permission.js'
import { labelOf, tagTypeOf } from './supplyChain.js'

/** 分析类型中文名映射。 */
export const ANALYSIS_KIND_LABELS = Object.freeze({
  profit_bridge: '利润桥',
  reconciliation: '结算对账',
  sensitivity: '敏感性分析'
})

/** 分析类型标签色。 */
export const ANALYSIS_KIND_TAG_TYPES = Object.freeze({
  profit_bridge: 'primary',
  reconciliation: 'success',
  sensitivity: 'warning'
})

/** 口径版本中文说明（口径 = 本次分析使用的规则/口径标识，由代码常量定义）。 */
export const CALIBER_VERSION_LABELS = Object.freeze({
  'real-v1': '真实数据口径 v1',
  'recon-v1': '对账口径 v1',
  'classroom-v1': '课堂算例口径 v1',
  'sensitivity-v1': '敏感性口径 v1'
})

/**
 * 利润与对账演示案例：真实只读已验证的时间窗口，便于演示时点击填入。
 * SKU 与案例来自 docs/03_profit_recon_erp_mapping.md 及历史真实只读验证记录。
 */
export const PROFIT_DEMO_CASES = Object.freeze([
  Object.freeze({
    key: 'bridge_30d',
    tab: 'bridge',
    label: '30 天利润桥（TEE-RD-XL）',
    sku: 'TEE-RD-XL',
    start: '2025-12-02',
    end: '2025-12-31',
    note: '已验证 136 单'
  }),
  Object.freeze({
    key: 'bridge_7d',
    tab: 'bridge',
    label: '7 天利润桥（TEE-RD-XL）',
    sku: 'TEE-RD-XL',
    start: '2025-12-02',
    end: '2025-12-08',
    note: '已验证 36 单'
  }),
  Object.freeze({
    key: 'invoice_bridge',
    tab: 'bridge',
    label: '发票佐证（TEE-BK-M）',
    sku: 'TEE-BK-M',
    start: '2026-05-01',
    end: '2026-05-02',
    note: '5 单，发票 936 元对照订单成本 273 元'
  }),
  Object.freeze({
    key: 'recon_h1',
    tab: 'reconciliation',
    label: '对账·上半月（TEE-RD-XL）',
    sku: 'TEE-RD-XL',
    start: '2026-01-01',
    end: '2026-01-15',
    note: '已验证 68 单'
  }),
  Object.freeze({
    key: 'recon_h2',
    tab: 'reconciliation',
    label: '对账·下半月（TEE-RD-XL）',
    sku: 'TEE-RD-XL',
    start: '2026-01-16',
    end: '2026-01-31',
    note: '已验证 56 单'
  }),
  Object.freeze({
    key: 'recon_all',
    tab: 'reconciliation',
    label: '对账全类型（演示模拟）',
    sku: 'DEMO-RECON-ALL',
    start: '2026-01-01',
    end: '2026-01-31',
    note: '演示模拟数据源专用：覆盖已对平/差异/未匹配/一单多结算/退款/不完整'
  })
])

/** 敏感性变动方向中文名。 */
export const SENSITIVITY_DIRECTION_LABELS = Object.freeze({
  increase: '增加',
  decrease: '减少',
  unchanged: '不变'
})

/** 扣费范围表状态中文名。 */
export const DEDUCTION_STATUS_LABELS = Object.freeze({
  deducted: '已扣',
  not_deducted: '未扣',
  unknown: '未知'
})

/** 扣费范围表状态标签色。 */
export const DEDUCTION_STATUS_TAG_TYPES = Object.freeze({
  deducted: 'success',
  not_deducted: 'info',
  unknown: 'warning'
})

/** 对账结果类型中文名。 */
export const RECON_STATUS_LABELS = Object.freeze({
  matched: '已对平',
  difference: '差异',
  unmatched_expected: '有预期无应收',
  unmatched_actual: '有应收无预期',
  refund: '退款单',
  row_expansion: '一单多结算',
  incomplete: '数据不完整'
})

/** 对账结果类型标签色。 */
export const RECON_STATUS_TAG_TYPES = Object.freeze({
  matched: 'success',
  difference: 'danger',
  unmatched_expected: 'warning',
  unmatched_actual: 'warning',
  refund: 'info',
  row_expansion: 'danger',
  incomplete: 'info'
})

/** 利润桥扣费表行展示（保留未知项，不伪装为已扣）。 */
export function buildDeductionRows(deductions = []) {
  if (!Array.isArray(deductions)) return []
  return deductions.map((line) => ({
    key: formatText(line.key),
    label: formatText(line.label),
    amount: formatDecimal(line.amount),
    status: line.status,
    statusLabel: labelOf(DEDUCTION_STATUS_LABELS, line.status, EMPTY_TEXT),
    statusTag: tagTypeOf(DEDUCTION_STATUS_TAG_TYPES, line.status, 'info'),
    reason: line.reason || ''
  }))
}

/** 对账差异表行展示（保留未知项，不伪装为已扣）。 */
export function buildReconRows(rows = []) {
  if (!Array.isArray(rows)) return []
  return rows.map((row) => ({
    status: row.status,
    statusLabel: labelOf(RECON_STATUS_LABELS, row.status, EMPTY_TEXT),
    statusTag: tagTypeOf(RECON_STATUS_TAG_TYPES, row.status, 'info'),
    orderSn: row.key?.orderSn ?? EMPTY_TEXT,
    transactionType: row.key?.transactionType ?? EMPTY_TEXT,
    currency: row.key?.currency ?? EMPTY_TEXT,
    period: row.key?.period
      ? `${row.key.period.start ?? ''} ~ ${row.key.period.end ?? ''}`
      : EMPTY_TEXT,
    expected: formatDecimal(row.expected),
    actual: formatDecimal(row.actual),
    difference: formatDecimal(row.difference),
    unit: row.unit ?? EMPTY_TEXT,
    orderIds: (row.orderRecordIds ?? []).join(', ') || EMPTY_TEXT,
    receivableIds: (row.receivableRecordIds ?? []).join(', ') || EMPTY_TEXT,
    feeRateVersion: row.feeRateVersion ?? EMPTY_TEXT,
    hypothesis: row.hypothesis ?? EMPTY_TEXT,
    nextEvidence: row.nextEvidence ?? EMPTY_TEXT,
    evidenceComplete: Boolean(row.evidenceComplete),
    evidenceStatus: row.evidenceStatus ?? EMPTY_TEXT,
    evidenceSource: row.evidenceSource ?? EMPTY_TEXT,
    confirmedCause: row.confirmedCause ?? EMPTY_TEXT,
    resolutionDueOn: row.resolutionDueOn ?? EMPTY_TEXT
  }))
}

/** 利润桥指标卡（订单额、净销售、贡献利润、贡献率、结算）。 */
export function buildBridgeMetrics(result = {}) {
  return [
    { key: 'orderAmount', label: '订单额', value: formatDecimal(result.orderAmount), tagType: 'primary' },
    { key: 'netSales', label: '净销售', value: formatDecimal(result.netSales), tagType: 'success' },
    { key: 'contributionProfit', label: '贡献利润', value: formatDecimal(result.contributionProfit), tagType: 'success' },
    { key: 'contributionRate', label: '贡献率', value: formatDecimal(result.contributionRate), tagType: 'warning' },
    { key: 'settlement', label: '结算', value: formatDecimal(result.settlement), tagType: 'info' }
  ]
}

/** 对账汇总指标卡。 */
export function buildReconMetrics(summary = {}) {
  return [
    { key: 'total', label: '匹配结果总数', value: formatText(summary.total ?? 0), tagType: 'info' },
    { key: 'matched', label: '已对平', value: formatText(summary.matched ?? 0), tagType: 'success' },
    { key: 'difference', label: '差异', value: formatText(summary.difference ?? 0), tagType: 'danger' },
    { key: 'unmatchedExpected', label: '有预期无应收', value: formatText(summary.unmatchedExpected ?? 0), tagType: 'warning' },
    { key: 'unmatchedActual', label: '有应收无预期', value: formatText(summary.unmatchedActual ?? 0), tagType: 'warning' }
  ]
}

/** 分析历史列表行。 */
export function buildAnalysisRows(items = []) {
  if (!Array.isArray(items)) return []
  return items.map((item) => ({
    id: formatText(item.id),
    analysisType: item.analysisType,
    analysisTypeLabel: labelOf(ANALYSIS_KIND_LABELS, item.analysisType, item.analysisType || EMPTY_TEXT),
    caliberVersion: formatText(item.caliberVersion),
    caliberLabel: labelOf(
      CALIBER_VERSION_LABELS,
      item.caliberVersion,
      formatText(item.caliberVersion, EMPTY_TEXT)
    ),
    businessDate: item.businessDate ?? EMPTY_TEXT,
    asOfDate: item.asOfDate ?? EMPTY_TEXT,
    versionNo: item.versionNo ?? 1,
    createdBy: formatText(item.createdBy),
    createdAt: formatDateTime(item.createdAt),
    parentId: item.parentId ?? null
  }))
}

/** 判断当前角色能否运行利润桥或对账分析。 */
export function canRunAnalysis(role) {
  return hasPermission(role, PERMISSIONS.RUN)
}

/** 判断当前角色能否执行财务确认。 */
export function canConfirmAnalysis(role) {
  return hasPermission(role, PERMISSIONS.CONFIRM)
}

/** 判断当前角色能否执行月末回刷。 */
export function canRefreshAnalysis(role) {
  return hasPermission(role, PERMISSIONS.MANAGE_VERSIONS)
}

/** 判断当前角色能否删除分析历史（仅 planner）。 */
export function canDeleteAnalysis(role) {
  return hasPermission(role, PERMISSIONS.DELETE_ANALYSIS)
}

/** FR-046 多 SKU 分行展示（缺项保留不完整标记与问题代码）。 */
export function buildSkuRows(perSku = []) {
  if (!Array.isArray(perSku)) return []
  return perSku.map((row) => {
    const complete = Boolean(row?.complete)
    const issueCodes = Array.isArray(row?.issueCodes) ? row.issueCodes : []
    return {
      sku: formatText(row?.sku),
      orderAmount: formatDecimal(row?.orderAmount),
      netSales: formatDecimal(row?.netSales),
      contributionProfit: formatDecimal(row?.contributionProfit),
      contributionRate: formatDecimal(row?.contributionRate),
      statusLabel: complete ? '完整' : '不完整',
      statusTag: complete ? 'success' : 'warning',
      issueText: issueCodes.join(', ')
    }
  })
}

/** FR-046 多 SKU 合计指标展示。 */
export function buildSkuTotalItems(total = {}) {
  return [
    { key: 'skuCount', label: 'SKU 数量', value: formatText(total.skuCount ?? 0) },
    { key: 'netSales', label: '合计净销售', value: formatDecimal(total.netSales) },
    { key: 'contributionProfit', label: '合计贡献利润', value: formatDecimal(total.contributionProfit) },
    { key: 'contributionRate', label: '合计贡献率', value: formatDecimal(total.contributionRate) }
  ]
}

/** FR-047 报表口径穿透展示项。 */
export function buildReportPenetrationItems(block = {}) {
  const available = Boolean(block.available)
  const message = block.message || EMPTY_TEXT
  const scope = block.requiredOrderScope || {}
  const range =
    scope.start && scope.end ? `${scope.start} ~ ${scope.end}` : EMPTY_TEXT
  const orderScope =
    [Array.isArray(scope.skus) ? scope.skus.join(', ') : '', range]
      .filter((part) => part && part !== EMPTY_TEXT)
      .join(' / ') || EMPTY_TEXT
  const feeCoverage = Array.isArray(block.feeCoverage) ? block.feeCoverage : []
  const coverageText = feeCoverage
    .map(
      (line) =>
        `${formatText(line.label)}:${labelOf(DEDUCTION_STATUS_LABELS, line.status, EMPTY_TEXT)}`
    )
    .join('；')
  const missingIds = Array.isArray(block.missingEconomicsRecordIds)
    ? block.missingEconomicsRecordIds
    : []
  return [
    {
      key: 'available',
      label: '报表口径对照',
      value: available ? '可用' : `不可用（${message}）`
    },
    {
      key: 'caliberDifference',
      label: '口径差异说明',
      value: block.caliberDifference || EMPTY_TEXT
    },
    {
      key: 'missingCount',
      label: '缺经济明细订单数',
      value: formatText(block.missingEconomicsCount ?? 0)
    },
    {
      key: 'missingIds',
      label: '需补齐订单记录',
      value: missingIds.join(', ') || EMPTY_TEXT
    },
    { key: 'orderScope', label: '订单范围', value: orderScope },
    { key: 'feeCoverage', label: '费用覆盖范围', value: coverageText || EMPTY_TEXT }
  ]
}

/** FR-051 费用争议待核对证据清单行。 */
export function buildFeeDisputeRows(block = {}) {
  const items = Array.isArray(block.items) ? block.items : []
  return items.map((row) => ({
    transactionId: row?.transactionId ?? EMPTY_TEXT,
    orderSn: row?.orderSn ?? EMPTY_TEXT,
    feeType: row?.feeType ?? EMPTY_TEXT,
    date: row?.date ?? EMPTY_TEXT,
    amount: formatDecimal(row?.amount),
    region: row?.region ?? EMPTY_TEXT,
    productSpec: row?.productSpec ?? EMPTY_TEXT,
    feeRateVersion: row?.feeRateVersion ?? EMPTY_TEXT,
    calculatedDifference: formatDecimal(row?.calculatedDifference),
    attachments: row?.attachments ?? EMPTY_TEXT,
    owner: row?.owner ?? EMPTY_TEXT,
    status: row?.status ?? EMPTY_TEXT,
    statusLabel: row?.status || '待核对',
    note: row?.note ?? block.disclaimer ?? ''
  }))
}

/** FR-052 退款成本回转证据行（展示 refund_view 与待补证据）。 */
export function buildRefundCostRows(block = {}) {
  const items = Array.isArray(block.items) ? block.items : []
  return items.map((row) => ({
    returnNo: row?.returnNo ?? EMPTY_TEXT,
    orderRef: row?.orderRef ?? EMPTY_TEXT,
    currency: row?.currency ?? EMPTY_TEXT,
    reason: row?.reason ?? EMPTY_TEXT,
    state: row?.state ?? EMPTY_TEXT,
    refundAmount: formatDecimal(row?.refundAmount),
    amount: formatDecimal(row?.refundAmount),
    requested: formatDecimal(row?.requested),
    authorized: formatDecimal(row?.authorized),
    actual: formatDecimal(row?.actual),
    evidenceStatus: row?.evidenceStatus ?? EMPTY_TEXT,
    inspectionRecord: row?.inspectionRecord ?? '待补',
    inventoryDisposal: row?.inventoryDisposal ?? '待补',
    costReversal: row?.costReversal ?? '待补证据',
    note: row?.note ?? block.message ?? ''
  }))
}

/** FR-053 敏感性对比行展示。 */
export function buildSensitivityRows(rows = []) {
  if (!Array.isArray(rows)) return []
  return rows.map((row) => ({
    factor: row?.factor ?? EMPTY_TEXT,
    factorLabel: row?.factorLabel ?? row?.factor ?? EMPTY_TEXT,
    delta: formatDecimal(row?.delta),
    direction: row?.direction,
    directionLabel: labelOf(SENSITIVITY_DIRECTION_LABELS, row?.direction, EMPTY_TEXT),
    adjustedProfit: formatDecimal(row?.adjustedProfit),
    profitChange: formatDecimal(row?.profitChange),
    adjustedRate: formatDecimal(row?.adjustedRate),
    responsibleAction: row?.responsibleAction || EMPTY_TEXT,
    note: row?.note || ''
  }))
}

/** FR-053 敏感性基准指标卡（数值保留 2 位小数）。 */
export function buildSensitivityBaselineItems(baseline = {}) {
  return [
    { key: 'orderAmount', label: '基准订单额', value: formatDecimal(baseline?.orderAmount) },
    { key: 'netSales', label: '基准净销售', value: formatDecimal(baseline?.netSales) },
    {
      key: 'contributionProfit',
      label: '基准贡献利润',
      value: formatDecimal(baseline?.contributionProfit)
    },
    {
      key: 'contributionRate',
      label: '基准贡献率',
      value: formatDecimal(baseline?.contributionRate)
    }
  ]
}

/** 待验证假设状态中文名与标签色。 */
export const ASSUMPTION_STATUS_LABELS = Object.freeze({
  pending_confirmation: '待确认',
  confirmed: '已确认',
  confirmed_fact: '已证实事实'
})

export const ASSUMPTION_STATUS_TAG_TYPES = Object.freeze({
  pending_confirmation: 'warning',
  confirmed: 'success',
  confirmed_fact: 'success'
})

/** 假设来源中文名。 */
export const ASSUMPTION_SOURCE_LABELS = Object.freeze({
  reconciliation: '对账差异',
  profit_bridge: '利润桥问题'
})

/** FR-054 回刷指标变化行。 */
export function buildRefreshChangeRows(comparison = {}) {
  const changes = Array.isArray(comparison?.changes) ? comparison.changes : []
  return changes.map((item) => ({
    key: formatText(item?.key),
    label: formatText(item?.label || item?.key),
    previous: formatDecimal(item?.previous),
    current: formatDecimal(item?.current),
    delta: formatDecimal(item?.delta)
  }))
}

/** FR-054 回刷对账行增删改摘要行。 */
export function buildRowDiffRows(comparison = {}) {
  if (!comparison || typeof comparison !== 'object') return []
  const rows = []
  for (const item of comparison.rowsAdded || []) {
    const statusLabel = labelOf(RECON_STATUS_LABELS, item?.status, EMPTY_TEXT)
    rows.push({
      type: '新增',
      orderSn: formatText(item?.orderSn),
      detail: `${statusLabel}，预期 ${formatDecimal(item?.expected)}，实际 ${formatDecimal(item?.actual)}，差额 ${formatDecimal(item?.difference)}`
    })
  }
  for (const item of comparison.rowsRemoved || []) {
    const statusLabel = labelOf(RECON_STATUS_LABELS, item?.status, EMPTY_TEXT)
    rows.push({
      type: '移除',
      orderSn: formatText(item?.orderSn),
      detail: `${statusLabel}，预期 ${formatDecimal(item?.expected)}，实际 ${formatDecimal(item?.actual)}，差额 ${formatDecimal(item?.difference)}`
    })
  }
  for (const item of comparison.rowsChanged || []) {
    const prevLabel = labelOf(RECON_STATUS_LABELS, item?.previousStatus, EMPTY_TEXT)
    const curLabel = labelOf(RECON_STATUS_LABELS, item?.currentStatus, EMPTY_TEXT)
    rows.push({
      type: '变更',
      orderSn: formatText(item?.orderSn),
      detail: `${prevLabel}→${curLabel}，差额 ${formatDecimal(item?.previousDifference)} → ${formatDecimal(item?.currentDifference)}`
    })
  }
  return rows
}

/** FR-056 待验证假设与补证据清单展示行。 */
export function buildAssumptionRows(assumptions = []) {
  if (!Array.isArray(assumptions)) return []
  return assumptions.map((row) => {
    const status = row?.status
    return {
      assumptionKey: formatText(row?.assumptionKey),
      sourceType: row?.sourceType,
      sourceLabel: labelOf(ASSUMPTION_SOURCE_LABELS, row?.sourceType, formatText(row?.sourceType)),
      status,
      statusLabel: labelOf(ASSUMPTION_STATUS_LABELS, status, formatText(status)),
      statusTag: tagTypeOf(ASSUMPTION_STATUS_TAG_TYPES, status, 'info'),
      confirmable: status === 'pending_confirmation',
      hypothesis: row?.hypothesis || EMPTY_TEXT,
      nextEvidence: row?.nextEvidence || EMPTY_TEXT,
      evidenceComplete: Boolean(row?.evidenceComplete),
      evidenceCompleteLabel: row?.evidenceComplete ? '是' : '否',
      confirmedCause: row?.confirmedCause || EMPTY_TEXT,
      orderSn: row?.orderSn ?? EMPTY_TEXT,
      expected: formatDecimal(row?.expected),
      actual: formatDecimal(row?.actual),
      difference: formatDecimal(row?.difference)
    }
  })
}

/** FR-056 模型边界声明展示项。 */
export function buildModelBoundaryItems(boundary = {}) {
  const allow = (value) => (value ? '允许' : '禁止')
  return [
    { key: 'readOnly', label: '只读分析', value: boundary?.readOnly ? '是' : '否' },
    { key: 'canInitiateDispute', label: '发起争议', value: allow(boundary?.canInitiateDispute) },
    { key: 'canModifyLedger', label: '修改账务', value: allow(boundary?.canModifyLedger) },
    { key: 'canModifyRefund', label: '改变退款', value: allow(boundary?.canModifyRefund) },
    { key: 'statement', label: '边界声明', value: boundary?.statement || EMPTY_TEXT }
  ]
}

/** FR-054 口径版本链展示行（按版本号升序并标记当前版本）。 */
export function buildVersionChainRows(records = [], currentId = '') {
  if (!Array.isArray(records)) return []
  return [...records]
    .sort((a, b) => (Number(a?.versionNo) || 0) - (Number(b?.versionNo) || 0))
    .map((row) => ({
      id: formatText(row?.id),
      versionNo: row?.versionNo ?? 0,
      versionLabel: `v${row?.versionNo ?? EMPTY_TEXT}`,
      caliberVersion: formatText(row?.caliberVersion),
      businessDate: row?.businessDate ?? EMPTY_TEXT,
      asOfDate: row?.asOfDate ?? EMPTY_TEXT,
      createdBy: formatText(row?.createdBy),
      createdAt: row?.createdAt ?? EMPTY_TEXT,
      current: String(row?.id) === String(currentId)
    }))
}

/**
 * 第 198 轮 G9 用途 1：未来生效汇率配置参考视图（仅参考，不改变历史订单核算）。
 *
 * @param {Record<string, unknown>|null|undefined} result 利润桥结果。
 * @returns {{ available: boolean, rows: Array<Record<string, string>>, note: string, message: string }|null} 展示视图；缺失返回 null。
 */
export function buildFxSettingsView(result) {
  const settings = result && typeof result === 'object' ? result.fxSettings : null
  if (!settings || typeof settings !== 'object' || Array.isArray(settings)) return null
  const items = Array.isArray(settings.items) ? settings.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object')
    .map((item) => ({
      baseCurrency: item.baseCurrency ?? EMPTY_TEXT,
      quoteCurrency: item.quoteCurrency ?? EMPTY_TEXT,
      rate: formatDecimal(item.rate),
      effectiveDate: item.effectiveDate ?? EMPTY_TEXT,
      version: item.version ?? EMPTY_TEXT,
      reason: item.reason ?? EMPTY_TEXT
    }))
  const note = settings.note ? String(settings.note) : ''
  if (settings.available !== true || !rows.length) {
    return {
      available: false,
      rows: [],
      note,
      message: settings.message ? String(settings.message) : ''
    }
  }
  return { available: true, rows, note, message: '' }
}

/** 第 199 轮 G9 用途 2：采购发票佐证状态中文名。 */
export const INVOICE_EVIDENCE_STATUS_LABELS = Object.freeze({
  invoiced: '有发票',
  pending_invoice: '待补'
})

/** 第 199 轮 G9 用途 2：采购发票佐证状态标签色。 */
export const INVOICE_EVIDENCE_STATUS_TAG_TYPES = Object.freeze({
  invoiced: 'success',
  pending_invoice: 'warning'
})

/**
 * 第 199 轮 G9 用途 2：采购发票佐证展示视图（逐 SKU 对照行，仅佐证不认定差异原因）。
 *
 * 可用且存在对照行时返回视图；降级（available=false）或旧快照无 invoiceEvidence 键返回 null（不渲染）。
 *
 * @param {Record<string, unknown>|null|undefined} result 利润桥或对账结果。
 * @returns {{ rows: Array<Record<string, string>>, note: string, message: string, droppedInvoiceCount: number }|null} 展示视图。
 */
export function buildInvoiceEvidenceView(result) {
  const evidence = result && typeof result === 'object' ? result.invoiceEvidence : null
  if (
    !evidence ||
    typeof evidence !== 'object' ||
    Array.isArray(evidence) ||
    evidence.available !== true
  ) {
    return null
  }
  const rows = (Array.isArray(evidence.rows) ? evidence.rows : [])
    .filter((row) => row && typeof row === 'object')
    .map((row) => {
      const totals = Array.isArray(row.invoiceAmountTotal) ? row.invoiceAmountTotal : []
      const invoiceText = totals
        .filter((item) => item && typeof item === 'object')
        .map((item) => `${formatDecimal(item.amount)} ${item.currency ?? ''}`.trim())
        .filter(Boolean)
        .join('；')
      const cost =
        row.orderCostTotal && typeof row.orderCostTotal === 'object'
          ? `${formatDecimal(row.orderCostTotal.amount)} ${row.orderCostTotal.currency ?? ''}`.trim()
          : ''
      const status = typeof row.status === 'string' ? row.status : ''
      return {
        sku: formatText(row.sku),
        invoiceAmounts: invoiceText || EMPTY_TEXT,
        orderCost: cost || EMPTY_TEXT,
        status,
        statusLabel: INVOICE_EVIDENCE_STATUS_LABELS[status] || formatText(status) || EMPTY_TEXT,
        statusTagType: INVOICE_EVIDENCE_STATUS_TAG_TYPES[status] || 'info'
      }
    })
  if (!rows.length) return null
  return {
    rows,
    note: evidence.note ? String(evidence.note) : '',
    message: evidence.message ? String(evidence.message) : '',
    droppedInvoiceCount: Number(evidence.droppedInvoiceCount) || 0
  }
}
