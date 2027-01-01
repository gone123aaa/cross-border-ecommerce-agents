/**
 * 广告与经营页面纯函数：表单校验与载荷构建、指标/分组/质量/打断记录展示格式化、角色操作可见性。
 * 不依赖 Vue / Element Plus，便于用 Node 内置测试运行器直接测试。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatInteger,
  formatNumber,
  formatText
} from './format.js'
import { STOP_REASON_LABELS } from './supplyChain.js'

/**
 * 整理广告经营总览展示数据（ERP 全局汇总来源记录数与 ad-report.metrics 整体指标）。
 *
 * @param {Record<string, unknown>|null|undefined} data 总览接口返回数据。
 * @returns {{ headerText: string, cards: Array<{ key: string, label: string, value: string, note: string }>, warnings: string[], fetchedAt: string }} 总览视图。
 */
export function buildOverviewView(data) {
  const source = data && typeof data === 'object' ? data : {}
  const hasCount =
    source.sourceCount !== null && source.sourceCount !== undefined && source.sourceCount !== ''
  const periodNote = formatText(source.periodNote, '统计期间未标明')
  const metrics = Array.isArray(source.metrics) ? source.metrics : []
  const cards = metrics
    .filter((item) => item && typeof item === 'object')
    .map((item, index) => ({
      key: `metric-${index}`,
      label: formatText(item.label),
      value: formatText(item.value),
      note: formatText(item.note, '')
    }))
    .filter((item) => item.label && item.value)
  return {
    headerText: hasCount
      ? `ERP 全局汇总 · ${formatInteger(source.sourceCount)} 条来源记录 · ${periodNote}`
      : `ERP 全局汇总 · 来源记录数未知 · ${periodNote}`,
    cards,
    warnings: Array.isArray(source.warnings)
      ? source.warnings.map((item) => formatText(item)).filter(Boolean)
      : [],
    fetchedAt: formatText(source.fetchedAt, '')
  }
}

/**
 * 整理 ERP 广告活动下拉选项（去重保序，统一 value 为字符串）。
 *
 * @param {Array<object>|{ items?: Array<object> }|null|undefined} data 活动列表接口返回数据。
 * @returns {Array<{ value: string, label: string, campaignId: string, campaignName: string }>} 下拉选项。
 */
export function buildCampaignOptions(data) {
  const items = Array.isArray(data)
    ? data
    : Array.isArray(data?.items)
      ? data.items
      : []
  const seen = new Set()
  const result = []
  for (const item of items) {
    if (!item || typeof item !== 'object') continue
    const rawId = item.campaignId ?? item.campaign_id
    if (rawId === null || rawId === undefined || String(rawId).trim() === '') continue
    const id = String(rawId).trim()
    if (seen.has(id)) continue
    seen.add(id)
    const name = formatText(item.campaignName ?? item.campaign_name, '')
    let label = formatText(item.label, '')
    if (!label) label = name ? `${id} · ${name}` : id
    if (!name && label === id) {
      result.push({ value: id, label, campaignId: id, campaignName: '' })
    } else {
      result.push({ value: id, label, campaignId: id, campaignName: name })
    }
  }
  return result
}

/**
 * 按币种 + 归因窗口整理活动分析分桶：汇总指标卡、比率指标与明细行（关键词/匹配方式/漏斗与金额）。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析结果快照。
 * @returns {Array<object>} 分桶列表。
 */
export function buildActivityBuckets(result) {
  const weighted = Array.isArray(result?.weightedAggregates) ? result.weightedAggregates : []
  const groups = Array.isArray(result?.groups) ? result.groups : []
  return weighted
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const currency = formatText(item.currency)
      const windowDays = item.attributionWindowDays
      const metrics = item.metrics && typeof item.metrics === 'object' ? item.metrics : {}
      const bucketGroups = groups.filter(
        (group) =>
          group &&
          typeof group === 'object' &&
          formatText(group.currency) === currency &&
          group.attributionWindowDays === windowDays
      )
      return {
        key: `${currency}-${windowDays}`,
        currency,
        windowDays,
        label: `${currency} · ${formatInteger(windowDays)} 天归因`,
        summaryItems: [
          { label: '曝光', value: formatInteger(metrics.impressions) },
          { label: '点击', value: formatInteger(metrics.clicks) },
          { label: '归因订单', value: formatInteger(metrics.attributedOrders) },
          { label: '花费', value: formatCents(metrics.spendCents, item.currency) },
          { label: '归因销售', value: formatCents(metrics.attributedSalesCents, item.currency) }
        ],
        metricItems: [
          { label: 'CTR', value: formatRatioPercent(metrics.ctr) },
          { label: 'CPC', value: formatMetricNumber(metrics.cpc) },
          { label: 'CVR', value: formatRatioPercent(metrics.cvr) },
          { label: 'ACOS', value: formatRatioPercent(metrics.acos) },
          { label: 'ROAS', value: formatMetricNumber(metrics.roas) }
        ],
        rows: bucketGroups.map((group) => {
          const groupMetrics =
            group.metrics && typeof group.metrics === 'object' ? group.metrics : {}
          const info = group.group && typeof group.group === 'object' ? group.group : {}
          const keyword =
            group.dimension === 'keywords'
              ? formatText(info.keywordText, '（自动投放）')
              : formatText(info.searchTerm || info.placement) || formatText(info.keywordText)
          return {
            keyword,
            matchType: formatText(info.matchType),
            impressions: formatInteger(groupMetrics.impressions),
            clicks: formatInteger(groupMetrics.clicks),
            attributedOrders: formatInteger(groupMetrics.attributedOrders),
            spend: formatCents(groupMetrics.spendCents, group.currency),
            attributedSales: formatCents(groupMetrics.attributedSalesCents, group.currency),
            acos: formatRatioPercent(groupMetrics.acos),
            roas: formatMetricNumber(groupMetrics.roas)
          }
        })
      }
    })
}

/**
 * 扫描关键词行中的零曝光 / 零点击 / 零归因订单异常，并输出调查方向与所需证据。
 *
 * @param {Record<string, unknown>|null|undefined} result 当前分析结果。
 * @returns {{ available: boolean, anomalies: Array<object>, message: string }} 异常诊断视图。
 */
export function buildKeywordAnomalies(result) {
  const groups = Array.isArray(result?.groups) ? result.groups : []
  const keywordGroups = groups.filter(
    (group) =>
      group &&
      typeof group === 'object' &&
      (group.dimension === 'keywords' || (result?.query?.dimension === 'keywords' && !group.dimension))
  )
  const anomalies = []
  for (const group of keywordGroups) {
    const metrics = group.metrics && typeof group.metrics === 'object' ? group.metrics : {}
    const info = group.group && typeof group.group === 'object' ? group.group : {}
    const impressions = Number(metrics.impressions)
    const clicks = Number(metrics.clicks)
    const orders = Number(metrics.attributedOrders)
    let anomalyCode = ''
    let anomalyLabel = ''
    let direction = ''
    let evidence = ''
    if (Number.isFinite(impressions) && impressions === 0) {
      anomalyCode = 'zero_impressions'
      anomalyLabel = '零曝光'
      direction = '曝光少：检查广告资格、出价、预算与市场需求'
      evidence = '广告资格与状态、出价与预算设置、类目需求与竞品出价'
    } else if (Number.isFinite(clicks) && clicks === 0) {
      anomalyCode = 'zero_clicks'
      anomalyLabel = '零点击'
      direction = '有曝光无点击：检查关键词/商品相关性、创意与广告位'
      evidence = '搜索词与投放词匹配度、主图/标题/价格、广告位与展示位置'
    } else if (Number.isFinite(orders) && orders === 0) {
      anomalyCode = 'zero_orders'
      anomalyLabel = '零归因订单'
      direction = '有点击无转化：检查详情页、价格、库存与商品适配；样本不足时继续观察'
      evidence = '详情页转化数据、价格与评价、库存与配送时效；累计点击与订单样本'
    } else {
      continue
    }
    anomalies.push({
      anomalyCode,
      anomalyLabel,
      keyword: formatText(info.keywordText, '（自动投放）'),
      matchType: formatText(info.matchType),
      currency: formatText(group.currency),
      window: `${formatInteger(group.attributionWindowDays)} 天`,
      direction,
      evidence
    })
  }
  return {
    available: keywordGroups.length > 0,
    anomalies,
    message: anomalies.length ? '' : '当前关键词未出现零曝光、零点击或零归因订单。'
  }
}

