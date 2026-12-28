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
import { PERMISSIONS, hasPermission } from './permission.js'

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

/** 补货扫描批次状态标签色。 */
const SCAN_STATUS_TAG_TYPES = Object.freeze({
  running: 'warning',
  completed: 'success',
  failed: 'danger'
})

/** 补货扫描触发来源中文名。 */
export const SCAN_TRIGGER_LABELS = Object.freeze({
  manual: '手动',
  script: '脚本',
  schedule: '定时',
  retry: '失败重试'
})

/** 补货扫描明细状态中文名与标签色。 */
export const SCAN_ITEM_STATUS_LABELS = Object.freeze({
  suggested: '建议补货',
  no_replenishment: '无需补货',
  stopped: '已停止',
  failed: '失败'
})

const SCAN_ITEM_STATUS_TAG_TYPES = Object.freeze({
  suggested: 'success',
  no_replenishment: 'info',
  stopped: 'warning',
  failed: 'danger'
})

/** 扫描明细状态筛选选项（空值表示全部）。 */
export const SCAN_ITEM_STATUS_OPTIONS = Object.freeze([
  { value: '', label: '全部状态' },
  { value: 'suggested', label: '建议补货' },
  { value: 'no_replenishment', label: '无需补货' },
  { value: 'stopped', label: '已停止' },
  { value: 'failed', label: '失败' }
])

/** 待补货 SKU 推荐状态筛选选项（仅含可生成决策结果的状态，空值表示全部）。 */
export const CANDIDATE_STATUS_OPTIONS = Object.freeze([
  { value: '', label: '全部状态' },
  { value: 'suggested', label: '建议补货' },
  { value: 'no_replenishment', label: '无需补货' },
  { value: 'stopped', label: '已停止' }
])

/**
 * 整理最近成功扫描批次中有决策结果的明细为推荐表格行：
 * 格式化决策指标、状态与停止/失败原因；非法项被过滤。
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
      const status = typeof item.status === 'string' ? item.status.trim() : ''
      const stopReason = typeof item.stopReason === 'string' ? item.stopReason.trim() : ''
      const errorMessage = formatText(item.errorMessage, '')
      let reasonText = EMPTY_TEXT
      if (errorMessage) reasonText = errorMessage
      else if (stopReason) reasonText = labelOf(STOP_REASON_LABELS, stopReason, stopReason)
      return {
        sku: formatText(item.sku),
        status,
        statusLabel: labelOf(SCAN_ITEM_STATUS_LABELS, status, EMPTY_TEXT),
        statusTagType: tagTypeOf(SCAN_ITEM_STATUS_TAG_TYPES, status),
        stopReason,
        reasonText,
        suggestedQty: formatInteger(item.suggestedQty),
        dailyAvg: formatNumber(item.dailyAvg),
        netGap: formatInteger(item.netGap),
        cargoValue: formatCurrency(item.cargoValue, currency),
        riskLevel: labelOf(RISK_LEVEL_LABELS, item.riskLevel, EMPTY_TEXT),
        approvalRoute:
          item.approvalRoute === 'deny'
            ? '拒绝执行'
            : labelOf(APPROVAL_ROUTE_LABELS, item.approvalRoute, EMPTY_TEXT),
        recommendedSupplier: formatText(item.recommendedSupplier),
        statusText: formatText(item.statusText),
        suggestedPurchaseDate: formatDate(item.suggestedPurchaseDate)
      }
    })
}

/**
 * 为推荐行标注「补货决策是否已生成」：按 SKU + 扫描观察日匹配已有运行记录。
 * 已匹配到的行携带最新运行 ID，供前端区分「已生成 / 未生成」并跳转查看闭环；
 * 已生成行的审批路由改为展示运行的实际路由（策略拒绝且无停止原因时展示拒绝执行），
 * 未生成行保留按当前生效策略重算的路由，避免推荐表与供应链闭环页不一致。
 *
 * @param {Array<Record<string, unknown>>} rows buildCandidateRows 生成的行。
 * @param {{ items?: Array<object> }|null|undefined} runsData 运行记录列表响应（新记录在前）。
 * @param {{ asOf?: string }|null|undefined} scan 扫描批次摘要（含格式化观察日）。
 * @returns {Array<Record<string, unknown>>} 带 decisionGenerated / decisionLabel / decisionTagType / generatedRunId 的行。
 */
