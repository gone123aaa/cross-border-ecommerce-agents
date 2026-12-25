/**
 * 供应链控制面板纯函数：动作选项、表单校验、判定结果展示、阈值说明、
 * 三级自治×风险矩阵、路由账本记录格式化与权限判断。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import { formatCurrency, formatDateTime, formatInteger, formatNumber, formatText } from './format.js'
import { PERMISSIONS, hasPermission } from './permission.js'
import {
  AUTONOMY_LEVEL_LABELS,
  POLICY_DECISION_LABELS,
  POLICY_DECISION_TAG_TYPES,
  RISK_LEVEL_TAG_TYPES,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

const EMPTY_TEXT = '—'
const DEFAULT_AUTO_LIMIT = 10000
const DEFAULT_APPROVAL_LIMIT = 500000
const DEFAULT_MODULE = 'supply_chain'
const DEFAULT_AGENT = 'procurement_agent'

/** 控制面板动作类型中文名（与后端 ActionType 枚举一致）。 */
export const CONTROL_PANEL_ACTION_LABELS = Object.freeze({
  read: '只读查询',
  create_purchase_order: '创建采购单',
  submit_purchase_order: '提交采购单',
  place_purchase_order: '下单采购单',
  payment: '付款'
})

/** 控制面板动作下拉选项（固定顺序）。 */
export const CONTROL_PANEL_ACTION_OPTIONS = Object.freeze(
  Object.entries(CONTROL_PANEL_ACTION_LABELS).map(([value, label]) =>
    Object.freeze({ value, label })
  )
)

/** 控制面板风险等级中文名（比全局单字标签更明确）。 */
export const CONTROL_PANEL_RISK_LABELS = Object.freeze({
  low: '低风险',
  medium: '中风险',
  high: '高风险'
})

/** 三级自治×风险矩阵（与后端 _WRITE_AUTONOMY_MATRIX 一致）。 */
export const AUTONOMY_MATRIX = Object.freeze({
  assisted: Object.freeze({ low: 'deny', medium: 'deny', high: 'deny' }),
  semi_auto: Object.freeze({ low: 'approval', medium: 'approval', high: 'multi_approval' }),
  auto: Object.freeze({ low: 'auto', medium: 'approval', high: 'multi_approval' })
})

const AUTONOMY_ORDER = Object.freeze(['assisted', 'semi_auto', 'auto'])
const RISK_ORDER = Object.freeze(['low', 'medium', 'high'])

/**
 * 清洗文本值：仅接受字符串或数字，合并连续空白。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 清洗后的字符串。
 */
