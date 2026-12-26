/**
 * 平台控制台纯函数：权限判断、模块/动作选项、路由判定表单、结果与矩阵展示、
 * 全局账本查询与行格式化、账号列表与总览汇总。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDateTime,
  formatInteger,
  formatNumber,
  formatText
} from './format.js'
import { ROLE_LABELS } from './permission.js'
import {
  AUTONOMY_LEVEL_LABELS,
  POLICY_DECISION_LABELS,
  POLICY_DECISION_TAG_TYPES,
  RISK_LEVEL_TAG_TYPES,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

const DEFAULT_AGENT = 'platform_console'
const DEFAULT_AUTO_LIMIT = 10000
const DEFAULT_APPROVAL_LIMIT = 500000

/** 平台模块状态中文名。 */
export const PLATFORM_MODULE_STATUS_LABELS = Object.freeze({
  online: '已上线',
  planning: '规划中'
})

/** 平台模块状态标签色。 */
export const PLATFORM_MODULE_STATUS_TAG_TYPES = Object.freeze({
  online: 'success',
  planning: 'info'
})

/** 动作性质中文名。 */
export const PLATFORM_ACTION_KIND_LABELS = Object.freeze({
  read: '只读',
  write: '写操作',
  payment: '付款'
})

/** 风险等级中文名。 */
export const PLATFORM_RISK_LABELS = Object.freeze({
  low: '低风险',
  medium: '中风险',
  high: '高风险'
})

/** 账本来源中文名。 */
export const PLATFORM_LEDGER_SOURCE_LABELS = Object.freeze({
  platform: '平台账本',
  legacy: '供应链历史'
})

/** 自治档标签色。 */
export const AUTONOMY_TAG_TYPES = Object.freeze({
  assisted: 'info',
  semi_auto: 'warning',
  auto: 'success'
})

/** 三级自治×风险矩阵（与后端一致）。 */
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
 * 判断角色能否访问平台控制台（仅 planner）。
 *
 * @param {unknown} role 当前角色。
 * @returns {boolean} 可访问返回 true。
 */
export function canAccessPlatformConsole(role) {
  return role === 'planner'
}

/**
 * 归一化模块列表。
 *
 * @param {unknown} modules 总览返回的模块数组。
 * @returns {Array<Record<string, unknown>>} 模块数组副本。
 */
function normalizeModules(modules) {
  return Array.isArray(modules)
    ? modules.filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    : []
}

/**
 * 构造模块下拉选项（规划中模块禁用）。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} modules 模块列表。
 * @returns {Array<{ value: string, label: string, status: string, statusLabel: string, disabled: boolean }>} 选项。
 */
export function buildModuleOptions(modules) {
  return normalizeModules(modules)
    .filter((item) => typeof item.key === 'string' && item.key.trim())
    .map((item) => ({
      value: item.key,
      label: formatText(item.name, item.key),
      status: typeof item.status === 'string' ? item.status : '',
      statusLabel: labelOf(PLATFORM_MODULE_STATUS_LABELS, item.status, EMPTY_TEXT),
      disabled: item.status === 'planning'
    }))
}

/**
 * 取指定模块的动作下拉选项。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} modules 模块列表。
 * @param {string} moduleKey 模块 key。
 * @returns {Array<{ value: string, label: string, description: string, kind: string, kindLabel: string }>} 动作选项。
 */
export function actionOptionsFor(modules, moduleKey) {
  const module = normalizeModules(modules).find((item) => item.key === moduleKey)
  const actions = Array.isArray(module?.actions) ? module.actions : []
  return actions
    .filter((action) => action && typeof action === 'object' && typeof action.key === 'string')
    .map((action) => ({
      value: action.key,
      label: formatText(action.label, action.key),
      description: formatText(action.description, ''),
      kind: typeof action.kind === 'string' ? action.kind : '',
      kindLabel: labelOf(PLATFORM_ACTION_KIND_LABELS, action.kind, EMPTY_TEXT)
    }))
}

/**
 * 校验平台路由判定表单并生成 camelCase 请求载荷。
 *
 * @param {Record<string, unknown>|null|undefined} form 表单值。
 * @param {Array<Record<string, unknown>>|null|undefined} modules 模块列表（来自总览）。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, unknown> }} 校验结果。
 */
