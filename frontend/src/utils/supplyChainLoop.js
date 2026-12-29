/**
 * 供应链闭环页展示纯函数：运行表单选项（来自最近成功扫描有决策结果明细）、
 * 四步闭环时间线（补货决策 → 采购计划 → 采购执行 → 到货跟踪）与下一步动作。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import { EMPTY_TEXT, formatDate, formatText } from './format.js'
import { BUSINESS_ROLES, PERMISSIONS, hasPermission } from './permission.js'
import {
  ARRIVAL_STATUS_LABELS,
  APPROVAL_ROUTE_LABELS,
  STOP_REASON_LABELS,
  canResumeRun,
  labelOf
} from './supplyChain.js'
import { applyCandidateDecisionState, buildCandidateRows } from './decision.js'

/** 闭环步骤状态中文名。 */
export const LOOP_STEP_STATUS_LABELS = Object.freeze({
  done: '已完成',
  waiting: '待审批',
  in_progress: '进行中',
  stopped: '已停止',
  failed: '失败',
  skipped: '未进入',
  pending: '待执行'
})

/** 闭环步骤状态标签色。 */
export const LOOP_STEP_STATUS_TAG_TYPES = Object.freeze({
  done: 'success',
  waiting: 'warning',
  in_progress: 'primary',
  stopped: 'danger',
  failed: 'danger',
  skipped: 'info',
  pending: 'info'
})

/**
 * 清洗枚举字符串。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 去空白字符串或空串。
 */
function cleanText(value) {
  return typeof value === 'string' ? value.trim() : ''
}

/**
 * 构造闭环步骤展示项。
 *
 * @param {string} key 步骤键。
 * @param {string} title 步骤标题。
 * @param {string} status 状态枚举。
 * @param {string} detail 步骤说明。
 * @returns {{ key: string, title: string, status: string, statusLabel: string, statusTagType: string, detail: string }} 步骤展示项。
 */
function buildStep(key, title, status, detail) {
  return {
    key,
    title,
    status,
    statusLabel: labelOf(LOOP_STEP_STATUS_LABELS, status, EMPTY_TEXT),
    statusTagType: LOOP_STEP_STATUS_TAG_TYPES[status] || 'info',
    detail: detail || EMPTY_TEXT
  }
}

/**
 * 整理运行供应链表单选项：仅包含最近成功扫描中「建议补货」且尚未生成补货决策/采购订单的 SKU，
 * 观察日取扫描批次。
 *
 * @param {{ scan?: Record<string, unknown>|null, items?: Array<object> }|null|undefined} data 待补货推荐接口响应。
 * @param {{ items?: Array<object> }|null|undefined} [runsData] 运行记录列表（用于排除已生成采购订单的 SKU）。
 * @returns {{ scanId: string, asOf: string, asOfLabel: string, options: Array<{ value: string, label: string, status: string, statusLabel: string }>, available: boolean }} 表单选项。
 */
export function buildLoopFormOptions(data, runsData = null) {
  const source = data && typeof data === 'object' ? data : {}
  const scan = source.scan && typeof source.scan === 'object' ? source.scan : null
  const scanId = scan ? cleanText(scan.scanId) : ''
  const rawAsOf = scan ? cleanText(scan.asOf) : ''
  const asOf = /^\d{4}-\d{2}-\d{2}$/.test(rawAsOf) ? rawAsOf : ''
  const markedRows = applyCandidateDecisionState(
    buildCandidateRows(source),
    runsData,
    { asOf }
  )
  const options = markedRows
    .filter(
      (row) =>
        row.sku !== EMPTY_TEXT &&
        row.status === 'suggested' &&
        !row.decisionGenerated
    )
    .map((row) => ({
      value: row.sku,
      label: row.sku,
      status: row.status,
      statusLabel: row.statusLabel
    }))
  return {
    scanId,
    asOf,
    asOfLabel: asOf ? formatDate(asOf) : EMPTY_TEXT,
    options,
    available: Boolean(scanId) && options.length > 0
  }
}

/**
 * 根据运行详情构建四步闭环时间线。
 *
 * @param {Record<string, unknown>|null|undefined} detail 运行详情（GET /runs/{runId}）。
 * @returns {{ hasDetail: boolean, steps: Array<{ key: string, title: string, status: string, statusLabel: string, statusTagType: string, detail: string }> }} 时间线。
 */
