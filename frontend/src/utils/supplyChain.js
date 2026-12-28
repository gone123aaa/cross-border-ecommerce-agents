/**
 * 供应链演示页面公共纯函数：枚举中文名与标签色、查询参数构建、决策展示项与操作可见性。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDate,
  formatInteger,
  formatNumber,
  formatText
} from './format.js'
import { PERMISSIONS, hasPermission } from './permission.js'

/** 停止原因中文名。 */
export const STOP_REASON_LABELS = Object.freeze({
  missing_sales: '缺少销量数据',
  negative_inventory: '库存为负',
  invalid_carton: '箱规无效',
  budget_conflict: '预算冲突',
  idempotency_conflict: '幂等键冲突',
  no_compliant_supplier: '无合规供应商'
})

/** 停止原因标签色。 */
export const STOP_REASON_TAG_TYPES = Object.freeze({
  missing_sales: 'warning',
  negative_inventory: 'danger',
  invalid_carton: 'danger',
  budget_conflict: 'warning',
  idempotency_conflict: 'warning',
  no_compliant_supplier: 'danger'
})

/** 审批路由中文名。 */
export const APPROVAL_ROUTE_LABELS = Object.freeze({
  auto: '自动执行',
  approval: '人工审批',
  multi_approval: '多级审批',
  deny: '拒绝执行'
})

/** 审批路由标签色。 */
export const APPROVAL_ROUTE_TAG_TYPES = Object.freeze({
  auto: 'success',
  approval: 'warning',
  multi_approval: 'danger',
  deny: 'danger'
})

/** 风险等级中文名。 */
export const RISK_LEVEL_LABELS = Object.freeze({
  low: '低',
  medium: '中',
  high: '高'
})

/** 风险等级标签色。 */
export const RISK_LEVEL_TAG_TYPES = Object.freeze({
  low: 'success',
  medium: 'warning',
  high: 'danger'
})

/** 补货草稿状态中文名。 */
export const DRAFT_STATUS_LABELS = Object.freeze({
  draft: '草稿',
  po_created: '已生成采购单',
  discarded: '已废弃'
})

/** 补货草稿状态标签色。 */
export const DRAFT_STATUS_TAG_TYPES = Object.freeze({
  draft: 'info',
  po_created: 'success',
  discarded: 'info'
})

/** 审批单状态中文名。 */
export const APPROVAL_STATUS_LABELS = Object.freeze({
  draft: '草稿',
  pending: '待审批',
  approved: '已通过',
  rejected: '已驳回',
  executed: '已执行'
})

/** 审批单状态标签色。 */
export const APPROVAL_STATUS_TAG_TYPES = Object.freeze({
  draft: 'info',
  pending: 'warning',
  approved: 'success',
  rejected: 'danger',
  executed: 'success'
})

/** 采购订单状态中文名。 */
export const PURCHASE_ORDER_STATUS_LABELS = Object.freeze({
  pending_approval: '待审批',
  confirmed: '已确认',
  rejected: '已驳回',
  failed: '执行失败'
})

/** 采购订单状态标签色。 */
export const PURCHASE_ORDER_STATUS_TAG_TYPES = Object.freeze({
  pending_approval: 'warning',
  confirmed: 'success',
  rejected: 'danger',
  failed: 'danger'
})

/** 到货状态中文名。 */
export const ARRIVAL_STATUS_LABELS = Object.freeze({
  scheduled: '在途',
  arrived: '已到货'
})

/** 到货状态标签色。 */
export const ARRIVAL_STATUS_TAG_TYPES = Object.freeze({
  scheduled: 'info',
  arrived: 'success'
})

/** 动作账本动作类型中文名。 */
export const ACTION_TYPE_LABELS = Object.freeze({
  read: '读取决策',
  create_purchase_order: '创建采购单',
  submit_purchase_order: '提交采购单',
  place_purchase_order: '下单',
  payment: '付款'
})

/** 动作账本动作类型标签色。 */
export const ACTION_TYPE_TAG_TYPES = Object.freeze({
  read: 'info',
  create_purchase_order: 'primary',
  submit_purchase_order: 'primary',
  place_purchase_order: 'success',
  payment: 'success'
})

/** 动作账本结果中文名。 */
export const LEDGER_RESULT_LABELS = Object.freeze({
  success: '成功',
  denied: '拒绝',
  approved: '审批通过',
  rejected: '已驳回',
  stopped: '已停止',
  failed: '失败'
})

