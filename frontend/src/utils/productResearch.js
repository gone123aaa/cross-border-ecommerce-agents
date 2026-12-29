/**
 * 选品调研纯函数：枚举标签与标签色、表单校验、步骤进度、来源降级标识、
 * 关键指标提取与 ECharts 趋势/竞品价格/评分雷达配置。
 * 不依赖 Vue / Element Plus / ECharts 运行时，便于用 Node 内置测试运行器直接测试。
 */
import {
  EMPTY_TEXT,
  formatCurrency,
  formatDateTime,
  formatInteger,
  formatNumber,
  formatText
} from './format.js'
import { PERMISSIONS, hasPermission } from './permission.js'
import { buildPageQuery, labelOf, tagTypeOf } from './supplyChain.js'

/** 目标站点中文名映射（标明亚马逊站点）。 */
export const MARKETPLACE_LABELS = Object.freeze({
  US: '亚马逊美国站',
  UK: '亚马逊英国站',
  DE: '亚马逊德国站',
  JP: '亚马逊日本站',
  CA: '亚马逊加拿大站'
})

/** 目标站点下拉选项，顺序与后端枚举一致。 */
export const MARKETPLACE_OPTIONS = Object.freeze(
  ['US', 'UK', 'DE', 'JP', 'CA'].map((value) => ({ value, label: MARKETPLACE_LABELS[value] }))
)

/** 识别意图中文名映射。 */
export const RESEARCH_INTENT_LABELS = Object.freeze({
  full_pipeline: '全流程调研',
  market_overview: '市场概览',
  trend: '趋势分析',
  category: '类目穿透',
  competitor: '竞品分析',
  review: '评论分析',
  keyword: '关键词研究',
  profit: '利润测算',
  supplier: '供应商寻源',
  score: '综合评分',
  qna: '通用问答'
})

/** 执行路径中文名映射。 */
export const RESEARCH_PATH_LABELS = Object.freeze({
  pipeline: '九步 Pipeline',
  single_step: '单工具分析',
  qna: '通用问答'
})

/** 九步 Pipeline 固定顺序。 */
export const RESEARCH_STEP_ORDER = Object.freeze([
  'market_overview',
  'trend',
  'category',
  'competitor',
  'review',
  'keyword',
  'profit',
  'supplier',
  'score'
])

/** Pipeline 步骤中文名映射。 */
export const RESEARCH_STEP_LABELS = Object.freeze({
  market_overview: '市场概览',
  trend: '趋势分析',
  category: '类目穿透',
  competitor: '竞品分析',
  review: '评论分析',
  keyword: '关键词研究',
  profit: '利润测算',
  supplier: '供应商寻源',
  score: '综合评分'
})

/** 运行状态中文名与标签色。 */
/** 选品调研数据源选项（发起表单）。 */
export const RESEARCH_DATA_SOURCE_OPTIONS = Object.freeze([
  Object.freeze({ value: 'auto', label: '自动（优先 OKData，空结果回退现有抓取）' }),
  Object.freeze({ value: 'okdata', label: '仅 OKData（不调现有抓取）' }),
  Object.freeze({ value: 'scraper', label: '现有抓取（不调 OKData）' })
])

/**
 * 11 个选品调研模拟问题（来源：docs/01_选品调研九步流程业务说明.md），
 * 用于发起页演示时一键填入问题输入框。
 */
export const RESEARCH_DEMO_QUESTIONS = Object.freeze([
  Object.freeze({
    key: 'full_pipeline',
    index: 1,
    label: '完整调研',
    question:
      '我想在亚马逊美国站卖宠物饮水机，请做一次完整的选品调研，看看还有没有市场机会，值不值得做？'
  }),
  Object.freeze({
    key: 'market_overview',
    index: 2,
    label: '市场概览',
    question: '亚马逊美国站宠物饮水机的市场规模有多大？月销量和平均售价是多少？'
  }),
  Object.freeze({
    key: 'trend',
    index: 3,
    label: '趋势分析',
    question: '亚马逊美国站宠物饮水机过去 12 个月的销量趋势如何？有没有明显的淡旺季？'
  }),
  Object.freeze({
    key: 'competitor',
    index: 4,
    label: '竞品分析',
    question: '亚马逊美国站宠物饮水机有哪些主要竞品？排名前十的竞品分别卖多少钱？'
  }),
  Object.freeze({
    key: 'profit',
    index: 5,
    label: '利润测算',
    question:
      '宠物饮水机采购成本为 40 元人民币，在亚马逊美国站售价 29.99 美元，扣除佣金、物流和 FBA 费用后，净利润是多少？'
  }),
  Object.freeze({
    key: 'keyword',
    index: 6,
    label: '关键词研究',
    question: '亚马逊美国站宠物饮水机有哪些高搜索量、低竞争度的关键词和长尾搜索词？'
  }),
  Object.freeze({
    key: 'review',
    index: 7,
    label: '评论分析',
    question: '亚马逊美国站宠物饮水机的差评主要集中在哪些方面？消费者有哪些尚未解决的痛点？'
  }),
  Object.freeze({
    key: 'supplier',
    index: 8,
    label: '供应商寻源',
    question:
      '帮我在 1688 上寻找适合亚马逊美国站的宠物饮水机供应商，采购单价不超过 50 元人民币，起订量不超过 100 件。'
  }),
  Object.freeze({
    key: 'category',
    index: 9,
    label: '类目穿透',
    question: '亚马逊美国站宠物饮水机属于哪个类目？请列出从一级类目到末级子类目的完整结构。'
  }),
  Object.freeze({
    key: 'score',
    index: 10,
    label: '综合评分',
    question: '请给亚马逊美国站的宠物饮水机做一个选品综合评分，满分 100 分，并说明各项得分理由。'
  }),
  Object.freeze({
    key: 'qna',
    index: 11,
    label: '通用问答',
    question: '亚马逊的 ASIN 和 SKU 有什么区别？请举例说明。'
  })
])

/** 可选分析维度（利润 / 评分 / 报告始终执行）。 */
export const RESEARCH_STEP_OPTIONS = Object.freeze([
  Object.freeze({ value: 'market_overview', label: '市场概览' }),
  Object.freeze({ value: 'trend', label: '趋势分析' }),
  Object.freeze({ value: 'category', label: '类目穿透' }),
  Object.freeze({ value: 'competitor', label: '竞品分析' }),
  Object.freeze({ value: 'review', label: '评论分析' }),
  Object.freeze({ value: 'keyword', label: '关键词研究' }),
  Object.freeze({ value: 'supplier', label: '供应商寻源' })
])

/** 海外补充数据源选项（通过 OKData 获取）。 */
export const OVERSEAS_SOURCE_OPTIONS = Object.freeze([
  Object.freeze({ value: 'walmart', label: 'Walmart 商品搜索 / 畅销榜' }),
  Object.freeze({ value: 'ebay', label: 'eBay 近 7 天已售' }),
  Object.freeze({ value: 'tiktok_shop', label: 'TikTok Shop 热卖榜 / 搜索' })
])

export const RESEARCH_RUN_STATUS_LABELS = Object.freeze({
  running: '运行中',
  completed: '已完成',
  stopped: '已停止',
  failed: '失败'
})

export const RESEARCH_RUN_STATUS_TAG_TYPES = Object.freeze({
  running: 'primary',
  completed: 'success',
  stopped: 'warning',
  failed: 'danger'
})

/** 步骤状态中文名与标签色。 */
export const RESEARCH_STEP_STATUS_LABELS = Object.freeze({
  pending: '等待中',
  running: '执行中',
  completed: '已完成',
  failed: '失败',
  skipped: '已跳过'
})

export const RESEARCH_STEP_STATUS_TAG_TYPES = Object.freeze({
  pending: 'info',
  running: 'primary',
  completed: 'success',
  failed: 'danger',
  skipped: 'info'
})

/** 数据来源中文名与标签色（兜底/混合来源需要显式标识）。 */
export const DATA_SOURCE_LABELS = Object.freeze({
  live: '实时数据',
  fallback: '兜底数据',
  mixed: '混合来源',
  none: '无外部数据'
})

export const DATA_SOURCE_TAG_TYPES = Object.freeze({
  live: 'success',
  fallback: 'warning',
  mixed: 'warning',
  none: 'info'
})

/** 置信度中文名与标签色。 */
export const CONFIDENCE_LABELS = Object.freeze({
  high: '高置信度',
  medium: '中置信度',
  low: '低置信度'
})

export const CONFIDENCE_TAG_TYPES = Object.freeze({
  high: 'success',
  medium: 'warning',
  low: 'danger'
})

/** 提前终止原因中文名与标签色。 */
export const RESEARCH_STOP_REASON_LABELS = Object.freeze({
  trend_down: '趋势下行',
  profit_below_target: '利润率低于目标',
  llm_budget_exceeded: 'LLM 调用预算已用尽'
})

export const RESEARCH_STOP_REASON_TAG_TYPES = Object.freeze({
  trend_down: 'danger',
  profit_below_target: 'danger',
  llm_budget_exceeded: 'warning'
})

/** 趋势方向中文名映射。 */
export const TREND_DIRECTION_LABELS = Object.freeze({
  up: '上升',
  stable: '平稳',
  down: '下降'
})

/** 综合推荐中文名与标签色。 */
export const RECOMMENDATION_LABELS = Object.freeze({
  go: '建议进入',
  caution: '谨慎评估',
  abandon: '建议放弃'
})

