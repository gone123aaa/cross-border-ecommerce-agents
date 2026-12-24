/**
 * 采购订单与动作账本/审计看板页展示纯函数：过滤选项、查询参数、列表行格式化、
 * 订单详情摘要、ERP 阶段回执、账本详情文本化、聚合计数与日期区间校验。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatInteger,
  formatText
} from './format.js'
import {
  ACTION_TYPE_LABELS,
  APPROVAL_ROUTE_LABELS,
  APPROVAL_ROUTE_TAG_TYPES,
  ARRIVAL_STATUS_LABELS,
  ARRIVAL_STATUS_TAG_TYPES,
  LEDGER_RESULT_LABELS,
  LEDGER_RESULT_TAG_TYPES,
  PURCHASE_ORDER_STATUS_LABELS,
  PURCHASE_ORDER_STATUS_TAG_TYPES,
  RISK_LEVEL_LABELS,
  RISK_LEVEL_TAG_TYPES,
  buildPageQuery,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

/** 动作账本动作类型枚举值（与后端 ActionType 一致）。 */
export const ACTION_TYPE_KEYS = Object.freeze([
  'read',
  'create_purchase_order',
  'submit_purchase_order',
  'place_purchase_order',
  'payment'
])

/** 动作账本风险等级枚举值（与后端 RiskLevel 一致）。 */
export const RISK_LEVEL_KEYS = Object.freeze(['low', 'medium', 'high'])

/** 动作账本结果枚举值（与后端动作账本 result 取值一致）。 */
export const LEDGER_RESULT_KEYS = Object.freeze([
  'success',
  'denied',
  'approved',
  'rejected',
  'stopped',
  'failed'
])

/** 动作类型过滤下拉选项：首项为全部动作。 */
export const ACTION_TYPE_OPTIONS = Object.freeze([
  Object.freeze({ value: '', label: '全部动作' }),
  ...ACTION_TYPE_KEYS.map((key) =>
    Object.freeze({ value: key, label: labelOf(ACTION_TYPE_LABELS, key) })
  )
])

/** 风险等级过滤下拉选项：首项为全部风险。 */
export const RISK_LEVEL_OPTIONS = Object.freeze([
  Object.freeze({ value: '', label: '全部风险' }),
  ...RISK_LEVEL_KEYS.map((key) =>
    Object.freeze({ value: key, label: labelOf(RISK_LEVEL_LABELS, key) })
  )
])

/** 账本结果过滤下拉选项：首项为全部结果。 */
export const LEDGER_RESULT_OPTIONS = Object.freeze([
  Object.freeze({ value: '', label: '全部结果' }),
  ...LEDGER_RESULT_KEYS.map((key) =>
    Object.freeze({ value: key, label: labelOf(LEDGER_RESULT_LABELS, key) })
  )
])

/** ERP 阶段键与中文名（固定展示顺序：创建采购单 → 提交采购单 → 下单）。 */
export const RECEIPT_STAGE_LABELS = Object.freeze({
  create: '创建采购单',
  submit: '提交采购单',
  place: '下单'
})

/** ERP 阶段固定展示顺序。 */
export const RECEIPT_STAGE_KEYS = Object.freeze(['create', 'submit', 'place'])

/**
 * 清洗查询字符串值：仅接受字符串或数字，去除首尾空白，其余返回空字符串。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 清洗后的字符串。
 */