/** 动作账本结果标签色。 */
export const LEDGER_RESULT_TAG_TYPES = Object.freeze({
  success: 'success',
  denied: 'danger',
  approved: 'success',
  rejected: 'danger',
  stopped: 'warning',
  failed: 'danger'
})

/** 自治档中文名。 */
export const AUTONOMY_LEVEL_LABELS = Object.freeze({
  assisted: '辅助模式',
  semi_auto: '半自动',
  auto: '全自动'
})

/** 自治档标签色。 */
export const AUTONOMY_LEVEL_TAG_TYPES = Object.freeze({
  assisted: 'info',
  semi_auto: 'warning',
  auto: 'success'
})

/** 运行状态中文名。 */
export const RUN_STATUS_LABELS = Object.freeze({
  running: '运行中',
  stopped: '已停止',
  pending_approval: '待审批',
  completed: '已完成',
  failed: '失败'
})

/** 运行状态标签色。 */
export const RUN_STATUS_TAG_TYPES = Object.freeze({
  running: 'primary',
  stopped: 'info',
  pending_approval: 'warning',
  completed: 'success',
  failed: 'danger'
})

/** 策略决策中文名。 */
export const POLICY_DECISION_LABELS = Object.freeze({
  auto: '自动通过',
  approval: '需审批',
  multi_approval: '需多级审批',
  deny: '拒绝'
})

/** 策略决策标签色。 */
export const POLICY_DECISION_TAG_TYPES = Object.freeze({
  auto: 'success',
  approval: 'warning',
  multi_approval: 'danger',
  deny: 'danger'
})

/** 枚举状态标签组注册表：key 供 `StatusTag` 组件与 `resolveStatusTag` 统一取值。 */
export const STATUS_TAG_REGISTRY = Object.freeze({
  stopReason: Object.freeze({ labels: STOP_REASON_LABELS, tagTypes: STOP_REASON_TAG_TYPES }),
  approvalRoute: Object.freeze({
    labels: APPROVAL_ROUTE_LABELS,
    tagTypes: APPROVAL_ROUTE_TAG_TYPES
  }),
  riskLevel: Object.freeze({ labels: RISK_LEVEL_LABELS, tagTypes: RISK_LEVEL_TAG_TYPES }),
  draftStatus: Object.freeze({ labels: DRAFT_STATUS_LABELS, tagTypes: DRAFT_STATUS_TAG_TYPES }),
  approvalStatus: Object.freeze({
    labels: APPROVAL_STATUS_LABELS,
    tagTypes: APPROVAL_STATUS_TAG_TYPES
  }),
  purchaseOrderStatus: Object.freeze({
    labels: PURCHASE_ORDER_STATUS_LABELS,
    tagTypes: PURCHASE_ORDER_STATUS_TAG_TYPES
  }),
  arrivalStatus: Object.freeze({
    labels: ARRIVAL_STATUS_LABELS,
    tagTypes: ARRIVAL_STATUS_TAG_TYPES
  }),
  actionType: Object.freeze({ labels: ACTION_TYPE_LABELS, tagTypes: ACTION_TYPE_TAG_TYPES }),
  ledgerResult: Object.freeze({
    labels: LEDGER_RESULT_LABELS,
    tagTypes: LEDGER_RESULT_TAG_TYPES
  }),
  autonomyLevel: Object.freeze({
    labels: AUTONOMY_LEVEL_LABELS,
    tagTypes: AUTONOMY_LEVEL_TAG_TYPES
  }),
  runStatus: Object.freeze({ labels: RUN_STATUS_LABELS, tagTypes: RUN_STATUS_TAG_TYPES }),
  policyDecision: Object.freeze({
    labels: POLICY_DECISION_LABELS,
    tagTypes: POLICY_DECISION_TAG_TYPES
  })
})

/** 默认页码。 */
export const DEFAULT_PAGE = 1

/** 默认每页条数（与后端分页默认值一致）。 */
export const DEFAULT_PAGE_SIZE = 20

/** 每页条数可选项（后端上限 100）。 */
export const PAGE_SIZE_OPTIONS = Object.freeze([10, 20, 50, 100])

/** 页面操作与所需权限映射。 */
export const ACTION_PERMISSIONS = Object.freeze({
  runDecision: PERMISSIONS.RUN,
  createPurchaseOrder: PERMISSIONS.RUN,
  approve: PERMISSIONS.APPROVE,
  reject: PERMISSIONS.REJECT,
  resumeRun: PERMISSIONS.RESUME,
  rollbackPolicy: PERMISSIONS.ROLLBACK_POLICY
})