export function buildLoopTimeline(detail) {
  if (!detail || typeof detail !== 'object' || Array.isArray(detail)) {
    return { hasDetail: false, steps: [] }
  }
  const status = cleanText(detail.status)
  const stopReason = cleanText(detail.stopReason)
  const approvalRoute = cleanText(detail.approvalRoute)
  const decision =
    detail.decision && typeof detail.decision === 'object' ? detail.decision : null
  const supplier =
    detail.supplier && typeof detail.supplier === 'object' ? detail.supplier : null
  const checkpoint =
    detail.checkpoint && typeof detail.checkpoint === 'object' ? detail.checkpoint : null
  const payload =
    checkpoint && checkpoint.payload && typeof checkpoint.payload === 'object'
      ? checkpoint.payload
      : {}
  const checkpointStep = cleanText(checkpoint?.step)
  const hasDecision = Boolean(decision)
  const suggestedQtyRaw = Number(decision?.suggestedQty)
  const suggestedQty = Number.isFinite(suggestedQtyRaw) ? suggestedQtyRaw : null
  const noNeed = hasDecision && suggestedQty === 0
  const recommended = cleanText(supplier?.recommended)
  const stopLabel = stopReason ? labelOf(STOP_REASON_LABELS, stopReason, stopReason) : ''

  let decisionStep
  if (hasDecision) {
    decisionStep = buildStep(
      'decision',
      '补货决策',
      'done',
      noNeed ? '无需补货（建议补货量 0）' : `建议补货 ${suggestedQty ?? EMPTY_TEXT} 件`
    )
  } else if (status === 'failed') {
    decisionStep = buildStep('decision', '补货决策', 'failed', stopLabel || '补货决策失败')
  } else if (stopReason) {
    decisionStep = buildStep('decision', '补货决策', 'stopped', stopLabel)
  } else {
    decisionStep = buildStep('decision', '补货决策', 'pending', '等待补货决策')
  }

  let planStep
  if (!hasDecision) {
    planStep = buildStep('plan', '采购计划', 'skipped', '等待补货决策')
  } else if (noNeed) {
    planStep = buildStep('plan', '采购计划', 'skipped', '无需创建采购计划')
  } else if (recommended) {
    planStep = buildStep('plan', '采购计划', 'done', `推荐供应商 ${recommended}`)
  } else if (status === 'stopped') {
    planStep = buildStep(
      'plan',
      '采购计划',
      'stopped',
      `采购计划未生成（${stopLabel || '运行已停止'}）`
    )
  } else {
    planStep = buildStep('plan', '采购计划', 'pending', '等待采购计划')
  }

  const poNo = cleanText(payload.po_no)
  const poId = cleanText(payload.po_id)
  let executeStep
  if (!hasDecision || noNeed) {
    executeStep = buildStep('execute', '采购执行', 'skipped', '无需采购执行')
  } else if (status === 'pending_approval') {
    const routeLabel = approvalRoute
      ? labelOf(APPROVAL_ROUTE_LABELS, approvalRoute, approvalRoute)
      : ''
    executeStep = buildStep(
      'execute',
      '采购执行',
      'waiting',
      routeLabel ? `待审批（${routeLabel}）` : '待审批'
    )
  } else if (status === 'completed') {
    executeStep = buildStep(
      'execute',
      '采购执行',
      'done',
      poNo || poId ? `采购单 ${poNo || poId}` : '采购单已确认'
    )
  } else if (status === 'running') {
    executeStep = buildStep('execute', '采购执行', 'in_progress', '采购执行中')
  } else if (status === 'failed') {
    executeStep = buildStep('execute', '采购执行', 'failed', '采购执行失败')
  } else if (status === 'stopped') {
    if (recommended || hasDecision) {
      const detailText =
        checkpointStep === 'rejected'
          ? '审批驳回，运行终止'
          : checkpointStep === 'denied'
            ? '策略拒绝，未创建采购单'
            : '采购执行已停止'
      executeStep = buildStep('execute', '采购执行', 'stopped', detailText)
    } else {
      executeStep = buildStep('execute', '采购执行', 'skipped', '未进入采购执行')
    }
  } else {
    executeStep = buildStep('execute', '采购执行', 'pending', '等待采购执行')
  }

  const eta = cleanText(payload.eta)
  const arrivalStatus = cleanText(payload.arrival_status)
  let arrivalStep
  if (!hasDecision || noNeed) {
    arrivalStep = buildStep('arrival', '到货跟踪', 'skipped', '无需采购执行')
  } else if (status === 'completed') {
    if (eta || arrivalStatus) {
      const etaLabel = eta ? formatDate(eta) : EMPTY_TEXT
      const arrivalLabel = arrivalStatus
        ? labelOf(ARRIVAL_STATUS_LABELS, arrivalStatus, EMPTY_TEXT)
        : EMPTY_TEXT
      arrivalStep = buildStep(
        'arrival',
        '到货跟踪',
        'done',
        `预计到货 ${etaLabel}（${arrivalLabel}）`
      )
    } else {
      arrivalStep = buildStep('arrival', '到货跟踪', 'pending', '等待到货信息')
    }
  } else if ((status === 'running' || status === 'pending_approval') && recommended) {
    arrivalStep = buildStep('arrival', '到货跟踪', 'pending', '待采购执行完成后生成')
  } else {
    arrivalStep = buildStep('arrival', '到货跟踪', 'skipped', '尚未进入采购执行')
  }

  return {
    hasDetail: true,
    steps: [decisionStep, planStep, executeStep, arrivalStep]
  }
}