/** 维度选项。 */
export const ADS_DIMENSION_OPTIONS = Object.freeze([
  { value: 'keywords', label: '关键词（keywords）' },
  { value: 'search-terms', label: '搜索词（search-terms）' },
  { value: 'placement', label: '广告位（placement）' }
])

/** 维度中文名。 */
export const ADS_DIMENSION_LABELS = Object.freeze({
  keywords: '关键词',
  'search-terms': '搜索词',
  placement: '广告位'
})

/** 分析类型中文名。 */
export const ADS_ANALYSIS_KIND_LABELS = Object.freeze({
  analysis: '广告分析',
  drilldown: '异常下钻',
  decision: '诊断与决策'
})

/** 数据质量级别中文名与标签色。 */
export const ADS_QUALITY_LABELS = Object.freeze({
  warning: '警示',
  blocking: '阻断'
})

/** 数据质量级别标签色。 */
export const ADS_QUALITY_TAG_TYPES = Object.freeze({
  warning: 'warning',
  blocking: 'danger'
})

/** 归因窗口快捷选项。 */
export const ADS_WINDOW_OPTIONS = Object.freeze([
  { value: 7, label: '7 天' },
  { value: 14, label: '14 天' }
])

/** 币种下拉选项（暂时仅支持 USD / CNY，可清空表示全部）。 */
export const ADS_CURRENCY_OPTIONS = Object.freeze([
  { value: 'USD', label: 'USD' },
  { value: 'CNY', label: 'CNY' }
])

/** 广告分析演示案例：真实只读已验证的时间窗口，便于演示时点击填入。 */
export const ADS_DEMO_CASES = Object.freeze([
  Object.freeze({
    key: 'keywords_nov',
    label: '关键词 · 全币种全窗口（2025-11）',
    dimension: 'keywords',
    dateFrom: '2025-11-01',
    dateTo: '2025-11-30',
    currency: '',
    attributionWindowDays: null,
    note: '已验证 720 组，含花费环比 +38% 演示（真实分析约 32–35 次只读 GET）'
  }),
  Object.freeze({
    key: 'search_terms_nov',
    label: '搜索词 · 全币种全窗口（2025-11）',
    dimension: 'search-terms',
    dateFrom: '2025-11-01',
    dateTo: '2025-11-30',
    currency: '',
    attributionWindowDays: null,
    note: '已验证 720 组（同一窗口下钻/分析）'
  }),
  Object.freeze({
    key: 'keywords_nov_usd_7d',
    label: '关键词 · USD / 7 天归因',
    dimension: 'keywords',
    dateFrom: '2025-11-01',
    dateTo: '2025-11-30',
    currency: 'USD',
    attributionWindowDays: 7,
    note: '同一窗口，本地筛选币种 USD 与 7 天归因窗口'
  })
])

/**
 * 判断角色能否发起广告分析/实验（planner、buyer）。
 *
 * @param {string} role 当前角色。
 * @returns {boolean} 可发起返回 true。
 */
export function canRunAdsAnalysis(role) {
  return role === 'planner' || role === 'buyer'
}

/**
 * 判断角色是否可删除广告分析历史（仅 planner）。
 *
 * @param {string} role 当前角色。
 * @returns {boolean} 可删除返回 true。
 */
export function canDeleteAdsAnalysis(role) {
  return role === 'planner'
}

/**
 * 判断角色能否审批广告实验单（仅 planner）。
 *
 * @param {string} role 当前角色。
 * @returns {boolean} 可审批返回 true。
 */
export function canApproveAdsExperiment(role) {
  return role === 'planner'
}

/**
 * 去除字符串首尾空白；空串返回空字符串。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 清洗后的字符串。
 */
function clean(value) {
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}

/**
 * 校验广告分析表单并生成 camelCase 请求载荷。
 * 规则：日期必须成对且 dateFrom <= dateTo；归因窗口为正整数；其余筛选可选。
 *
 * @param {Record<string, unknown>|null|undefined} form 表单对象。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, unknown> }} 校验结果。
 */
export function validateAdsAnalysisForm(form) {
  const source = form && typeof form === 'object' ? form : {}
  const errors = {}
  const payload = {}
  const dimension =
    typeof source.dimension === 'string' && source.dimension.trim()
      ? source.dimension.trim()
      : 'keywords'
  payload.dimension = dimension
  const dateFrom = clean(source.dateFrom)
  const dateTo = clean(source.dateTo)
  if (dateFrom && !dateTo) errors.dateRange = '请同时选择开始和结束日期'
  if (!dateFrom && dateTo) errors.dateRange = '请同时选择开始和结束日期'
  if (dateFrom && dateTo && dateFrom > dateTo) {
    errors.dateRange = '开始日期不能晚于结束日期'
  }
  if (dateFrom && dateTo && !errors.dateRange) {
    payload.dateFrom = dateFrom
    payload.dateTo = dateTo
  }
  for (const [key, field] of [
    ['storeId', 'storeId'],
    ['campaignId', 'campaignId'],
    ['sku', 'sku']
  ]) {
    const value = clean(source[key])
    if (value) payload[field] = value
  }
  const currency = clean(source.currency)
  if (currency) payload.currency = currency.toUpperCase()
  if (source.attributionWindowDays !== undefined && source.attributionWindowDays !== null && source.attributionWindowDays !== '') {
    const parsed = Number(source.attributionWindowDays)
    if (!Number.isFinite(parsed) || parsed < 1 || !Number.isInteger(parsed)) {
      errors.attributionWindowDays = '归因窗口必须是正整数'
    } else {
      payload.attributionWindowDays = parsed
    }
  }
  return { valid: Object.keys(errors).length === 0, errors, payload }
}

/**
 * 构建广告分析历史分页查询参数。
 *
 * @param {{ page?: unknown, pageSize?: unknown }} [params] 分页参数。
 * @returns {{ page: number, pageSize: number }} 规范化参数。
 */
export function buildAdsAnalysisListQuery(params = {}) {
  const source = params && typeof params === 'object' ? params : {}
  const toInt = (value, fallback, min, max) => {
    const parsed = Number(value)
    if (!Number.isFinite(parsed) || parsed < min) return fallback
    return Math.min(Math.floor(parsed), max)
  }
  return {
    page: toInt(source.page, 1, 1, 100000),
    pageSize: toInt(source.pageSize, 10, 1, 100)
  }
}

