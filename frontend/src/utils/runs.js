/**
 * 运行记录与检查点页展示纯函数：分页查询、列表行格式化、详情摘要、
 * 最新检查点视图与载荷文本化、路由查询值清洗。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import { EMPTY_TEXT, formatDate, formatDateTime, formatText } from './format.js'
import { ROLE_LABELS } from './permission.js'
import {
  APPROVAL_ROUTE_LABELS,
  APPROVAL_ROUTE_TAG_TYPES,
  RUN_STATUS_LABELS,
  RUN_STATUS_TAG_TYPES,
  STOP_REASON_LABELS,
  STOP_REASON_TAG_TYPES,
  buildPageQuery,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

/** 后端已知检查点步骤（与检查点写入处的 step 取值一致）。 */
export const CHECKPOINT_STEP_KEYS = Object.freeze([
  'decision_completed',
  'pending_approval',
  'completed',
  'stopped',
  'failed',
  'denied',
  'rejected'
])

/** 检查点步骤中文名；未知步骤保留原值展示。 */
export const CHECKPOINT_STEP_LABELS = Object.freeze({
  decision_completed: '决策完成',
  pending_approval: '待审批',
  completed: '已完成',
  stopped: '已停止',
  failed: '失败',
  denied: '已拒绝',
  rejected: '已驳回'
})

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
 * 取非空枚举原值：字符串去空白，其余返回空字符串。
 *
 * @param {unknown} value 原始枚举值。
 * @returns {string} 枚举原值或空字符串。
 */
function resolveEnum(value) {
  return typeof value === 'string' ? value.trim() : ''
}

/**
 * 将创建人角色值转为中文名，未知角色保留原值。
 *
 * @param {unknown} value 角色值。
 * @returns {string} 展示文本或占位符。
 */
function resolveRole(value) {
  const raw = formatText(value, '')
  return raw ? labelOf(ROLE_LABELS, raw, raw) : EMPTY_TEXT
}

/**
 * 构建带枚举标签的摘要项；空枚举仅回退占位符，不附标签色。
 *
 * @param {string} key 摘要项键。
 * @param {string} label 摘要项中文标签。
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
 * 构建运行列表查询参数：接口不支持状态过滤，仅规范化分页参数。
 *
 * @param {{ page?: number|string, pageSize?: number|string }} [filters] 分页条件。
 * @returns {{ page: number, pageSize: number }} 查询参数对象。
 */
export function buildRunQuery(filters = {}) {
  const source = filters && typeof filters === 'object' ? filters : {}
  return buildPageQuery(source)
}

/**
 * 整理运行列表分页结果为表格行；过滤非法项，缺失字段回退占位符。
 * status / stopReason / approvalRoute 保留后端原枚举值，供 StatusTag 映射中文名与标签色。
 *
 * @param {{ items?: Array<object>, total?: unknown }|null|undefined} data 运行列表分页响应。
 * @returns {{ rows: Array<object>, total: number }} 表格行与总条数。
 */
export function buildRunList(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({
      runId: formatText(item.runId),
      sku: formatText(item.sku),
      asOf: formatDate(item.asOf),
      status: resolveEnum(item.status),
      stopReason: resolveEnum(item.stopReason),
      approvalRoute: resolveEnum(item.approvalRoute),
      idempotencyKey: formatText(item.idempotencyKey),
      createdBy: resolveRole(item.createdBy),
      createdAt: formatDateTime(item.createdAt),
      updatedAt: formatDateTime(item.updatedAt)
    }))
  const rawTotal = Number(source.total)
  const total = Number.isFinite(rawTotal) && rawTotal >= 0 ? rawTotal : rows.length
  return { rows, total }
}

/**
 * 构建运行详情摘要项：运行基础字段、状态/停止原因/审批路由标签与北京时间。
 *
 * @param {Record<string, unknown>|null|undefined} detail 运行详情或列表项。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 摘要展示项。
 */