export const RECOMMENDATION_TAG_TYPES = Object.freeze({
  go: 'success',
  caution: 'warning',
  abandon: 'danger'
})

/** 综合等级标签色。 */
export const GRADE_TAG_TYPES = Object.freeze({
  A: 'success',
  B: 'primary',
  C: 'warning',
  D: 'danger'
})

/** 综合评分五个维度固定顺序与中文名。 */
export const SCORE_DIMENSION_ORDER = Object.freeze([
  'market_demand',
  'trend',
  'competition',
  'profit',
  'supply_chain'
])

export const SCORE_DIMENSION_LABELS = Object.freeze({
  market_demand: '市场需求',
  trend: '趋势',
  competition: '竞争',
  profit: '盈利能力',
  supply_chain: '供应链'
})

/** 评分类步骤 data 经接口层递归转 camelCase 后的维度键映射（兼容 snake_case 输入）。 */
const SCORE_DIMENSION_API_KEYS = Object.freeze({
  market_demand: 'marketDemand',
  trend: 'trend',
  competition: 'competition',
  profit: 'profit',
  supply_chain: 'supplyChain'
})

/** 竞品月销量估算依据中文名映射。 */
const SALES_BASIS_LABELS = Object.freeze({
  bsr: '按 BSR 估算',
  review_count: '按评论数估算',
  none: '无法估算'
})

/** 关键词竞争度中文名与标签色。 */
export const KEYWORD_COMPETITION_LABELS = Object.freeze({
  low: '低竞争',
  medium: '中竞争',
  high: '高竞争'
})

export const KEYWORD_COMPETITION_TAG_TYPES = Object.freeze({
  low: 'success',
  medium: 'warning',
  high: 'danger'
})

/** 供应商平台中文名映射。 */
export const SUPPLIER_PLATFORM_LABELS = Object.freeze({
  1688: '1688',
  alibaba: 'Alibaba'
})

/** 评论情感中文名映射。 */
export const REVIEW_SENTIMENT_LABELS = Object.freeze({
  positive: '正面',
  neutral: '中性',
  negative: '负面'
})

/** 评论情感图表颜色（对齐 Element Plus success/info/danger 标签色）。 */
export const REVIEW_SENTIMENT_COLORS = Object.freeze({
  positive: '#67c23a',
  neutral: '#909399',
  negative: '#f56c6c'
})

/** 供应链维度评分分档说明（与后端 score_supply_chain 口径一致）。 */
export const SUPPLY_CHAIN_TIER_NOTE =
  '供应链维度按可用供应商数量分档：≥5 家 90 分、3–4 家 75 分、1–2 家 60 分、0 家或不可用 0 分'

/** 意图附加参数中文名映射；未列出的键原样展示。 */
const RESEARCH_PARAM_LABELS = Object.freeze({
  timeframe: '时间范围',
  product_count: '样本数量',
  keyword_count: '关键词数量',
  selling_price: '售价',
  cost_price: '成本价',
  weight_lb: '重量（lb）',
  size_tier: '尺寸档位',
  storage_fee: '仓储费',
  shipping_cost: '头程运费',
  duty_rate: '关税率',
  commission_rate: '佣金率',
  target_margin: '目标利润率',
  currency: '币种',
  max_reviews: '最大评论数',
  asins: 'ASIN 列表',
  category_name: '类目名称',
  depth: '类目深度',
  platform: '供应商平台',
  min_price: '供应商最低价',
  max_price: '供应商最高价',
  min_order_quantity: '最小起订量',
  supplier_count: '供应商数量'
})

/** 调研问题最大长度（与后端请求校验一致）。 */
export const RESEARCH_QUERY_MAX_LENGTH = 1000

/** 运行中调研的详情轮询间隔（毫秒）。 */
export const RESEARCH_POLL_INTERVAL_MS = 1500

/** 运行中调研自动轮询上限（毫秒，10 分钟）；超时后停止并需手动继续。 */
export const RESEARCH_POLL_TIMEOUT_MS = 600000

/** 轮询超时提示文案。 */
export const RESEARCH_POLL_TIMEOUT_MESSAGE =
  '获取进度超时，已停止自动刷新，请点击「继续获取进度」重试。'

/**
 * 判断轮询是否已达到上限，并返回对应超时文案。
 *
 * @param {unknown} elapsedMs 本次连续轮询已持续毫秒数。
 * @param {unknown} [timeoutMs] 上限毫秒数，缺省取 RESEARCH_POLL_TIMEOUT_MS。
 * @returns {{ timedOut: boolean, message: string }} 超时判定结果。
 */
export function evaluateResearchPollTimeout(
  elapsedMs,
  timeoutMs = RESEARCH_POLL_TIMEOUT_MS
) {
  const elapsed = typeof elapsedMs === 'number' ? elapsedMs : Number(elapsedMs)
  const limit = timeoutMs === undefined ? RESEARCH_POLL_TIMEOUT_MS : Number(timeoutMs)
  if (!Number.isFinite(elapsed) || !Number.isFinite(limit) || limit <= 0) {
    return { timedOut: false, message: '' }
  }
  if (elapsed >= limit) {
    return { timedOut: true, message: RESEARCH_POLL_TIMEOUT_MESSAGE }
  }
  return { timedOut: false, message: '' }
}

/**
 * 判断调研运行状态是否为终态（终态后停止轮询）。
 *
 * @param {unknown} status 运行状态字符串。
 * @returns {boolean} completed/stopped/failed 返回 true，其余返回 false。
 */
export function isResearchRunTerminal(status) {
  return status === 'completed' || status === 'stopped' || status === 'failed'
}

/**
 * 生成运行中调研的轮询提示文案；终态返回空字符串。
 *
 * @param {Record<string, unknown>|null|undefined} run 运行详情或摘要。
 * @returns {string} 轮询提示文案或空字符串。
 */
export function buildResearchPollHint(run) {
  const source = asObject(run)
  if (isResearchRunTerminal(source.status)) return ''
  const progress = buildStepProgress(source.steps)
  if (progress.total > 0) {
    return `调研执行中：已完成 ${progress.completed}/${progress.total} 步，失败 ${progress.failed} 步，跳过 ${progress.skipped} 步，结束后自动展示完整结果`
  }
  return '调研执行中：正在识别意图并执行步骤，页面每 1.5 秒自动刷新'
}

/**
 * 判断角色是否可发起选品调研（需要 run 权限，viewer 不可发起）。
 *
 * @param {string} role 角色。
 * @returns {boolean} 具备 run 权限返回 true。
 */
export function canRunResearch(role) {
  return hasPermission(role, PERMISSIONS.RUN)
}

/**
 * 判断角色是否可管理选品调研缓存（强制刷新、清理缓存；需要 manage_cache 权限，仅 planner）。
 *
 * @param {string} role 角色。
 * @returns {boolean} 具备 manage_cache 权限返回 true。
 */
export function canManageCache(role) {
  return hasPermission(role, PERMISSIONS.MANAGE_CACHE)
}

/**
 * 根据运行 ID 生成选品调研结果详情页路径（hash 路由）；运行 ID 去空白后编码，空值返回空字符串。
 *
 * @param {unknown} runId 运行 ID（字符串或数字）。
 * @returns {string} 结果详情页路径；无有效 ID 时返回 ''。
 */
export function buildRunDetailPath(runId) {
  const raw = typeof runId === 'number' && Number.isFinite(runId) ? String(runId) : runId
  const id = cleanText(raw)
  if (!id) return ''
  return `/product-research/runs/${encodeURIComponent(id)}`
}

/**
 * 校验发起调研表单并构造后端请求载荷。
 * 规则与后端一致：query 去空白后 1~1000 字符；marketplace 可选且限定五站点；
 * 输出语言不在表单中选择（后端默认中文）；空值不进入载荷。
 *
 * @param {{ query?: unknown, marketplace?: unknown }|null|undefined} form 表单输入。
 * @returns {{ valid: boolean, errors: Record<string, string>, payload: Record<string, string> }} 校验结果、错误信息与请求载荷。
 */
export function validateResearchForm(form) {
  const source = form && typeof form === 'object' ? form : {}
  const query = cleanText(source.query)
  const marketplace = cleanText(source.marketplace).toUpperCase()
  const errors = {}

  if (!query) {
    errors.query = '请输入调研问题或关键词'
  } else if (query.length > RESEARCH_QUERY_MAX_LENGTH) {
    errors.query = `调研问题不超过 ${RESEARCH_QUERY_MAX_LENGTH} 个字符`
  }
  if (
    marketplace &&
    !Object.prototype.hasOwnProperty.call(MARKETPLACE_LABELS, marketplace)
  ) {
    errors.marketplace = '不支持的目标站点'
  }

  const dataSource = cleanText(source.dataSource)
  if (
    dataSource &&
    !RESEARCH_DATA_SOURCE_OPTIONS.some((option) => option.value === dataSource)
  ) {
    errors.dataSource = '不支持的数据源'
  }
  let steps
  if (Array.isArray(source.steps)) {
    const allowed = new Set(RESEARCH_STEP_OPTIONS.map((option) => option.value))
    const cleaned = []
    for (const raw of source.steps) {
      const value = cleanText(raw)
      if (!allowed.has(value)) {
        errors.steps = '包含不支持的分析维度'
        continue
      }
      if (!cleaned.includes(value)) cleaned.push(value)
    }
    steps = cleaned
  }
  let overseasSources
  if (Array.isArray(source.overseasSources) && source.overseasSources.length > 0) {
    const allowed = new Set(OVERSEAS_SOURCE_OPTIONS.map((option) => option.value))
    const cleaned = []
    for (const raw of source.overseasSources) {
      const value = cleanText(raw)
      if (!allowed.has(value)) {
        errors.overseasSources = '包含不支持的海外数据源'
        continue
      }
      if (!cleaned.includes(value)) cleaned.push(value)
    }
    overseasSources = cleaned
  }
  if (
    overseasSources &&
    overseasSources.length > 0 &&
    steps &&
    !steps.includes('market_overview')
  ) {
    errors.overseasSources = '选择海外补充数据时需要同时勾选市场概览'
  }

  const additionalParams = validateAdditionalParams(source.additionalParams, errors)

  const payload = { query }
  if (marketplace) payload.marketplace = marketplace
  if (source.forceRefresh === true) payload.forceRefresh = true
  if (dataSource) payload.dataSource = dataSource
  if (steps) payload.steps = steps
  if (overseasSources && overseasSources.length > 0) {
    payload.overseasSources = overseasSources
  }
  if (additionalParams) payload.additionalParams = additionalParams
  return { valid: Object.keys(errors).length === 0, errors, payload }
}

