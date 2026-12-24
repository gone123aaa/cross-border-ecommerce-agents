// 供应链计划看板纯函数测试：策略版本行格式化与审批路由图表配置。
import assert from 'node:assert/strict'
import test from 'node:test'
import { buildPolicyVersionRows, buildRouteChartOption } from '../src/utils/dashboard.js'

test('buildPolicyVersionRows 格式化策略版本、阈值与自治档', () => {
  const result = buildPolicyVersionRows({
    activeVersion: 'v1',
    items: [
      {
        version: 'v2',
        active: false,
        thresholds: { autoLimit: 5000, approvalLimit: 200000 },
        autonomyLevel: 'semi_auto'
      },
      {
        version: 'v1',
        active: true,
        thresholds: { autoLimit: 10000, approvalLimit: 500000 },
        autonomyLevel: 'auto'
      }
    ]
  })

  assert.equal(result.activeVersion, 'v1')
  assert.equal(result.total, 2)
  assert.deepEqual(
    result.rows.map((row) => row.version),
    ['v2', 'v1']
  )

  const [inactive, active] = result.rows
  assert.equal(inactive.active, false)
  assert.equal(inactive.statusLabel, '历史版本')
  assert.equal(inactive.statusTagType, 'info')
  assert.equal(inactive.autoLimit, '¥5,000.00')
  assert.equal(inactive.approvalLimit, '¥200,000.00')
  assert.equal(inactive.autonomyLevel, 'semi_auto')
  assert.equal(inactive.autonomyLevelLabel, '半自动')
  assert.equal(inactive.autonomyLevelTagType, 'warning')

  assert.equal(active.active, true)
  assert.equal(active.statusLabel, '当前生效')
  assert.equal(active.statusTagType, 'success')
  assert.equal(active.autoLimit, '¥10,000.00')
  assert.equal(active.approvalLimit, '¥500,000.00')
  assert.equal(active.autonomyLevelLabel, '全自动')
  assert.equal(active.autonomyLevelTagType, 'success')
})

test('buildPolicyVersionRows 对缺失或非法数据安全回退', () => {
  for (const input of [undefined, null, {}, { items: null }]) {
    const result = buildPolicyVersionRows(input)
    assert.equal(result.activeVersion, '—')
    assert.equal(result.total, 0)
    assert.deepEqual(result.rows, [])
  }

  const fallback = buildPolicyVersionRows({
    items: [{ active: true }, null, { version: 'v9', active: false, autonomyLevel: 'unknown' }]
  })
  assert.equal(fallback.activeVersion, '—')
  assert.equal(fallback.total, 2)
  assert.equal(fallback.rows[0].version, '—')
  assert.equal(fallback.rows[0].active, true)
  assert.equal(fallback.rows[0].statusLabel, '当前生效')
  assert.equal(fallback.rows[0].autoLimit, '—')
  assert.equal(fallback.rows[0].approvalLimit, '—')
  assert.equal(fallback.rows[0].autonomyLevelLabel, '—')
  assert.equal(fallback.rows[1].version, 'v9')
  assert.equal(fallback.rows[1].autonomyLevelLabel, '—')
  assert.equal(fallback.rows[1].autonomyLevelTagType, 'info')
})

test('buildRouteChartOption 按固定路由顺序生成饼图数据与颜色', () => {
  const option = buildRouteChartOption([
    { key: 'auto', label: '自动通过', count: 2, percent: 50, tagType: 'success' },
    { key: 'approval', label: '需审批', count: 1, percent: 25, tagType: 'warning' },
    { key: 'multi_approval', label: '需多级审批', count: 1, percent: 25, tagType: 'danger' },
    { key: 'deny', label: '拒绝', count: 0, percent: 0, tagType: 'danger' }
  ])

  assert.equal(option.series[0].type, 'pie')
  assert.equal(option.series[0].name, '审批路由')
  assert.deepEqual(
    option.series[0].data.map((item) => item.name),
    ['自动通过', '需审批', '需多级审批', '拒绝']
  )
  assert.deepEqual(
    option.series[0].data.map((item) => item.value),
    [2, 1, 1, 0]
  )
  assert.equal(option.series[0].data[0].itemStyle.color, '#67c23a')
  assert.equal(option.series[0].data[1].itemStyle.color, '#e6a23c')
  assert.equal(option.series[0].data[2].itemStyle.color, '#f56c6c')
  assert.equal(option.series[0].data[3].itemStyle.color, '#909399')
  assert.equal(option.legend.bottom, 0)
})

test('buildRouteChartOption 对空输入与非法计数安全回退', () => {
  for (const input of [undefined, null, 'bad', {}]) {
    const option = buildRouteChartOption(input)
    assert.deepEqual(option.series[0].data, [])
  }

  const option = buildRouteChartOption([
    { key: 'unknown', label: '', count: -2, percent: 0 },
    { key: 'auto', label: '自动通过', count: '3', percent: 100 }
  ])
  assert.equal(option.series[0].data[0].name, '—')
  assert.equal(option.series[0].data[0].value, 0)
  assert.equal(option.series[0].data[0].itemStyle.color, '#909399')
  assert.equal(option.series[0].data[1].value, 3)
})