/**
 * 把比率格式化为百分比（空值回退占位符）。
 *
 * @param {unknown} value 比率（0.125 表示 12.5%）。
 * @returns {string} 百分比文本。
 */
export function formatRatioPercent(value) {
  const number = Number(value)
  if (value === null || value === undefined || value === '' || !Number.isFinite(number)) {
    return EMPTY_TEXT
  }
  return `${formatNumber(number * 100, { maximumFractionDigits: 2 })}%`
}

/**
 * 格式化无量纲指标（ROAS / CPC）。
 *
 * @param {unknown} value 指标值。
 * @returns {string} 展示文本。
 */
export function formatMetricNumber(value) {
  return formatNumber(value, { maximumFractionDigits: 2 })
}

/**
 * 把分币金额格式化为币种金额。
 *
 * @param {unknown} cents 金额（分）。
 * @param {unknown} currency 币种。
 * @returns {string} 金额文本。
 */
export function formatCents(cents, currency) {
  const number = Number(cents)
  if (cents === null || cents === undefined || !Number.isFinite(number)) return EMPTY_TEXT
  return formatCurrency(number / 100, formatText(currency, 'CNY'))
}

/**
 * 整理单组指标为展示用格式化对象。
 *
 * @param {Record<string, unknown>|null|undefined} metrics 指标对象（camelCase）。
 * @returns {Record<string, string>} 格式化指标。
 */
export function formatAdsMetrics(metrics) {
  const source = metrics && typeof metrics === 'object' ? metrics : {}
  const currency = source.currency || 'USD'
  return {
    impressions: formatInteger(source.impressions),
    clicks: formatInteger(source.clicks),
    attributedOrders: formatInteger(source.attributedOrders),
    spend: formatCents(source.spendCents, source.currency || currency),
    attributedSales: formatCents(source.attributedSalesCents, source.currency || currency),
    ctr: formatRatioPercent(source.ctr),
    cpc: formatMetricNumber(source.cpc),
    cvr: formatRatioPercent(source.cvr),
    acos: formatRatioPercent(source.acos),
    roas: formatMetricNumber(source.roas)
  }
}

/**
 * 整理加权合计表格行（含错误行均值 ACOS 对比）。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析结果。
 * @returns {Array<Record<string, string>>} 加权合计行。
 */
export function buildWeightedRows(result) {
  const list = Array.isArray(result?.weightedAggregates) ? result.weightedAggregates : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const currency = typeof item.currency === 'string' ? item.currency : 'CNY'
      const metrics = item.metrics && typeof item.metrics === 'object' ? item.metrics : {}
      return {
        currency,
        window: `${formatInteger(item.attributionWindowDays)} 天`,
        groupCount: formatInteger(item.groupCount),
        impressions: formatInteger(metrics.impressions),
        clicks: formatInteger(metrics.clicks),
        attributedOrders: formatInteger(metrics.attributedOrders),
        spend: formatCents(metrics.spendCents, currency),
        attributedSales: formatCents(metrics.attributedSalesCents, currency),
        ctr: formatRatioPercent(metrics.ctr),
        cpc: formatMetricNumber(metrics.cpc),
        cvr: formatRatioPercent(metrics.cvr),
        acos: formatRatioPercent(metrics.acos),
        roas: formatMetricNumber(metrics.roas),
        rowMeanAcos: formatRatioPercent(item.rowMeanAcos)
      }
    })
}

/**
 * 生成维度分组行的展示标签。
 *
 * @param {Record<string, unknown>} group 分组字段。
 * @returns {string} 分组标签。
 */
function groupLabel(group) {
  const source = group && typeof group === 'object' ? group : {}
  const parts = []
  if (source.campaignId !== undefined && source.campaignId !== null) {
    parts.push(`活动 ${source.campaignId}`)
  }
  if (source.keywordText) parts.push(`关键词 ${source.keywordText}`)
  if (source.matchType) parts.push(`匹配 ${source.matchType}`)
  if (source.searchTerm) parts.push(`搜索词 ${source.searchTerm}`)
  if (source.placement) parts.push(`广告位 ${source.placement}`)
  return parts.length ? parts.join(' · ') : EMPTY_TEXT
}

/**
 * 整理指标分组表格行。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析结果。
 * @returns {Array<Record<string, string>>} 分组行。
 */
export function buildGroupRows(result) {
  const list = Array.isArray(result?.groups) ? result.groups : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const metrics = item.metrics && typeof item.metrics === 'object' ? item.metrics : {}
      return {
        groupKey: formatText(item.groupKey),
        groupLabel: groupLabel(item.group),
        dimensionLabel: ADS_DIMENSION_LABELS[item.dimension] || formatText(item.dimension),
        currency: formatText(item.currency),
        window: `${formatInteger(item.attributionWindowDays)} 天`,
        impressions: formatInteger(metrics.impressions),
        spend: formatCents(metrics.spendCents, item.currency),
        attributedSales: formatCents(metrics.attributedSalesCents, item.currency),
        ctr: formatRatioPercent(metrics.ctr),
        cpc: formatMetricNumber(metrics.cpc),
        cvr: formatRatioPercent(metrics.cvr),
        acos: formatRatioPercent(metrics.acos),
        roas: formatMetricNumber(metrics.roas),
        nullFlags: Array.isArray(metrics.nullFlags) && metrics.nullFlags.length
          ? metrics.nullFlags.join(', ')
          : EMPTY_TEXT,
        storeNames: Array.isArray(item.storeNames) && item.storeNames.length
          ? item.storeNames.join('、')
          : EMPTY_TEXT,
        skus: Array.isArray(item.skus) && item.skus.length ? item.skus.join('、') : EMPTY_TEXT,
        businessDates:
          Array.isArray(item.businessDates) && item.businessDates.length
            ? item.businessDates.join('、')
            : EMPTY_TEXT,
        factIds: Array.isArray(item.factIds) && item.factIds.length
          ? item.factIds.join('、')
          : EMPTY_TEXT,
        listingIds: Array.isArray(item.listingIds) && item.listingIds.length
          ? item.listingIds.join('、')
          : EMPTY_TEXT
      }
    })
}

/**
 * 整理数据质量警示列表。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析结果。
 * @returns {Array<{ code: string, severity: string, severityLabel: string, tagType: string, message: string }>} 警示列表。
 */
export function buildQualityItems(result) {
  const list = Array.isArray(result?.qualityIssues) ? result.qualityIssues : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const severity = typeof item.severity === 'string' ? item.severity : ''
      return {
        code: formatText(item.code),
        severity,
        severityLabel: ADS_QUALITY_LABELS[severity] || formatText(severity),
        tagType: ADS_QUALITY_TAG_TYPES[severity] || 'info',
        message: formatText(item.message)
      }
    })
}

/**
 * 整理拒绝/阻断记录列表。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析结果。
 * @returns {Array<{ code: string, message: string, alternative: string }>} 拒绝记录。
 */
export function buildRefusalItems(result) {
  const list = Array.isArray(result?.refusals) ? result.refusals : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => ({
      code: formatText(item.code),
      message: formatText(item.message),
      alternative: formatText(item.alternative)
    }))
}

/**
 * 整理被阻断的明细记录。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析结果。
 * @returns {Array<{ reasonCode: string, reasonLabel: string, message: string, detail: string }>} 阻断记录。
 */