/** 高级参数白名单（与后端 additionalParams 校验表一致）。 */
const ADDITIONAL_PARAM_KEYS = Object.freeze({
  timeframe: 'string',
  selling_price: 'nonnegative',
  cost_price: 'nonnegative',
  weight_lb: 'nonnegative',
  storage_fee: 'nonnegative',
  shipping_cost: 'nonnegative',
  duty_rate: 'rate',
  commission_rate: 'rate',
  target_margin: 'rate',
  size_tier: 'size_tier',
  currency: 'currency',
  product_count: 'positive_int',
  keyword_count: 'positive_int',
  max_reviews: 'positive_int',
  asins: 'asins',
  category_name: 'category_name',
  depth: 'positive_int',
  platform: 'platform',
  min_price: 'nonnegative',
  max_price: 'nonnegative',
  min_order_quantity: 'positive_int',
  supplier_count: 'positive_int'
})

const ADDITIONAL_SIZE_TIERS = Object.freeze([
  'small_standard',
  'large_standard',
  'oversize'
])
const ADDITIONAL_SUPPLIER_PLATFORMS = Object.freeze(['1688', 'alibaba'])

/**
 * 校验并规范化表单附加参数；空值键不入载荷，未知键或非法值写入 errors.additionalParams。
 *
 * @param {unknown} raw 表单 additionalParams。
 * @param {Record<string, unknown>} errors 表单错误对象（原地写入 additionalParams 字段错误）。
 * @returns {Record<string, unknown>|null} 规范化后的非空附加参数，或 null。
 */
function validateAdditionalParams(raw, errors) {
  if (raw === undefined || raw === null) return null
  if (typeof raw !== 'object' || Array.isArray(raw)) {
    errors.additionalParams = { _form: '高级参数必须是对象' }
    return null
  }
  const fieldErrors = {}
  const normalized = {}
  for (const [key, rawValue] of Object.entries(raw)) {
    const kind = ADDITIONAL_PARAM_KEYS[key]
    if (!kind) {
      fieldErrors[key] = '不支持的参数'
      continue
    }
    if (rawValue === undefined || rawValue === null) continue
    if (typeof rawValue === 'string' && !rawValue.trim()) continue
    if (Array.isArray(rawValue) && rawValue.length === 0) continue

    if (kind === 'string' || kind === 'currency' || kind === 'category_name') {
      if (typeof rawValue !== 'string') {
        fieldErrors[key] = '必须是字符串'
        continue
      }
      const text = rawValue.trim()
      if (kind === 'string') {
        if (!text) {
          fieldErrors[key] = '不能为空'
          continue
        }
        if (text.length > 16) {
          fieldErrors[key] = '长度不能超过 16 个字符'
          continue
        }
        normalized[key] = text
      } else if (kind === 'currency') {
        if (text.length > 8) {
          fieldErrors[key] = '长度不能超过 8 个字符'
          continue
        }
        normalized[key] = text.toUpperCase()
      } else {
        if (text.length > 100) {
          fieldErrors[key] = '长度不能超过 100 个字符'
          continue
        }
        if (text) normalized[key] = text
      }
      continue
    }

    if (kind === 'size_tier' || kind === 'platform') {
      if (typeof rawValue !== 'string') {
        fieldErrors[key] = '必须是字符串'
        continue
      }
      const text = rawValue.trim().toLowerCase()
      const allowed = kind === 'size_tier' ? ADDITIONAL_SIZE_TIERS : ADDITIONAL_SUPPLIER_PLATFORMS
      if (!allowed.includes(text)) {
        fieldErrors[key] = kind === 'size_tier' ? '尺寸档位不合法' : '供应商平台不合法'
        continue
      }
      normalized[key] = text
      continue
    }

    if (kind === 'asins') {
      let items
      if (Array.isArray(rawValue)) {
        items = rawValue.map((item) => (typeof item === 'string' ? item.trim() : ''))
        if (items.some((item) => !item)) {
          fieldErrors[key] = 'ASIN 列表每项必须是非空字符串'
          continue
        }
      } else if (typeof rawValue === 'string') {
        items = rawValue
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean)
      } else {
        fieldErrors[key] = 'ASIN 列表必须是字符串列表'
        continue
      }
      if (items.length === 0) continue
      if (items.length > 10) {
        fieldErrors[key] = 'ASIN 列表不能超过 10 项'
        continue
      }
      normalized[key] = items
      continue
    }

    const number = toNumber(rawValue)
    if (number === null) {
      fieldErrors[key] = '必须是数值'
      continue
    }
    if (kind === 'nonnegative') {
      if (number < 0) {
        fieldErrors[key] = '不能为负数'
        continue
      }
      normalized[key] = number
      continue
    }
    if (kind === 'rate') {
      if (number < 0 || number > 1) {
        fieldErrors[key] = '必须在 0 到 1 之间'
        continue
      }
      normalized[key] = number
      continue
    }
    if (kind === 'positive_int') {
      if (!Number.isInteger(number) || number <= 0) {
        fieldErrors[key] = '必须是正整数'
        continue
      }
      normalized[key] = number
    }
  }
  if (Object.keys(fieldErrors).length > 0) {
    errors.additionalParams = fieldErrors
    return null
  }
  return Object.keys(normalized).length > 0 ? normalized : null
}

/**
 * 构建运行列表分页查询参数（规范化 page 与 pageSize）。
 *
 * @param {{ page?: number|string, pageSize?: number|string }|null|undefined} [params] 分页参数。
 * @returns {{ page: number, pageSize: number }} 规范化后的分页参数。
 */
export function buildResearchRunQuery(params = {}) {
  return buildPageQuery(params)
}

/**
 * 把运行摘要或详情整理为统一展示对象（枚举转中文与标签色，时间转北京时间）。
 *
 * @param {Record<string, unknown>|null|undefined} item 运行摘要（列表项或详情）。
 * @returns {Record<string, string>} 展示字段与枚举标签。
 */
export function buildResearchRunSummary(item) {
  const source = item && typeof item === 'object' ? item : {}
  const status = typeof source.status === 'string' ? source.status : ''
  const stopReason = typeof source.stopReason === 'string' ? source.stopReason : ''
  const cached = source.cached === true
  // 运行中且意图仍为占位 qna 时显示「识别中…」，避免误报为通用问答
  const pendingIntent = status === 'running' && source.intent === 'qna'
  return {
    runId: formatText(source.runId),
    query: formatText(source.query),
    keyword: formatText(source.keyword),
    intent: typeof source.intent === 'string' ? source.intent : '',
    intentLabel: pendingIntent
      ? '识别中…'
      : labelOf(RESEARCH_INTENT_LABELS, source.intent, EMPTY_TEXT),
    marketplace: typeof source.marketplace === 'string' ? source.marketplace : '',
    marketplaceLabel: labelOf(MARKETPLACE_LABELS, source.marketplace, EMPTY_TEXT),
    status,
    statusLabel: labelOf(RESEARCH_RUN_STATUS_LABELS, status, EMPTY_TEXT),
    statusTagType: tagTypeOf(RESEARCH_RUN_STATUS_TAG_TYPES, status),
    stopReason,
    stopReasonLabel: labelOf(RESEARCH_STOP_REASON_LABELS, stopReason, EMPTY_TEXT),
    stopReasonTagType: tagTypeOf(RESEARCH_STOP_REASON_TAG_TYPES, stopReason),
    path: typeof source.path === 'string' ? source.path : '',
    pathLabel: pendingIntent
      ? '识别中…'
      : labelOf(RESEARCH_PATH_LABELS, source.path, EMPTY_TEXT),
    createdBy: formatText(source.createdBy),
    createdAt: formatDateTime(source.createdAt),
    updatedAt: formatDateTime(source.updatedAt),
    cached,
    cachedLabel: cached ? '缓存命中' : '实时执行',
    cachedTagType: cached ? 'warning' : 'info'
  }
}

/**
 * 把缓存统计（GET /cache/stats）整理为键值展示项。
 *
 * @param {Record<string, unknown>|null|undefined} stats 缓存统计。
 * @returns {Array<{ key: string, label: string, value: string }>} 缓存统计展示项。
 */