function cleanText(value) {
  if (typeof value === 'string') return value.trim().replace(/\s+/g, ' ')
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

/**
 * 校验控制面板路由判定表单并生成 camelCase 请求载荷。
 *
 * @param {Record<string, unknown>|null|undefined} form 表单值。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, unknown> }} 校验结果与载荷。
 */
export function validateControlPanelForm(form) {
  const source = form && typeof form === 'object' && !Array.isArray(form) ? form : {}
  const errors = {}

  const moduleName = cleanText(source.module) || DEFAULT_MODULE
  const action = cleanText(source.action)
  if (!action) {
    errors.action = '请选择动作类型'
  } else if (!Object.prototype.hasOwnProperty.call(CONTROL_PANEL_ACTION_LABELS, action)) {
    errors.action = '动作类型不合法'
  }

  const rawAmount =
    typeof source.amount === 'number'
      ? source.amount
      : typeof source.amount === 'string'
        ? source.amount.trim()
        : ''
  let amount = null
  if (rawAmount === '') {
    errors.amount = '请输入金额'
  } else {
    const parsed = Number(rawAmount)
    if (!Number.isFinite(parsed) || parsed < 0) {
      errors.amount = '金额必须是非负数值'
    } else {
      amount = parsed
    }
  }

  const agent = cleanText(source.agent) || DEFAULT_AGENT
  if (agent.length > 64) errors.agent = 'Agent 长度不能超过 64'
  const target = cleanText(source.target)
  if (target.length > 128) errors.target = '动作对象长度不能超过 128'

  const autonomyLevel = cleanText(source.autonomyLevel)
  if (
    autonomyLevel &&
    !Object.prototype.hasOwnProperty.call(AUTONOMY_LEVEL_LABELS, autonomyLevel)
  ) {
    errors.autonomyLevel = '自治档取值不合法'
  }

  const payload = {
    module: moduleName,
    action,
    amount: amount === null ? 0 : amount,
    agent,
    target
  }
  if (autonomyLevel) payload.autonomyLevel = autonomyLevel
  return { valid: Object.keys(errors).length === 0, errors, payload }
}

/**
 * 构造控制面板判定结果展示项；非法输入返回空数组。
 *
 * @param {Record<string, unknown>|null|undefined} result 路由判定结果。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 展示项。
 */
export function buildControlPanelResultItems(result) {
  if (!result || typeof result !== 'object' || Array.isArray(result)) return []
  const approvers = Array.isArray(result.requiredApprovers)
    ? result.requiredApprovers.filter((item) => typeof item === 'string' && item.trim())
    : []
  return [
    {
      key: 'decision',
      label: '策略判定',
      value: labelOf(POLICY_DECISION_LABELS, result.decision, EMPTY_TEXT),
      tagType: tagTypeOf(POLICY_DECISION_TAG_TYPES, result.decision)
    },
    {
      key: 'riskLevel',
      label: '风险等级',
      value: labelOf(CONTROL_PANEL_RISK_LABELS, result.riskLevel, EMPTY_TEXT),
      tagType: tagTypeOf(RISK_LEVEL_TAG_TYPES, result.riskLevel)
    },
    {
      key: 'approvalRequired',
      label: '是否需要审批',
      value: result.approvalRequired === true ? '需要审批' : '无需审批',
      tagType: result.approvalRequired === true ? 'warning' : 'success'
    },
    {
      key: 'requiredApprovers',
      label: '所需审批人',
      value: approvers.length ? approvers.join('、') : EMPTY_TEXT
    },
    {
      key: 'autonomyLevel',
      label: '本次自治档',
      value: labelOf(AUTONOMY_LEVEL_LABELS, result.autonomyLevel, EMPTY_TEXT),
      tagType: tagTypeOf(
        { assisted: 'info', semi_auto: 'warning', auto: 'success' },
        result.autonomyLevel
      )
    },
    { key: 'policyVersion', label: '策略版本', value: formatText(result.policyVersion) },
    {
      key: 'amount',
      label: '金额',
      value: formatNumber(result.amount, { maximumFractionDigits: 2 })
    },
    { key: 'agent', label: 'Agent', value: formatText(result.agent) },
    { key: 'target', label: '动作对象', value: formatText(result.target) },
    { key: 'ledgerRecordId', label: '账本记录 ID', value: formatInteger(result.ledgerRecordId) }
  ]
}

/**
 * 按策略阈值构造三档风险说明行。
 *
 * @param {{ autoLimit?: unknown, approvalLimit?: unknown }|null|undefined} thresholds 阈值配置。
 * @returns {Array<{ riskLevel: string, label: string, range: string, tagType: string }>} 阈值行。
 */
export function buildRiskThresholdRows(thresholds) {
  const source = thresholds && typeof thresholds === 'object' ? thresholds : {}
  const autoLimit = Number.isFinite(Number(source.autoLimit))
    ? Number(source.autoLimit)
    : DEFAULT_AUTO_LIMIT
  const approvalLimit = Number.isFinite(Number(source.approvalLimit))
    ? Number(source.approvalLimit)
    : DEFAULT_APPROVAL_LIMIT
  const autoText = formatCurrency(autoLimit, 'CNY')
  const approvalText = formatCurrency(approvalLimit, 'CNY')
  return [
    {
      riskLevel: 'low',
      label: CONTROL_PANEL_RISK_LABELS.low,
      range: `0 ≤ 金额 < ${autoText}`,
      tagType: RISK_LEVEL_TAG_TYPES.low
    },
    {
      riskLevel: 'medium',
      label: CONTROL_PANEL_RISK_LABELS.medium,
      range: `${autoText} ≤ 金额 ≤ ${approvalText}`,
      tagType: RISK_LEVEL_TAG_TYPES.medium
    },
    {
      riskLevel: 'high',
      label: CONTROL_PANEL_RISK_LABELS.high,
      range: `金额 > ${approvalText}`,
      tagType: RISK_LEVEL_TAG_TYPES.high
    }
  ]
}

/**
 * 构造三级自治×风险矩阵展示行。
 *
 * @returns {Array<{ autonomyLevel: string, label: string, cells: Array<{ riskLevel: string, riskLabel: string, decision: string, label: string, tagType: string }> }>} 矩阵行。
 */
export function buildAutonomyMatrixRows() {
  return AUTONOMY_ORDER.map((autonomyLevel) => ({
    autonomyLevel,
    label: labelOf(AUTONOMY_LEVEL_LABELS, autonomyLevel, EMPTY_TEXT),
    cells: RISK_ORDER.map((riskLevel) => {
      const decision = AUTONOMY_MATRIX[autonomyLevel][riskLevel]
      return {
        riskLevel,
        riskLabel: CONTROL_PANEL_RISK_LABELS[riskLevel],
        decision,
        label: labelOf(POLICY_DECISION_LABELS, decision, EMPTY_TEXT),
        tagType: tagTypeOf(POLICY_DECISION_TAG_TYPES, decision)
      }
    })
  }))
}

/**
 * 过滤并格式化控制面路由账本记录（仅 objectType=control_plane）。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} items 动作账本记录列表。
 * @returns {Array<Record<string, string>>} 路由记录展示行。
 */
export function buildControlPanelRecordRows(items) {
  if (!Array.isArray(items)) return []
  return items
    .filter(
      (item) =>
        item &&
        typeof item === 'object' &&
        !Array.isArray(item) &&
        item.objectType === 'control_plane'
    )
    .map((item) => {
      const detail =
        item.detail && typeof item.detail === 'object' && !Array.isArray(item.detail)
          ? item.detail
          : {}
      const actionType = typeof item.actionType === 'string' ? item.actionType : ''
      const riskLevel = typeof item.riskLevel === 'string' ? item.riskLevel : ''
      const decision = typeof item.result === 'string' ? item.result : ''
      return {
        recordId: formatInteger(item.recordId),
        createdAt: formatDateTime(item.createdAt),
        actionType,
        actionLabel: labelOf(CONTROL_PANEL_ACTION_LABELS, actionType, EMPTY_TEXT),
        riskLevel,
        riskLabel: labelOf(CONTROL_PANEL_RISK_LABELS, riskLevel, EMPTY_TEXT),
        riskTagType: tagTypeOf(RISK_LEVEL_TAG_TYPES, riskLevel),
        decision,
        decisionLabel: labelOf(POLICY_DECISION_LABELS, decision, EMPTY_TEXT),
        decisionTagType: tagTypeOf(POLICY_DECISION_TAG_TYPES, decision),
        amount: formatNumber(detail.amount, { maximumFractionDigits: 2 }),
        agent: formatText(detail.agent),
        target: formatText(detail.target),
        autonomyLabel: labelOf(AUTONOMY_LEVEL_LABELS, detail.autonomyLevel, EMPTY_TEXT),
        policyVersion: formatText(item.policyVersion),
        objectId: formatText(item.objectId)
      }
    })
}

/**
 * 判断角色是否可以执行控制面路由判定（需 run 权限）。
 *
 * @param {string} role 角色。
 * @returns {boolean} 可判定返回 true。
 */
export function canRouteControlPlane(role) {
  return hasPermission(role, PERMISSIONS.RUN)
}