export function buildRunSummaryItems(detail) {
  if (!detail || typeof detail !== 'object') return []
  const status = resolveEnum(detail.status)
  const stopReason = resolveEnum(detail.stopReason)
  const approvalRoute = resolveEnum(detail.approvalRoute)
  return [
    { key: 'runId', label: '运行 ID', value: formatText(detail.runId) },
    { key: 'sku', label: '商品 SKU', value: formatText(detail.sku) },
    { key: 'asOf', label: '决策日期', value: formatDate(detail.asOf) },
    buildTaggedItem('status', '状态', status, RUN_STATUS_LABELS, RUN_STATUS_TAG_TYPES),
    buildTaggedItem('stopReason', '停止原因', stopReason, STOP_REASON_LABELS, STOP_REASON_TAG_TYPES),
    buildTaggedItem(
      'approvalRoute',
      '审批路由',
      approvalRoute,
      APPROVAL_ROUTE_LABELS,
      APPROVAL_ROUTE_TAG_TYPES
    ),
    { key: 'idempotencyKey', label: '幂等键', value: formatText(detail.idempotencyKey) },
    { key: 'createdBy', label: '创建人', value: resolveRole(detail.createdBy) },
    { key: 'createdAt', label: '创建时间', value: formatDateTime(detail.createdAt) },
    { key: 'updatedAt', label: '更新时间', value: formatDateTime(detail.updatedAt) }
  ]
}

/**
 * 把任意值转为单行展示文本：空值回退占位符，对象/数组转 JSON 字符串。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 展示文本。
 */
function formatCheckpointValue(value) {
  if (value === null || value === undefined) return EMPTY_TEXT
  if (typeof value === 'string') return formatText(value)
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    const text = JSON.stringify(value)
    return text ? text : EMPTY_TEXT
  } catch {
    return EMPTY_TEXT
  }
}

/**
 * 把检查点载荷转为格式化展示文本：对象/数组为缩进 JSON，空值回退占位符。
 *
 * @param {unknown} payload 检查点载荷（还原后的任意 JSON）。
 * @returns {string} 展示文本。
 */
export function formatCheckpointPayload(payload) {
  if (payload === null || payload === undefined) return EMPTY_TEXT
  if (typeof payload === 'string') return formatText(payload)
  if (typeof payload === 'number' || typeof payload === 'boolean') return String(payload)
  try {
    const text = JSON.stringify(payload, null, 2)
    return text ? text : EMPTY_TEXT
  } catch {
    return EMPTY_TEXT
  }
}

/**
 * 构建最新检查点视图：步骤中文名、基础信息、载荷文本与对象键值项。
 * 载荷为普通对象时额外生成键值项，其余类型仅提供格式化文本。
 *
 * @param {Record<string, unknown>|null|undefined} checkpoint 详情中的最新检查点。
 * @returns {{ hasCheckpoint: boolean, checkpointId: string, runId: string, step: string, stepLabel: string, createdAt: string, payloadText: string, payloadItems: Array<{ key: string, value: string }> }} 检查点展示视图。
 */
export function buildCheckpointView(checkpoint) {
  if (!checkpoint || typeof checkpoint !== 'object' || Array.isArray(checkpoint)) {
    return {
      hasCheckpoint: false,
      checkpointId: EMPTY_TEXT,
      runId: EMPTY_TEXT,
      step: '',
      stepLabel: EMPTY_TEXT,
      createdAt: EMPTY_TEXT,
      payloadText: EMPTY_TEXT,
      payloadItems: []
    }
  }
  const step = resolveEnum(checkpoint.step)
  const isPlainObject =
    checkpoint.payload &&
    typeof checkpoint.payload === 'object' &&
    !Array.isArray(checkpoint.payload)
  const payloadItems = isPlainObject
    ? Object.keys(checkpoint.payload).map((key) => ({
        key,
        value: formatCheckpointValue(checkpoint.payload[key])
      }))
    : []
  return {
    hasCheckpoint: true,
    checkpointId: formatText(checkpoint.checkpointId),
    runId: formatText(checkpoint.runId),
    step,
    stepLabel: step ? labelOf(CHECKPOINT_STEP_LABELS, step, step) : EMPTY_TEXT,
    createdAt: formatDateTime(checkpoint.createdAt),
    payloadText: formatCheckpointPayload(checkpoint.payload),
    payloadItems
  }
}

/**
 * 清洗路由查询中的 runId：接受字符串、有限数字或数组首项，空值与占位符返回空字符串。
 *
 * @param {unknown} raw 路由 query.runId 原始值。
 * @returns {string} 清洗后的运行 ID 或空字符串。
 */
export function resolveQueryRunId(raw) {
  const value = Array.isArray(raw) ? raw[0] : raw
  const text = cleanText(value)
  return text === EMPTY_TEXT ? '' : text
}