export function buildCacheStatsItems(stats) {
  const source = asObject(stats)
  return [
    { key: 'entries', label: '缓存条目数', value: formatInteger(source.entries) },
    { key: 'hits', label: '命中次数', value: formatInteger(source.hits) },
    { key: 'misses', label: '未命中次数', value: formatInteger(source.misses) },
    { key: 'ttlHours', label: '缓存有效期', value: formatTtlHours(source.ttlHours) }
  ]
}

/**
 * 批量整理运行摘要列表为表格行，过滤非法条目。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} items 运行摘要列表。
 * @returns {Array<Record<string, string>>} 展示行。
 */
export function buildResearchRunRows(items) {
  if (!Array.isArray(items)) return []
  return items
    .filter((item) => item && typeof item === 'object')
    .map((item) => buildResearchRunSummary(item))
}

/**
 * 构建运行详情页元信息项（按固定顺序展示，缺失值回退占位符）。
 *
 * @param {Record<string, unknown>|null|undefined} run 运行详情。
 * @returns {Array<{ key: string, label: string, value: string }>} 元信息展示项。
 */
export function buildResearchRunMetaItems(run) {
  const source = run && typeof run === 'object' ? run : {}
  const pendingIntent = source.status === 'running' && source.intent === 'qna'
  return [
    { key: 'runId', label: '运行 ID', value: formatText(source.runId) },
    { key: 'keyword', label: '关键词', value: formatText(source.keyword) },
    {
      key: 'intent',
      label: '识别意图',
      value: pendingIntent
        ? '识别中…'
        : labelOf(RESEARCH_INTENT_LABELS, source.intent, EMPTY_TEXT)
    },
    {
      key: 'marketplace',
      label: '目标站点',
      value: labelOf(MARKETPLACE_LABELS, source.marketplace, EMPTY_TEXT)
    },
    {
      key: 'path',
      label: '执行路径',
      value: pendingIntent
        ? '识别中…'
        : labelOf(RESEARCH_PATH_LABELS, source.path, EMPTY_TEXT)
    },
    { key: 'createdBy', label: '发起人', value: formatText(source.createdBy) },
    { key: 'createdAt', label: '创建时间', value: formatDateTime(source.createdAt) },
    { key: 'updatedAt', label: '更新时间', value: formatDateTime(source.updatedAt) },
    { key: 'llmCalls', label: 'LLM 调用次数', value: formatInteger(source.llmCalls) }
  ]
}

/**
 * 把意图附加参数整理为键值展示行，已知参数映射中文名，未知键保留原名。
 *
 * @param {Record<string, unknown>|null|undefined} additionalParams 意图附加参数。
 * @returns {Array<{ key: string, label: string, value: string }>} 参数展示行。
 */
export function buildResearchIntentParamRows(additionalParams) {
  if (
    !additionalParams ||
    typeof additionalParams !== 'object' ||
    Array.isArray(additionalParams)
  ) {
    return []
  }
  return Object.entries(additionalParams).map(([key, value]) => ({
    key,
    label: labelOf(RESEARCH_PARAM_LABELS, key, key),
    value: formatParamValue(value)
  }))
}

/**
 * 按执行路径选择报告或问答文本，保留多行换行并去除首尾空白。
 * Pipeline 展示报告；qna 展示问答回答；单工具路径展示分析结论。
 *
 * @param {Record<string, unknown>|null|undefined} run 运行详情。
 * @returns {{ kind: string, label: string, content: string, hasContent: boolean, emptyText: string }} 结果文本展示对象。
 */
export function buildResearchResultText(run) {
  const source = run && typeof run === 'object' ? run : {}
  if (source.path === 'pipeline') {
    const content = normalizeMultiline(source.report)
    return {
      kind: 'report',
      label: '调研报告',
      content,
      hasContent: content.length > 0,
      emptyText: '本次运行未生成报告'
    }
  }
  const content = normalizeMultiline(source.answer)
  const isQna = source.path === 'qna'
  return {
    kind: 'answer',
    label: isQna ? '问答回答' : '分析结论',
    content,
    hasContent: content.length > 0,
    emptyText: isQna ? '本次运行未返回问答回答' : '本次运行未返回分析结论'
  }
}

/**
 * 整理步骤进度：状态/来源/置信度标签、降级标识、耗时调用与完成占比。
 * 降级标识在来源为兜底或混合、置信度为低时置为 true，便于页面显式提示。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} steps 步骤快照列表。
 * @returns {{ rows: Array<Record<string, unknown>>, total: number, completed: number, failed: number, skipped: number, percent: number }} 步骤进度。
 */
export function buildStepProgress(steps) {
  const list = Array.isArray(steps)
    ? steps.filter((item) => item && typeof item === 'object')
    : []
  const rows = list.map((item, index) => {
    const rawStep = typeof item.step === 'string' ? item.step : ''
    const status = typeof item.status === 'string' ? item.status : ''
    const source = typeof item.source === 'string' ? item.source : ''
    const confidence = typeof item.confidence === 'string' ? item.confidence : ''
    const data = asObject(item.data)
    return {
      step: rawStep,
      label: labelOf(RESEARCH_STEP_LABELS, rawStep, formatText(rawStep, '未知步骤')),
      index: index + 1,
      status,
      statusLabel: labelOf(RESEARCH_STEP_STATUS_LABELS, status, EMPTY_TEXT),
      statusTagType: tagTypeOf(RESEARCH_STEP_STATUS_TAG_TYPES, status),
      source,
      sourceLabel: labelOf(DATA_SOURCE_LABELS, source, EMPTY_TEXT),
      sourceTagType: tagTypeOf(DATA_SOURCE_TAG_TYPES, source),
      confidence,
      confidenceLabel: labelOf(CONFIDENCE_LABELS, confidence, EMPTY_TEXT),
      confidenceTagType: tagTypeOf(CONFIDENCE_TAG_TYPES, confidence),
      message: formatText(item.message, ''),
      sourceName: cleanText(data.sourceName),
      fetchedAt: cleanText(data.fetchedAt),
      llmCalls: toNonNegativeInt(item.llmCalls),
      isFallback: source === 'fallback',
      isMixed: source === 'mixed',
      isDegraded: source === 'fallback' || source === 'mixed' || confidence === 'low',
      data
    }
  })
  const completed = rows.filter((row) => row.status === 'completed').length
  const failed = rows.filter((row) => row.status === 'failed').length
  const skipped = rows.filter((row) => row.status === 'skipped').length
  return {
    rows,
    total: rows.length,
    completed,
    failed,
    skipped,
    percent: rows.length ? Math.round((completed / rows.length) * 100) : 0
  }
}

/**
 * 从步骤列表中查找指定步骤的数据对象；缺失或非对象返回 null。
 *
 * @param {Array<Record<string, unknown>>|null|undefined} steps 步骤快照列表。
 * @param {string} step 步骤标识。
 * @returns {Record<string, unknown>|null} 步骤 data。
 */
export function findStepData(steps, step) {
  if (!Array.isArray(steps)) return null
  const found = steps.find(
    (item) => item && typeof item === 'object' && item.step === step
  )
  if (!found) return null
  const data = found.data
  return data && typeof data === 'object' && !Array.isArray(data) ? data : null
}

/**
 * 按步骤类型提取关键指标展示项（只识别已知字段，未知步骤或缺失字段回退占位符）。
 *
 * @param {{ step?: string, data?: Record<string, unknown> }|null|undefined} row 步骤行或步骤快照。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
export function buildStepDataItems(row) {
  if (!row || typeof row !== 'object') return []
  const data = row.data
  if (!data || typeof data !== 'object' || Array.isArray(data)) return []
  switch (row.step) {
    case 'trend':
      return buildTrendItems(data)
    case 'market_overview':
      return buildMarketOverviewItems(data)
    case 'profit':
      return buildProfitItems(data)
    case 'competitor':
      return buildCompetitorItems(data)
    case 'category':
      return buildCategoryItems(data)
    case 'review':
      return buildReviewItems(data)
    case 'keyword':
      return buildKeywordItems(data)
    case 'supplier':
      return buildSupplierItems(data)
    case 'score':
      return buildScoreItems(data)
    default:
      return []
  }
}

/**
 * 整理竞品明细为表格行，标识详情是否降级以及竞品数据来源。
 *
 * @param {Record<string, unknown>|null|undefined} data 竞品步骤 data。
 * @returns {Array<Record<string, unknown>>} 竞品展示行。
 */
export function buildCompetitorRows(data) {
  const source = asObject(data)
  const list = Array.isArray(source.competitors) ? source.competitors : []
  return list
    .filter((item) => item && typeof item === 'object')
    .map((item) => {
      const detailAvailable = item.detailAvailable === true
      return {
        asin: formatText(item.asin),
        title: formatText(item.title),
        price: formatAmount(item.price),
        rating: formatNumber(item.rating, {
          minimumFractionDigits: 1,
          maximumFractionDigits: 2
        }),
        reviewCount: formatInteger(item.reviewCount),
        bsr: formatInteger(item.bsr),
        estimatedSales: formatInteger(item.estimatedSales),
        estimatedSalesBasis: labelOf(
          SALES_BASIS_LABELS,
          item.estimatedSalesBasis,
          EMPTY_TEXT
        ),
        brand: formatText(item.brand),
        listingQualityScore: formatNumber(item.listingQualityScore, {
          maximumFractionDigits: 1
        }),
        detailAvailable,
        detailLabel: detailAvailable ? '详情可用' : '仅搜索字段',
        detailTagType: detailAvailable ? 'success' : 'warning',
        source: typeof item.source === 'string' ? item.source : '',
        sourceLabel: labelOf(DATA_SOURCE_LABELS, item.source, EMPTY_TEXT),
        sourceTagType: tagTypeOf(DATA_SOURCE_TAG_TYPES, item.source)
      }
    })
}

