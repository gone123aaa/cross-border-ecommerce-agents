/**
 * 公共格式化纯函数：空值占位、数字/整数/金额、日期与日期时间。
 * 后端时间字段为 ISO 字符串（UTC 带时区），前端统一换算为北京时间（UTC+8）展示，
 * 不依赖运行环境时区，便于用 Node 内置测试运行器直接验证。
 */

/** 空值统一占位符。 */
export const EMPTY_TEXT = '—'

/** 北京时间相对 UTC 的偏移毫秒数。 */
const BEIJING_OFFSET_MS = 8 * 60 * 60 * 1000

/** 常见币种符号映射；未列出的币种以代码前缀展示。 */
const CURRENCY_SYMBOLS = Object.freeze({
  CNY: '¥',
  USD: '$',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
  HKD: 'HK$',
  AUD: 'A$',
  CAD: 'C$'
})

const DATE_ONLY_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/
const TIMEZONE_SUFFIX_PATTERN = /(?:[zZ]|[+-]\d{2}:?\d{2})$/

/**
 * 把任意值转为有限数字；空值、布尔、非数字字符串与无穷大返回 null。
 *
 * @param {unknown} value 原始值。
 * @returns {number|null} 有限数字或 null。
 */
function toFiniteNumber(value) {
  if (value === null || value === undefined) return null
  if (typeof value === 'boolean') return null
  if (typeof value === 'string') {
    const trimmed = value.trim()
    if (!trimmed) return null
    const parsed = Number(trimmed)
    return Number.isFinite(parsed) ? parsed : null
  }
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  return null
}

/**
 * 文本格式化：去除首尾空白，空值回退占位符；数字等非字符串值转字符串。
 *
 * @param {unknown} value 原始值。
 * @param {string} [fallback] 空值时的占位文本（默认“—”）。
 * @returns {string} 展示文本。
 */
export function formatText(value, fallback = EMPTY_TEXT) {
  if (value === null || value === undefined) return fallback
  const text = typeof value === 'string' ? value.trim() : String(value).trim()
  return text ? text : fallback
}

/**
 * 数字格式化：千分位分组，可控制小数位数。
 *
 * @param {unknown} value 原始值（数字或数字字符串）。
 * @param {{ maximumFractionDigits?: number, minimumFractionDigits?: number }} [options] 小数位配置。
 * @returns {string} 格式化后的数字；非法值返回“—”。
 */
export function formatNumber(value, options = {}) {
  const number = toFiniteNumber(value)
  if (number === null) return EMPTY_TEXT
  const { maximumFractionDigits = 2, minimumFractionDigits = 0 } = options || {}
  const max = Math.max(0, Math.floor(Number(maximumFractionDigits) || 0))
  const min = Math.min(max, Math.max(0, Math.floor(Number(minimumFractionDigits) || 0)))
  return number.toLocaleString('zh-CN', {
    minimumFractionDigits: min,
    maximumFractionDigits: max
  })
}

/**
 * 整数格式化：四舍五入到整数并带千分位。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 格式化后的整数；非法值返回“—”。
 */
export function formatInteger(value) {
  return formatNumber(value, { maximumFractionDigits: 0 })
}

/**
 * 金额格式化：币种符号 + 千分位 + 两位小数，负数符号置于币种符号之前。
 *
 * @param {unknown} value 金额。
 * @param {string} [currency] ISO 币种代码（默认 CNY）。
 * @returns {string} 格式化后的金额；非法值返回“—”。
 */
export function formatCurrency(value, currency = 'CNY') {
  const number = toFiniteNumber(value)
  if (number === null) return EMPTY_TEXT
  const code =
    typeof currency === 'string' && currency.trim() ? currency.trim().toUpperCase() : 'CNY'
  const abs = Math.abs(number).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })
  const sign = number < 0 ? '-' : ''
  const symbol = CURRENCY_SYMBOLS[code]
  return symbol ? `${sign}${symbol}${abs}` : `${sign}${code} ${abs}`
}

/**
 * 校验并规范化纯日期字符串，非法日历日期返回 null。
 *
 * @param {string} raw 形如 YYYY-MM-DD 的字符串。
 * @returns {string|null} 合法日期字符串或 null。
 */
function normalizeDateOnly(raw) {
  const match = DATE_ONLY_PATTERN.exec(raw)
  if (!match) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(Date.UTC(year, month - 1, day))
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null
  }
  return raw
}