/** 闭环运行终态（无需继续执行）。 */
export const LOOP_TERMINAL_STATUSES = Object.freeze(['completed', 'stopped', 'failed'])

/**
 * 判断运行是否已到终态（终态无需继续执行）。
 *
 * @param {{ status?: string }|string|null|undefined} run 运行记录或状态字符串。
 * @returns {boolean} 终态返回 true。
 */
export function isLoopRunTerminal(run) {
  const status = typeof run === 'string' ? run.trim() : cleanText(run?.status)
  return LOOP_TERMINAL_STATUSES.includes(status)
}

/**
 * 从运行详情最新检查点载荷中取待审批审批单 ID；缺失返回空串。
 *
 * @param {Record<string, unknown>|null|undefined} detail 运行详情。
 * @returns {string} 审批单 ID 或空串。
 */
export function resolvePendingApprovalId(detail) {
  if (!detail || typeof detail !== 'object' || Array.isArray(detail)) return ''
  const checkpoint =
    detail.checkpoint && typeof detail.checkpoint === 'object' ? detail.checkpoint : null
  const payload =
    checkpoint && checkpoint.payload && typeof checkpoint.payload === 'object'
      ? checkpoint.payload
      : {}
  return cleanText(payload.approval_id) || cleanText(payload.approvalId)
}

/**
 * 根据运行详情与角色生成闭环下一步操作。
 *
 * 待审批运行：planner 且存在审批单时提供「审批通过并续跑（写 ERP/到货跟踪）」一步执行；
 * 其他可续跑状态提供「续跑运行」；buyer/viewer 提供去审批中心；完成且需要采购时提供查看订单。
 *
 * @param {Record<string, unknown>|null|undefined} detail 运行详情。
 * @param {string} role 当前角色。
 * @returns {Array<{ key: string, label: string, type: string, poId?: string }>} 下一步操作列表。
 */
export function buildLoopNextActions(detail, role) {
  if (!detail || typeof detail !== 'object' || Array.isArray(detail)) return []
  const actions = []
  const status = cleanText(detail.status)
  const approvalId = resolvePendingApprovalId(detail)
  const canApprove = hasPermission(role, PERMISSIONS.APPROVE)
  if (status === 'pending_approval' && canApprove && approvalId) {
    actions.push({
      key: 'approve_and_resume',
      label: '审批通过并续跑（写 ERP/到货跟踪）',
      type: 'primary'
    })
  } else if (canResumeRun(role, detail)) {
    actions.push({
      key: 'resume',
      label: '续跑运行（写 ERP/到货跟踪）',
      type: 'primary'
    })
  }
  if (
    status === 'pending_approval' &&
    BUSINESS_ROLES.includes(role) &&
    hasPermission(role, PERMISSIONS.READ) &&
    !(canApprove && approvalId)
  ) {
    actions.push({ key: 'approvals', label: '去审批中心', type: 'warning' })
  }
  if (status === 'completed') {
    const decision =
      detail.decision && typeof detail.decision === 'object' ? detail.decision : null
    const suggestedQty = Number(decision?.suggestedQty)
    if (Number.isFinite(suggestedQty) && suggestedQty > 0) {
      const checkpoint =
        detail.checkpoint && typeof detail.checkpoint === 'object' ? detail.checkpoint : null
      const payload =
        checkpoint && checkpoint.payload && typeof checkpoint.payload === 'object'
          ? checkpoint.payload
          : {}
      actions.push({
        key: 'orders',
        label: '查看采购订单与到货',
        type: 'success',
        poId: cleanText(payload.po_id)
      })
    }
  }
  return actions
}


/** 运行级解释模式中文标签。 */
export const RUN_EXPLANATION_MODE_LABELS = Object.freeze({
  llm: 'LLM 解释',
  deterministic: '确定性模板'
})

