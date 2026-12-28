/**
 * 审批中心页展示纯函数：状态过滤选项与查询参数、列表行格式化。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import { EMPTY_TEXT, formatDateTime, formatText } from './format.js'
import { ROLE_LABELS } from './permission.js'
import {
  APPROVAL_STATUS_LABELS,
  buildPageQuery,
  canPerformAction,
  labelOf
} from './supplyChain.js'

/** 后端审批单状态枚举值（与 ApprovalStatus 一致）。 */
export const APPROVAL_STATUS_KEYS = Object.freeze([
  'draft',
  'pending',
  'approved',
  'rejected',
  'executed'
])

/** 状态过滤下拉选项：首项为全部状态。 */
export const APPROVAL_STATUS_OPTIONS = Object.freeze([
  Object.freeze({ value: '', label: '全部状态' }),
  ...APPROVAL_STATUS_KEYS.map((key) =>
    Object.freeze({ value: key, label: labelOf(APPROVAL_STATUS_LABELS, key) })
  )
])

/**
 * 构建审批单列表查询参数：仅保留合法状态过滤条件并合并规范分页参数。
 *
 * @param {{ status?: string, page?: number|string, pageSize?: number|string }} [filters] 过滤与分页条件。
 * @returns {{ status?: string, page: number, pageSize: number }} 查询参数对象。
 */
export function buildApprovalQuery(filters = {}) {
  const source = filters && typeof filters === 'object' ? filters : {}
  const status = typeof source.status === 'string' ? source.status.trim() : ''
  const query = {}
  if (APPROVAL_STATUS_KEYS.includes(status)) query.status = status
  return { ...query, ...buildPageQuery(source) }
}

/**
 * 将决策人角色值转为中文名，未知角色保留原值。
 *
 * @param {unknown} value 角色值。
 * @returns {string} 展示文本或占位符。
 */
function resolveRole(value) {
  const raw = formatText(value, '')
  return raw ? labelOf(ROLE_LABELS, raw, raw) : EMPTY_TEXT
}

/**
 * 拼接所需审批人列表为展示文本；只保留非空字符串，空列表回退占位符。
 *
 * @param {unknown} value 审批人数组。
 * @returns {string} 以顿号分隔的展示文本。
 */
function resolveApprovers(value) {
  if (!Array.isArray(value)) return EMPTY_TEXT
  const names = value
    .filter((item) => typeof item === 'string' && item.trim())
    .map((item) => item.trim())
  return names.length > 0 ? names.join('、') : EMPTY_TEXT
}

/**
 * 整理审批单列表分页结果为表格行；过滤非法项，缺失字段回退占位符。
 * route 与 status 保留后端原枚举值，供 StatusTag 统一映射中文名与标签色。
 *
 * @param {{ items?: Array<object>, total?: unknown }|null|undefined} data 审批单列表分页响应。
 * @returns {{ rows: Array<object>, total: number }} 表格行与总条数。
 */
export function buildApprovalList(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => ({
      approvalId: formatText(item.approvalId),
      poId: formatText(item.poId),
      runId: formatText(item.runId, ''),
      route: typeof item.route === 'string' ? item.route.trim() : '',
      policyVersion: formatText(item.policyVersion),
      status: typeof item.status === 'string' ? item.status.trim() : '',
      requiredApprovers: resolveApprovers(item.requiredApprovers),
      decidedBy: resolveRole(item.decidedBy),
      decidedAt: formatDateTime(item.decidedAt),
      createdAt: formatDateTime(item.createdAt)
    }))
  const rawTotal = Number(source.total)
  const total = Number.isFinite(rawTotal) && rawTotal >= 0 ? rawTotal : rows.length
  return { rows, total }
}

/**
 * 判断角色是否可对已通过的审批单执行续跑写 ERP：仅具备 resumeRun 权限且审批单已通过、
 * 带关联运行 ID 时可操作。
 *
 * @param {string} role 当前角色。
 * @param {{ status?: string, runId?: string }|null|undefined} row 审批单行。
 * @returns {boolean} 可续跑返回 true。
 */
export function canResumeApproval(role, row) {
  if (!row || row.status !== 'approved' || !row.runId) return false
  return canPerformAction(role, 'resumeRun')
}