export function validatePlatformRouteForm(form, modules) {
  const source = form && typeof form === 'object' && !Array.isArray(form) ? form : {}
  const errors = {}
  const moduleList = normalizeModules(modules)
  const moduleKey = cleanText(source.module)
  const module = moduleList.find((item) => item.key === moduleKey)
  if (!moduleKey) {
    errors.module = '请选择模块'
  } else if (!module) {
    errors.module = '模块不合法'
  } else if (module.status === 'planning') {
    errors.module = '规划中模块暂无可用动作'
  }

  const actionKey = cleanText(source.action)
  const actions = Array.isArray(module?.actions) ? module.actions : []
  if (!actionKey) {
    errors.action = '请选择动作类型'
  } else if (!actions.some((action) => action?.key === actionKey)) {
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
    module: moduleKey,
    action: actionKey,
    amount: amount === null ? 0 : amount,
    agent,
    target
  }
  if (autonomyLevel) payload.autonomyLevel = autonomyLevel
  return { valid: Object.keys(errors).length === 0, errors, payload }
}

/**
 * 从生效策略生成策略编辑表单初始值。
 *
 * @param {Record<string, unknown>|null|undefined} policy 策略对象（camelCase）。
 * @returns {{ autoLimit: string, approvalLimit: string, autonomyLevel: string }} 表单值。
 */
export function buildPolicyForm(policy) {
  const source = policy && typeof policy === 'object' && !Array.isArray(policy) ? policy : {}
  return {
    autoLimit: source.autoLimit === undefined || source.autoLimit === null ? '10000' : String(source.autoLimit),
    approvalLimit:
      source.approvalLimit === undefined || source.approvalLimit === null
        ? '500000'
        : String(source.approvalLimit),
    autonomyLevel:
      typeof source.autonomyLevel === 'string' && source.autonomyLevel
        ? source.autonomyLevel
        : 'auto'
  }
}

/**
 * 校验策略编辑表单（风险阈值与自治档）并生成 camelCase 载荷。
 *
 * @param {Record<string, unknown>|null|undefined} form 表单值。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, unknown> }} 校验结果。
 */
export function validatePolicyForm(form) {
  const source = form && typeof form === 'object' && !Array.isArray(form) ? form : {}
  const errors = {}
  const parseAmount = (raw) => {
    const text =
      typeof raw === 'number' ? raw : typeof raw === 'string' ? raw.trim() : ''
    if (text === '') return null
    const parsed = Number(text)
    if (!Number.isFinite(parsed) || parsed < 0) return Number.NaN
    return parsed
  }
  const autoLimit = parseAmount(source.autoLimit)
  if (autoLimit === null) {
    errors.autoLimit = '请输入自动执行上限'
  } else if (Number.isNaN(autoLimit)) {
    errors.autoLimit = '自动执行上限必须是非负数值'
  }
  const approvalLimit = parseAmount(source.approvalLimit)
  if (approvalLimit === null) {
    errors.approvalLimit = '请输入多级审批上限'
  } else if (Number.isNaN(approvalLimit)) {
    errors.approvalLimit = '多级审批上限必须是非负数值'
  } else if (autoLimit !== null && !Number.isNaN(autoLimit) && approvalLimit < autoLimit) {
    errors.approvalLimit = '多级审批上限不能小于自动执行上限'
  }
  const autonomyLevel = cleanText(source.autonomyLevel)
  if (!autonomyLevel) {
    errors.autonomyLevel = '请选择默认自治档'
  } else if (!Object.prototype.hasOwnProperty.call(AUTONOMY_LEVEL_LABELS, autonomyLevel)) {
    errors.autonomyLevel = '自治档取值不合法'
  }
  return {
    valid: Object.keys(errors).length === 0,
    errors,
    payload: {
      autoLimit: autoLimit === null || Number.isNaN(autoLimit) ? 0 : autoLimit,
      approvalLimit: approvalLimit === null || Number.isNaN(approvalLimit) ? 0 : approvalLimit,
      autonomyLevel
    }
  }
}

/**
 * 构造路由判定结果展示项。
 *
 * @param {Record<string, unknown>|null|undefined} result 路由判定结果。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 展示项。
 */