/**
 * 构建趋势折线图配置；无有效趋势点时返回 null，由页面展示空态。
 *
 * @param {Record<string, unknown>|null|undefined} data 趋势步骤 data（含 trendData）。
 * @returns {Record<string, unknown>|null} ECharts 折线图配置或 null。
 */
export function buildTrendChartOption(data) {
  const source = asObject(data)
  const points = Array.isArray(source.trendData) ? source.trendData : []
  const labels = []
  const values = []
  for (const point of points) {
    const item = asObject(point)
    const date = formatText(item.date, '')
    const value = toNumber(item.value)
    if (!date || value === null) continue
    labels.push(date)
    values.push(value)
  }
  if (!values.length) return null
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 16, right: 16, top: 32, bottom: 16, containLabel: true },
    xAxis: { type: 'category', boundaryGap: false, data: labels },
    yAxis: { type: 'value', name: '趋势热度' },
    series: [
      {
        name: '趋势热度',
        type: 'line',
        smooth: true,
        showSymbol: true,
        data: values,
        lineStyle: { width: 2, color: '#1f5bd8' },
        itemStyle: { color: '#1f5bd8' },
        areaStyle: { opacity: 0.12, color: '#1f5bd8' }
      }
    ]
  }
}

/**
 * 整理趋势步骤峰值月份明细（Top3）为表格行；空数组或非法输入返回空列表。
 *
 * @param {Record<string, unknown>|null|undefined} data 趋势步骤 data（含 peakMonthsDetail）。
 * @returns {Array<{ rank: string, month: string, value: string }>} 峰值月份行。
 */
export function buildTrendPeakRows(data) {
  const source = asObject(data)
  const list = Array.isArray(source.peakMonthsDetail) ? source.peakMonthsDetail : []
  return list
    .map((item) => {
      const row = asObject(item)
      return {
        rank: formatInteger(row.rank),
        month: formatText(row.month),
        value: formatNumber(row.value, { maximumFractionDigits: 2 })
      }
    })
    .filter(
      (row) =>
        row.rank !== EMPTY_TEXT || row.month !== EMPTY_TEXT || row.value !== EMPTY_TEXT
    )
}

/**
 * 构造趋势步骤证据区间与公式说明；无有效证据且公式为空时返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} data 趋势步骤 data（含 evidence/formula）。
 * @returns {{ earlierPeriod: string, recentPeriod: string, earlierAvg: string, recentAvg: string, formula: string, hasEvidence: boolean }|null} 证据展示对象或 null。
 */
export function buildTrendEvidence(data) {
  const source = asObject(data)
  const raw = asObject(source.evidence)
  const formula = formatText(source.formula, '')
  const earlierPeriod = formatText(raw.earlierPeriod)
  const recentPeriod = formatText(raw.recentPeriod)
  const earlierAvg = formatNumber(raw.earlierAvg, { maximumFractionDigits: 2 })
  const recentAvg = formatNumber(raw.recentAvg, { maximumFractionDigits: 2 })
  const hasEvidence = [earlierPeriod, recentPeriod, earlierAvg, recentAvg].some(
    (value) => value !== EMPTY_TEXT
  )
  if (!hasEvidence && !formula) return null
  return {
    earlierPeriod,
    recentPeriod,
    earlierAvg,
    recentAvg,
    formula,
    hasEvidence
  }
}

/**
 * 构建竞品价格横向条形图配置；跳过空价格，无有效价格时返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} data 竞品步骤 data（含 competitors）。
 * @returns {Record<string, unknown>|null} ECharts 条形图配置或 null。
 */
export function buildCompetitorPriceOption(data) {
  const source = asObject(data)
  const list = Array.isArray(source.competitors) ? source.competitors : []
  const labels = []
  const prices = []
  list.forEach((item, index) => {
    const competitor = asObject(item)
    const price = toNumber(competitor.price)
    if (price === null || price < 0) return
    const asin = formatText(competitor.asin, '')
    const title = formatText(competitor.title, '')
    labels.push(asin || title || `竞品 ${index + 1}`)
    prices.push(price)
  })
  if (!prices.length) return null
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 16, right: 32, top: 40, bottom: 16, containLabel: true },
    xAxis: { type: 'value', name: '价格' },
    yAxis: {
      type: 'category',
      inverse: true,
      data: labels,
      axisLabel: { width: 96, overflow: 'truncate' }
    },
    series: [
      {
        name: '竞品价格',
        type: 'bar',
        barMaxWidth: 22,
        data: prices,
        itemStyle: { color: '#1f5bd8', borderRadius: [0, 4, 4, 0] },
        markLine: {
          symbol: 'none',
          label: { formatter: '均价 {c}' },
          data: [{ type: 'average', name: '均价' }]
        }
      }
    ]
  }
}

/**
 * 构建五维综合评分雷达图配置；全部维度无有效数值时返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} data 综合评分步骤 data（含 scoreBreakdown）。
 * @returns {Record<string, unknown>|null} ECharts 雷达图配置或 null。
 */
export function buildScoreChartOption(data) {
  const source = asObject(data)
  const breakdown = asObject(source.scoreBreakdown)
  const values = []
  let hasValid = false
  for (const key of SCORE_DIMENSION_ORDER) {
    const value = toNumber(readDimensionValue(breakdown, key))
    if (value === null) {
      values.push(0)
    } else {
      hasValid = true
      values.push(Math.min(100, Math.max(0, value)))
    }
  }
  if (!hasValid) return null
  const indicators = SCORE_DIMENSION_ORDER.map((key) => ({
    name: SCORE_DIMENSION_LABELS[key],
    max: 100
  }))
  return {
    tooltip: { trigger: 'item' },
    radar: { indicator: indicators, radius: '62%', splitNumber: 4 },
    series: [
      {
        name: '综合评分',
        type: 'radar',
        data: [
          {
            value: values,
            name: '维度得分',
            lineStyle: { color: '#1f5bd8', width: 2 },
            itemStyle: { color: '#1f5bd8' },
            areaStyle: { opacity: 0.18, color: '#1f5bd8' }
          }
        ]
      }
    ]
  }
}

/**
 * 构建综合评分五维明细行（得分、权重百分比与是否缺失数据）。
 *
 * @param {Record<string, unknown>|null|undefined} data 综合评分步骤 data。
 * @returns {Array<{ key: string, label: string, score: string, weight: string, missing: boolean }>} 维度评分行。
 */
export function buildScoreRows(data) {
  const source = asObject(data)
  const breakdown = asObject(source.scoreBreakdown)
  const weights = asObject(source.weights)
  const missing = Array.isArray(source.missingDimensions) ? source.missingDimensions : []
  return SCORE_DIMENSION_ORDER.map((key) => ({
    key,
    label: SCORE_DIMENSION_LABELS[key],
    score: formatNumber(readDimensionValue(breakdown, key), { maximumFractionDigits: 1 }),
    weight: formatRatePercent(readDimensionValue(weights, key)),
    missing: missing.includes(key)
  }))
}

/**
 * 按可用供应商数量返回供应链维度分档文案（与后端 score_supply_chain 一致）。
 *
 * @param {unknown} supplierCount 可用供应商数量。
 * @returns {string} 分档文案（如「≥5 家（90 分）」）。
 */
export function describeSupplyChainTier(supplierCount) {
  const count = toNumber(supplierCount)
  if (count === null || count <= 0) return '0 家或不可用（0 分）'
  if (count >= 5) return '≥5 家（90 分）'
  if (count >= 3) return '3–4 家（75 分）'
  return '1–2 家（60 分）'
}

/**
 * 展开类目穿透步骤的类目树为表格树行（保留 children 供树形表格使用）。
 *
 * @param {Record<string, unknown>|null|undefined} data 类目步骤 data（含 categoryTree）。
 * @returns {Array<Record<string, unknown>>} 类目树行。
 */
export function buildCategoryRows(data) {
  const source = asObject(data)
  const tree = Array.isArray(source.categoryTree) ? source.categoryTree : []
  return buildCategoryNodeRows(tree, '')
}

/**
 * 构造评论评分分布行（固定 5 星到 1 星）；无有效分布时返回空数组。
 *
 * @param {Record<string, unknown>|null|undefined} data 评论步骤 data（含 ratingDistribution）。
 * @returns {Array<{ key: string, star: string, count: string }>} 评分分布行。
 */
export function buildReviewRatingRows(data) {
  const source = asObject(data)
  const distribution = asObject(source.ratingDistribution)
  const hasEntry = Object.values(distribution).some((value) => toNumber(value) !== null)
  if (!hasEntry) return []
  return ['5', '4', '3', '2', '1'].map((star) => ({
    key: star,
    star: `${star} 星`,
    count: formatInteger(distribution[star])
  }))
}

/**
 * 构造评论情感占比行（正面 / 中性 / 负面）；无有效占比时返回空数组。
 *
 * @param {Record<string, unknown>|null|undefined} data 评论步骤 data（含 sentimentScores）。
 * @returns {Array<{ key: string, label: string, percent: string }>} 情感占比行。
 */
export function buildReviewSentimentRows(data) {
  const source = asObject(data)
  const scores = asObject(source.sentimentScores)
  const rows = []
  for (const key of ['positive', 'neutral', 'negative']) {
    const value = toNumber(scores[key])
    if (value === null) continue
    rows.push({
      key,
      label: REVIEW_SENTIMENT_LABELS[key],
      percent: formatRatePercent(value)
    })
  }
  return rows
}