export function applyCandidateDecisionState(rows, runsData, scan) {
  const list = Array.isArray(rows) ? rows : []
  const runItems =
    runsData && typeof runsData === 'object' && Array.isArray(runsData.items)
      ? runsData.items
      : []
  const scanAsOf = scan && typeof scan.asOf === 'string' ? scan.asOf.trim() : ''
  const runMap = new Map()
  for (const run of runItems) {
    if (!run || typeof run !== 'object' || Array.isArray(run)) continue
    const sku = formatText(run.sku, '')
    const runId = formatText(run.runId, '')
    if (!sku || !runId) continue
    const key = `${sku}::${formatDate(run.asOf)}`
    if (!runMap.has(key)) {
      const status = typeof run.status === 'string' ? run.status.trim() : ''
      const approvalRoute =
        typeof run.approvalRoute === 'string' ? run.approvalRoute.trim() : ''
      const stopReason = typeof run.stopReason === 'string' ? run.stopReason.trim() : ''
      runMap.set(key, { runId, status, approvalRoute, stopReason })
    }
  }
  return list.map((row) => {
    const hit = scanAsOf ? runMap.get(`${row.sku}::${scanAsOf}`) : null
    let approvalRoute = row.approvalRoute
    if (hit) {
      if (hit.approvalRoute) {
        approvalRoute = labelOf(APPROVAL_ROUTE_LABELS, hit.approvalRoute, approvalRoute)
      } else if (hit.status === 'stopped' && !hit.stopReason) {
        // 策略拒绝的运行无审批路由且无停止原因，展示拒绝执行。
        approvalRoute = labelOf(APPROVAL_ROUTE_LABELS, 'deny', '拒绝执行')
      }
    }
    return {
      ...row,
      approvalRoute,
      decisionGenerated: Boolean(hit),
      decisionLabel: hit ? '已生成' : '未生成',
      decisionTagType: hit ? 'success' : 'info',
      generatedRunId: hit ? hit.runId : '',
      generatedRunStatus: hit ? hit.status : ''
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
  const trigger = typeof scan.trigger === 'string' ? scan.trigger.trim() : ''
  return {
    scanId: formatText(scan.scanId),
    status,
    statusLabel: labelOf(SCAN_STATUS_LABELS, status, EMPTY_TEXT),
    statusTagType: tagTypeOf(SCAN_STATUS_TAG_TYPES, status),
    trigger,
    triggerLabel: labelOf(SCAN_TRIGGER_LABELS, trigger, EMPTY_TEXT),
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

/**
 * 整理扫描批次历史为列表行（过滤非法项）。
 *
 * @param {{ items?: Array<object> }|null|undefined} data 扫描历史分页响应。
 * @returns {Array<object>} 扫描批次摘要行列表。
 */
export function buildScanHistoryRows(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  return items.map((item) => buildScanSummary(item)).filter(Boolean)
}

/**
 * 整理扫描明细为展示行：状态、停止/失败原因与建议指标格式化。
 *
 * @param {{ items?: Array<object> }|null|undefined} data 扫描明细分页响应。
 * @returns {Array<Record<string, string>>} 明细展示行列表；非法项被过滤。
 */
export function buildScanItemRows(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  return items
    .filter(
      (item) =>
        item && typeof item === 'object' && !Array.isArray(item) && formatText(item.sku) !== EMPTY_TEXT
    )
    .map((item) => {
      const status = typeof item.status === 'string' ? item.status.trim() : ''
      const currency =
        typeof item.currency === 'string' && item.currency.trim() ? item.currency.trim() : 'CNY'
      const stopReason = typeof item.stopReason === 'string' ? item.stopReason.trim() : ''
      const errorMessage = formatText(item.errorMessage, '')
      let reasonText = EMPTY_TEXT
      if (errorMessage) reasonText = errorMessage
      else if (stopReason) reasonText = labelOf(STOP_REASON_LABELS, stopReason, stopReason)
      return {
        sku: formatText(item.sku),
        status,
        statusLabel: labelOf(SCAN_ITEM_STATUS_LABELS, status, EMPTY_TEXT),
        statusTagType: tagTypeOf(SCAN_ITEM_STATUS_TAG_TYPES, status),
        suggestedQty: formatInteger(item.suggestedQty),
        dailyAvg: formatNumber(item.dailyAvg),
        netGap: formatInteger(item.netGap),
        cargoValue: formatCurrency(item.cargoValue, currency),
        riskLevel: labelOf(RISK_LEVEL_LABELS, item.riskLevel, EMPTY_TEXT),
        approvalRoute:
          item.approvalRoute === 'deny'
            ? '拒绝执行'
            : labelOf(APPROVAL_ROUTE_LABELS, item.approvalRoute, EMPTY_TEXT),
        recommendedSupplier: formatText(item.recommendedSupplier),
        urgency: formatText(item.urgency),
        statusText: formatText(item.statusText),
        suggestedPurchaseDate: formatDate(item.suggestedPurchaseDate),
        stopReason,
        errorMessage,
        reasonText
      }
    })
}

/**
 * 整理定时扫描配置为展示字段；无配置返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} schedule GET/PUT /replenishment-scan-schedule 响应。
 * @returns {Record<string, unknown>|null} 展示字段（状态、每日时间、观察日、下次执行、最近修改）。
 */
export function buildScanScheduleView(schedule) {
  if (!schedule || typeof schedule !== 'object' || Array.isArray(schedule)) return null
  const enabled = Boolean(schedule.enabled)
  const rawAsOf = typeof schedule.asOf === 'string' ? schedule.asOf.trim() : ''
  const rawNextRunAt = typeof schedule.nextRunAt === 'string' ? schedule.nextRunAt.trim() : ''
  return {
    enabled,
    statusLabel: enabled ? '已启用' : '已暂停',
    statusTagType: enabled ? 'success' : 'info',
    dailyTime: formatText(schedule.dailyTime, '08:00'),
    asOf: rawAsOf,
    asOfLabel: rawAsOf ? formatDate(rawAsOf) : '跟随默认观察日',
    updatedBy: formatText(schedule.updatedBy, 'system'),
    updatedAt: formatDateTime(schedule.updatedAt),
    nextRunAt: rawNextRunAt,
    nextRunAtLabel: rawNextRunAt ? formatDateTime(rawNextRunAt) : EMPTY_TEXT
  }
}

/**
 * 校验定时扫描配置表单并生成 PUT 请求载荷。
 * 规则：dailyTime 必须为 HH:MM（00:00~23:59）；asOf 可空，非空必须为 YYYY-MM-DD。
 *
 * @param {{ enabled?: unknown, dailyTime?: unknown, asOf?: unknown }|null|undefined} form 表单状态。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: { enabled: boolean, dailyTime: string, asOf: string|null } }} 校验结果与载荷。
 */
export function validateScanScheduleForm(form) {
  const source = form && typeof form === 'object' ? form : {}
  const errors = {}
  const dailyTime = typeof source.dailyTime === 'string' ? source.dailyTime.trim() : ''
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(dailyTime)) {
    errors.dailyTime = '执行时间格式为 HH:MM（00:00~23:59）'
  }
  const asOf = typeof source.asOf === 'string' ? source.asOf.trim() : ''
  if (asOf && !/^\d{4}-\d{2}-\d{2}$/.test(asOf)) {
    errors.asOf = '观察日格式为 YYYY-MM-DD'
  }
  return {
    valid: Object.keys(errors).length === 0,
    errors,
    payload: {
      enabled: Boolean(source.enabled),
      dailyTime,
      asOf: asOf || null
    }
  }
}

/**
 * 判断角色是否可修改定时扫描配置（仅 planner）。
 *
 * @param {string} role 当前角色。
 * @returns {boolean} 可修改返回 true。
 */
export function canManageScanSchedule(role) {
  return hasPermission(role, PERMISSIONS.MANAGE_SCAN_SCHEDULE)
}

/**
 * 判断角色是否可重试指定扫描批次的失败项：需 run 权限且该批次存在失败 SKU。
 *
 * @param {string} role 当前角色。
 * @param {{ failedCount?: unknown }|null|undefined} scan 扫描批次摘要。
 * @returns {boolean} 可重试返回 true。
 */
export function canRetryFailedScan(role, scan) {
  if (!scan || typeof scan !== 'object') return false
  const failedCount = Number(scan.failedCount)
  return (
    hasPermission(role, PERMISSIONS.RUN) &&
    Number.isFinite(failedCount) &&
    failedCount > 0
  )
}

/**
 * 判断角色是否可删除扫描批次（仅 planner）。
 *
 * @param {string} role 当前角色。
 * @returns {boolean} 可删除返回 true。
 */
export function canDeleteScan(role) {
  return hasPermission(role, PERMISSIONS.DELETE_SCAN)
}
