// 公共格式化纯函数测试：空值、数字、金额、日期与日期时间（统一按北京时间 UTC+8 展示）。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatInteger,
  formatNumber,
  formatText,
  todayDateString
} from '../src/utils/format.js'

test('formatText 空值回退占位符，字符串去除首尾空白，数字零保留', () => {
  assert.equal(EMPTY_TEXT, '—')
  assert.equal(formatText(null), '—')
  assert.equal(formatText(undefined), '—')
  assert.equal(formatText(''), '—')
  assert.equal(formatText('   '), '—')
  assert.equal(formatText('  TEE-RD-S  '), 'TEE-RD-S')
  assert.equal(formatText(0), '0')
  assert.equal(formatText(null, '无'), '无')
})

test('formatNumber 千分位与小数位控制，非法输入返回占位符', () => {
  assert.equal(formatNumber(null), '—')
  assert.equal(formatNumber(undefined), '—')
  assert.equal(formatNumber(''), '—')
  assert.equal(formatNumber('  '), '—')
  assert.equal(formatNumber('abc'), '—')
  assert.equal(formatNumber(Number.NaN), '—')
  assert.equal(formatNumber(Number.POSITIVE_INFINITY), '—')
  assert.equal(formatNumber(0), '0')
  assert.equal(formatNumber(12345.678), '12,345.68')
  assert.equal(formatNumber(1234.5), '1,234.5')
  assert.equal(formatNumber(-1234.5), '-1,234.5')
  assert.equal(formatNumber('12.5'), '12.5')
  assert.equal(formatNumber(12345.678, { maximumFractionDigits: 0 }), '12,346')
  assert.equal(formatNumber(12.3, { minimumFractionDigits: 2, maximumFractionDigits: 2 }), '12.30')
})

test('formatInteger 四舍五入为整数并带千分位', () => {
  assert.equal(formatInteger(null), '—')
  assert.equal(formatInteger('abc'), '—')
  assert.equal(formatInteger(0), '0')
  assert.equal(formatInteger(1234.6), '1,235')
  assert.equal(formatInteger(-12.2), '-12')
  assert.equal(formatInteger('2000'), '2,000')
})

test('formatCurrency 按币种展示符号与两位小数，负数符号前置', () => {
  assert.equal(formatCurrency(null), '—')
  assert.equal(formatCurrency(''), '—')
  assert.equal(formatCurrency(12345.6), '¥12,345.60')
  assert.equal(formatCurrency(12345.6, 'CNY'), '¥12,345.60')
  assert.equal(formatCurrency(100, 'USD'), '$100.00')
  assert.equal(formatCurrency(100.5, 'EUR'), '€100.50')
  assert.equal(formatCurrency(-50.5, 'CNY'), '-¥50.50')
  assert.equal(formatCurrency('2000', 'CNY'), '¥2,000.00')
  assert.equal(formatCurrency(1234.5, 'SGD'), 'SGD 1,234.50')
  assert.equal(formatCurrency(10, ''), '¥10.00')
})

test('formatDateTime 把带时区时间换算为北京时间并格式化', () => {
  assert.equal(formatDateTime(null), '—')
  assert.equal(formatDateTime(''), '—')
  assert.equal(formatDateTime('not-a-date'), '—')
  // UTC 16:30:05 跨天到北京时间次日 00:30:05
  assert.equal(formatDateTime('2026-03-31T16:30:05+00:00'), '2026-04-01 00:30:05')
  assert.equal(formatDateTime('2026-03-31T16:30:05Z'), '2026-04-01 00:30:05')
  // 无时区时间按 UTC 处理，结果与运行环境时区无关
  assert.equal(formatDateTime('2026-03-31T08:30:05'), '2026-03-31 16:30:05')
  assert.equal(formatDateTime('2026-03-31 08:30:05'), '2026-03-31 16:30:05')
  assert.equal(formatDateTime('2026-03-31T08:30:05+08:00'), '2026-03-31 08:30:05')
})

test('formatDate 日期原样展示，日期时间换算北京时间取日期', () => {
  assert.equal(formatDate(null), '—')
  assert.equal(formatDate(''), '—')
  assert.equal(formatDate('2026-04-14'), '2026-04-14')
  assert.equal(formatDate('2026-02-30'), '—')
  assert.equal(formatDate('2026-03-31T16:30:05+00:00'), '2026-04-01')
  assert.equal(formatDate('2026-03-31T15:59:59+00:00'), '2026-03-31')
  assert.equal(formatDate('invalid'), '—')
})


test('todayDateString 返回本地时区今日日期字符串', () => {
  assert.equal(todayDateString(new Date(2026, 11, 26, 15, 30)), '2026-12-26')
  assert.equal(todayDateString(new Date(2026, 0, 5, 0, 0)), '2026-01-05')
})

test('formatDecimal 计算数值统一保留 2 位小数并保留非数值文本', async () => {
  const { formatDecimal } = await import('../src/utils/format.js')
  assert.equal(formatDecimal('175.1299546122839619'), '175.13')
  assert.equal(formatDecimal('0.6400012959080631347714613094'), '0.64')
  assert.equal(formatDecimal('0.7256'), '0.73')
  assert.equal(formatDecimal('250'), '250.00')
  assert.equal(formatDecimal('-50'), '-50.00')
  assert.equal(formatDecimal(1234.567), '1,234.57')
  assert.equal(formatDecimal('待补'), '待补')
  assert.equal(formatDecimal('—'), '—')
  assert.equal(formatDecimal(null), '—')
  assert.equal(formatDecimal(''), '—')
  assert.equal(formatDecimal(Number.NaN), '—')
})