/**
 * 按映射取中文名；未知或空值返回兜底文案。
 *
 * @param {Record<string, string>} labels 中文名映射。
 * @param {unknown} value 枚举值。
 * @param {string} [fallback] 兜底文案（默认“未知”）。
 * @returns {string} 中文名或兜底文案。
 */
export function labelOf(labels, value, fallback = '未知') {
  if (value === null || value === undefined || value === '') return fallback
  if (!labels || typeof labels !== 'object') return fallback
  if (!Object.prototype.hasOwnProperty.call(labels, value)) return fallback
  return labels[value]
}

/**
 * 按映射取标签色；未知值返回兜底标签色。
 *
 * @param {Record<string, string>} tagTypes 标签色映射。
 * @param {unknown} value 枚举值。
 * @param {string} [fallback] 兜底标签色（默认“info”）。
 * @returns {string} Element Plus 标签类型。
 */
export function tagTypeOf(tagTypes, value, fallback = 'info') {
  if (value === null || value === undefined || value === '') return fallback
  if (!tagTypes || typeof tagTypes !== 'object') return fallback
  if (!Object.prototype.hasOwnProperty.call(tagTypes, value)) return fallback
  return tagTypes[value]
}

/**
 * 按标签组解析枚举值的中文名与标签色，供 StatusTag 组件统一渲染。
 *
 * @param {string} kind STATUS_TAG_REGISTRY 中的标签组键。
 * @param {unknown} value 枚举值。
 * @param {string} [fallback] 未知或空值时的兜底文案（默认“未知”）。
 * @returns {{ label: string, tagType: string }} 中文名与 Element Plus 标签类型。
 */
export function resolveStatusTag(kind, value, fallback = '未知') {
  const entry = Object.prototype.hasOwnProperty.call(STATUS_TAG_REGISTRY, kind)
    ? STATUS_TAG_REGISTRY[kind]
    : null
  if (!entry) return { label: fallback, tagType: 'info' }
  return {
    label: labelOf(entry.labels, value, fallback),
    tagType: tagTypeOf(entry.tagTypes, value)
  }
}

/**
 * 校验纯日期字符串（YYYY-MM-DD）是否为真实存在的日历日期。
 *
 * @param {string} raw 日期字符串。
 * @returns {boolean} 合法返回 true。
 */
function isValidDateOnly(raw) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw)
  if (!match) return false
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(Date.UTC(year, month - 1, day))
  return (
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day
  )
}

/**
 * 校验运行补货决策表单并生成 camelCase 请求载荷（对应 POST /runs）。
 * 规则：SKU、观察日（YYYY-MM-DD）、幂等键必填；自治档可选且需为合法枚举值。
 *
 * @param {{ sku?: string, asOf?: string, idempotencyKey?: string, autonomyLevel?: string }|null|undefined} form 表单值。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, string> }} 校验结果与规范化载荷。
 */
export function validateRunForm(form) {
  const source = form && typeof form === 'object' ? form : {}
  const sku = cleanQueryValue(source.sku)
  const asOf = cleanQueryValue(source.asOf)
  const idempotencyKey = cleanQueryValue(source.idempotencyKey)
  const autonomyLevel = cleanQueryValue(source.autonomyLevel)
  const errors = {}

  if (!sku) errors.sku = '请输入商品 SKU'
  if (!asOf) {
    errors.asOf = '请选择观察日'
  } else if (!isValidDateOnly(asOf)) {
    errors.asOf = '观察日格式应为 YYYY-MM-DD'
  }
  if (!idempotencyKey) errors.idempotencyKey = '请输入幂等键'
  if (
    autonomyLevel &&
    !Object.prototype.hasOwnProperty.call(AUTONOMY_LEVEL_LABELS, autonomyLevel)
  ) {
    errors.autonomyLevel = '自治档取值不合法'
  }

  const payload = { sku, asOf, idempotencyKey }
  if (autonomyLevel) payload.autonomyLevel = autonomyLevel
  return { valid: Object.keys(errors).length === 0, errors, payload }
}

/**
 * 清洗查询字符串值：仅接受字符串或数字，去除首尾空白，其余返回空字符串。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 清洗后的字符串。
 */