/**
 * 构建评论情感占比环形图配置（正面 / 中性 / 负面）；无有效占比时返回 null。
 *
 * @param {Record<string, unknown>|null|undefined} data 评论步骤 data（含 sentimentScores）。
 * @returns {Record<string, unknown>|null} ECharts 饼图配置或 null。
 */
export function buildReviewSentimentChartOption(data) {
  const source = asObject(data)
  const scores = asObject(source.sentimentScores)
  const items = []
  let total = 0
  for (const key of ['positive', 'neutral', 'negative']) {
    const value = toNumber(scores[key])
    if (value === null || value < 0) continue
    total += value
    items.push({
      name: REVIEW_SENTIMENT_LABELS[key],
      value,
      itemStyle: { color: REVIEW_SENTIMENT_COLORS[key] }
    })
  }
  if (!items.length || total <= 0) return null
  return {
    tooltip: { trigger: 'item', formatter: '{b}: {d}%' },
    legend: { bottom: 0 },
    series: [
      {
        name: '评论情感占比',
        type: 'pie',
        radius: ['45%', '70%'],
        center: ['50%', '45%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { formatter: '{b} {d}%' },
        data: items
      }
    ]
  }
}

/**
 * 整理评论步骤的称赞点、痛点与改进建议列表（过滤空值与非法项）。
 *
 * @param {Record<string, unknown>|null|undefined} data 评论步骤 data。
 * @returns {{ praise: string[], pain: string[], suggestions: string[] }} 要点分组。
 */
export function buildReviewPoints(data) {
  const source = asObject(data)
  return {
    praise: normalizeReviewPointList(source.topPraisePoints),
    pain: normalizeReviewPointList(source.topPainPoints),
    suggestions: normalizeStringList(source.improvementSuggestions)
  }
}

/**
 * 整理市场概览步骤中的海外补充数据块（Walmart / eBay / TikTok Shop）。
 *
 * @param {Record<string, unknown>|null|undefined} data 市场概览步骤 data（含 overseas）。
 * @returns {Array<Record<string, unknown>>} 海外数据块列表。
 */
export function buildOverseasBlocks(data) {
  const source = asObject(data)
  const overseas = asObject(source.overseas)
  const blocks = Array.isArray(overseas.blocks) ? overseas.blocks : []
  return blocks
    .filter((block) => block && typeof block === 'object' && !Array.isArray(block))
    .map((block) => {
      const items = Array.isArray(block.items) ? block.items : []
      return {
        key: formatText(block.key),
        label: formatText(block.label),
        source: typeof block.source === 'string' ? block.source : '',
        sourceLabel: labelOf(DATA_SOURCE_LABELS, block.source, EMPTY_TEXT),
        sourceTagType: tagTypeOf(DATA_SOURCE_TAG_TYPES, block.source),
        sourceName: formatText(block.sourceName),
        fetchedAt: formatText(block.fetchedAt, ''),
        available: block.available !== false,
        message: formatText(block.message, ''),
        items: items
          .filter((item) => item && typeof item === 'object')
          .map((item) => ({
            title: formatText(item.title),
            url: formatText(item.url, ''),
            hasUrl: typeof item.url === 'string' && item.url.length > 0,
            price:
              item.price === null || item.price === undefined
                ? EMPTY_TEXT
                : formatCurrency(item.price, formatText(item.currency, 'USD')),
            rating: formatNumber(item.rating, { maximumFractionDigits: 1 }),
            sold: formatInteger(item.sold),
            reviews: formatInteger(item.reviews),
            shop: formatText(item.shop)
          }))
      }
    })
}

/**
 * 整理关键词研究步骤的关键词明细行（竞争度中文名与标签色、长尾标记）。
 *
 * @param {Record<string, unknown>|null|undefined} data 关键词步骤 data（含 keywords）。
 * @returns {Array<Record<string, unknown>>} 关键词行。
 */
export function buildKeywordRows(data) {
  const source = asObject(data)
  const list = Array.isArray(source.keywords) ? source.keywords : []
  return list
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => {
      const isLongTail = item.isLongTail === true
      return {
        keyword: formatText(item.keyword),
        searchVolume: formatInteger(item.searchVolume),
        competition: typeof item.competition === 'string' ? item.competition : '',
        competitionLabel: labelOf(KEYWORD_COMPETITION_LABELS, item.competition, EMPTY_TEXT),
        competitionTagType: tagTypeOf(KEYWORD_COMPETITION_TAG_TYPES, item.competition),
        suggestedCpc: formatCurrency(item.suggestedCpc, 'USD'),
        isLongTail,
        keywordTypeLabel: isLongTail ? '长尾词' : '核心词',
        keywordTypeTagType: isLongTail ? 'warning' : 'primary'
      }
    })
}

/**
 * 整理供应商寻源步骤的供应商明细行（平台、报价、MOQ、店铺评分与链接）。
 *
 * @param {Record<string, unknown>|null|undefined} data 供应商步骤 data（含 suppliers）。
 * @returns {Array<Record<string, unknown>>} 供应商行。
 */
export function buildSupplierRows(data) {
  const source = asObject(data)
  const list = Array.isArray(source.suppliers) ? source.suppliers : []
  return list
    .filter((item) => item && typeof item === 'object' && !Array.isArray(item))
    .map((item) => {
      const url = cleanText(item.url)
      const currency = formatText(item.currency, '') || formatText(source.currency, 'CNY')
      return {
        name: formatText(item.name),
        platform: typeof item.platform === 'string' ? item.platform : '',
        platformLabel: labelOf(SUPPLIER_PLATFORM_LABELS, item.platform, EMPTY_TEXT),
        price: formatCurrency(item.price, currency),
        minOrderQuantity: formatInteger(item.minOrderQuantity),
        shopRating: formatNumber(item.shopRating, { maximumFractionDigits: 2 }),
        revenue: formatText(item.revenue),
        contact: formatText(item.contact),
        url,
        hasUrl: url.length > 0
      }
    })
}