export function buildBlockedRows(result) {
  const list = Array.isArray(result?.blockedRecords) ? result.blockedRecords : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const detail = item.detail && typeof item.detail === 'object' ? item.detail : {}
      const parts = []
      if (detail.campaign_id !== undefined && detail.campaign_id !== null) {
        parts.push(`活动 ${detail.campaign_id}`)
      }
      if (detail.keyword_text) parts.push(`关键词 ${detail.keyword_text}`)
      if (detail.search_term) parts.push(`搜索词 ${detail.search_term}`)
      if (detail.placement) parts.push(`广告位 ${detail.placement}`)
      if (detail.currency !== undefined && detail.currency !== null && detail.currency !== '') {
        parts.push(`币种 ${detail.currency}`)
      }
      if (detail.attribution_window_days !== undefined && detail.attribution_window_days !== null) {
        parts.push(`归因 ${detail.attribution_window_days} 天`)
      }
      return {
        reasonCode: formatText(item.reasonCode),
        reasonLabel:
          item.reasonCode === 'missing_currency'
            ? '币种缺失'
            : item.reasonCode === 'missing_attribution_window'
              ? '归因窗口缺失'
              : formatText(item.reasonCode),
        message: formatText(item.message),
        detail: parts.join(' · ') || EMPTY_TEXT
      }
    })
}

/**
 * 整理分析历史列表行。
 *
 * @param {{ items?: Array<Record<string, unknown>> }|null|undefined} data 分页响应。
 * @returns {Array<Record<string, string>>} 历史行。
 */
export function buildAnalysisListRows(data) {
  const items = Array.isArray(data?.items) ? data.items : []
  return items
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const filters = []
      if (item.dimension) filters.push(ADS_DIMENSION_LABELS[item.dimension] || item.dimension)
      if (item.dateFrom || item.dateTo) {
        filters.push(`${formatText(item.dateFrom, '')}~${formatText(item.dateTo, '')}`)
      }
      if (item.storeId) filters.push(`店铺 ${item.storeId}`)
      if (item.campaignId) filters.push(`活动 ${item.campaignId}`)
      if (item.sku) filters.push(`SKU ${item.sku}`)
      if (item.currency) filters.push(item.currency)
      if (item.attributionWindowDays) filters.push(`${item.attributionWindowDays} 天`)
      return {
        analysisId: formatText(item.analysisId),
        kindLabel: ADS_ANALYSIS_KIND_LABELS[item.kind] || formatText(item.kind),
        filterText: filters.join(' / ') || '默认筛选',
        groupCount: formatInteger(item.groupCount),
        warningCount: formatInteger(item.warningCount),
        createdBy: formatText(item.createdBy),
        createdAt: formatText(item.createdAt)
      }
    })
}

/** 经营模式选项。 */
export const ADS_OPERATING_MODE_OPTIONS = Object.freeze([
  { value: 'broad', label: '铺货' },
  { value: 'boutique', label: '精品' },
  { value: 'brand', label: '品牌' }
])

/** 经营模式中文名。 */
export const ADS_OPERATING_MODE_LABELS = Object.freeze({
  broad: '铺货',
  boutique: '精品',
  brand: '品牌'
})

/** 诊断与决策演示案例：点击填入决策表单，并自动从最新利润桥快照带入广告前贡献率。 */
export const ADS_DECISION_DEMO_CASES = Object.freeze([
  Object.freeze({
    key: 'stockout_boutique',
    label: '断货风险 · 精品模式（TEE-RD-XL）',
    sku: 'TEE-RD-XL',
    operatingMode: 'boutique',
    useProfitPrefill: true,
    availableDays: '5',
    availableStock: '120',
    dailySales: '24',
    replenishEta: '2025-12-15',
    brandTerms: 'pet water fountain, acme official',
    searchTerms: 'pet water fountain filter, cat water fountain',
    competitorTerms: 'competitor brand',
    restrictedTerms: '',
    productFitNotes: '适合家庭养宠场景',
    note: '演示 ACOS 低但可售仅够 5 天、补货 ETA 较晚时的联合决策卡'
  }),
  Object.freeze({
    key: 'scale_brand',
    label: '正常扩量 · 品牌模式（TEE-RD-XL）',
    sku: 'TEE-RD-XL',
    operatingMode: 'brand',
    useProfitPrefill: true,
    availableDays: '30',
    availableStock: '900',
    dailySales: '30',
    replenishEta: '2025-12-25',
    brandTerms: 'acme, acme official',
    searchTerms: '',
    competitorTerms: '',
    restrictedTerms: '',
    productFitNotes: '品牌词与通用词分开观察',
    note: '演示库存充足、可考虑扩量时的预算上限与经营模式建议'
  })
])

/** 实验单状态中文名与标签色。 */
export const ADS_EXPERIMENT_STATUS_LABELS = Object.freeze({
  pending_approval: '待审批',
  approved: '已通过',
  rejected: '已驳回'
})

export const ADS_EXPERIMENT_STATUS_TAG_TYPES = Object.freeze({
  pending_approval: 'warning',
  approved: 'success',
  rejected: 'danger'
})

/** 实验主因素（单变量）选项。 */
export const ADS_CHANGE_FACTOR_OPTIONS = Object.freeze([
  { value: 'bid', label: '竞价' },
  { value: 'budget', label: '预算' },
  { value: 'negative_keyword', label: '否定词' },
  { value: 'creative', label: '创意' },
  { value: 'listing_price', label: '售价' }
])

/** 实验对象类型选项。 */
export const ADS_OBJECT_TYPE_OPTIONS = Object.freeze([
  { value: 'campaign', label: '活动' },
  { value: 'keyword', label: '关键词' },
  { value: 'search_term', label: '搜索词' },
  { value: 'placement', label: '广告位' }
])

/** 单变量实验单演示案例：点击填入实验单表单，便于演示创建与审批流程。 */
export const ADS_EXPERIMENT_DEMO_CASES = Object.freeze([
  Object.freeze({
    key: 'bid_down_keyword',
    label: '关键词竞价下调 · 降无效花费',
    objectType: 'keyword',
    objectKey: 'pet water fountain',
    campaignId: '101',
    currentState: 'ACOS 24%，点击 4800，花费 $7,200',
    changeFactor: 'bid',
    primaryChange: '竞价下调 15%（仅改变竞价）',
    primaryMetric: 'acos',
    guardrailMetrics: 'clicks, attributed_orders, roas',
    budgetCapCents: 720000,
    stopLine: '点击连续 3 天下降 30% 或 ACOS 高于 30% 时停止',
    owner: '广告运营',
    rollbackAction: '恢复原竞价',
    reason: '降低无效花费，提升 ACOS 表现',
    observationWindow: '观察 7 天，期间不做其他改动',
    interferenceNotes: '无大促、无断货',
    observationLimits: ''
  }),
  Object.freeze({
    key: 'budget_up_campaign',
    label: '活动预算上调 · 扩量测试',
    objectType: 'campaign',
    objectKey: '演示活动-宠物饮水机',
    campaignId: '101',
    currentState: '日预算 $200，ACOS 24%，可售 30 天',
    changeFactor: 'budget',
    primaryChange: '日预算上调 20%（仅改变预算）',
    primaryMetric: 'roas',
    guardrailMetrics: 'clicks, attributed_orders, acos',
    budgetCapCents: 240000,
    stopLine: 'ROAS 低于 3.5 连续 3 天时停止',
    owner: '广告运营',
    rollbackAction: '恢复原日预算 $200',
    reason: '库存充足且广告前贡献率较高，测试扩量空间',
    observationWindow: '观察 14 天',
    interferenceNotes: '无大促',
    observationLimits: ''
  })
])

