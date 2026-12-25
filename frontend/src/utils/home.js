/**
 * 首页大屏展示纯函数：概览指标、审批路由分布、最近运行行数据与业务页面快捷入口。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import { EMPTY_TEXT, formatDate, formatDateTime, formatInteger, formatText } from './format.js'
import { BUSINESS_ROLES, canAccessRoute } from './permission.js'
import {
  APPROVAL_ROUTE_LABELS,
  POLICY_DECISION_LABELS,
  POLICY_DECISION_TAG_TYPES,
  RUN_STATUS_LABELS,
  STOP_REASON_LABELS,
  labelOf
} from './supplyChain.js'

/** 审批路由分布固定展示顺序（含策略拒绝结果）。 */
export const HOME_ROUTE_KEYS = Object.freeze(['auto', 'approval', 'multi_approval', 'deny'])

/** 首页快捷入口配置：与六模块导航中的已有页面保持一致（按模块顺序），按角色与权限过滤后展示。 */
export const HOME_SHORTCUTS = Object.freeze([
  Object.freeze({
    path: '/product-research',
    title: '选品调研发起',
    description: '输入选品问题或关键词，同步执行九步 Pipeline、单工具分析或问答。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/product-research?lookup=1',
    title: '选品调研结果',
    description: '按运行 ID 查看步骤进度、数据来源与置信度、关键图表和调研报告。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/dashboard',
    title: '供应链计划看板',
    description: '查看运行概览、审批路由分布与最新补货动态。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/decision',
    title: '演示 SKU 决策结果',
    description: '试算演示 SKU 的补货建议、净缺口、货值与风险路由。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/drafts',
    title: '补货建议与草稿',
    description: '查看补货草稿详情，并按权限生成采购订单。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/approvals',
    title: '审批中心',
    description: '集中处理待审批采购单，支持通过或驳回。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/orders',
    title: '采购订单与审计',
    description: '查看采购订单、到货跟踪与动作账本。',
    permission: 'read',
    roles: BUSINESS_ROLES
  }),
  Object.freeze({
    path: '/runs',
    title: '运行记录与检查点',
    description: '回看补货运行历史、停止原因与检查点状态。',
    permission: 'read',
    roles: BUSINESS_ROLES
  })
])

/**
 * 把原始计数规范化为非负整数；空值、负数与非数字统一回退 0。
 *
 * @param {unknown} value 原始计数。
 * @returns {number} 非负整数。
 */
function toCount(value) {
  if (value === null || value === undefined || typeof value === 'boolean') return 0
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed <= 0) return 0
  return Math.floor(parsed)
}

/**
 * 取概览中的审批路由分布对象；非对象时返回空对象。
 *
 * @param {Record<string, unknown>|null|undefined} overview 看板概览。
 * @returns {Record<string, unknown>} 审批路由分布映射。
 */
function readDistribution(overview) {
  const distribution = overview && typeof overview === 'object' ? overview.approvalRouteDistribution : null
  return distribution && typeof distribution === 'object' ? distribution : {}
}

/**
 * 计算审批路由分布的总计数（仅统计已知路由键，忽略未知键与非法值）。
 *
 * @param {Record<string, unknown>} distribution 审批路由分布映射。
 * @returns {number} 路由记录总数。
 */
function sumRouteCounts(distribution) {
  return HOME_ROUTE_KEYS.reduce((sum, key) => sum + toCount(distribution[key]), 0)
}

/**
 * 生成首页顶部指标卡数据：补货草稿、待审批单、审批路由记录与最近运行数。
 *
 * @param {Record<string, unknown>|null|undefined} overview 看板概览（GET /dashboard/overview）。
 * @returns {Array<{key: string, label: string, value: string, hint: string, tagType: string}>} 指标卡列表。
 */
export function buildHomeMetrics(overview) {
  const source = overview && typeof overview === 'object' ? overview : {}
  const distribution = readDistribution(source)
  const recentRuns = Array.isArray(source.recentRuns) ? source.recentRuns : []
  return [
    {
      key: 'draftCount',
      label: '补货草稿',
      value: formatInteger(toCount(source.draftCount)),
      hint: '控制面已保存的补货草稿总数',
      tagType: 'primary'
    },
    {
      key: 'pendingApprovalCount',
      label: '待审批审批单',
      value: formatInteger(toCount(source.pendingApprovalCount)),
      hint: '等待计划员处理的审批单数量',
      tagType: 'warning'
    },
    {
      key: 'approvalRouteTotal',
      label: '审批路由记录',
      value: formatInteger(sumRouteCounts(distribution)),
      hint: '已产生审批路由结果的运行总数',
      tagType: 'success'
    },
    {
      key: 'recentRunCount',
      label: '最近运行',
      value: formatInteger(recentRuns.length),
      hint: '概览返回的最近运行记录条数',
      tagType: 'info'
    }
  ]
}

/**
 * 生成审批路由分布行数据：固定展示 auto / approval / multi_approval / deny，
 * 计算整数占比（向下取整，合计不超过 100）并附中文名与标签色。
 *
 * @param {Record<string, unknown>|null|undefined} overview 看板概览。
 * @returns {{ total: number, rows: Array<{key: string, label: string, count: number, percent: number, tagType: string}> }} 分布总数与行数据。
 */
export function buildApprovalRouteRows(overview) {
  const distribution = readDistribution(overview)
  const total = sumRouteCounts(distribution)
  const rows = HOME_ROUTE_KEYS.map((key) => {
    const count = toCount(distribution[key])
    return {
      key,
      label: labelOf(POLICY_DECISION_LABELS, key),
      count,
      percent: total > 0 ? Math.floor((count * 100) / total) : 0,
      tagType: POLICY_DECISION_TAG_TYPES[key] || 'info'
    }
  })
  return { total, rows }
}

/**
 * 把最近运行摘要整理为表格行：格式化文本/日期/时间，保留枚举原值并附中文名。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} runs 最近运行摘要列表。
 * @returns {Array<Record<string, string>>} 表格行数据；空输入返回空数组。
 */
export function buildHomeRunRows(runs) {
  if (!Array.isArray(runs)) return []
  return runs.map((item) => {
    const run = item && typeof item === 'object' ? item : {}
    const status = run.status ?? ''
    const approvalRoute = run.approvalRoute ?? ''
    const stopReason = run.stopReason ?? ''
    return {
      runId: formatText(run.runId),
      sku: formatText(run.sku),
      asOf: formatDate(run.asOf),
      status,
      statusLabel: labelOf(RUN_STATUS_LABELS, status, EMPTY_TEXT),
      approvalRoute,
      approvalRouteLabel: labelOf(APPROVAL_ROUTE_LABELS, approvalRoute, EMPTY_TEXT),
      stopReason,
      stopReasonLabel: labelOf(STOP_REASON_LABELS, stopReason, EMPTY_TEXT),
      createdBy: formatText(run.createdBy),
      createdAt: formatDateTime(run.createdAt)
    }
  })
}

/**
 * 按当前角色权限过滤首页快捷入口，返回新数组副本。
 *
 * @param {string} role 当前角色。
 * @returns {Array<{path: string, title: string, description: string, permission: string, roles: string[]}>} 可访问入口列表。
 */
export function buildHomeShortcuts(role) {
  return HOME_SHORTCUTS.filter((item) =>
    canAccessRoute(role, { roles: item.roles, permission: item.permission })
  ).map((item) => ({ ...item }))
}