function cleanText(value) {
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

/**
 * 取字段的币种代码，空值默认 CNY。
 *
 * @param {unknown} value 原始币种。
 * @returns {string} 规范化币种代码。
 */
function resolveCurrency(value) {
  const raw = typeof value === 'string' ? value.trim() : ''
  return raw || 'CNY'
}

/**
 * 把布尔可撤销标记转为中文展示；非布尔值回退占位符。
 *
 * @param {unknown} value 原始值。
 * @returns {string} “是”“否”或占位符。
 */
function resolveReversible(value) {
  if (value === true) return '是'
  if (value === false) return '否'
  return EMPTY_TEXT
}

/**
 * 取非空枚举原值：字符串去空白，其余返回空字符串。
 *
 * @param {unknown} value 原始枚举值。
 * @returns {string} 枚举原值或空字符串。
 */
function resolveEnum(value) {
  return typeof value === 'string' ? value.trim() : ''
}

/**
 * 构建采购订单列表查询参数：仅保留非空 SKU 并合并规范分页参数。
 *
 * @param {{ sku?: string|number, page?: number|string, pageSize?: number|string }} [filters] 过滤与分页条件。
 * @returns {{ sku?: string, page: number, pageSize: number }} 查询参数对象。
 */
export function buildPurchaseOrderQuery(filters = {}) {
  const source = filters && typeof filters === 'object' ? filters : {}
  const sku = cleanText(source.sku)
  const query = {}
  if (sku) query.sku = sku
  return { ...query, ...buildPageQuery(source) }
}

/**
 * 整理采购订单列表分页结果为表格行；过滤非法项，缺失字段回退占位符。
 * approvalRoute / status / arrivalStatus 保留后端原枚举值，供 StatusTag 映射中文名与标签色。
 *
 * @param {{ items?: Array<object>, total?: unknown }|null|undefined} data 采购订单列表分页响应。
 * @returns {{ rows: Array<object>, total: number }} 表格行与总条数。
 */
export function buildPurchaseOrderList(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => {
      const currency = resolveCurrency(item.currency)
      return {
        poId: formatText(item.poId),
        sku: formatText(item.sku),
        supplierId: formatText(item.supplierId),
        quantity: formatInteger(item.quantity),
        unitCost: formatCurrency(item.unitCost, currency),
        cargoValue: formatCurrency(item.cargoValue, currency),
        currency: formatText(item.currency),
        approvalRoute: resolveEnum(item.approvalRoute),
        policyVersion: formatText(item.policyVersion),
        status: resolveEnum(item.status),
        poNo: formatText(item.poNo),
        reversible: resolveReversible(item.reversible),
        draftId: formatText(item.draftId),
        eta: formatDate(item.eta),
        arrivalStatus: resolveEnum(item.arrivalStatus),
        orderDate: formatDate(item.orderDate),
        createdAt: formatDateTime(item.createdAt),
        updatedAt: formatDateTime(item.updatedAt)
      }
    })
  const rawTotal = Number(source.total)
  const total = Number.isFinite(rawTotal) && rawTotal >= 0 ? rawTotal : rows.length
  return { rows, total }
}

/**
 * 构建带标签类型的摘要项；枚举为空时仅展示占位符，不附加标签色。
 *
 * @param {string} key 字段键。
 * @param {string} label 展示标签。
 * @param {string} raw 枚举原值。
 * @param {Record<string, string>} labels 中文名映射。
 * @param {Record<string, string>} tagTypes 标签色映射。
 * @returns {{ key: string, label: string, value: string, tagType?: string }} 摘要展示项。
 */
function buildTaggedItem(key, label, raw, labels, tagTypes) {
  if (!raw) return { key, label, value: EMPTY_TEXT }
  return {
    key,
    label,
    value: labelOf(labels, raw, raw),
    tagType: tagTypeOf(tagTypes, raw)
  }
}

/**
 * 构建采购订单详情摘要项：订单基础字段、状态/到货/审批路由标签与北京时间。
 *
 * @param {Record<string, unknown>|null|undefined} detail 采购订单详情或列表项。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 摘要展示项。
 */