function cleanQueryValue(value) {
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

/**
 * 构建只读决策试算查询参数：前端驼峰映射为后端 snake_case，空值不传。
 *
 * @param {{ sku?: string, asOf?: string, idempotencyKey?: string }} [params] 试算参数。
 * @returns {{ sku?: string, as_of?: string, idempotency_key?: string }} 查询参数对象。
 */
export function buildDemoDecisionQuery(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  const query = {}
  const sku = cleanQueryValue(source.sku)
  if (sku) query.sku = sku
  const asOf = cleanQueryValue(source.asOf)
  if (asOf) query.as_of = asOf
  const idempotencyKey = cleanQueryValue(source.idempotencyKey)
  if (idempotencyKey) query.idempotency_key = idempotencyKey
  return query
}

/** 待补货 SKU 推荐分页默认与最大每页条数（前端默认 10/页，最大 200，避免单页过长）。 */
export const CANDIDATE_PAGE_SIZE = 10
export const CANDIDATE_PAGE_SIZE_MAX = 200

/** 待补货推荐允许的状态过滤值（只返回有决策结果的明细）。 */
const CANDIDATE_STATUSES = Object.freeze([
  'suggested',
  'no_replenishment',
  'stopped',
  'failed'
])

/**
 * 构建待补货 SKU 推荐查询参数：分页 page≥1、pageSize 1~200（默认 10），仅保留合法状态过滤。
 *
 * @param {{ status?: unknown, page?: unknown, pageSize?: unknown }} [params] 查询参数。
 * @returns {{ page: number, pageSize: number, status?: string }} 查询参数对象。
 */
export function buildReplenishmentCandidateQuery(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  const query = {
    page: toPositiveInt(source.page, 1, Number.MAX_SAFE_INTEGER),
    pageSize: toPositiveInt(source.pageSize, CANDIDATE_PAGE_SIZE, CANDIDATE_PAGE_SIZE_MAX)
  }
  const status = cleanQueryValue(source.status)
  if (status && CANDIDATE_STATUSES.includes(status)) query.status = status
  return query
}

/**
 * 校验按扫描快照生成补货决策/运行供应链的表单并生成 camelCase 载荷。
 *
 * @param {{ sku?: unknown, idempotencyKey?: unknown }|null|undefined} form 表单状态。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: { sku: string, idempotencyKey: string } }} 校验结果与载荷。
 */
export function validateScanRunForm(form) {
  const source = form && typeof form === 'object' ? form : {}
  const sku = cleanQueryValue(source.sku)
  const idempotencyKey = cleanQueryValue(source.idempotencyKey)
  const errors = {}
  if (!sku) errors.sku = '请选择商品 SKU'
  if (!idempotencyKey) errors.idempotencyKey = '缺少幂等键'
  return {
    valid: Object.keys(errors).length === 0,
    errors,
    payload: { sku, idempotencyKey }
  }
}

/**
 * 构建手动补货扫描请求体：仅保留非空参数，limit 限制在 1~500，skus 去空去重。
 *
 * @param {{ asOf?: unknown, limit?: unknown, skus?: unknown }} [params] 扫描参数。
 * @returns {{ asOf?: string, limit?: number, skus?: string[] }} 请求体载荷。
 */
export function buildReplenishmentScanPayload(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  const payload = {}
  const asOf = cleanQueryValue(source.asOf)
  if (asOf) payload.asOf = asOf
  if (source.limit !== undefined && source.limit !== null && source.limit !== '') {
    const parsed = Number(source.limit)
    if (Number.isFinite(parsed) && parsed >= 1) {
      payload.limit = Math.min(Math.floor(parsed), 500)
    }
  }
  if (Array.isArray(source.skus)) {
    const skus = []
    for (const raw of source.skus) {
      const sku = cleanQueryValue(raw)
      if (sku && !skus.includes(sku)) skus.push(sku)
    }
    if (skus.length) payload.skus = skus
  }
  return payload
}

/** 扫描明细允许的状态过滤值。 */
const SCAN_ITEM_STATUSES = Object.freeze([
  'suggested',
  'no_replenishment',
  'stopped',
  'failed'
])

/**
 * 构建补货扫描历史列表查询参数：page ≥1、pageSize 1~100（默认 1/10）。
 *
 * @param {{ page?: unknown, pageSize?: unknown }} [params] 分页参数。
 * @returns {{ page: number, pageSize: number }} 查询参数对象。
 */
export function buildReplenishmentScanListQuery(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  return {
    page: toPositiveInt(source.page, 1, Number.MAX_SAFE_INTEGER),
    pageSize: toPositiveInt(source.pageSize, 10, 100)
  }
}

/**
 * 构建补货扫描明细查询参数：page ≥1、pageSize 1~200（默认 1/100），仅保留合法状态过滤。
 *
 * @param {{ page?: unknown, pageSize?: unknown, status?: unknown }} [params] 分页与状态过滤。
 * @returns {{ page: number, pageSize: number, status?: string }} 查询参数对象。
 */
export function buildReplenishmentScanItemsQuery(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  const query = {
    page: toPositiveInt(source.page, 1, Number.MAX_SAFE_INTEGER),
    pageSize: toPositiveInt(source.pageSize, 100, 200)
  }
  const status = cleanQueryValue(source.status)
  if (status && SCAN_ITEM_STATUSES.includes(status)) query.status = status
  return query
}

/**
 * 构建定时扫描配置更新载荷：enabled 布尔化、dailyTime 默认 08:00、asOf 为空时传 null。
 *
 * @param {{ enabled?: unknown, dailyTime?: unknown, asOf?: unknown }} [params] 定时配置表单状态。
 * @returns {{ enabled: boolean, dailyTime: string, asOf: string|null }} 请求体载荷。
 */
export function buildReplenishmentScanSchedulePayload(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  const dailyTime = cleanQueryValue(source.dailyTime) || '08:00'
  const asOf = cleanQueryValue(source.asOf)
  return {
    enabled: Boolean(source.enabled),
    dailyTime,
    asOf: asOf || null
  }
}

/**
 * 把值规范化为正整数；非法或越界时回退默认值，上限 100。
 *
 * @param {unknown} value 原始值。
 * @param {number} fallback 默认值。
 * @param {number} max 上限。
 * @returns {number} 规范化后的正整数。
 */
function toPositiveInt(value, fallback, max) {
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 1) return fallback
  return Math.min(Math.floor(parsed), max)
}