/**
 * 构建异常下钻请求体。
 *
 * @param {unknown} dimension 目标维度。
 * @returns {{ dimension: string }} 下钻请求体。
 */
export function buildDrilldownPayload(dimension) {
  const allowed = ADS_DIMENSION_OPTIONS.map((item) => item.value)
  const value = typeof dimension === 'string' ? dimension.trim() : ''
  return { dimension: allowed.includes(value) ? value : 'keywords' }
}

/**
 * 构建决策请求体：只保留非空且合法的字段。
 *
 * @param {Record<string, unknown>|null|undefined} form 决策表单。
 * @returns {Record<string, unknown>} 决策请求载荷。
 */
export function buildDecisionPayload(form) {
  const source = form && typeof form === 'object' ? form : {}
  const payload = {}
  const mode = clean(source.operatingMode)
  if (ADS_OPERATING_MODE_LABELS[mode]) payload.operatingMode = mode
  for (const [key, field] of [
    ['preAdContributionRate', 'preAdContributionRate'],
    ['availableStock', 'availableStock'],
    ['dailySales', 'dailySales'],
    ['availableDays', 'availableDays']
  ]) {
    const value = clean(source[key])
    if (value !== '') {
      const number = Number(value)
      if (Number.isFinite(number) && number >= 0) payload[field] = number
    }
  }
  for (const [key, field] of [
    ['replenishEta', 'replenishEta'],
    ['asOf', 'asOf'],
    ['owner', 'owner']
  ]) {
    const value = clean(source[key])
    if (value) payload[field] = value
  }
  for (const [key, field] of [
    ['brandTerms', 'brandTerms'],
    ['searchTerms', 'searchTerms'],
    ['competitorTerms', 'competitorTerms'],
    ['restrictedTerms', 'restrictedTerms'],
    ['productFitNotes', 'productFitNotes']
  ]) {
    const list = splitList(source[key])
    if (list.length) payload[field] = list
  }
  return payload
}

/**
 * 整理诊断方向表格行。
 *
 * @param {Record<string, unknown>|null|undefined} result 决策快照。
 * @returns {Array<Record<string, string>>} 诊断方向行。
 */
export function buildDiagnosisRows(result) {
  const diagnoses = Array.isArray(result?.diagnoses) ? result.diagnoses : []
  const rows = []
  for (const scope of diagnoses) {
    if (!scope || typeof scope !== 'object') continue
    const directions = Array.isArray(scope.directions) ? scope.directions : []
    for (const item of directions) {
      if (!item || typeof item !== 'object') continue
      rows.push({
        currency: formatText(scope.currency),
        window: `${formatInteger(scope.attributionWindowDays)} 天`,
        stage: formatText(item.stage),
        direction: formatText(item.direction),
        evidence: Array.isArray(item.requiredEvidence) && item.requiredEvidence.length
          ? item.requiredEvidence.map((x) => formatText(x)).join('；')
          : EMPTY_TEXT
      })
    }
  }
  return rows
}

/**
 * 整理观察截点展示数据（G2）：查询截止日、归因窗口与成熟度提示。
 *
 * @param {Record<string, unknown>|null|undefined} result 分析或决策快照。
 * @returns {{ available: boolean, dateTo: string, windowLabel: string, maturityNote: string }} 展示数据。
 */
export function buildObservationCutoffView(result) {
  const cutoff = result?.observationCutoff
  if (!cutoff || typeof cutoff !== 'object' || Array.isArray(cutoff)) {
    return { available: false, dateTo: EMPTY_TEXT, windowLabel: '未指定', maturityNote: '' }
  }
  const window = Number(cutoff.attributionWindowDays)
  return {
    available: true,
    dateTo: cutoff.dateTo ? String(cutoff.dateTo) : EMPTY_TEXT,
    windowLabel: Number.isFinite(window) && window > 0 ? `${window} 天` : '未指定',
    maturityNote: cutoff.maturityNote ? String(cutoff.maturityNote) : ''
  }
}

/**
 * 整理经营模式决策展示数据；未选择经营模式返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} operatingMode 决策快照中的 operatingMode。
 * @returns {{ modeLabel: string, suggestions: string[], goalDifferences: string[], note: string }|null} 展示数据。
 */
export function buildOperatingModeView(operatingMode) {
  if (!operatingMode || typeof operatingMode !== 'object' || Array.isArray(operatingMode)) {
    return null
  }
  const mode = typeof operatingMode.mode === 'string' ? operatingMode.mode : ''
  return {
    modeLabel: ADS_OPERATING_MODE_LABELS[mode] || formatText(mode),
    suggestions: Array.isArray(operatingMode.suggestions)
      ? operatingMode.suggestions.map((x) => formatText(x))
      : [],
    goalDifferences: Array.isArray(operatingMode.goalDifferences)
      ? operatingMode.goalDifferences.map((x) => formatText(x))
      : [],
    note: formatText(operatingMode.note, '')
  }
}

/**
 * 整理解释结果展示数据。
 *
 * @param {Record<string, unknown>|null|undefined} explanation 解释对象。
 * @returns {{ mode: string, modeLabel: string, text: string, guardedLabel: string, replacedClaims: string[], degraded: boolean, message: string }|null} 展示数据。
 */
export function buildExplanationView(explanation) {
  if (!explanation || typeof explanation !== 'object' || Array.isArray(explanation)) {
    return null
  }
  const mode = typeof explanation.mode === 'string' ? explanation.mode : ''
  const replaced = Array.isArray(explanation.replacedClaims)
    ? explanation.replacedClaims.map((x) => formatText(x))
    : []
  return {
    mode,
    modeLabel: mode === 'llm' ? 'LLM 解释' : '确定性模板',
    text: formatText(explanation.text),
    guardedLabel: explanation.guarded ? `已守卫替换：${replaced.join('、') || '是'}` : '',
    replacedClaims: replaced,
    degraded: Boolean(explanation.degraded),
    message: formatText(explanation.message, '')
  }
}

/**
 * 把逗号/顿号/换行分隔文本拆为去空去重数组。
 *
 * @param {unknown} value 原始值（数组或字符串）。
 * @returns {string[]} 清洗后的列表。
 */
function splitList(value) {
  if (Array.isArray(value)) {
    return [...new Set(value.map((item) => clean(item)).filter(Boolean))]
  }
  if (typeof value !== 'string') return []
  return [
    ...new Set(
      value
        .split(/[,，;；\n]/)
        .map((item) => item.trim())
        .filter(Boolean)
    )
  ]
}

/**
 * 校验并构建广告实验单载荷（单变量实验，字段 camelCase）。
 *
 * @param {Record<string, unknown>|null|undefined} form 实验单表单。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, unknown> }} 校验结果。
 */