export function buildPurchaseOrderSummaryItems(detail) {
  if (!detail || typeof detail !== 'object') return []
  const currency = resolveCurrency(detail.currency)
  return [
    { key: 'poId', label: '采购订单 ID', value: formatText(detail.poId) },
    { key: 'poNo', label: 'ERP 采购单号', value: formatText(detail.poNo) },
    { key: 'sku', label: '商品 SKU', value: formatText(detail.sku) },
    { key: 'supplierId', label: '供应商', value: formatText(detail.supplierId) },
    { key: 'quantity', label: '采购数量', value: formatInteger(detail.quantity) },
    { key: 'unitCost', label: '采购单价', value: formatCurrency(detail.unitCost, currency) },
    { key: 'cargoValue', label: '货值', value: formatCurrency(detail.cargoValue, currency) },
    { key: 'currency', label: '币种', value: formatText(detail.currency) },
    buildTaggedItem(
      'approvalRoute',
      '审批路由',
      resolveEnum(detail.approvalRoute),
      APPROVAL_ROUTE_LABELS,
      APPROVAL_ROUTE_TAG_TYPES
    ),
    { key: 'policyVersion', label: '策略版本', value: formatText(detail.policyVersion) },
    { key: 'idempotencyKey', label: '幂等键', value: formatText(detail.idempotencyKey) },
    { key: 'orderDate', label: '下单日期', value: formatDate(detail.orderDate) },
    buildTaggedItem(
      'status',
      '订单状态',
      resolveEnum(detail.status),
      PURCHASE_ORDER_STATUS_LABELS,
      PURCHASE_ORDER_STATUS_TAG_TYPES
    ),
    { key: 'reversible', label: '是否可撤销', value: resolveReversible(detail.reversible) },
    { key: 'draftId', label: '来源草稿', value: formatText(detail.draftId) },
    { key: 'eta', label: '预计到货日期', value: formatDate(detail.eta) },
    buildTaggedItem(
      'arrivalStatus',
      '到货状态',
      resolveEnum(detail.arrivalStatus),
      ARRIVAL_STATUS_LABELS,
      ARRIVAL_STATUS_TAG_TYPES
    ),
    { key: 'createdAt', label: '创建时间', value: formatDateTime(detail.createdAt) },
    { key: 'updatedAt', label: '更新时间', value: formatDateTime(detail.updatedAt) }
  ]
}

/**
 * 整理 ERP 阶段回执为表格行：已知阶段按固定顺序在前，未知阶段按原顺序追加。
 * 回执非对象时把原值作为状态展示，缺失字段回退占位符。
 *
 * @param {unknown} receipts 订单详情中的 erpReceipts。
 * @returns {Array<{ stage: string, stageLabel: string, poNo: string, status: string, message: string }>} 回执表格行。
 */
export function buildErpReceiptRows(receipts) {
  if (!receipts || typeof receipts !== 'object' || Array.isArray(receipts)) return []
  const keys = Object.keys(receipts)
  const ordered = [
    ...RECEIPT_STAGE_KEYS.filter((stage) => Object.prototype.hasOwnProperty.call(receipts, stage)),
    ...keys.filter((stage) => !RECEIPT_STAGE_KEYS.includes(stage))
  ]
  return ordered.map((stage) => {
    const receipt = receipts[stage]
    const stageLabel = labelOf(RECEIPT_STAGE_LABELS, stage, stage)
    if (!receipt || typeof receipt !== 'object' || Array.isArray(receipt)) {
      return {
        stage,
        stageLabel,
        poNo: EMPTY_TEXT,
        status: formatText(receipt),
        message: EMPTY_TEXT
      }
    }
    return {
      stage,
      stageLabel,
      poNo: formatText(receipt.poNo),
      status: formatText(receipt.status),
      message: formatText(receipt.message)
    }
  })
}

/**
 * 把账本 detail 任意值转为单行展示文本：空值回退占位符，对象转 JSON 字符串。
 *
 * @param {unknown} detail 账本详情值。
 * @returns {string} 展示文本。
 */
export function formatLedgerDetail(detail) {
  if (detail === null || detail === undefined) return EMPTY_TEXT
  if (typeof detail === 'string') return formatText(detail)
  if (typeof detail === 'number' || typeof detail === 'boolean') return String(detail)
  try {
    const text = JSON.stringify(detail)
    return text ? text : EMPTY_TEXT
  } catch {
    return EMPTY_TEXT
  }
}