/** LLM 解释降级提示文案。 */
export const RUN_EXPLANATION_DEGRADED_HINT =
  'LLM 解释已降级为确定性解释，数字与结论保持不变。'

/**
 * 判断运行详情是否展示「生成 LLM 解释」入口：
 * 需同时满足后端开关已开启、运行到终态且当前角色具备 run 权限。
 *
 * @param {Record<string, unknown>|null|undefined} detail 运行详情。
 * @param {string} role 当前角色。
 * @returns {boolean} 可展示入口返回 true。
 */
export function canGenerateRunExplanation(detail, role) {
  if (!detail || typeof detail !== 'object' || Array.isArray(detail)) return false
  if (detail.llmExplanationEnabled !== true) return false
  if (!isLoopRunTerminal(detail)) return false
  return BUSINESS_ROLES.includes(role) && hasPermission(role, PERMISSIONS.RUN)
}

/**
 * 判断角色是否可一键重置供应链演示数据。
 *
 * @param {string} role 当前角色。
 * @returns {boolean} 具备 reset_demo_data 权限返回 true（仅 planner）。
 */
export function canResetDemoData(role) {
  return hasPermission(role, PERMISSIONS.RESET_DEMO_DATA)
}

/**
 * 整理演示数据重置结果的成功提示文案。
 *
 * @param {Record<string, unknown>|null|undefined} result 重置接口返回数据。
 * @returns {string} 成功提示文案。
 */
export function buildDemoResetSummary(result) {
  const source = result && typeof result === 'object' ? result : {}
  const cleared = source.cleared && typeof source.cleared === 'object' ? source.cleared : {}
  const labels = [
    ['runs', '运行'],
    ['runCheckpoints', '检查点'],
    ['drafts', '草稿'],
    ['approvals', '审批单'],
    ['purchaseOrders', '采购单'],
    ['actionLedger', '动作账本'],
    ['idempotencyKeys', '幂等键']
  ]
  const parts = labels
    .filter(([key]) => Number(cleared[key]) > 0)
    .map(([key, label]) => `${label} ${Number(cleared[key])}`)
  const base = parts.length ? `已清空 ${parts.join('、')}` : '演示数据已恢复初始状态'
  return source.erpSequenceReset ? `${base}；Fake ERP 序号已复位` : base
}

/**
 * 整理运行级 LLM 解释展示数据（模式标签、守卫与降级提示等）。
 *
 * @param {Record<string, unknown>|null|undefined} explanation 解释对象。
 * @returns {object|null} 展示数据；缺失返回 null。
 */
export function buildRunExplanationView(explanation) {
  if (!explanation || typeof explanation !== 'object' || Array.isArray(explanation)) {
    return null
  }
  const mode = cleanText(explanation.mode)
  const replacedClaims = Array.isArray(explanation.replacedClaims)
    ? explanation.replacedClaims.map((item) => cleanText(item)).filter(Boolean)
    : []
  const guarded = Boolean(explanation.guarded)
  const degraded = Boolean(explanation.degraded)
  return {
    mode,
    modeLabel: RUN_EXPLANATION_MODE_LABELS[mode] || '确定性模板',
    text: formatText(explanation.text),
    guarded,
    guardedLabel: guarded
      ? `已守卫替换无证据表述${replacedClaims.length ? `：${replacedClaims.join('、')}` : ''}`
      : '',
    replacedClaims,
    degraded,
    degradedHint: degraded ? RUN_EXPLANATION_DEGRADED_HINT : '',
    message: formatText(explanation.message, ''),
    model: formatText(explanation.model, ''),
    savedAt: formatText(explanation.savedAt, ''),
    requestedBy: formatText(explanation.requestedBy, '')
  }
}

/**
 * 整理生成 LLM 解释失败时的展示文案（保留后端 409 明确说明并提供兜底）。
 *
 * @param {unknown} error 请求错误对象或文案。
 * @returns {string} 可展示错误文案。
 */
export function buildRunExplanationError(error) {
  if (typeof error === 'string') {
    const text = error.trim()
    return text || '生成 LLM 解释失败，请稍后重试'
  }
  const source = error && typeof error === 'object' ? error : {}
  const message = cleanText(source.message)
  if (message) return message
  const status = Number(
    source.status ?? (source.response && source.response.status) ?? NaN
  )
  if (status === 409) return '当前无法生成 LLM 解释（可能未启用或运行尚未结束）'
  return '生成 LLM 解释失败，请稍后重试'
}
