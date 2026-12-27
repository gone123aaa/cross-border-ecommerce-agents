/**
 * 补货决策页展示纯函数：停止条件提示、策略判定摘要与供应商推荐面板。
 * 兼容只读试算预览（扁平字段）与运行/草稿详情（嵌套 supplier 字段），不依赖 Vue / Element Plus。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatInteger,
  formatNumber,
  formatText
} from './format.js'
import {
  APPROVAL_ROUTE_LABELS,
  AUTONOMY_LEVEL_LABELS,
  AUTONOMY_LEVEL_TAG_TYPES,
  POLICY_DECISION_LABELS,
  POLICY_DECISION_TAG_TYPES,
  RISK_LEVEL_LABELS,
  STOP_REASON_LABELS,
  STOP_REASON_TAG_TYPES,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

/**
 * 把天数格式化为「N 天」；非法值回退占位符。
 *
 * @param {unknown} value 天数。
 * @returns {string} 展示文本。
 */
function daysText(value) {
  const display = formatInteger(value)
  return display === EMPTY_TEXT ? EMPTY_TEXT : `${display} 天`
}

/**
 * 根据预览返回的停止条件生成醒目提示所需数据。
 * 无停止条件（空值或非字符串）返回 stopped=false；未知原因保留原值并用 info 标签色。
 *
 * @param {unknown} stopCondition 停止原因枚举值（stopCondition 字段）。
 * @returns {{ stopped: boolean, stopReason: string, label: string, tagType: string }} 停止条件提示数据。
 */
export function buildStopAlert(stopCondition) {
  const raw = typeof stopCondition === 'string' ? stopCondition.trim() : ''
  if (!raw) {
    return { stopped: false, stopReason: '', label: '', tagType: 'info' }
  }
  return {
    stopped: true,
    stopReason: raw,
    label: labelOf(STOP_REASON_LABELS, raw, raw),
    tagType: tagTypeOf(STOP_REASON_TAG_TYPES, raw)
  }
}

/**
 * 提取策略判定、自治档、策略版本与幂等键摘要，供结果区标签展示。
 * 停止预览时策略判定与自治档为空，统一回退占位符与 info 标签色。
 *
 * @param {Record<string, unknown>|null|undefined} data 预览结果对象（camelCase）。
 * @returns {{ policyDecision: string, policyDecisionLabel: string, policyDecisionTagType: string, autonomyLevel: string, autonomyLevelLabel: string, autonomyLevelTagType: string, policyVersion: string, idempotencyKey: string }} 策略摘要。
 */
export function buildPolicySummary(data) {
  const source = data && typeof data === 'object' ? data : {}
  const policyDecision = typeof source.policyDecision === 'string' ? source.policyDecision : ''
  const autonomyLevel = typeof source.autonomyLevel === 'string' ? source.autonomyLevel : ''
  return {
    policyDecision,
    policyDecisionLabel: labelOf(POLICY_DECISION_LABELS, policyDecision, EMPTY_TEXT),
    policyDecisionTagType: tagTypeOf(POLICY_DECISION_TAG_TYPES, policyDecision),
    autonomyLevel,
    autonomyLevelLabel: labelOf(AUTONOMY_LEVEL_LABELS, autonomyLevel, EMPTY_TEXT),
    autonomyLevelTagType: tagTypeOf(AUTONOMY_LEVEL_TAG_TYPES, autonomyLevel),
    policyVersion: formatText(source.policyVersion),
    idempotencyKey: formatText(source.idempotencyKey)
  }
}

/**
 * 整理供应商推荐面板数据：兼容预览扁平字段（recommendedSupplier / supplierReason）
 * 与运行/草稿详情嵌套 supplier 字段（recommended / reason / ranked）。
 * 预览接口不返回 ranked，此时 ranked 为空数组且 hasRanked=false。
 *
 * @param {Record<string, unknown>|null|undefined} data 预览或详情对象。
 * @returns {{ recommended: string, hasRecommended: boolean, reason: string, ranked: Array<Record<string, unknown>>, hasRanked: boolean }} 推荐供应商与候选评分表。
 */