export function buildRouteResultItems(result) {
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
      value: labelOf(PLATFORM_RISK_LABELS, result.riskLevel, EMPTY_TEXT),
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
      tagType: tagTypeOf(AUTONOMY_TAG_TYPES, result.autonomyLevel)
    },
    {
      key: 'policyAutonomyLevel',
      label: '策略自治档',
      value: labelOf(AUTONOMY_LEVEL_LABELS, result.policyAutonomyLevel, EMPTY_TEXT)
    },
    {
      key: 'autonomyOverridden',
      label: '是否模拟覆盖',
      value: result.autonomyOverridden === true ? '是（本次模拟）' : '否',
      tagType: result.autonomyOverridden === true ? 'warning' : 'info'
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
 * @param {{ autoLimit?: unknown, approvalLimit?: unknown }|null|undefined} thresholds 阈值。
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
      label: PLATFORM_RISK_LABELS.low,
      range: `0 ≤ 金额 < ${autoText}`,
      tagType: RISK_LEVEL_TAG_TYPES.low
    },
    {
      riskLevel: 'medium',
      label: PLATFORM_RISK_LABELS.medium,
      range: `${autoText} ≤ 金额 ≤ ${approvalText}`,
      tagType: RISK_LEVEL_TAG_TYPES.medium
    },
    {
      riskLevel: 'high',
      label: PLATFORM_RISK_LABELS.high,
      range: `金额 > ${approvalText}`,
      tagType: RISK_LEVEL_TAG_TYPES.high
    }
  ]
}

/**
 * 构造三级自治×风险矩阵展示行。
 *
 * @returns {Array<{ autonomyLevel: string, label: string, cells: Array<Record<string, string>> }>} 矩阵行。
 */
export function buildAutonomyMatrixRows() {
  return AUTONOMY_ORDER.map((autonomyLevel) => ({
    autonomyLevel,
    label: labelOf(AUTONOMY_LEVEL_LABELS, autonomyLevel, EMPTY_TEXT),
    cells: RISK_ORDER.map((riskLevel) => {
      const decision = AUTONOMY_MATRIX[autonomyLevel][riskLevel]
      return {
        riskLevel,
        riskLabel: PLATFORM_RISK_LABELS[riskLevel],
        decision,
        label: labelOf(POLICY_DECISION_LABELS, decision, EMPTY_TEXT),
        tagType: tagTypeOf(POLICY_DECISION_TAG_TYPES, decision)
      }
    })
  }))
}

/**
 * 构造全局账本查询参数：去除空筛选并保留分页。
 *
 * @param {Record<string, unknown>|null|undefined} filters 筛选与分页条件。
 * @returns {Record<string, string|number>} 查询参数。
 */
export function buildLedgerQuery(filters) {
  const source = filters && typeof filters === 'object' && !Array.isArray(filters) ? filters : {}
  const params = {}
  const moduleKey = cleanText(source.module)
  if (moduleKey) params.module = moduleKey
  const actionKey = cleanText(source.action)
  if (actionKey) params.action = actionKey
  const start = cleanText(source.start)
  if (start) params.start = start
  const end = cleanText(source.end)
  if (end) params.end = end
  const page = Number.isInteger(Number(source.page)) && Number(source.page) >= 1 ? Number(source.page) : 1
  const pageSize =
    Number.isInteger(Number(source.pageSize)) && Number(source.pageSize) >= 1
      ? Number(source.pageSize)
      : 20
  params.page = page
  params.pageSize = pageSize
  return params
}

/**
 * 为模块与动作生成中文标签查询函数。
 *
 * @param {unknown} modules 模块列表。
 * @returns {{ moduleLabel: (key: string) => string, actionLabel: (moduleKey: string, actionKey: string) => string }} 查询函数。
 */
function labelLookup(modules) {
  const list = normalizeModules(modules)
  const moduleMap = new Map(list.map((item) => [item.key, item]))
  return {
    moduleLabel(key) {
      const module = moduleMap.get(key)
      return module ? formatText(module.name, key) : formatText(key)
    },
    actionLabel(moduleKey, actionKey) {
      const module = moduleMap.get(moduleKey)
      const actions = Array.isArray(module?.actions) ? module.actions : []
      const action = actions.find((item) => item?.key === actionKey)
      return action ? formatText(action.label, actionKey) : formatText(actionKey)
    }
  }
}

/**
 * 过滤并格式化全局账本记录为展示行。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} items 账本记录列表。
 * @param {unknown} modules 模块列表（用于中文名映射）。
 * @returns {Array<Record<string, string>>} 展示行。
 */