/**
 * 整理动作账本分页结果为表格行；过滤非法项，缺失字段回退占位符。
 * actionType / result / riskLevel 保留后端原枚举值，供 StatusTag 统一映射。
 *
 * @param {{ items?: Array<object>, total?: unknown }|null|undefined} data 账本分页响应。
 * @returns {{ rows: Array<object>, total: number }} 表格行与总条数。
 */
export function buildLedgerList(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({
      recordId: formatText(item.recordId),
      actionType: resolveEnum(item.actionType),
      objectType: formatText(item.objectType),
      objectId: formatText(item.objectId),
      result: resolveEnum(item.result),
      riskLevel: resolveEnum(item.riskLevel),
      approvalId: formatText(item.approvalId),
      idempotencyKey: formatText(item.idempotencyKey),
      policyVersion: formatText(item.policyVersion),
      detail: formatLedgerDetail(item.detail),
      createdAt: formatDateTime(item.createdAt)
    }))
  const rawTotal = Number(source.total)
  const total = Number.isFinite(rawTotal) && rawTotal >= 0 ? rawTotal : rows.length
  return { rows, total }
}

/**
 * 规范非负整数计数：非法或负数回退 0，小数向下取整。
 *
 * @param {unknown} value 原始计数。
 * @returns {number} 规范化计数。
 */
function toCount(value) {
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) return 0
  return Math.floor(parsed)
}

/**
 * 把计数映射整理为固定顺序的展示项：已知键按枚举顺序补齐零值，未知键按原顺序追加。
 *
 * @param {unknown} counts 计数映射（byResult / byRisk）。
 * @param {readonly string[]} knownKeys 已知键顺序。
 * @param {Record<string, string>} labels 中文名映射。
 * @param {Record<string, string>} tagTypes 标签色映射。
 * @returns {Array<{ key: string, label: string, value: number, tagType: string }>} 展示项列表。
 */
function buildCountItems(counts, knownKeys, labels, tagTypes) {
  const source = counts && typeof counts === 'object' && !Array.isArray(counts) ? counts : {}
  const ordered = [
    ...knownKeys,
    ...Object.keys(source).filter((key) => !knownKeys.includes(key))
  ]
  return ordered.map((key) => ({
    key,
    label: labelOf(labels, key, key),
    value: toCount(source[key]),
    tagType: tagTypeOf(tagTypes, key)
  }))
}

/**
 * 整理审计看板聚合计数：总数、按结果分布与按风险分布。
 *
 * @param {unknown} aggregate 账本响应中的 aggregate（{ total, byResult, byRisk }）。
 * @returns {{ total: number, byResult: Array<object>, byRisk: Array<object> }} 聚合展示数据。
 */
export function buildLedgerAggregate(aggregate) {
  const source =
    aggregate && typeof aggregate === 'object' && !Array.isArray(aggregate) ? aggregate : {}
  return {
    total: toCount(source.total),
    byResult: buildCountItems(
      source.byResult,
      LEDGER_RESULT_KEYS,
      LEDGER_RESULT_LABELS,
      LEDGER_RESULT_TAG_TYPES
    ),
    byRisk: buildCountItems(source.byRisk, RISK_LEVEL_KEYS, RISK_LEVEL_LABELS, RISK_LEVEL_TAG_TYPES)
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
 * 校验账本日期区间过滤：格式须为 YYYY-MM-DD 且开始日期不晚于结束日期。
 *
 * @param {{ from?: unknown, to?: unknown }|null|undefined} filters 过滤条件。
 * @returns {{ valid: boolean, errors: Record<string, string> }} 校验结果与错误信息。
 */
export function validateLedgerFilters(filters) {
  const source = filters && typeof filters === 'object' ? filters : {}
  const from = cleanText(source.from)
  const to = cleanText(source.to)
  const errors = {}
  if (from && !isValidDateOnly(from)) errors.from = '开始日期格式应为 YYYY-MM-DD'
  if (to && !isValidDateOnly(to)) errors.to = '结束日期格式应为 YYYY-MM-DD'
  if (!errors.from && !errors.to && from && to && from > to) {
    errors.range = '开始日期不能晚于结束日期'
  }
  return { valid: Object.keys(errors).length === 0, errors }
}