/**
 * 构建通用分页查询参数。
 *
 * @param {{ page?: number|string, pageSize?: number|string }} [params] 分页参数。
 * @returns {{ page: number, pageSize: number }} 规范化后的分页参数。
 */
export function buildPageQuery(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  return {
    page: toPositiveInt(source.page, DEFAULT_PAGE, Number.MAX_SAFE_INTEGER),
    pageSize: toPositiveInt(source.pageSize, DEFAULT_PAGE_SIZE, 100)
  }
}

/**
 * 构建动作账本查询参数：过滤空条件并合并规范分页参数。
 *
 * @param {{ actionType?: string, risk?: string, result?: string, object?: string, from?: string, to?: string, page?: number|string, pageSize?: number|string }} [filters] 过滤与分页条件。
 * @returns {Record<string, string|number>} 可直接传给后端的查询参数对象。
 */
export function buildLedgerQuery(filters = {}) {
  const source = filters && typeof filters === 'object' ? filters : {}
  const query = {}
  for (const key of ['actionType', 'risk', 'result', 'object', 'from', 'to']) {
    const cleaned = cleanQueryValue(source[key])
    if (cleaned) query[key] = cleaned
  }
  return { ...query, ...buildPageQuery(source) }
}

/**
 * 判断角色是否可运行补货决策。
 *
 * @param {string} role 角色。
 * @returns {boolean} 具备 run 权限返回 true。
 */
export function canRunDecision(role) {
  return hasPermission(role, PERMISSIONS.RUN)
}

/**
 * 按动作名判断角色是否具备执行权限。
 *
 * @param {string} role 角色。
 * @param {string} action ACTION_PERMISSIONS 中的动作键。
 * @returns {boolean} 具备权限返回 true；未知动作返回 false。
 */
export function canPerformAction(role, action) {
  if (!Object.prototype.hasOwnProperty.call(ACTION_PERMISSIONS, action)) return false
  return hasPermission(role, ACTION_PERMISSIONS[action])
}

/**
 * 判断是否可把补货草稿转为采购单：需 run 权限、草稿状态为 draft，
 * 且关联决策未被策略拒绝（approvalRoute !== 'deny'）。
 *
 * @param {string} role 角色。
 * @param {{ status?: string, decision?: { approvalRoute?: string }|null }|null|undefined} draft 草稿。
 * @returns {boolean} 可操作返回 true。
 */
export function canCreatePurchaseOrder(role, draft) {
  if (!draft || draft.status !== 'draft' || !canRunDecision(role)) return false
  const route = draft.decision && typeof draft.decision === 'object' ? draft.decision.approvalRoute : ''
  return route !== 'deny'
}