export function buildSupplierPanel(data) {
  const source = data && typeof data === 'object' ? data : {}
  const nested =
    source.supplier && typeof source.supplier === 'object' ? source.supplier : null
  const rawRecommended = nested ? nested.recommended : source.recommendedSupplier
  const recommended = formatText(rawRecommended)
  const rawReason = nested ? nested.reason : source.supplierReason
  const reason = formatText(rawReason)
  const currency =
    typeof source.currency === 'string' && source.currency.trim()
      ? source.currency.trim()
      : typeof source.decision?.currency === 'string' && source.decision.currency.trim()
        ? source.decision.currency.trim()
        : 'CNY'

  const rankedSource = nested && Array.isArray(nested.ranked) ? nested.ranked : []
  const ranked = rankedSource
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const quote = item.quote && typeof item.quote === 'object' ? item.quote : {}
      return {
        supplierId: formatText(item.supplierId),
        isRecommended: Boolean(nested?.recommended) && item.supplierId === nested.recommended,
        unitPrice: formatCurrency(quote.unitPrice, currency),
        leadTimeDays: daysText(quote.leadTimeDays),
        qualityNote: formatText(quote.qualityNote),
        moq: formatInteger(quote.moq),
        priceScore: formatNumber(item.priceScore),
        leadTimeScore: formatNumber(item.leadTimeScore),
        qualityScore: formatNumber(item.qualityScore),
        moqScore: formatNumber(item.moqScore),
        totalScore: formatNumber(item.totalScore)
      }
    })

  return {
    recommended,
    hasRecommended: recommended !== EMPTY_TEXT,
    reason,
    ranked,
    hasRanked: ranked.length > 0
  }
}

/** 补货扫描批次状态中文名。 */
const SCAN_STATUS_LABELS = Object.freeze({
  running: '扫描中',
  completed: '已完成',
  failed: '失败'
})

/**
 * 整理最近成功扫描批次的建议为推荐表格行：格式化决策指标与参考字段。
 *
 * @param {{ items?: Array<object> }|null|undefined} data 待补货 SKU 接口响应。
 * @returns {Array<Record<string, string>>} 推荐行列表；非法项被过滤。
 */
export function buildCandidateRows(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  return items
    .filter(
      (item) =>
        item && typeof item === 'object' && !Array.isArray(item) && formatText(item.sku) !== EMPTY_TEXT
    )
    .map((item) => {
      const currency =
        typeof item.currency === 'string' && item.currency.trim() ? item.currency.trim() : 'CNY'
      return {
        sku: formatText(item.sku),
        suggestedQty: formatInteger(item.suggestedQty),
        dailyAvg: formatNumber(item.dailyAvg),
        netGap: formatInteger(item.netGap),
        cargoValue: formatCurrency(item.cargoValue, currency),
        riskLevel: labelOf(RISK_LEVEL_LABELS, item.riskLevel, EMPTY_TEXT),
        approvalRoute: labelOf(APPROVAL_ROUTE_LABELS, item.approvalRoute, EMPTY_TEXT),
        recommendedSupplier: formatText(item.recommendedSupplier),
        urgency: formatText(item.urgency),
        statusText: formatText(item.statusText),
        suggestedPurchaseDate: formatDate(item.suggestedPurchaseDate)
      }
    })
}

/**
 * 整理补货扫描批次摘要为展示字段；无批次返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} scan 扫描批次摘要。
 * @returns {{ scanId: string, status: string, statusLabel: string, asOf: string, finishedAt: string, scannedCount: number, suggestedCount: number, noReplenishmentCount: number, stoppedCount: number, failedCount: number, errorMessage: string }|null} 摘要。
 */
export function buildScanSummary(scan) {
  if (!scan || typeof scan !== 'object' || Array.isArray(scan)) return null
  const count = (value) => {
    const parsed = Number(value)
    return Number.isFinite(parsed) && parsed >= 0 ? Math.floor(parsed) : 0
  }
  const status = typeof scan.status === 'string' ? scan.status.trim() : ''
  return {
    scanId: formatText(scan.scanId),
    status,
    statusLabel: labelOf(SCAN_STATUS_LABELS, status, EMPTY_TEXT),
    asOf: formatDate(scan.asOf),
    finishedAt: formatDateTime(scan.finishedAt || scan.startedAt),
    scannedCount: count(scan.scannedCount),
    suggestedCount: count(scan.suggestedCount),
    noReplenishmentCount: count(scan.noReplenishmentCount),
    stoppedCount: count(scan.stoppedCount),
    failedCount: count(scan.failedCount),
    errorMessage: formatText(scan.errorMessage, '')
  }
}

/**
 * 确定点击推荐行「填入」时的 SKU 与观察日：观察日取扫描批次观察日，
 * 而不是 ERP 建议补货日期（两者语义不同，填错会导致销量窗口错位）。
 *
 * @param {Record<string, unknown>|null|undefined} row 推荐表格行。
 * @param {{ asOf?: string }|null|undefined} scan 扫描批次摘要。
 * @returns {{ sku: string, asOf: string }} 填入表单的 SKU 与合法观察日（缺失/非法为空串）。
 */
export function resolveCandidateFill(row, scan) {
  const sourceRow = row && typeof row === 'object' ? row : {}
  const sourceScan = scan && typeof scan === 'object' ? scan : {}
  const sku = formatText(sourceRow.sku, '')
  const rawAsOf = typeof sourceScan.asOf === 'string' ? sourceScan.asOf.trim() : ''
  const asOf = /^\d{4}-\d{2}-\d{2}$/.test(rawAsOf) ? rawAsOf : ''
  return { sku, asOf }
}