/**
 * 构造趋势步骤关键指标。
 *
 * @param {Record<string, unknown>} data 趋势步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildTrendItems(data) {
  const peakMonths = Array.isArray(data.peakMonths)
    ? data.peakMonths
        .filter((item) => typeof item === 'string' && item.trim())
        .join('、')
    : ''
  return [
    {
      key: 'direction',
      label: '趋势方向',
      value: labelOf(TREND_DIRECTION_LABELS, data.direction, EMPTY_TEXT)
    },
    { key: 'growthRate', label: '增长率', value: formatRatePercent(data.growthRate) },
    { key: 'yoyGrowth', label: '同比增长', value: formatRatePercent(data.yoyGrowth) },
    { key: 'peakMonths', label: '峰值月份', value: peakMonths || EMPTY_TEXT },
    { key: 'timeframe', label: '时间范围', value: formatText(data.timeframe) },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造市场概览步骤关键指标。
 *
 * @param {Record<string, unknown>} data 市场概览步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildMarketOverviewItems(data) {
  const priceStats = asObject(data.priceStats)
  const ratingStats = asObject(data.ratingStats)
  const reviewStats = asObject(data.reviewStats)
  return [
    {
      key: 'totalProductCount',
      label: '商品总数',
      value: formatInteger(data.totalProductCount)
    },
    { key: 'averagePrice', label: '平均价格', value: formatAmount(priceStats.average) },
    { key: 'medianPrice', label: '价格中位数', value: formatAmount(priceStats.median) },
    {
      key: 'priceRange',
      label: '价格区间',
      value: formatRange(priceStats.min, priceStats.max)
    },
    { key: 'brandCount', label: '品牌数', value: formatInteger(data.brandCount) },
    {
      key: 'brandConcentration',
      label: '品牌集中度',
      value: formatRatePercent(data.brandConcentration)
    },
    {
      key: 'averageRating',
      label: '平均评分',
      value: formatNumber(ratingStats.average, { maximumFractionDigits: 2 })
    },
    {
      key: 'averageReviews',
      label: '平均评论数',
      value: formatNumber(reviewStats.average, { maximumFractionDigits: 2 })
    },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造利润测算步骤关键指标（金额按步骤币种格式化）。
 *
 * @param {Record<string, unknown>} data 利润步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildProfitItems(data) {
  const currency =
    typeof data.currency === 'string' && data.currency.trim()
      ? data.currency.trim().toUpperCase()
      : 'USD'
  const meetsTargetItem = { key: 'meetsTarget', label: '是否达标', value: '—' }
  if (data.meetsTarget === true) {
    meetsTargetItem.value = '达标'
    meetsTargetItem.tagType = 'success'
  } else if (data.meetsTarget === false) {
    meetsTargetItem.value = '未达标'
    meetsTargetItem.tagType = 'danger'
  }
  return [
    {
      key: 'sellingPrice',
      label: '售价',
      value: formatCurrency(data.sellingPrice, currency)
    },
    { key: 'costPrice', label: '成本价', value: formatCurrency(data.costPrice, currency) },
    { key: 'totalFees', label: '总费用', value: formatCurrency(data.totalFees, currency) },
    { key: 'netProfit', label: '净利润', value: formatCurrency(data.netProfit, currency) },
    { key: 'profitMargin', label: '利润率', value: formatPercentValue(data.profitMarginPercent) },
    {
      key: 'targetMargin',
      label: '目标利润率',
      value: formatRatePercent(data.targetMarginRate)
    },
    meetsTargetItem,
    { key: 'currency', label: '币种', value: formatText(data.currency) }
  ]
}

/**
 * 构造竞品分析步骤关键指标。
 *
 * @param {Record<string, unknown>} data 竞品步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildCompetitorItems(data) {
  const priceRange = asObject(data.priceRange)
  return [
    {
      key: 'competitorCount',
      label: '竞品数量',
      value: formatInteger(data.competitorCount)
    },
    {
      key: 'priceRange',
      label: '价格区间',
      value: formatRange(priceRange.min, priceRange.max)
    },
    {
      key: 'averageRating',
      label: '平均评分',
      value: formatNumber(data.averageRating, { maximumFractionDigits: 2 })
    },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造综合评分步骤关键指标（推荐建议带标签色）。
 *
 * @param {Record<string, unknown>} data 综合评分步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildScoreItems(data) {
  const missingList = Array.isArray(data.missingDimensions) ? data.missingDimensions : null
  const missing = missingList
    ? missingList
        .filter((item) => typeof item === 'string' && item)
        .map((item) => labelOf(SCORE_DIMENSION_LABELS, item, item))
        .join('、')
    : ''
  const recommendationItem = {
    key: 'recommendation',
    label: '推荐建议',
    value: labelOf(RECOMMENDATION_LABELS, data.recommendation, EMPTY_TEXT)
  }
  const recommendationTag = tagTypeOf(RECOMMENDATION_TAG_TYPES, data.recommendation, '')
  if (recommendationTag) recommendationItem.tagType = recommendationTag
  return [
    {
      key: 'overallScore',
      label: '综合得分',
      value: formatNumber(data.overallScore, { maximumFractionDigits: 1 })
    },
    { key: 'grade', label: '综合等级', value: formatText(data.grade) },
    recommendationItem,
    { key: 'advice', label: '建议', value: formatText(data.advice) },
    {
      key: 'missingDimensions',
      label: '缺失维度',
      value: missingList ? missing || '无' : EMPTY_TEXT
    },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造类目穿透步骤关键指标。
 *
 * @param {Record<string, unknown>} data 类目步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildCategoryItems(data) {
  return [
    { key: 'categoryName', label: '类目名称', value: formatText(data.categoryName) },
    { key: 'depth', label: '下钻深度', value: formatInteger(data.depth) },
    { key: 'nodeCount', label: '节点数', value: formatInteger(data.nodeCount) },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造评论分析步骤关键指标。
 *
 * @param {Record<string, unknown>} data 评论步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildReviewItems(data) {
  const sentiment = asObject(data.sentimentScores)
  const asins = normalizeStringList(data.asins).join('、')
  return [
    { key: 'asins', label: '分析 ASIN', value: asins || EMPTY_TEXT },
    { key: 'reviewCount', label: '评论数', value: formatInteger(data.reviewCount) },
    {
      key: 'avgRating',
      label: '平均评分',
      value: formatNumber(data.avgRating, { maximumFractionDigits: 2 })
    },
    {
      key: 'positiveSentiment',
      label: '正面情感占比',
      value: formatRatePercent(sentiment.positive)
    },
    {
      key: 'negativeSentiment',
      label: '负面情感占比',
      value: formatRatePercent(sentiment.negative)
    },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造关键词研究步骤关键指标。
 *
 * @param {Record<string, unknown>} data 关键词步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildKeywordItems(data) {
  const core = normalizeStringList(data.coreKeywords)
  const longTail = normalizeStringList(data.longTailKeywords)
  const lowCompetition = normalizeStringList(data.lowCompetitionKeywords)
  return [
    { key: 'keywordCount', label: '关键词数', value: formatInteger(data.keywordCount) },
    { key: 'coreKeywords', label: '核心词', value: core.join('、') || EMPTY_TEXT },
    { key: 'longTailKeywords', label: '长尾词', value: longTail.join('、') || EMPTY_TEXT },
    {
      key: 'lowCompetitionKeywords',
      label: '低竞争词',
      value: lowCompetition.join('、') || EMPTY_TEXT
    },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 构造供应商寻源步骤关键指标（含供应链分档文案）。
 *
 * @param {Record<string, unknown>} data 供应商步骤 data。
 * @returns {Array<{ key: string, label: string, value: string, tagType?: string }>} 指标展示项。
 */
function buildSupplierItems(data) {
  const priceRange = asObject(data.priceRange)
  const currency = formatText(data.currency, 'CNY')
  const supplyCount = resolveSupplierCount(data)
  return [
    { key: 'supplierCount', label: '供应商数量', value: formatInteger(data.supplierCount) },
    {
      key: 'platform',
      label: '寻源平台',
      value: labelOf(SUPPLIER_PLATFORM_LABELS, data.platform, EMPTY_TEXT)
    },
    {
      key: 'priceRange',
      label: '报价区间',
      value: formatCurrencyRange(priceRange.min, priceRange.max, currency)
    },
    { key: 'currency', label: '币种', value: formatText(data.currency) },
    {
      key: 'supplyChainTier',
      label: '供应链分档',
      value: describeSupplyChainTier(supplyCount)
    },
    { key: 'sourceName', label: '数据来源', value: formatText(data.sourceName) },
    withAvailability({ key: 'available', label: '数据状态' }, data.available)
  ]
}

/**
 * 递归展开类目树节点为带路径 key 的表格行。
 *
 * @param {unknown} nodes 类目节点数组。
 * @param {string} prefix 父级路径前缀。
 * @returns {Array<Record<string, unknown>>} 类目树行。
 */
function buildCategoryNodeRows(nodes, prefix) {
  if (!Array.isArray(nodes)) return []
  return nodes
    .filter((node) => node && typeof node === 'object' && !Array.isArray(node))
    .map((node, index) => {
      const key = prefix ? `${prefix}-${index}` : String(index)
      return {
        key,
        name: formatText(node.name),
        nodeId: formatText(node.nodeId),
        level: formatInteger(node.level),
        bsrBenchmark: formatInteger(node.bsrBenchmark),
        marketSizeEstimate: formatText(node.marketSizeEstimate),
        children: buildCategoryNodeRows(node.children, key)
      }
    })
}

/**
 * 从供应商步骤 data 解析可用供应商数量：优先 supplierCount，缺失时回退 suppliers 长度。
 *
 * @param {Record<string, unknown>} data 供应商步骤 data。
 * @returns {number|null} 可用供应商数量；无数据返回 null。
 */
function resolveSupplierCount(data) {
  const raw = toNumber(data.supplierCount)
  if (raw !== null) return raw
  if (Array.isArray(data.suppliers)) return data.suppliers.length
  return null
}

/**
 * 把数组中的字符串项去空白并过滤空值/非法项。
 *
 * @param {unknown} value 原始数组。
 * @returns {string[]} 清洗后的字符串列表。
 */
function normalizeStringList(value) {
  if (!Array.isArray(value)) return []
  return value
    .filter((item) => typeof item === 'string')
    .map((item) => item.trim())
    .filter((item) => item.length > 0)
}

/**
 * 整理评论要点列表：兼容后端 { keyword, count } 对象与纯字符串两种形态。
 * 带有效次数的对象展示为「keyword（N 次）」，无效项忽略。
 *
 * @param {unknown} value 原始要点数组。
 * @returns {string[]} 清洗后的展示文本列表。
 */
function normalizeReviewPointList(value) {
  if (!Array.isArray(value)) return []
  const result = []
  for (const item of value) {
    if (typeof item === 'string') {
      const text = item.trim()
      if (text) result.push(text)
      continue
    }
    if (item && typeof item === 'object' && !Array.isArray(item)) {
      const keyword = cleanText(item.keyword)
      if (!keyword) continue
      const count = toNumber(item.count)
      result.push(
        count !== null && count >= 0
          ? `${keyword}（${Math.floor(count)} 次）`
          : keyword
      )
    }
  }
  return result
}

/**
 * 读取评分维度值：优先接口层 camelCase 键（如 marketDemand），缺失时回退 snake_case。
 *
 * @param {Record<string, unknown>} source 维度映射（scoreBreakdown 或 weights）。
 * @param {string} key 维度 snake_case 键。
 * @returns {unknown} 维度值。
 */
function readDimensionValue(source, key) {
  const object = asObject(source)
  const apiKey = SCORE_DIMENSION_API_KEYS[key]
  if (apiKey && Object.prototype.hasOwnProperty.call(object, apiKey)) {
    return object[apiKey]
  }
  return object[key]
}

/**
 * 按币种格式化金额区间（如供应商报价区间）；两端都非法时回退占位符。
 *
 * @param {unknown} min 下限。
 * @param {unknown} max 上限。
 * @param {string} currency 币种代码。
 * @returns {string} 金额区间文本。
 */
function formatCurrencyRange(min, max, currency) {
  const low = toNumber(min)
  const high = toNumber(max)
  if (low === null && high === null) return EMPTY_TEXT
  return `${formatCurrency(low, currency)} ~ ${formatCurrency(high, currency)}`
}

/**
 * 为指标补全数据可用性文案与标签色；非布尔值保持占位符。
 *
 * @param {{ key: string, label: string }} base 指标基础信息。
 * @param {unknown} available 数据可用性标记。
 * @returns {{ key: string, label: string, value: string, tagType?: string }} 指标项。
 */
function withAvailability(base, available) {
  if (available === true) return { ...base, value: '可用', tagType: 'success' }
  if (available === false) return { ...base, value: '不可用', tagType: 'warning' }
  return { ...base, value: EMPTY_TEXT }
}