/**
 * 判断是否可对审批单执行通过/驳回：仅 planner 且审批单为 pending。
 *
 * @param {string} role 角色。
 * @param {{ status?: string }|null|undefined} approval 审批单。
 * @param {'approve'|'reject'} decision 审批动作。
 * @returns {boolean} 可操作返回 true。
 */
export function canDecideApproval(role, approval, decision) {
  if (!approval || approval.status !== 'pending') return false
  if (decision === 'approve') return canPerformAction(role, 'approve')
  if (decision === 'reject') return canPerformAction(role, 'reject')
  return false
}

/**
 * 判断是否可续跑运行：需 resume 权限且运行处于 running / pending_approval。
 *
 * @param {string} role 角色。
 * @param {{ status?: string }|null|undefined} run 运行记录。
 * @returns {boolean} 可操作返回 true。
 */
export function canResumeRun(role, run) {
  if (!run) return false
  if (run.status !== 'running' && run.status !== 'pending_approval') return false
  return canPerformAction(role, 'resumeRun')
}

/**
 * 判断是否可回滚到指定策略版本：需 rollback_policy 权限且目标版本非当前生效版本。
 *
 * @param {string} role 角色。
 * @param {{ active?: boolean }|null|undefined} version 策略版本。
 * @returns {boolean} 可操作返回 true。
 */
export function canRollbackPolicyVersion(role, version) {
  if (!version || version.active) return false
  return canPerformAction(role, 'rollbackPolicy')
}

/**
 * 构建决策指标展示项，供预览页、运行详情与草稿详情复用。
 * 每项返回 `{ key, label, value }`，标签类字段附加 `tagType`，建议补货量附加 `highlight`。
 *
 * @param {Record<string, unknown>|null|undefined} decision 决策对象（camelCase）。
 * @returns {Array<{key: string, label: string, value: string, tagType?: string, highlight?: boolean}>} 展示项列表。
 */
export function buildDecisionItems(decision) {
  if (!decision || typeof decision !== 'object') return []
  const currency = decision.currency
  const daysText = (value) => {
    const display = formatInteger(value)
    return display === EMPTY_TEXT ? EMPTY_TEXT : `${display} 天`
  }
  const routeValue = labelOf(APPROVAL_ROUTE_LABELS, decision.approvalRoute, EMPTY_TEXT)
  const riskValue = labelOf(RISK_LEVEL_LABELS, decision.riskLevel, EMPTY_TEXT)
  return [
    { key: 'sku', label: '商品 SKU', value: formatText(decision.sku) },
    { key: 'asOf', label: '观察日', value: formatDate(decision.asOf) },
    { key: 'dailyAvg', label: '日均销量', value: formatNumber(decision.dailyAvg) },
    { key: 'leadTimeDays', label: '采购提前期', value: daysText(decision.leadTimeDays) },
    { key: 'safetyDays', label: '安全库存天数', value: daysText(decision.safetyDays) },
    { key: 'targetArrivalDate', label: '目标到货日期', value: formatDate(decision.targetArrivalDate) },
    { key: 'targetQty', label: '目标库存', value: formatInteger(decision.targetQty) },
    { key: 'onHand', label: '在库库存', value: formatInteger(decision.onHand) },
    { key: 'fba', label: 'FBA 库存', value: formatInteger(decision.fba) },
    { key: 'effectiveInTransit', label: '有效在途', value: formatNumber(decision.effectiveInTransit) },
    { key: 'netGap', label: '净缺口', value: formatInteger(decision.netGap) },
    { key: 'moq', label: '起订量', value: formatInteger(decision.moq) },
    { key: 'cartonQty', label: '箱规', value: formatInteger(decision.cartonQty) },
    {
      key: 'suggestedQty',
      label: '建议补货量',
      value: formatInteger(decision.suggestedQty),
      highlight: true
    },
    { key: 'unitCost', label: '采购单价', value: formatCurrency(decision.unitCost, currency) },
    { key: 'cargoValue', label: '货值', value: formatCurrency(decision.cargoValue, currency) },
    {
      key: 'approvalRoute',
      label: '审批路由',
      value: routeValue,
      tagType: tagTypeOf(APPROVAL_ROUTE_TAG_TYPES, decision.approvalRoute)
    },
    {
      key: 'riskLevel',
      label: '风险等级',
      value: riskValue,
      tagType: tagTypeOf(RISK_LEVEL_TAG_TYPES, decision.riskLevel)
    },
    { key: 'policyVersion', label: '策略版本', value: formatText(decision.policyVersion) }
  ]
}