export function buildLedgerRows(items, modules) {
  if (!Array.isArray(items)) return []
  const lookup = labelLookup(modules)
  return items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => {
      const amountNumber = Number(item.amount)
      return {
        recordId: formatInteger(item.recordId),
        objectId: formatText(item.objectId),
        source: typeof item.source === 'string' ? item.source : '',
        sourceLabel: labelOf(PLATFORM_LEDGER_SOURCE_LABELS, item.source, EMPTY_TEXT),
        module: formatText(item.module),
        moduleLabel: lookup.moduleLabel(item.module),
        action: formatText(item.action),
        actionLabel: lookup.actionLabel(item.module, item.action),
        amount: Number.isFinite(amountNumber)
          ? formatCurrency(amountNumber, 'CNY')
          : formatText(item.amount),
        agent: formatText(item.agent),
        target: formatText(item.target),
        decision: typeof item.decision === 'string' ? item.decision : '',
        decisionLabel: labelOf(POLICY_DECISION_LABELS, item.decision, EMPTY_TEXT),
        decisionTagType: tagTypeOf(POLICY_DECISION_TAG_TYPES, item.decision),
        riskLevel: typeof item.riskLevel === 'string' ? item.riskLevel : '',
        riskLabel: labelOf(PLATFORM_RISK_LABELS, item.riskLevel, EMPTY_TEXT),
        riskTagType: tagTypeOf(RISK_LEVEL_TAG_TYPES, item.riskLevel),
        autonomyLabel: labelOf(AUTONOMY_LEVEL_LABELS, item.autonomyLevel, EMPTY_TEXT),
        policyVersion: formatText(item.policyVersion),
        explanation: formatText(item.explanation, ''),
        createdAt: formatDateTime(item.createdAt)
      }
    })
}

/**
 * 格式化账号只读列表行。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} items 账号列表。
 * @returns {Array<{ username: string, role: string, roleLabel: string, displayName: string, createdAt: string }>} 展示行。
 */
export function buildAccountRows(items) {
  if (!Array.isArray(items)) return []
  return items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({
      username: formatText(item.username),
      role: formatText(item.role),
      roleLabel: labelOf(ROLE_LABELS, item.role, EMPTY_TEXT),
      displayName: formatText(item.displayName),
      createdAt: formatDateTime(item.createdAt)
    }))
}

/**
 * 汇总平台总览：模块状态卡、系统开关与账本统计。
 *
 * @param {Record<string, unknown>|null|undefined} overview 总览响应。
 * @returns {{ stats: Array<Record<string, string>>, flags: Array<Record<string, string>>, moduleRows: Array<Record<string, unknown>> }} 汇总结果。
 */
export function buildOverviewSummary(overview) {
  const source = overview && typeof overview === 'object' && !Array.isArray(overview) ? overview : {}
  const statsSource =
    source.ledgerStats && typeof source.ledgerStats === 'object' ? source.ledgerStats : {}
  const flagsSource =
    source.systemFlags && typeof source.systemFlags === 'object' ? source.systemFlags : {}
  const modules = normalizeModules(source.modules)
  return {
    stats: [
      { key: 'total', label: '账本总记录', value: formatInteger(statsSource.total) },
      { key: 'platform', label: '平台账本', value: formatInteger(statsSource.platform) },
      { key: 'legacy', label: '供应链历史', value: formatInteger(statsSource.legacy) }
    ],
    flags: [
      {
        key: 'erpWriteEnabled',
        label: 'ERP 写操作',
        valueLabel: flagsSource.erpWriteEnabled === true ? '已开启' : '已关闭',
        tagType: flagsSource.erpWriteEnabled === true ? 'warning' : 'info'
      },
      {
        key: 'llmConfigured',
        label: 'LLM 解释配置',
        valueLabel: flagsSource.llmConfigured === true ? '已配置' : '未配置',
        tagType: flagsSource.llmConfigured === true ? 'success' : 'info'
      }
    ],
    moduleRows: modules.map((module) => {
      const policy = module.policy && typeof module.policy === 'object' ? module.policy : null
      const actionCount = Array.isArray(module.actions) ? module.actions.length : 0
      return {
        key: module.key,
        name: formatText(module.name, module.key),
        description: formatText(module.description, ''),
        status: typeof module.status === 'string' ? module.status : '',
        statusLabel: labelOf(PLATFORM_MODULE_STATUS_LABELS, module.status, EMPTY_TEXT),
        statusTagType: tagTypeOf(PLATFORM_MODULE_STATUS_TAG_TYPES, module.status),
        policyVersion: policy ? formatText(policy.version) : EMPTY_TEXT,
        autonomyLabel: policy
          ? labelOf(AUTONOMY_LEVEL_LABELS, policy.autonomyLevel, EMPTY_TEXT)
          : EMPTY_TEXT,
        actionCount: formatInteger(actionCount),
        actionSummary:
          actionCount > 0
            ? `${actionCount} 个受控动作`
            : module.status === 'online'
              ? '暂无受控写操作'
              : EMPTY_TEXT
      }
    })
  }
}