export function validateExperimentForm(form) {
  const source = form && typeof form === 'object' ? form : {}
  const errors = {}
  const textFields = [
    ['objectType', '实验对象类型'],
    ['objectKey', '实验对象'],
    ['currentState', '现状'],
    ['changeFactor', '主因素'],
    ['primaryChange', '唯一主改动'],
    ['primaryMetric', '主指标'],
    ['stopLine', '停止线'],
    ['owner', '负责人'],
    ['rollbackAction', '回退动作'],
    ['reason', '为什么改'],
    ['observationWindow', '观察多久']
  ]
  const payload = {}
  for (const [key, label] of textFields) {
    const value = clean(source[key])
    if (!value) {
      errors[key] = `请填写${label}`
    } else {
      payload[key] = value
    }
  }
  const guardrails = splitList(source.guardrailMetrics)
  if (!guardrails.length) {
    errors.guardrailMetrics = '至少填写一个守护指标'
  } else {
    payload.guardrailMetrics = guardrails
  }
  const budget = Number(source.budgetCapCents)
  if (
    source.budgetCapCents === undefined ||
    source.budgetCapCents === null ||
    source.budgetCapCents === '' ||
    !Number.isFinite(budget) ||
    budget < 0 ||
    !Number.isInteger(budget)
  ) {
    errors.budgetCapCents = '预算上限必须是非负整数（分）'
  } else {
    payload.budgetCapCents = budget
  }
  const campaignId = clean(source.campaignId)
  if (campaignId) payload.campaignId = campaignId
  const notes = splitList(source.interferenceNotes)
  if (notes.length) payload.interferenceNotes = notes
  const limits = splitList(source.observationLimits)
  if (limits.length) payload.observationLimits = limits
  return { valid: Object.keys(errors).length === 0, errors, payload }
}

/**
 * 构建实验单列表分页查询参数。
 *
 * @param {{ page?: unknown, pageSize?: unknown }} [params] 分页参数。
 * @returns {{ page: number, pageSize: number }} 规范化参数。
 */
export function buildExperimentQuery(params = {}) {
  return buildAdsAnalysisListQuery(params)
}

/**
 * 整理实验单列表行。
 *
 * @param {{ items?: Array<Record<string, unknown>> }|null|undefined} data 分页响应。
 * @returns {Array<Record<string, string>>} 展示行。
 */
export function buildExperimentRows(data) {
  const items = Array.isArray(data?.items) ? data.items : []
  return items
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const status = typeof item.status === 'string' ? item.status : ''
      const objectLabel = ADS_OBJECT_TYPE_OPTIONS.find((o) => o.value === item.objectType)?.label
      const factorLabel = ADS_CHANGE_FACTOR_OPTIONS.find((o) => o.value === item.changeFactor)?.label
      return {
        experimentId: formatText(item.experimentId),
        objectLabel: `${objectLabel || formatText(item.objectType)}：${formatText(item.objectKey)}`,
        factorLabel: factorLabel || formatText(item.changeFactor),
        primaryChange: formatText(item.primaryChange),
        primaryMetric: formatText(item.primaryMetric),
        status,
        statusLabel: ADS_EXPERIMENT_STATUS_LABELS[status] || formatText(status),
        statusTagType: ADS_EXPERIMENT_STATUS_TAG_TYPES[status] || 'info',
        owner: formatText(item.owner),
        createdBy: formatText(item.createdBy),
        createdAt: formatDateTime(item.createdAt),
        decidedBy: formatText(item.decidedBy),
        decidedAt: formatDateTime(item.decidedAt),
        decisionNote: formatText(item.decisionNote)
      }
    })
}

/**
 * 整理预算上限表格行（FR-063）。
 *
 * @param {Record<string, unknown>|null|undefined} result 决策快照。
 * @returns {Array<Record<string, string>>} 预算上限行。
 */
export function buildBudgetCapRows(result) {
  const list = Array.isArray(result?.budgetCaps) ? result.budgetCaps : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => ({
      currency: formatText(item.currency),
      rate: formatRatioPercent(item.preAdContributionRate),
      attributedSales: formatCents(item.attributedSalesCents, item.currency),
      budgetCap: formatCents(item.budgetCapCents, item.currency),
      assumptions: Array.isArray(item.assumptions)
        ? item.assumptions.map((x) => formatText(x)).join('；')
        : EMPTY_TEXT
    }))
}

/**
 * 整理库存与广告联合决策卡展示数据（FR-064）。
 *
 * @param {Record<string, unknown>|null|undefined} result 决策快照。
 * @returns {Record<string, unknown>|null} 展示数据；无决策卡返回 null。
 */
export function buildInventoryCardView(result) {
  const card = result?.inventoryDecisionCard
  if (!card || typeof card !== 'object' || Array.isArray(card)) return null
  const risk = typeof card.stockoutRisk === 'string' ? card.stockoutRisk : ''
  const riskLabels = { low: '低', medium: '中', high: '高', unknown: '未知' }
  const riskTagTypes = { low: 'success', medium: 'warning', high: 'danger', unknown: 'info' }
  return {
    availableDays:
      card.availableDays === null || card.availableDays === undefined
        ? EMPTY_TEXT
        : `${formatNumber(card.availableDays, { maximumFractionDigits: 2 })} 天`,
    replenishEta: formatDate(card.replenishEta),
    daysUntilEta:
      card.daysUntilEta === null || card.daysUntilEta === undefined
        ? EMPTY_TEXT
        : `${formatInteger(card.daysUntilEta)} 天`,
    stockoutRiskLabel: riskLabels[risk] || formatText(risk),
    stockoutRiskTagType: riskTagTypes[risk] || 'info',
    owner: formatText(card.owner),
    options: Array.isArray(card.options)
      ? card.options
          .filter((item) => item && typeof item === 'object')
          .map((item) => ({
            action: formatText(item.action),
            impact: formatText(item.impact),
            owner: formatText(item.owner)
          }))
      : [],
    notes: Array.isArray(card.notes) ? card.notes.map((x) => formatText(x)) : []
  }
}

/**
 * 整理品牌词/非品牌词分离展示数据（FR-068）。
 *
 * @param {Record<string, unknown>|null|undefined} result 决策快照。
 * @returns {Record<string, unknown>|null} 展示数据；未请求该分析项返回 null。
 */
export function buildBrandSeparationView(result) {
  const sep = result?.brandSeparation
  if (!sep || typeof sep !== 'object' || Array.isArray(sep)) return null
  const rows = []
  const scopes = Array.isArray(sep.scopes) ? sep.scopes : []
  for (const scope of scopes) {
    if (!scope || typeof scope !== 'object') continue
    const currency = formatText(scope.currency)
    const window = `${formatInteger(scope.attributionWindowDays)} 天`
    for (const [segment, weighted] of [
      ['品牌词', scope.brand],
      ['非品牌词', scope.nonBrand]
    ]) {
      if (!weighted || typeof weighted !== 'object') continue
      const metrics = weighted.metrics && typeof weighted.metrics === 'object' ? weighted.metrics : {}
      rows.push({
        currency,
        window,
        segment,
        groupCount: formatInteger(weighted.groupCount),
        spend: formatCents(metrics.spendCents, scope.currency),
        attributedSales: formatCents(metrics.attributedSalesCents, scope.currency),
        acos: formatRatioPercent(metrics.acos),
        roas: formatMetricNumber(metrics.roas),
        rowMeanAcos: formatRatioPercent(weighted.rowMeanAcos)
      })
    }
  }
  return {
    applicable: Boolean(sep.applicable),
    brandTerms: Array.isArray(sep.brandTerms) ? sep.brandTerms.map((x) => formatText(x)) : [],
    note: formatText(sep.note, ''),
    interpretation: Array.isArray(sep.interpretation)
      ? sep.interpretation.map((x) => formatText(x))
      : [],
    evidenceRequired: Array.isArray(sep.evidenceRequired)
      ? sep.evidenceRequired.map((x) => formatText(x))
      : [],
    rows
  }
}

