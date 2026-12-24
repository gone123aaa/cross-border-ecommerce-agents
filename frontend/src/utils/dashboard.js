/**
 * 供应链计划看板纯函数：策略版本行格式化与审批路由分布图表配置。
 * 不依赖 Vue / Element Plus / ECharts 运行时，便于用 Node 内置测试运行器直接测试。
 */
import { EMPTY_TEXT, formatCurrency, formatText } from './format.js'
import {
  AUTONOMY_LEVEL_LABELS,
  AUTONOMY_LEVEL_TAG_TYPES,
  labelOf,
  tagTypeOf
} from './supplyChain.js'

/** 审批路由图表配色（与 Element Plus 标签色系保持一致）。 */
export const ROUTE_CHART_COLORS = Object.freeze({
  auto: '#67c23a',
  approval: '#e6a23c',
  multi_approval: '#f56c6c',
  deny: '#909399'
})

/**
 * 把策略版本列表响应整理为表格展示行。
 * 阈值按人民币金额展示；自治档映射中文名与标签色；缺失或非法值回退占位符。
 *
 * @param {{ activeVersion?: string, items?: Array<Record<string, unknown>> }|null|undefined} data 策略版本分页响应。
 * @returns {{ activeVersion: string, total: number, rows: Array<Record<string, unknown>> }} 当前生效版本、总数与展示行。
 */
export function buildPolicyVersionRows(data) {
  const source = data && typeof data === 'object' ? data : {}
  const items = Array.isArray(source.items) ? source.items : []
  const rows = items
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const active = item.active === true
      const thresholds = item.thresholds && typeof item.thresholds === 'object' ? item.thresholds : {}
      return {
        version: formatText(item.version),
        active,
        statusLabel: active ? '当前生效' : '历史版本',
        statusTagType: active ? 'success' : 'info',
        autoLimit: formatCurrency(thresholds.autoLimit, 'CNY'),
        approvalLimit: formatCurrency(thresholds.approvalLimit, 'CNY'),
        autonomyLevel: typeof item.autonomyLevel === 'string' ? item.autonomyLevel : '',
        autonomyLevelLabel: labelOf(AUTONOMY_LEVEL_LABELS, item.autonomyLevel, EMPTY_TEXT),
        autonomyLevelTagType: tagTypeOf(AUTONOMY_LEVEL_TAG_TYPES, item.autonomyLevel)
      }
    })
  const activeVersion =
    source.activeVersion ||
    items.find((item) => item && typeof item === 'object' && item.active === true)?.version
  return {
    activeVersion: formatText(activeVersion),
    total: rows.length,
    rows
  }
}

/**
 * 构建审批路由分布饼图配置；非法计数回退为 0，未知路由使用兜底颜色。
 *
 * @param {Array<{key?: string, label?: string, count?: unknown, percent?: unknown}>|null|undefined} rows 路由分布行。
 * @returns {Record<string, unknown>} ECharts 饼图配置对象。
 */
export function buildRouteChartOption(rows) {
  const list = Array.isArray(rows) ? rows : []
  const data = list.map((row) => {
    const source = row && typeof row === 'object' ? row : {}
    const parsed = Number(source.count)
    const value = Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : 0
    return {
      name: formatText(source.label),
      value,
      itemStyle: {
        color: ROUTE_CHART_COLORS[source.key] || ROUTE_CHART_COLORS.deny
      }
    }
  })
  return {
    tooltip: {
      trigger: 'item',
      formatter: '{b}：{c} 条（{d}%）'
    },
    legend: {
      bottom: 0,
      icon: 'circle'
    },
    series: [
      {
        name: '审批路由',
        type: 'pie',
        radius: ['46%', '68%'],
        center: ['50%', '45%'],
        avoidLabelOverlap: true,
        itemStyle: {
          borderRadius: 6,
          borderColor: '#ffffff',
          borderWidth: 2
        },
        label: {
          formatter: '{b}\n{c} 条'
        },
        data
      }
    ]
  }
}