/**
 * 解析日期/时间字符串为时间戳（毫秒）；无时区信息按 UTC 处理，保证跨环境一致。
 *
 * @param {unknown} value ISO 日期或日期时间字符串。
 * @returns {number|null} 时间戳（毫秒）或 null。
 */
function parseTimestamp(value) {
  if (typeof value !== 'string') return null
  let raw = value.trim()
  if (!raw) return null
  // 空格分隔的日期时间统一转为 ISO 的 T 分隔
  raw = raw.replace(' ', 'T')
  if (DATE_ONLY_PATTERN.test(raw)) {
    raw = `${raw}T00:00:00Z`
  } else if (!TIMEZONE_SUFFIX_PATTERN.test(raw)) {
    // 后端时间均为带时区的 UTC，缺失时区时按 UTC 解释
    raw = `${raw}Z`
  }
  const ms = Date.parse(raw)
  return Number.isFinite(ms) ? ms : null
}

/**
 * 把时间戳换算为北京时间的各字段。
 *
 * @param {number} timestamp 时间戳（毫秒）。
 * @returns {{ year: number, month: number, day: number, hour: number, minute: number, second: number }} 北京时间字段。
 */
function toBeijingParts(timestamp) {
  const shifted = new Date(timestamp + BEIJING_OFFSET_MS)
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(),
    second: shifted.getUTCSeconds()
  }
}

/**
 * 补零为两位字符串。
 *
 * @param {number} value 数字。
 * @returns {string} 两位字符串。
 */
function pad2(value) {
  return String(value).padStart(2, '0')
}

/**
 * 日期格式化：纯日期原样展示；日期时间换算为北京时间日期 YYYY-MM-DD。
 *
 * @param {unknown} value 日期或日期时间字符串。
 * @returns {string} 日期字符串；非法值返回“—”。
 */
export function formatDate(value) {
  if (typeof value !== 'string') return EMPTY_TEXT
  const raw = value.trim()
  if (!raw) return EMPTY_TEXT
  if (DATE_ONLY_PATTERN.test(raw)) return normalizeDateOnly(raw) || EMPTY_TEXT
  const timestamp = parseTimestamp(raw)
  if (timestamp === null) return EMPTY_TEXT
  const parts = toBeijingParts(timestamp)
  return `${parts.year}-${pad2(parts.month)}-${pad2(parts.day)}`
}

/**
 * 日期时间格式化：换算为北京时间 YYYY-MM-DD HH:mm:ss。
 *
 * @param {unknown} value 日期时间字符串。
 * @returns {string} 北京时间字符串；非法值返回“—”。
 */
export function formatDateTime(value) {
  const timestamp = parseTimestamp(value)
  if (timestamp === null) return EMPTY_TEXT
  const parts = toBeijingParts(timestamp)
  return (
    `${parts.year}-${pad2(parts.month)}-${pad2(parts.day)} ` +
    `${pad2(parts.hour)}:${pad2(parts.minute)}:${pad2(parts.second)}`
  )
}

/**
 * 返回本地时区的今日日期字符串（YYYY-MM-DD）。
 *
 * @param {Date} [now] 当前时间（测试可注入）。
 * @returns {string} 今日日期字符串。
 */
export function todayDateString(now = new Date()) {
  const ref = now instanceof Date && !Number.isNaN(now.getTime()) ? now : new Date()
  return `${ref.getFullYear()}-${pad2(ref.getMonth() + 1)}-${pad2(ref.getDate())}`
}

/**
 * 计算数值格式化：有限数字统一保留 2 位小数（四舍五入），非数值文本原样展示。
 * 用于利润/对账/敏感性等计算结果展示，避免长浮点小数直接暴露；空值回退占位符。
 *
 * @param {unknown} value 原始值（数字或数字字符串）。
 * @param {string} [fallback] 空值时的占位文本（默认“—”）。
 * @returns {string} 保留 2 位小数的展示文本。
 */
export function formatDecimal(value, fallback = EMPTY_TEXT) {
  if (value === null || value === undefined) return fallback
  if (typeof value === 'string') {
    const trimmed = value.trim()
    if (!trimmed) return fallback
    const parsed = Number(trimmed)
    if (!Number.isFinite(parsed)) return trimmed
    return formatNumber(parsed, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return fallback
    return formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  }
  return formatText(value, fallback)
}
