/**
 * 补货建议/草稿页展示纯函数：状态过滤选项与查询参数、列表行格式化、详情摘要。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDateTime,
  formatInteger,
  formatText
} from './format.js'
import { ROLE_LABELS } from './permission.js'
import {
  DRAFT_STATUS_LABELS,
  DRAFT_STATUS_TAG_TYPES,
  buildPageQuery,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

/** 后端草稿状态枚举值（与 DraftStatus 一致）。 */
export const DRAFT_STATUS_KEYS = Object.freeze(['draft', 'po_created', 'discarded'])

/** 状态过滤下拉选项：首项为全部状态。 */
export const DRAFT_STATUS_OPTIONS = Object.freeze([
  Object.freeze({ value: '', label: '全部状态' }),
  ...DRAFT_STATUS_KEYS.map((key) =>
    Object.freeze({ value: key, label: labelOf(DRAFT_STATUS_LABELS, key) })
  )
])

/**
 * 构建草稿列表查询参数：仅保留合法状态过滤条件并合并规范分页参数。
 *
 * @param {{ status?: string, page?: number|string, pageSize?: number|string }} [filters] 过滤与分页条件。
 * @returns {{ status?: string, page: number, pageSize: number }} 查询参数对象。
 */
export function buildDraftQuery(filters = {}) {
  const source = filters && typeof filters === 'object' ? filters : {}
  const status = typeof source.status === 'string' ? source.status.trim() : ''
  const query = {}
  if (DRAFT_STATUS_KEYS.includes(status)) query.status = status
  return { ...query, ...buildPageQuery(source) }
}

/**
 * 取文本字段的币种，空值默认 CNY。
 *
 * @param {unknown} value 原始币种。
 * @returns {string} 规范化币种代码。
 */
function resolveCurrency(value) {
  const raw = typeof value === 'string' ? value.trim() : ''
  return raw || 'CNY'
}

/**
 * 将运行/草稿创建人角色值转为中文名，未知角色保留原值。
 *
 * @param {unknown} value 角色值。
 * @returns {string} 展示文本或占位符。
 */
function resolveRole(value) {
  const raw = formatText(value, '')
  return raw ? labelOf(ROLE_LABELS, raw, raw) : EMPTY_TEXT
}

/**
 * 整理草稿列表分页结果为表格行；过滤非法项，缺失字段回退占位符。
 *
 * @param {{ items?: Array<object>, total?: unknown }|null|undefined} data 草稿列表分页响应。
 * @returns {{ rows: Array<object>, total: number }} 表格行与总条数。
 */
export function buildDraftList(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => {
      const currency = resolveCurrency(item.currency)
      return {
        draftId: formatText(item.draftId),
        sku: formatText(item.sku),
        supplierId: formatText(item.supplierId),
        quantity: formatInteger(item.quantity),
        unitCost: formatCurrency(item.unitCost, currency),
        cargoValue: formatCurrency(item.cargoValue, currency),
        status: typeof item.status === 'string' ? item.status.trim() : '',
        idempotencyKey: formatText(item.idempotencyKey),
        createdBy: resolveRole(item.createdBy),
        runId: formatText(item.runId),
        createdAt: formatDateTime(item.createdAt)
      }
    })
  const rawTotal = Number(source.total)
  const total = Number.isFinite(rawTotal) && rawTotal >= 0 ? rawTotal : rows.length
  return { rows, total }
}

/**
 * 构建草稿详情摘要项：草稿基础字段、状态标签、创建人中文名与北京时间。
 *
 * @param {Record<string, unknown>|null|undefined} detail 草稿详情或列表项。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 摘要展示项。
 */
export function buildDraftSummaryItems(detail) {
  if (!detail || typeof detail !== 'object') return []
  const currency = resolveCurrency(detail.currency)
  const statusRaw = typeof detail.status === 'string' ? detail.status.trim() : ''
  const statusItem = statusRaw
    ? {
        key: 'status',
        label: '状态',
        value: labelOf(DRAFT_STATUS_LABELS, statusRaw, statusRaw),
        tagType: tagTypeOf(DRAFT_STATUS_TAG_TYPES, statusRaw)
      }
    : { key: 'status', label: '状态', value: EMPTY_TEXT }
  return [
    { key: 'draftId', label: '草稿 ID', value: formatText(detail.draftId) },
    { key: 'sku', label: '商品 SKU', value: formatText(detail.sku) },
    { key: 'supplierId', label: '供应商', value: formatText(detail.supplierId) },
    { key: 'quantity', label: '补货数量', value: formatInteger(detail.quantity) },
    { key: 'unitCost', label: '采购单价', value: formatCurrency(detail.unitCost, currency) },
    { key: 'cargoValue', label: '货值', value: formatCurrency(detail.cargoValue, currency) },
    statusItem,
    { key: 'idempotencyKey', label: '幂等键', value: formatText(detail.idempotencyKey) },
    { key: 'createdBy', label: '创建人', value: resolveRole(detail.createdBy) },
    { key: 'runId', label: '关联运行', value: formatText(detail.runId) },
    { key: 'createdAt', label: '创建时间', value: formatDateTime(detail.createdAt) }
  ]
}