/**
 * 清洗字符串输入：仅接受字符串并去除首尾空白，其余返回空字符串。
 *
 * @param {unknown} value 原始值。
 * @returns {string} 清洗后的字符串。
 */
function cleanText(value) {
  return typeof value === 'string' ? value.trim() : ''
}

/**
 * 把可转数字的值解析为有限数字；空值、布尔与非法字符串返回 null。
 *
 * @param {unknown} value 原始值。
 * @returns {number|null} 有限数字或 null。
 */
function toNumber(value) {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

/**
 * 把非负计数解析为整数；非法或负数回退为 0。
 *
 * @param {unknown} value 原始计数。
 * @returns {number} 非负整数。
 */
function toNonNegativeInt(value) {
  const number = toNumber(value)
  if (number === null || number < 0) return 0
  return Math.floor(number)
}

/**
 * 确保值为普通对象，否则返回空对象。
 *
 * @param {unknown} value 原始值。
 * @returns {Record<string, unknown>} 普通对象。
 */
function asObject(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
}

/**
 * 比率转百分比文本（0.35 → 35%）；非法值回退占位符。
 *
 * @param {unknown} value 比率值。
 * @returns {string} 百分比文本。
 */
function formatRatePercent(value) {
  const number = toNumber(value)
  if (number === null) return EMPTY_TEXT
  return `${formatNumber(number * 100, { maximumFractionDigits: 2 })}%`
}

/**
 * 已是百分数的数值转百分比文本（34.3 → 34.3%）；非法值回退占位符。
 *
 * @param {unknown} value 百分数值。
 * @returns {string} 百分比文本。
 */
function formatPercentValue(value) {
  const number = toNumber(value)
  if (number === null) return EMPTY_TEXT
  return `${formatNumber(number, { maximumFractionDigits: 2 })}%`
}

/**
 * 缓存有效期小时数格式化（如 6 → "6 小时"）；非法或负数回退占位符。
 *
 * @param {unknown} value 小时数。
 * @returns {string} 展示文本。
 */
function formatTtlHours(value) {
  const number = toNumber(value)
  if (number === null || number < 0) return EMPTY_TEXT
  return `${formatNumber(number, { maximumFractionDigits: 1 })} 小时`
}

/**
 * 金额数字格式化（两位小数，无币种符号）；非法值回退占位符。
 *
 * @param {unknown} value 金额数字。
 * @returns {string} 格式化金额。
 */
function formatAmount(value) {
  const number = toNumber(value)
  if (number === null) return EMPTY_TEXT
  return formatNumber(number, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/**
 * 格式化区间文本（如价格区间）；两端都非法时回退占位符。
 *
 * @param {unknown} min 下限。
 * @param {unknown} max 上限。
 * @returns {string} 区间文本。
 */
function formatRange(min, max) {
  const low = toNumber(min)
  const high = toNumber(max)
  if (low === null && high === null) return EMPTY_TEXT
  return `${formatAmount(low)} ~ ${formatAmount(high)}`
}

/**
 * 格式化意图附加参数值：文本去空白，数字/布尔转字符串，空值回退占位符。
 *
 * @param {unknown} value 参数值。
 * @returns {string} 展示文本。
 */
function formatParamValue(value) {
  if (value === null || value === undefined) return EMPTY_TEXT
  if (typeof value === 'string') return formatText(value)
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : EMPTY_TEXT
  if (typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return EMPTY_TEXT
  }
}

/**
 * 规范化多行文本：统一换行符为 \n 并去除首尾空白，保留内部换行。
 *
 * @param {unknown} value 原始文本。
 * @returns {string} 规范化后的文本。
 */
function normalizeMultiline(value) {
  if (typeof value !== 'string') return ''
  return value.replace(/\r\n?/g, '\n').trim()
}

/**
 * 转义 HTML 特殊字符，避免 Markdown 原文中的标签被浏览器执行。
 *
 * @param {unknown} value 原始文本。
 * @returns {string} 转义后的文本。
 */
function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/**
 * 渲染单行 Markdown 内联格式（行内代码与加粗），输入原文时内部先做 HTML 转义。
 *
 * @param {string} text 已转义的文本片段。
 * @returns {string} 可安全插入的 HTML 片段。
 */
function renderInlineHtml(text) {
  const codes = []
  const withPlaceholders = String(text ?? '').replace(/`([^`]+)`/g, (_, code) => {
    codes.push(code)
    return `\uE000${codes.length - 1}\uE001`
  })
  const withBold = withPlaceholders.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
  return withBold.replace(/\uE000(\d+)\uE001/g, (_, index) => `<code>${codes[Number(index)]}</code>`)
}

/**
 * 拆分 Markdown 表格行单元格（去除首尾竖线并按竖线分割）。
 *
 * @param {string} line 表格行文本。
 * @returns {string[]} 单元格文本列表。
 */
function splitTableCells(line) {
  const trimmed = String(line ?? '').trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split('|').map((cell) => cell.trim())
}

/**
 * 判断是否为 Markdown 表格行。
 *
 * @param {string} line 行文本。
 * @returns {boolean} 是表格行返回 true。
 */
function isTableRow(line) {
  const text = String(line ?? '').trim()
  return text.startsWith('|') && text.endsWith('|') && text.length > 2
}

/**
 * 判断是否为 Markdown 表格分隔行（如 | --- | --- |）。
 *
 * @param {string} line 行文本。
 * @returns {boolean} 是分隔行返回 true。
 */
function isTableSeparator(line) {
  const cells = splitTableCells(line)
  return cells.length > 0 && cells.every((cell) => /^:?-{2,}:?$/.test(cell))
}

/**
 * 判断某行是否开启一个块级 Markdown 元素（用于段落收集时终止）。
 *
 * @param {string} line 行文本。
 * @returns {boolean} 是块级起始返回 true。
 */
function isBlockStart(line) {
  const trimmed = String(line ?? '').trim()
  if (!trimmed) return true
  if (isTableRow(line)) return true
  if (/^(#{1,6})\s+/.test(trimmed)) return true
  if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) return true
  if (/^>\s?/.test(trimmed)) return true
  if (/^[-*]\s+/.test(trimmed)) return true
  if (/^\d+\.\s+/.test(trimmed)) return true
  return false
}

/**
 * 把 Markdown 报告渲染为安全的 HTML（支持标题、段落、列表、引用、表格、加粗与行内代码）。
 *
 * @param {unknown} markdown Markdown 文本。
 * @returns {string} 可直接用于 v-html 的安全 HTML。
 */
export function renderMarkdownToHtml(markdown) {
  const lines = normalizeMultiline(markdown).split('\n')
  const html = []
  let index = 0
  const inline = (text) => renderInlineHtml(escapeHtml(text))
  while (index < lines.length) {
    const line = lines[index]
    const trimmed = line.trim()
    if (!trimmed) {
      index += 1
      continue
    }
    if (isTableRow(line)) {
      const tableLines = []
      while (index < lines.length && isTableRow(lines[index])) {
        tableLines.push(lines[index])
        index += 1
      }
      if (tableLines.length >= 2 && isTableSeparator(tableLines[1])) {
        const headers = splitTableCells(tableLines[0])
        const bodyRows = tableLines.slice(2).map(splitTableCells)
        const headHtml = headers.map((cell) => `<th>${inline(cell)}</th>`).join('')
        const bodyHtml = bodyRows
          .map((cells) => `<tr>${cells.map((cell) => `<td>${inline(cell)}</td>`).join('')}</tr>`)
          .join('')
        html.push(
          `<div class="md-table-wrap"><table><thead><tr>${headHtml}</tr></thead>` +
            `<tbody>${bodyHtml}</tbody></table></div>`
        )
      } else {
        html.push(`<p>${tableLines.map((item) => inline(item.trim())).join('<br>')}</p>`)
      }
      continue
    }
    const heading = trimmed.match(/^(#{1,6})\s+(.*)$/)
    if (heading) {
      const level = Math.min(heading[1].length, 4)
      html.push(`<h${level}>${inline(heading[2])}</h${level}>`)
      index += 1
      continue
    }
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      html.push('<hr>')
      index += 1
      continue
    }
    if (/^>\s?/.test(trimmed)) {
      const parts = []
      while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
        parts.push(inline(lines[index].replace(/^\s*>\s?/, '')))
        index += 1
      }
      html.push(`<blockquote>${parts.join('<br>')}</blockquote>`)
      continue
    }
    if (/^\s*[-*]\s+/.test(line)) {
      const items = []
      while (index < lines.length && /^\s*[-*]\s+/.test(lines[index])) {
        items.push(inline(lines[index].replace(/^\s*[-*]\s+/, '')))
        index += 1
      }
      html.push(`<ul>${items.map((item) => `<li>${item}</li>`).join('')}</ul>`)
      continue
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = []
      while (index < lines.length && /^\s*\d+\.\s+/.test(lines[index])) {
        items.push(inline(lines[index].replace(/^\s*\d+\.\s+/, '')))
        index += 1
      }
      html.push(`<ol>${items.map((item) => `<li>${item}</li>`).join('')}</ol>`)
      continue
    }
    const paragraph = [trimmed]
    index += 1
    while (index < lines.length && !isBlockStart(lines[index])) {
      paragraph.push(lines[index].trim())
      index += 1
    }
    html.push(`<p>${paragraph.map((item) => inline(item)).join('<br>')}</p>`)
  }
  return html.join('\n')
}