/** 搜索词合规线索中文名。 */
export const ADS_SEARCH_TERM_FLAG_LABELS = Object.freeze({
  possible_competitor_trademark: '疑似竞品商标线索',
  possible_restricted_expression: '疑似禁限用表述线索'
})

/**
 * 整理搜索词审核边界展示数据（FR-069）。
 *
 * @param {Record<string, unknown>|null|undefined} result 决策快照。
 * @returns {Record<string, unknown>|null} 展示数据；未请求该分析项返回 null。
 */
export function buildSearchTermReviewView(result) {
  const review = result?.searchTermReview
  if (!review || typeof review !== 'object' || Array.isArray(review)) return null
  const status = typeof review.status === 'string' ? review.status : ''
  const items = Array.isArray(review.items) ? review.items : []
  return {
    status,
    statusLabel: status === 'flagged' ? '有合规线索，需人工复核' : '无适用规则，转人工复核',
    statusTagType: status === 'flagged' ? 'warning' : 'info',
    note: formatText(review.note, ''),
    escalation: formatText(review.escalation, ''),
    rows: items
      .filter((item) => item && typeof item === 'object')
      .map((item) => ({
        term: formatText(item.term),
        statusLabel: item.status === 'flagged' ? '有合规线索' : '转人工复核',
        flags: Array.isArray(item.flags) && item.flags.length
          ? item.flags
              .map((flag) => ADS_SEARCH_TERM_FLAG_LABELS[flag] || formatText(flag))
              .join('、')
          : EMPTY_TEXT,
        note: formatText(item.note)
      }))
  }
}

/**
 * 载入历史快照时还原页面状态：决策类快照还原为决策结果，已保存解释一并还原。
 *
 * @param {unknown} snapshot GET /analyses/{id} 返回的快照。
 * @returns {{ decisionResult: Record<string, unknown>|null, explanation: Record<string, unknown>|null }} 还原后的决策结果与解释。
 */
export function resolveLoadedSnapshotState(snapshot) {
  if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) {
    return { decisionResult: null, explanation: null }
  }
  const decisionResult = snapshot.kind === 'decision' ? snapshot : null
  const rawExplanation = snapshot.explanation
  const explanation =
    rawExplanation && typeof rawExplanation === 'object' && !Array.isArray(rawExplanation)
      ? rawExplanation
      : null
  return { decisionResult, explanation }
}

/**
 * 解析「生成解释」的目标快照 ID：优先刚生成的决策快照，否则当前载入的分析/决策快照。
 *
 * @param {Record<string, unknown>|null|undefined} result 当前载入的分析快照。
 * @param {Record<string, unknown>|null|undefined} decisionResult 刚生成的决策结果。
 * @returns {string} 目标快照 ID；无有效 ID 时返回空字符串。
 */
export function resolveExplainTargetId(result, decisionResult) {
  for (const candidate of [decisionResult, result]) {
    if (candidate && typeof candidate === 'object' && !Array.isArray(candidate)) {
      const id = clean(candidate.analysisId)
      if (id) return id
    }
  }
  return ''
}

/**
 * 判断值是否为有限数字（拒绝空串、布尔、null/undefined）。
 *
 * @param {unknown} value 待判断值。
 * @returns {boolean} 是有限数字返回 true。
 */
function isFiniteNumber(value) {
  if (value === null || value === undefined || value === '' || typeof value === 'boolean') {
    return false
  }
  return Number.isFinite(Number(value))
}

/**
 * 校验 YYYY-MM-DD 日期字符串是否为真实存在的日历日期。
 *
 * @param {unknown} value 日期字符串。
 * @returns {boolean} 合法返回 true。
 */
function isValidIsoDate(value) {
  if (typeof value !== 'string') return false
  const trimmed = value.trim()
  if (!/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return false
  const parsed = new Date(`${trimmed}T00:00:00Z`)
  if (Number.isNaN(parsed.getTime())) return false
  return parsed.toISOString().slice(0, 10) === trimmed
}

/**
 * 第 197 轮 G8：把供应链只读试算结果转为广告决策卡表单预填值（前端组合，不伪造）。
 *
 * 口径：availableStock = onHand + fba（可售口径）；dailySales = dailyAvg；
 * availableDays = (onHand + fba) ÷ dailyAvg（dailyAvg 缺失或 ≤0 不产出并警告）；
 * replenishEta = targetArrivalDate（观察日 + 交期 = 今日下追单最早到货）。
 * 试算停止、缺字段或日期非法时相应字段不产出（返回 undefined）并写入 warnings。
 *
 * @param {Record<string, unknown>|null|undefined} demo 供应链试算响应（GET /supply-chain/decisions/demo）。
 * @returns {{ stopped: boolean, availableStock?: number, dailySales?: number, availableDays?: number, replenishEta?: string, sourceNote: string, warnings: string[] }} 预填结果。
 */
export function buildInventoryPrefillFromDecision(demo) {
  const source = demo && typeof demo === 'object' && !Array.isArray(demo) ? demo : null
  const result = { stopped: false, sourceNote: '', warnings: [] }
  if (!source) {
    result.warnings.push('供应链试算未返回数据，未带入库存与补货信息')
    return result
  }
  const stopCode = source.stopCondition ? String(source.stopCondition) : ''
  // 第 202 轮 O197-1：供应商/预算阶段停止时 decision 已构建，库存侧数据仍有效
  const supplierSideStop =
    stopCode !== '' &&
    (stopCode === 'no_compliant_supplier' || stopCode === 'budget_conflict')
  if (stopCode && !supplierSideStop) {
    result.stopped = true
    const label = STOP_REASON_LABELS[stopCode]
    result.warnings.push(`供应链试算已停止（${label || stopCode}），未带入库存与补货数据`)
    return result
  }
  if (supplierSideStop) {
    result.stopped = true
    const label = STOP_REASON_LABELS[stopCode]
    result.warnings.push(
      `供应链试算在供应商侧停止（${label || stopCode}）——库存侧数据仍带入，补货 ETA 未产出`
    )
  }
  if (!supplierSideStop) {
    const asOf = typeof source.asOf === 'string' && source.asOf.trim() ? source.asOf.trim() : ''
    result.sourceNote = `补货 ETA = 观察日 + 交期，即今日下追单最早到货；来源：供应链试算（观察日 ${asOf || '—'}）`
  }

  let availableStock
  if (isFiniteNumber(source.onHand) && isFiniteNumber(source.fba)) {
    availableStock = Number(source.onHand) + Number(source.fba)
    result.availableStock = availableStock
  } else {
    result.warnings.push('缺少库存字段（onHand/fba），可售库存未带入')
  }

  if (!isFiniteNumber(source.dailyAvg)) {
    result.warnings.push('无销量数据，覆盖天数不可算')
  } else {
    const dailyAvg = Number(source.dailyAvg)
    if (dailyAvg < 0) {
      result.warnings.push('无销量数据，覆盖天数不可算')
    } else {
      result.dailySales = dailyAvg
      if (dailyAvg > 0 && availableStock !== undefined) {
        // 覆盖天数保留 4 位小数，避免输入框出现长浮点尾数
        result.availableDays = Number((availableStock / dailyAvg).toFixed(4))
      } else if (dailyAvg === 0) {
        result.warnings.push('无销量数据，覆盖天数不可算')
      }
    }
  }

  const rawEta = source.targetArrivalDate
  if (supplierSideStop) {
    // 供应商侧停止即便 targetArrivalDate 有效也不产出 ETA；缺失/非法走既有 warning 分支
    if (rawEta === null || rawEta === undefined || rawEta === '') {
      result.warnings.push('缺少目标到货日期，补货 ETA 未带入')
    } else if (!isValidIsoDate(rawEta)) {
      result.warnings.push('目标到货日期非法，补货 ETA 未带入')
    }
  } else if (rawEta === null || rawEta === undefined || rawEta === '') {
    result.warnings.push('缺少目标到货日期，补货 ETA 未带入')
  } else if (!isValidIsoDate(rawEta)) {
    result.warnings.push('目标到货日期非法，补货 ETA 未带入')
  } else {
    result.replenishEta = String(rawEta).trim()
  }
  return result
}

/**
 * 第 202 轮 O197-1：判断预填结果是否实际产出了任意表单字段（用于供应商侧停止时决定是否应用预填）。
 *
 * @param {Record<string, unknown>|null|undefined} prefill 预填结果。
 * @returns {boolean} 至少一个字段有效返回 true。
 */
export function hasInventoryPrefillValues(prefill) {
  if (!prefill || typeof prefill !== 'object') return false
  return ['availableStock', 'dailySales', 'availableDays', 'replenishEta'].some(
    (key) => prefill[key] !== undefined && prefill[key] !== null && prefill[key] !== ''
  )
}

/**
 * 第 197 轮 G8：只把预填结果中实际产出的字段写入决策表单，其余字段保留用户手工值。
 *
 * @param {Record<string, unknown>} form 当前决策表单。
 * @param {Record<string, unknown>|null|undefined} prefill buildInventoryPrefillFromDecision 的结果。
 * @returns {{ availableDays: unknown, availableStock: unknown, dailySales: unknown, replenishEta: unknown }} 合并后的四字段。
 */
export function applyInventoryPrefill(form, prefill) {
  const source = form && typeof form === 'object' ? form : {}
  const incoming = prefill && typeof prefill === 'object' ? prefill : {}
  const next = {
    availableDays: source.availableDays,
    availableStock: source.availableStock,
    dailySales: source.dailySales,
    replenishEta: source.replenishEta
  }
  for (const key of ['availableDays', 'availableStock', 'dailySales', 'replenishEta']) {
    const value = incoming[key]
    if (value !== undefined && value !== null && value !== '') {
      next[key] = value
    }
  }
  return next
}

/**
 * 第 199 轮 4②：从最新利润桥快照详情提取广告前贡献率，预填广告决策卡。
 *
 * 口径：利润桥 contributionProfit 不扣广告费（advertising_fee 为 not_deducted），
 * 其 contributionRate 即「广告前」口径，与决策卡定义一致；两端均为 0~1 小数字符串，
 * 不做单位换算，仅校验合法范围 [0, 1]——缺失/不可解析/越界时不产出、不伪造、不裁剪。
 *
 * @param {Record<string, unknown>|null|undefined} record 利润桥快照详情（GET /profit-recon/analyses/{id}）。
 * @returns {{ value?: string, sourceNote?: string, warnings: string[] }} 预填结果（失败时仅有 warnings）。
 */
export function buildContributionPrefillFromProfit(record) {
  const result = { warnings: [] }
  if (!record || typeof record !== 'object' || Array.isArray(record)) {
    result.warnings.push('未读取到利润桥快照，未带入广告前贡献率')
    return result
  }
  const analysis = record.result && typeof record.result === 'object' && !Array.isArray(record.result)
    ? record.result
    : {}
  const raw = analysis.contributionRate
  if (raw === null || raw === undefined || (typeof raw === 'string' && !raw.trim())) {
    result.warnings.push('最新利润桥快照缺失贡献率（可能成本或汇率不完整），未带入')
    return result
  }
  const text = typeof raw === 'string' ? raw.trim() : typeof raw === 'number' ? String(raw) : ''
  const value = Number(text)
  if (!text || !Number.isFinite(value)) {
    result.warnings.push('利润桥贡献率不可解析，未带入')
    return result
  }
  if (value < 0 || value > 1) {
    result.warnings.push(`利润桥贡献率 ${text} 不在 [0,1] 范围，未带入（不做裁剪或换算）`)
    return result
  }
  const params = record.params && typeof record.params === 'object' && !Array.isArray(record.params)
    ? record.params
    : {}
  const skuText = Array.isArray(params.skus)
    ? params.skus.map((item) => formatText(item)).join('、')
    : formatText(params.sku)
  const start = params.start || record.businessDate || EMPTY_TEXT
  const end = params.end || record.asOfDate || EMPTY_TEXT
  const currency = typeof analysis.currency === 'string' && analysis.currency
    ? analysis.currency
    : EMPTY_TEXT
  const id = record.id || analysis.analysisId || EMPTY_TEXT
  result.value = text
  result.sourceNote = `来自最新利润桥快照 ${id}（期间 ${start}~${end}，SKU ${skuText}，币种 ${currency}）：贡献率即广告前口径（advertising_fee 未扣）；原值 ${text}，不做单位换算`
  return result
}

/**
 * 第 202 轮 G7：整理花费环比对照（ADS-002）展示视图。
 *
 * 降级（available=false）/旧快照无键/无行时返回 null（不渲染）；仅呈现两期事实变化，
 * 不输出「浪费/正常」判定。
 *
 * @param {Record<string, unknown>|null|undefined} result 广告分析结果快照。
 * @returns {{ rows: Array<Record<string, string>>, note: string, currentWindow: string, previousWindow: string }|null} 展示视图。
 */
export function buildSpendPeriodComparisonView(result) {
  const comparison = result && typeof result === 'object' ? result.spendPeriodComparison : null
  if (
    !comparison ||
    typeof comparison !== 'object' ||
    Array.isArray(comparison) ||
    comparison.available !== true
  ) {
    return null
  }
  const formatPctChange = (value) => {
    if (value === null || value === undefined || value === '') return EMPTY_TEXT
    const number = Number(value)
    if (!Number.isFinite(number)) return EMPTY_TEXT
    const sign = number > 0 ? '+' : ''
    return `${sign}${number.toFixed(2)}%`
  }
  const formatWindow = (window) => {
    if (!window || typeof window !== 'object') return EMPTY_TEXT
    if (!window.from || !window.to) return EMPTY_TEXT
    return `${window.from}~${window.to}`
  }
  const rows = (Array.isArray(comparison.rows) ? comparison.rows : [])
    .filter((row) => row && typeof row === 'object')
    .map((row) => ({
      currency: formatText(row.currency),
      window: `${formatInteger(row.attributionWindowDays)} 天`,
      spendCurrent: formatCents(row.spendCurrent, row.currency),
      spendPrevious: formatCents(row.spendPrevious, row.currency),
      spendChange: formatPctChange(row.spendChangePct),
      attributedSalesCurrent: formatCents(row.attributedSalesCurrent, row.currency),
      attributedSalesPrevious: formatCents(row.attributedSalesPrevious, row.currency),
      attributedSalesChange: formatPctChange(row.attributedSalesChangePct)
    }))
  if (!rows.length) return null
  return {
    rows,
    note: comparison.note ? String(comparison.note) : '',
    currentWindow: formatWindow(comparison.currentWindow),
    previousWindow: formatWindow(comparison.previousWindow)
  }
}
