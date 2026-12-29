// 选品调研纯函数测试：枚举映射、表单校验、运行摘要、步骤进度、来源降级标识与图表配置。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  CONFIDENCE_LABELS,
  CONFIDENCE_TAG_TYPES,
  DATA_SOURCE_LABELS,
  DATA_SOURCE_TAG_TYPES,
  GRADE_TAG_TYPES,
  KEYWORD_COMPETITION_LABELS,
  KEYWORD_COMPETITION_TAG_TYPES,
  MARKETPLACE_LABELS,
  MARKETPLACE_OPTIONS,
  RECOMMENDATION_LABELS,
  RECOMMENDATION_TAG_TYPES,
  RESEARCH_INTENT_LABELS,
  RESEARCH_DEMO_QUESTIONS,
  RESEARCH_PATH_LABELS,
  RESEARCH_POLL_INTERVAL_MS,
  RESEARCH_POLL_TIMEOUT_MESSAGE,
  RESEARCH_POLL_TIMEOUT_MS,
  RESEARCH_QUERY_MAX_LENGTH,
  RESEARCH_RUN_STATUS_LABELS,
  RESEARCH_RUN_STATUS_TAG_TYPES,
  RESEARCH_STEP_LABELS,
  RESEARCH_STEP_ORDER,
  RESEARCH_STEP_STATUS_LABELS,
  RESEARCH_STEP_STATUS_TAG_TYPES,
  RESEARCH_STOP_REASON_LABELS,
  RESEARCH_STOP_REASON_TAG_TYPES,
  REVIEW_SENTIMENT_LABELS,
  SCORE_DIMENSION_LABELS,
  SCORE_DIMENSION_ORDER,
  SUPPLIER_PLATFORM_LABELS,
  SUPPLY_CHAIN_TIER_NOTE,
  TREND_DIRECTION_LABELS,
  buildCategoryRows,
  buildCacheStatsItems,
  buildCompetitorPriceOption,
  buildCompetitorRows,
  buildKeywordRows,
  buildResearchIntentParamRows,
  buildResearchPollHint,
  buildResearchResultText,
  buildRunDetailPath,
  buildResearchRunMetaItems,
  buildResearchRunQuery,
  buildResearchRunRows,
  buildResearchRunSummary,
  buildReviewPoints,
  buildReviewRatingRows,
  buildReviewSentimentChartOption,
  buildReviewSentimentRows,
  buildScoreChartOption,
  buildScoreRows,
  buildStepDataItems,
  buildStepProgress,
  buildSupplierRows,
  buildTrendChartOption,
  buildTrendEvidence,
  buildTrendPeakRows,
  canManageCache,
  canRunResearch,
  describeSupplyChainTier,
  evaluateResearchPollTimeout,
  findStepData,
  isResearchRunTerminal,
  renderMarkdownToHtml,
  validateResearchForm
} from '../src/utils/productResearch.js'

const VALID_TAG_TYPES = ['primary', 'success', 'warning', 'danger', 'info']

const SAMPLE_RUN = {
  runId: 'run-001',
  query: '无线充电器',
  keyword: 'wireless charger',
  intent: 'full_pipeline',
  marketplace: 'US',
  status: 'stopped',
  stopReason: 'trend_down',
  path: 'pipeline',
  createdBy: 'planner',
  createdAt: '2026-12-24T01:02:03+00:00',
  updatedAt: '2026-12-24T01:05:00+00:00',
  intentResult: {
    query: '无线充电器',
    intent: 'full_pipeline',
    keyword: 'wireless charger',
    marketplace: 'US',
    additionalParams: { timeframe: '12m', selling_price: 29.99 }
  },
  steps: [],
  report: '# 报告\n\n- 结论',
  answer: '',
  message: '趋势下行，已提前终止',
  llmCalls: 3
}

test('RESEARCH_DEMO_QUESTIONS 提供 11 个模拟问题且问题非空不重复', () => {
  assert.equal(RESEARCH_DEMO_QUESTIONS.length, 11)
  assert.deepEqual(
    RESEARCH_DEMO_QUESTIONS.map((item) => item.index),
    [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
  )
  assert.equal(new Set(RESEARCH_DEMO_QUESTIONS.map((item) => item.key)).size, 11)
  for (const item of RESEARCH_DEMO_QUESTIONS) {
    assert.ok(item.label.trim())
    assert.ok(item.question.trim())
    assert.ok(item.question.length <= RESEARCH_QUERY_MAX_LENGTH)
  }
  assert.equal(new Set(RESEARCH_DEMO_QUESTIONS.map((item) => item.question)).size, 11)
})

test('枚举映射覆盖后端枚举并保持标签色合法', () => {
  assert.ok(Object.isFrozen(RESEARCH_INTENT_LABELS))
  assert.deepEqual(Object.keys(RESEARCH_INTENT_LABELS), [
    'full_pipeline',
    'market_overview',
    'trend',
    'category',
    'competitor',
    'review',
    'keyword',
    'profit',
    'supplier',
    'score',
    'qna'
  ])
  assert.equal(RESEARCH_INTENT_LABELS.full_pipeline, '全流程调研')
  assert.equal(RESEARCH_INTENT_LABELS.qna, '通用问答')
  assert.deepEqual(RESEARCH_PATH_LABELS, {
    pipeline: '九步 Pipeline',
    single_step: '单工具分析',
    qna: '通用问答'
  })
  assert.deepEqual(RESEARCH_STEP_ORDER, [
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
  for (const step of RESEARCH_STEP_ORDER) {
    assert.equal(typeof RESEARCH_STEP_LABELS[step], 'string')
  }
  assert.deepEqual(Object.keys(MARKETPLACE_LABELS), ['US', 'UK', 'DE', 'JP', 'CA'])
  assert.deepEqual(
    MARKETPLACE_OPTIONS.map((item) => item.value),
    ['US', 'UK', 'DE', 'JP', 'CA']
  )
  for (const [value, label] of Object.entries(MARKETPLACE_LABELS)) {
    assert.ok(label.startsWith('亚马逊'), `${value} 标签应标明亚马逊`)
  }
  for (const item of MARKETPLACE_OPTIONS) {
    assert.equal(item.label, MARKETPLACE_LABELS[item.value])
  }
  assert.equal(RESEARCH_QUERY_MAX_LENGTH, 1000)

  assert.equal(DATA_SOURCE_LABELS.fallback, '兜底数据')
  assert.equal(DATA_SOURCE_LABELS.mixed, '混合来源')
  assert.equal(CONFIDENCE_LABELS.low, '低置信度')
  assert.equal(TREND_DIRECTION_LABELS.down, '下降')
  assert.equal(RECOMMENDATION_LABELS.caution, '谨慎评估')
  assert.deepEqual(SCORE_DIMENSION_ORDER, [
    'market_demand',
    'trend',
    'competition',
    'profit',
    'supply_chain'
  ])
  for (const key of SCORE_DIMENSION_ORDER) {
    assert.equal(typeof SCORE_DIMENSION_LABELS[key], 'string')
  }

  const tagMaps = [
    RESEARCH_RUN_STATUS_TAG_TYPES,
    RESEARCH_STEP_STATUS_TAG_TYPES,
    DATA_SOURCE_TAG_TYPES,
    CONFIDENCE_TAG_TYPES,
    RESEARCH_STOP_REASON_TAG_TYPES,
    RECOMMENDATION_TAG_TYPES,
    GRADE_TAG_TYPES
  ]
  for (const map of tagMaps) {
    for (const value of Object.values(map)) {
      assert.ok(VALID_TAG_TYPES.includes(value))
    }
  }
  assert.equal(RESEARCH_RUN_STATUS_LABELS.running, '运行中')
  assert.equal(RESEARCH_STEP_STATUS_LABELS.skipped, '已跳过')
  assert.equal(RESEARCH_STOP_REASON_LABELS.llm_budget_exceeded, 'LLM 调用预算已用尽')
})

test('canRunResearch 仅允许具备 run 权限的 planner 与 buyer', () => {
  assert.equal(canRunResearch('planner'), true)
  assert.equal(canRunResearch('buyer'), true)
  assert.equal(canRunResearch('viewer'), false)
  assert.equal(canRunResearch('unknown-role'), false)
  assert.equal(canRunResearch(null), false)
})

test('validateResearchForm 清洗输入并生成请求载荷（不再传输出语言）', () => {
  const result = validateResearchForm({
    query: '  无线充电器  ',
    marketplace: ' US ',
    language: '  zh '
  })
  assert.equal(result.valid, true)
  assert.deepEqual(result.errors, {})
  assert.deepEqual(result.payload, {
    query: '无线充电器',
    marketplace: 'US'
  })
  assert.equal(Object.prototype.hasOwnProperty.call(result.payload, 'language'), false)

  const minimal = validateResearchForm({ query: '蓝牙耳机', marketplace: '' })
  assert.equal(minimal.valid, true)
  assert.deepEqual(minimal.payload, { query: '蓝牙耳机' })
  assert.equal(Object.prototype.hasOwnProperty.call(minimal.payload, 'marketplace'), false)
})

test('validateResearchForm 校验长度与站点枚举', () => {
  const empty = validateResearchForm(null)
  assert.equal(empty.valid, false)
  assert.ok(empty.errors.query)
  assert.equal(empty.payload.query, '')

  const blank = validateResearchForm({ query: '   ' })
  assert.equal(blank.valid, false)
  assert.ok(blank.errors.query)

  const tooLong = validateResearchForm({ query: 'a'.repeat(1001) })
  assert.equal(tooLong.valid, false)
  assert.ok(tooLong.errors.query)

  const exactQuery = validateResearchForm({ query: 'a'.repeat(1000) })
  assert.equal(exactQuery.valid, true)

  const badMarketplace = validateResearchForm({ query: '充电器', marketplace: 'FR' })
  assert.equal(badMarketplace.valid, false)
  assert.ok(badMarketplace.errors.marketplace)
})

test('buildResearchRunQuery 规范分页参数', () => {
  assert.deepEqual(buildResearchRunQuery(), { page: 1, pageSize: 20 })
  assert.deepEqual(buildResearchRunQuery(null), { page: 1, pageSize: 20 })
  assert.deepEqual(buildResearchRunQuery({ page: '3', pageSize: 50 }), { page: 3, pageSize: 50 })
  assert.deepEqual(buildResearchRunQuery({ page: 0, pageSize: 1000 }), { page: 1, pageSize: 100 })
  assert.deepEqual(buildResearchRunQuery({ page: -2, pageSize: 'abc' }), { page: 1, pageSize: 20 })
})

test('buildResearchRunSummary 与列表行格式化枚举与时间', () => {
  const summary = buildResearchRunSummary(SAMPLE_RUN)
  assert.equal(summary.runId, 'run-001')
  assert.equal(summary.query, '无线充电器')
  assert.equal(summary.keyword, 'wireless charger')
  assert.equal(summary.intent, 'full_pipeline')
  assert.equal(summary.intentLabel, '全流程调研')
  assert.equal(summary.marketplace, 'US')
  assert.equal(summary.marketplaceLabel, '亚马逊美国站')
  assert.equal(summary.status, 'stopped')
  assert.equal(summary.statusLabel, '已停止')
  assert.equal(summary.statusTagType, 'warning')
  assert.equal(summary.stopReason, 'trend_down')
  assert.equal(summary.stopReasonLabel, '趋势下行')
  assert.equal(summary.stopReasonTagType, 'danger')
  assert.equal(summary.path, 'pipeline')
  assert.equal(summary.pathLabel, '九步 Pipeline')
  assert.equal(summary.createdBy, 'planner')
  assert.equal(summary.createdAt, '2026-12-24 09:02:03')
  assert.equal(summary.updatedAt, '2026-12-24 09:05:00')

  const fallback = buildResearchRunSummary({
    intent: 'mystery',
    status: 'unknown',
    stopReason: null,
    path: 'other',
    marketplace: 'FR'
  })
  assert.equal(fallback.runId, '—')
  assert.equal(fallback.query, '—')
  assert.equal(fallback.intentLabel, '—')
  assert.equal(fallback.statusLabel, '—')
  assert.equal(fallback.statusTagType, 'info')
  assert.equal(fallback.stopReasonLabel, '—')
  assert.equal(fallback.stopReasonTagType, 'info')
  assert.equal(fallback.pathLabel, '—')
  assert.equal(fallback.marketplaceLabel, '—')
  assert.equal(fallback.createdBy, '—')
  assert.equal(fallback.createdAt, '—')

  const rows = buildResearchRunRows([null, SAMPLE_RUN, 'bad', { runId: 'run-002' }])
  assert.equal(rows.length, 2)
  assert.equal(rows[0].runId, 'run-001')
  assert.equal(rows[1].runId, 'run-002')
  assert.deepEqual(buildResearchRunRows(null), [])
  assert.deepEqual(buildResearchRunRows({ items: [] }), [])
})

test('buildResearchRunMetaItems 输出详情元信息与空值占位', () => {
  const items = buildResearchRunMetaItems(SAMPLE_RUN)
  assert.deepEqual(
    items.map((item) => item.key),
    [
      'runId',
      'keyword',
      'intent',
      'marketplace',
      'path',
      'createdBy',
      'createdAt',
      'updatedAt',
      'llmCalls'
    ]
  )
  assert.deepEqual(
    items.map((item) => item.label),
    [
      '运行 ID',
      '关键词',
      '识别意图',
      '目标站点',
      '执行路径',
      '发起人',
      '创建时间',
      '更新时间',
      'LLM 调用次数'
    ]
  )
  assert.deepEqual(
    items.map((item) => item.value),
    [
      'run-001',
      'wireless charger',
      '全流程调研',
      '亚马逊美国站',
      '九步 Pipeline',
      'planner',
      '2026-12-24 09:02:03',
      '2026-12-24 09:05:00',
      '3'
    ]
  )

  const empty = buildResearchRunMetaItems(null)
  assert.deepEqual(
    empty.map((item) => item.value),
    ['—', '—', '—', '—', '—', '—', '—', '—', '—']
  )
})

test('buildResearchIntentParamRows 映射已知附加参数并保留未知键名', () => {
  const rows = buildResearchIntentParamRows({
    timeframe: '12m',
    selling_price: 29.99,
    product_count: '20',
    custom_flag: true,
    empty_value: '',
    nullable: null
  })
  assert.deepEqual(
    rows.map((row) => row.key),
    ['timeframe', 'selling_price', 'product_count', 'custom_flag', 'empty_value', 'nullable']
  )
  assert.deepEqual(
    rows.map((row) => row.label),
    ['时间范围', '售价', '样本数量', 'custom_flag', 'empty_value', 'nullable']
  )
  assert.deepEqual(
    rows.map((row) => row.value),
    ['12m', '29.99', '20', 'true', '—', '—']
  )
  assert.deepEqual(buildResearchIntentParamRows(SAMPLE_RUN.intentResult.additionalParams), [
    { key: 'timeframe', label: '时间范围', value: '12m' },
    { key: 'selling_price', label: '售价', value: '29.99' }
  ])
  assert.deepEqual(buildResearchIntentParamRows(null), [])
  assert.deepEqual(buildResearchIntentParamRows([]), [])
})

test('buildResearchResultText 按执行路径选择报告或回答并保留换行', () => {
  const report = buildResearchResultText({
    path: 'pipeline',
    report: '  # 调研报告\r\n\r\n- 第一行\n- 第二行  ',
    answer: '不应展示'
  })
  assert.equal(report.kind, 'report')
  assert.equal(report.label, '调研报告')
  assert.equal(report.content, '# 调研报告\n\n- 第一行\n- 第二行')
  assert.equal(report.hasContent, true)

  const emptyReport = buildResearchResultText({ path: 'pipeline', report: '   ', answer: '忽略' })
  assert.equal(emptyReport.content, '')
  assert.equal(emptyReport.hasContent, false)
  assert.ok(emptyReport.emptyText.trim().length > 0)

  const qna = buildResearchResultText({
    path: 'qna',
    report: '',
    answer: '第一行\r\n\r\n第二行\n第三行'
  })
  assert.equal(qna.kind, 'answer')
  assert.equal(qna.label, '问答回答')
  assert.equal(qna.content, '第一行\n\n第二行\n第三行')
  assert.equal(qna.hasContent, true)

  const single = buildResearchResultText({ path: 'single_step', answer: '单工具结论' })
  assert.equal(single.kind, 'answer')
  assert.equal(single.label, '分析结论')
  assert.equal(single.content, '单工具结论')

  const missing = buildResearchResultText(null)
  assert.equal(missing.kind, 'answer')
  assert.equal(missing.content, '')
  assert.equal(missing.hasContent, false)
})

test('buildStepProgress 整理步骤状态、来源、置信度与降级标识', () => {
  const steps = [
    {
      step: 'market_overview',
      status: 'completed',
      source: 'live',
      confidence: 'high',
      message: ' 搜索完成 ',
      llmCalls: 0,
      data: { available: true, totalProductCount: 8 }
    },
    {
      step: 'competitor',
      status: 'completed',
      source: 'mixed',
      confidence: 'low',
      message: '1 个竞品详情不可用，已使用搜索结果基础字段降级',
      llmCalls: 0,
      data: { available: true }
    },
    {
      step: 'trend',
      status: 'failed',
      source: 'fallback',
      confidence: 'low',
      message: 'trend 步骤执行失败：timeout',
      llmCalls: 0,
      data: { available: false }
    },
    {
      step: 'category',
      status: 'skipped',
      source: 'none',
      confidence: null,
      message: '',
      llmCalls: null,
      data: null
    },
    {
      step: 'unknown_step',
      status: 'completed',
      source: 'mystery',
      confidence: 'mystery',
      message: null,
      llmCalls: '2',
      data: {}
    }
  ]
  const progress = buildStepProgress(steps)
  assert.equal(progress.total, 5)
  assert.equal(progress.completed, 3)
  assert.equal(progress.failed, 1)
  assert.equal(progress.skipped, 1)
  assert.equal(progress.percent, 60)
  assert.equal(progress.rows.length, 5)
  assert.deepEqual(
    progress.rows.map((row) => row.label),
    ['市场概览', '竞品分析', '趋势分析', '类目穿透', 'unknown_step']
  )
  assert.deepEqual(
    progress.rows.map((row) => row.index),
    [1, 2, 3, 4, 5]
  )

  const live = progress.rows[0]
  assert.equal(live.statusLabel, '已完成')
  assert.equal(live.statusTagType, 'success')
  assert.equal(live.sourceLabel, '实时数据')
  assert.equal(live.sourceTagType, 'success')
  assert.equal(live.confidenceLabel, '高置信度')
  assert.equal(live.confidenceTagType, 'success')
  assert.equal(live.message, '搜索完成')
  assert.equal(live.llmCalls, 0)
  assert.equal(live.isFallback, false)
  assert.equal(live.isMixed, false)
  assert.equal(live.isDegraded, false)
  assert.equal(live.data.totalProductCount, 8)

  const mixed = progress.rows[1]
  assert.equal(mixed.sourceLabel, '混合来源')
  assert.equal(mixed.sourceTagType, 'warning')
  assert.equal(mixed.confidenceLabel, '低置信度')
  assert.equal(mixed.confidenceTagType, 'danger')
  assert.equal(mixed.isMixed, true)
  assert.equal(mixed.isDegraded, true)

  const failed = progress.rows[2]
  assert.equal(failed.statusLabel, '失败')
  assert.equal(failed.statusTagType, 'danger')
  assert.equal(failed.sourceLabel, '兜底数据')
  assert.equal(failed.isFallback, true)
  assert.equal(failed.isDegraded, true)

  const skipped = progress.rows[3]
  assert.equal(skipped.statusLabel, '已跳过')
  assert.equal(skipped.confidenceLabel, '—')
  assert.equal(skipped.confidenceTagType, 'info')
  assert.equal(skipped.message, '')
  assert.equal(skipped.llmCalls, 0)
  assert.equal(skipped.isDegraded, false)
  assert.deepEqual(skipped.data, {})

  const unknown = progress.rows[4]
  assert.equal(unknown.sourceLabel, '—')
  assert.equal(unknown.sourceTagType, 'info')
  assert.equal(unknown.confidenceLabel, '—')
  assert.equal(unknown.llmCalls, 2)
  assert.equal(unknown.message, '')

  const empty = buildStepProgress(null)
  assert.deepEqual(empty, {
    rows: [],
    total: 0,
    completed: 0,
    failed: 0,
    skipped: 0,
    percent: 0
  })
  assert.deepEqual(buildStepProgress([null, 'bad']).rows, [])
})

test('findStepData 按键提取步骤数据并容错', () => {
  const steps = [
    { step: 'market_overview', data: { totalProductCount: 8 } },
    { step: 'trend', data: { direction: 'up' } },
    { step: 'category', data: null }
  ]
  assert.deepEqual(findStepData(steps, 'trend'), { direction: 'up' })
  assert.equal(findStepData(steps, 'category'), null)
  assert.equal(findStepData(steps, 'profit'), null)
  assert.equal(findStepData(null, 'trend'), null)
})

test('buildStepDataItems 提取趋势与市场概览关键指标', () => {
  const trend = buildStepDataItems({
    step: 'trend',
    data: {
      direction: 'up',
      growthRate: 0.35,
      yoyGrowth: 0.12,
      peakMonths: ['2026-07', '2026-08'],
      timeframe: '12m',
      sourceName: 'Fake 趋势源',
      available: true
    }
  })
  assert.deepEqual(
    trend.map((item) => item.key),
    ['direction', 'growthRate', 'yoyGrowth', 'peakMonths', 'timeframe', 'sourceName', 'available']
  )
  assert.deepEqual(
    trend.map((item) => item.value),
    ['上升', '35%', '12%', '2026-07、2026-08', '12m', 'Fake 趋势源', '可用']
  )

  const trendEmpty = buildStepDataItems({ step: 'trend', data: {} })
  assert.deepEqual(
    trendEmpty.map((item) => item.value),
    ['—', '—', '—', '—', '—', '—', '—']
  )
  const trendDown = buildStepDataItems({
    step: 'trend',
    data: { direction: 'down', growthRate: -0.2, peakMonths: 'bad', available: false }
  })
  assert.equal(trendDown[0].value, '下降')
  assert.equal(trendDown[1].value, '-20%')
  assert.equal(trendDown[3].value, '—')
  assert.equal(trendDown[6].value, '不可用')

  const market = buildStepDataItems({
    step: 'market_overview',
    data: {
      totalProductCount: 12,
      priceStats: { average: 25.5, median: 22, min: 9.9, max: 59.9 },
      ratingStats: { average: 4.35 },
      reviewStats: { average: 180.5 },
      brandCount: 7,
      brandConcentration: 0.42,
      sourceName: 'Fake 亚马逊',
      available: true
    }
  })
  assert.deepEqual(
    market.map((item) => item.key),
    [
      'totalProductCount',
      'averagePrice',
      'medianPrice',
      'priceRange',
      'brandCount',
      'brandConcentration',
      'averageRating',
      'averageReviews',
      'sourceName',
      'available'
    ]
  )
  assert.deepEqual(
    market.map((item) => item.value),
    ['12', '25.50', '22.00', '9.90 ~ 59.90', '7', '42%', '4.35', '180.5', 'Fake 亚马逊', '可用']
  )

  const marketEmpty = buildStepDataItems({
    step: 'market_overview',
    data: {
      totalProductCount: 0,
      priceStats: { average: null, median: null, min: null, max: null },
      ratingStats: { average: null },
      reviewStats: { average: null },
      brandCount: 0,
      brandConcentration: null,
      sourceName: null,
      available: false
    }
  })
  assert.equal(marketEmpty[0].value, '0')
  assert.equal(marketEmpty[1].value, '—')
  assert.equal(marketEmpty[3].value, '—')
  assert.equal(marketEmpty[5].value, '—')
  assert.equal(marketEmpty[8].value, '—')
  assert.equal(marketEmpty[9].value, '不可用')
  assert.deepEqual(buildStepDataItems({ step: 'market_overview', data: null }), [])
})

test('buildStepDataItems 提取利润、竞品与综合评分指标', () => {
  const profit = buildStepDataItems({
    step: 'profit',
    data: {
      sellingPrice: 29.99,
      costPrice: 8.5,
      totalFees: 11.2,
      netProfit: 10.29,
      profitMarginPercent: 34.3,
      targetMarginRate: 0.25,
      meetsTarget: true,
      currency: 'USD'
    }
  })
  assert.deepEqual(
    profit.map((item) => item.key),
    [
      'sellingPrice',
      'costPrice',
      'totalFees',
      'netProfit',
      'profitMargin',
      'targetMargin',
      'meetsTarget',
      'currency'
    ]
  )
  assert.deepEqual(
    profit.map((item) => item.value),
    ['$29.99', '$8.50', '$11.20', '$10.29', '34.3%', '25%', '达标', 'USD']
  )
  assert.equal(profit[6].tagType, 'success')

  const profitFail = buildStepDataItems({
    step: 'profit',
    data: { sellingPrice: 19.99, meetsTarget: false }
  })
  assert.equal(profitFail[0].value, '$19.99')
  assert.equal(profitFail[5].value, '—')
  assert.equal(profitFail[6].value, '未达标')
  assert.equal(profitFail[6].tagType, 'danger')
  assert.equal(profitFail[7].value, '—')

  const competitor = buildStepDataItems({
    step: 'competitor',
    data: {
      competitorCount: 2,
      priceRange: { min: 12.5, max: 39.9 },
      averageRating: 4.25,
      sourceName: 'Fake 亚马逊',
      available: true
    }
  })
  assert.deepEqual(
    competitor.map((item) => item.value),
    ['2', '12.50 ~ 39.90', '4.25', 'Fake 亚马逊', '可用']
  )

  const score = buildStepDataItems({
    step: 'score',
    data: {
      overallScore: 78.5,
      grade: 'B',
      recommendation: 'caution',
      advice: '建议先小批量测试',
      missingDimensions: ['supply_chain', 'profit'],
      available: true
    }
  })
  assert.deepEqual(
    score.map((item) => item.key),
    ['overallScore', 'grade', 'recommendation', 'advice', 'missingDimensions', 'available']
  )
  assert.deepEqual(
    score.map((item) => item.value),
    ['78.5', 'B', '谨慎评估', '建议先小批量测试', '供应链、盈利能力', '可用']
  )
  assert.equal(score[2].tagType, 'warning')

  const scoreNoMissing = buildStepDataItems({
    step: 'score',
    data: { overallScore: 90, recommendation: 'go', missingDimensions: [] }
  })
  assert.equal(scoreNoMissing[4].value, '无')

  const categoryUnavailable = buildStepDataItems({
    step: 'category',
    data: { available: false }
  })
  assert.deepEqual(
    categoryUnavailable.map((item) => item.value),
    ['—', '—', '—', '—', '不可用']
  )
  assert.deepEqual(buildStepDataItems({ step: 'unknown', data: {} }), [])
  assert.deepEqual(buildStepDataItems(null), [])
})

test('buildCompetitorRows 格式化竞品明细并标识详情降级', () => {
  const rows = buildCompetitorRows({
    competitors: [
      {
        asin: 'B001',
        title: '充电器 A',
        price: 19.99,
        rating: 4.5,
        reviewCount: 1234,
        bsr: 1000,
        estimatedSales: 300,
        estimatedSalesBasis: 'bsr',
        brand: 'Anker',
        listingQualityScore: 85,
        detailAvailable: true,
        source: 'live'
      },
      {
        asin: 'B002',
        title: null,
        price: null,
        rating: null,
        reviewCount: null,
        bsr: null,
        estimatedSales: null,
        estimatedSalesBasis: 'none',
        brand: null,
        listingQualityScore: null,
        detailAvailable: false,
        source: 'fallback'
      }
    ]
  })
  assert.equal(rows.length, 2)
  assert.equal(rows[0].asin, 'B001')
  assert.equal(rows[0].title, '充电器 A')
  assert.equal(rows[0].price, '19.99')
  assert.equal(rows[0].rating, '4.5')
  assert.equal(rows[0].reviewCount, '1,234')
  assert.equal(rows[0].bsr, '1,000')
  assert.equal(rows[0].estimatedSales, '300')
  assert.equal(rows[0].estimatedSalesBasis, '按 BSR 估算')
  assert.equal(rows[0].brand, 'Anker')
  assert.equal(rows[0].listingQualityScore, '85')
  assert.equal(rows[0].detailAvailable, true)
  assert.equal(rows[0].detailLabel, '详情可用')
  assert.equal(rows[0].detailTagType, 'success')
  assert.equal(rows[0].sourceLabel, '实时数据')
  assert.equal(rows[0].sourceTagType, 'success')

  assert.equal(rows[1].asin, 'B002')
  assert.equal(rows[1].title, '—')
  assert.equal(rows[1].price, '—')
  assert.equal(rows[1].rating, '—')
  assert.equal(rows[1].reviewCount, '—')
  assert.equal(rows[1].bsr, '—')
  assert.equal(rows[1].estimatedSales, '—')
  assert.equal(rows[1].estimatedSalesBasis, '无法估算')
  assert.equal(rows[1].brand, '—')
  assert.equal(rows[1].listingQualityScore, '—')
  assert.equal(rows[1].detailAvailable, false)
  assert.equal(rows[1].detailLabel, '仅搜索字段')
  assert.equal(rows[1].detailTagType, 'warning')
  assert.equal(rows[1].sourceLabel, '兜底数据')
  assert.equal(rows[1].sourceTagType, 'warning')

  assert.deepEqual(buildCompetitorRows(null), [])
  assert.deepEqual(buildCompetitorRows({ competitors: 'bad' }), [])
})

test('buildTrendChartOption 构建折线图并在无有效点时返回 null', () => {
  const option = buildTrendChartOption({
    trendData: [
      { date: '2026-01', value: 50 },
      { date: '2026-02', value: '55.5' },
      { date: '2026-03', value: null },
      { value: 10 },
      { date: '2026-04', value: 'bad' }
    ]
  })
  assert.ok(option)
  assert.equal(option.tooltip.trigger, 'axis')
  assert.deepEqual(option.xAxis.data, ['2026-01', '2026-02'])
  assert.equal(option.series[0].type, 'line')
  assert.deepEqual(option.series[0].data, [50, 55.5])

  assert.equal(buildTrendChartOption(null), null)
  assert.equal(buildTrendChartOption({}), null)
  assert.equal(buildTrendChartOption({ trendData: [] }), null)
  assert.equal(buildTrendChartOption({ trendData: [{ date: '2026-01', value: null }] }), null)
})

test('buildTrendPeakRows 格式化峰值月份明细并容错', () => {
  const rows = buildTrendPeakRows({
    peakMonthsDetail: [
      { rank: 1, month: '2026-11', year: 2026, value: 88.5 },
      { rank: '2', month: '2026-10', value: '76.25' },
      { rank: 3, month: '', value: null },
      'bad',
      null,
      {}
    ]
  })
  assert.deepEqual(rows, [
    { rank: '1', month: '2026-11', value: '88.5' },
    { rank: '2', month: '2026-10', value: '76.25' },
    { rank: '3', month: '—', value: '—' }
  ])

  assert.deepEqual(buildTrendPeakRows({ peakMonthsDetail: [] }), [])
  assert.deepEqual(buildTrendPeakRows({ peakMonthsDetail: 'bad' }), [])
  assert.deepEqual(buildTrendPeakRows({}), [])
  assert.deepEqual(buildTrendPeakRows(null), [])
})

test('buildTrendEvidence 格式化证据区间、均值与公式并回退空值', () => {
  const evidence = buildTrendEvidence({
    evidence: {
      earlierPeriod: '2025-12~2026-05',
      recentPeriod: '2026-06~2026-11',
      earlierAvg: 30.1234,
      recentAvg: 40.5
    },
    formula: 'growth_rate = (recent_avg / earlier_avg - 1) = (40.5 / 30.1234 - 1)'
  })
  assert.deepEqual(evidence, {
    earlierPeriod: '2025-12~2026-05',
    recentPeriod: '2026-06~2026-11',
    earlierAvg: '30.12',
    recentAvg: '40.5',
    formula: 'growth_rate = (recent_avg / earlier_avg - 1) = (40.5 / 30.1234 - 1)',
    hasEvidence: true
  })

  const partial = buildTrendEvidence({
    evidence: { earlierPeriod: '2026-01~2026-06', earlierAvg: 'bad' }
  })
  assert.deepEqual(partial, {
    earlierPeriod: '2026-01~2026-06',
    recentPeriod: '—',
    earlierAvg: '—',
    recentAvg: '—',
    formula: '',
    hasEvidence: true
  })

  const formulaOnly = buildTrendEvidence({ evidence: null, formula: 'growth_rate = 0' })
  assert.deepEqual(formulaOnly, {
    earlierPeriod: '—',
    recentPeriod: '—',
    earlierAvg: '—',
    recentAvg: '—',
    formula: 'growth_rate = 0',
    hasEvidence: false
  })

  assert.equal(buildTrendEvidence({ evidence: null, formula: '' }), null)
  assert.equal(buildTrendEvidence({ evidence: {}, formula: '' }), null)
  assert.equal(buildTrendEvidence({ evidence: 'bad', formula: '   ' }), null)
  assert.equal(buildTrendEvidence({ evidence: [] }), null)
  assert.equal(buildTrendEvidence({}), null)
  assert.equal(buildTrendEvidence(null), null)
})

test('buildCompetitorPriceOption 构建竞品价格条形图并跳过无效价格', () => {
  const option = buildCompetitorPriceOption({
    competitors: [
      { asin: 'B001', title: '充电器 A', price: 19.99 },
      { asin: '', title: '', price: 25 },
      { asin: 'B003', price: null },
      { asin: 'B004', price: 'bad' }
    ]
  })
  assert.ok(option)
  assert.deepEqual(option.yAxis.data, ['B001', '竞品 2'])
  assert.deepEqual(option.series[0].data, [19.99, 25])
  assert.equal(option.series[0].type, 'bar')
  assert.equal(option.series[0].markLine.data[0].type, 'average')
  assert.equal(buildCompetitorPriceOption(null), null)
  assert.equal(buildCompetitorPriceOption({ competitors: [] }), null)
})

test('buildScoreChartOption 与 buildScoreRows 构建五维评分雷达与明细', () => {
  const data = {
    scoreBreakdown: {
      market_demand: 90,
      trend: 85,
      competition: 65,
      profit: 80,
      supply_chain: 0
    },
    weights: {
      market_demand: 0.3,
      trend: 0.15,
      competition: 0.25,
      profit: 0.2,
      supply_chain: 0.1
    },
    missingDimensions: ['supply_chain']
  }
  const option = buildScoreChartOption(data)
  assert.ok(option)
  assert.deepEqual(
    option.radar.indicator.map((item) => item.name),
    ['市场需求', '趋势', '竞争', '盈利能力', '供应链']
  )
  for (const indicator of option.radar.indicator) {
    assert.equal(indicator.max, 100)
  }
  assert.equal(option.series[0].type, 'radar')
  assert.deepEqual(option.series[0].data[0].value, [90, 85, 65, 80, 0])
  assert.equal(buildScoreChartOption(null), null)
  assert.equal(buildScoreChartOption({ scoreBreakdown: {} }), null)
  assert.equal(buildScoreChartOption({ scoreBreakdown: { trend: null } }), null)
  const partial = buildScoreChartOption({ scoreBreakdown: { market_demand: '75' } })
  assert.deepEqual(partial.series[0].data[0].value, [75, 0, 0, 0, 0])

  const rows = buildScoreRows(data)
  assert.equal(rows.length, 5)
  assert.deepEqual(rows[0], {
    key: 'market_demand',
    label: '市场需求',
    score: '90',
    weight: '30%',
    missing: false
  })
  assert.deepEqual(rows[1], {
    key: 'trend',
    label: '趋势',
    score: '85',
    weight: '15%',
    missing: false
  })
  assert.deepEqual(rows[3], {
    key: 'profit',
    label: '盈利能力',
    score: '80',
    weight: '20%',
    missing: false
  })
  assert.deepEqual(rows[4], {
    key: 'supply_chain',
    label: '供应链',
    score: '0',
    weight: '10%',
    missing: true
  })

  const emptyRows = buildScoreRows(null)
  assert.equal(emptyRows.length, 5)
  for (const row of emptyRows) {
    assert.equal(row.score, '—')
    assert.equal(row.weight, '—')
    assert.equal(row.missing, false)
  }
})

test('评分雷达与明细兼容 API camelCase 维度键并回退 snake_case', () => {
  const apiData = {
    scoreBreakdown: {
      marketDemand: 90,
      trend: 85,
      competition: 65,
      profit: 80,
      supplyChain: 90
    },
    weights: {
      marketDemand: 0.3,
      trend: 0.15,
      competition: 0.25,
      profit: 0.2,
      supplyChain: 0.1
    },
    missingDimensions: []
  }
  const option = buildScoreChartOption(apiData)
  assert.ok(option)
  assert.deepEqual(option.series[0].data[0].value, [90, 85, 65, 80, 90])

  const rows = buildScoreRows(apiData)
  assert.deepEqual(
    rows.map((row) => row.score),
    ['90', '85', '65', '80', '90']
  )
  assert.deepEqual(
    rows.map((row) => row.weight),
    ['30%', '15%', '25%', '20%', '10%']
  )
  assert.equal(rows.every((row) => row.missing === false), true)

  const mixed = {
    scoreBreakdown: { marketDemand: 88, trend: 70, supplyChain: 75 },
    weights: { marketDemand: 0.3 }
  }
  assert.deepEqual(
    buildScoreChartOption(mixed).series[0].data[0].value,
    [88, 70, 0, 0, 75]
  )
  const mixedRows = buildScoreRows(mixed)
  assert.deepEqual(
    mixedRows.map((row) => row.score),
    ['88', '70', '—', '—', '75']
  )
  assert.equal(mixedRows[0].weight, '30%')
  assert.equal(mixedRows[4].weight, '—')
})

test('buildRunDetailPath 根据运行 ID 生成结果详情路径并容错', () => {
  assert.equal(buildRunDetailPath('run-001'), '/product-research/runs/run-001')
  assert.equal(buildRunDetailPath('  run 001  '), '/product-research/runs/run%20001')
  assert.equal(buildRunDetailPath('run/1?a=b'), '/product-research/runs/run%2F1%3Fa%3Db')
  assert.equal(buildRunDetailPath(123), '/product-research/runs/123')
  assert.equal(buildRunDetailPath(''), '')
  assert.equal(buildRunDetailPath('   '), '')
  assert.equal(buildRunDetailPath(null), '')
  assert.equal(buildRunDetailPath(undefined), '')
})

test('P1 展示常量覆盖关键词竞争度、供应商平台、评论情感与供应链分档', () => {
  assert.ok(Object.isFrozen(KEYWORD_COMPETITION_LABELS))
  assert.deepEqual(KEYWORD_COMPETITION_LABELS, {
    low: '低竞争',
    medium: '中竞争',
    high: '高竞争'
  })
  assert.deepEqual(KEYWORD_COMPETITION_TAG_TYPES, {
    low: 'success',
    medium: 'warning',
    high: 'danger'
  })
  assert.ok(Object.isFrozen(SUPPLIER_PLATFORM_LABELS))
  assert.deepEqual(SUPPLIER_PLATFORM_LABELS, { '1688': '1688', alibaba: 'Alibaba' })
  assert.ok(Object.isFrozen(REVIEW_SENTIMENT_LABELS))
  assert.deepEqual(REVIEW_SENTIMENT_LABELS, {
    positive: '正面',
    neutral: '中性',
    negative: '负面'
  })
  assert.ok(SUPPLY_CHAIN_TIER_NOTE.includes('≥5 家 90 分'))
  assert.ok(SUPPLY_CHAIN_TIER_NOTE.includes('3–4 家 75 分'))
  assert.ok(SUPPLY_CHAIN_TIER_NOTE.includes('1–2 家 60 分'))
  assert.ok(SUPPLY_CHAIN_TIER_NOTE.includes('0 家或不可用 0 分'))
  for (const value of Object.values(KEYWORD_COMPETITION_TAG_TYPES)) {
    assert.ok(VALID_TAG_TYPES.includes(value))
  }

  assert.equal(describeSupplyChainTier(6), '≥5 家（90 分）')
  assert.equal(describeSupplyChainTier(5), '≥5 家（90 分）')
  assert.equal(describeSupplyChainTier(4), '3–4 家（75 分）')
  assert.equal(describeSupplyChainTier(3), '3–4 家（75 分）')
  assert.equal(describeSupplyChainTier(2), '1–2 家（60 分）')
  assert.equal(describeSupplyChainTier(1), '1–2 家（60 分）')
  assert.equal(describeSupplyChainTier(0), '0 家或不可用（0 分）')
  assert.equal(describeSupplyChainTier(null), '0 家或不可用（0 分）')
  assert.equal(describeSupplyChainTier('bad'), '0 家或不可用（0 分）')
})

test('buildStepDataItems 提取类目、评论、关键词与供应商关键指标', () => {
  const category = buildStepDataItems({
    step: 'category',
    data: {
      categoryName: 'Home & Kitchen',
      depth: 2,
      nodeCount: 5,
      sourceName: 'Fake 类目',
      available: true
    }
  })
  assert.deepEqual(
    category.map((item) => item.key),
    ['categoryName', 'depth', 'nodeCount', 'sourceName', 'available']
  )
  assert.deepEqual(
    category.map((item) => item.value),
    ['Home & Kitchen', '2', '5', 'Fake 类目', '可用']
  )

  const review = buildStepDataItems({
    step: 'review',
    data: {
      asins: ['B001', 'B002'],
      reviewCount: 20,
      avgRating: 4.25,
      sentimentScores: { positive: 0.6, neutral: 0.15, negative: 0.25 },
      sourceName: 'Fake 评论',
      available: true
    }
  })
  assert.deepEqual(
    review.map((item) => item.key),
    [
      'asins',
      'reviewCount',
      'avgRating',
      'positiveSentiment',
      'negativeSentiment',
      'sourceName',
      'available'
    ]
  )
  assert.deepEqual(
    review.map((item) => item.value),
    ['B001、B002', '20', '4.25', '60%', '25%', 'Fake 评论', '可用']
  )

  const keyword = buildStepDataItems({
    step: 'keyword',
    data: {
      keywordCount: 3,
      coreKeywords: ['wireless charger'],
      longTailKeywords: ['wireless charger fast'],
      lowCompetitionKeywords: ['wireless charger fast'],
      sourceName: '预设扩展词（兜底）',
      available: true
    }
  })
  assert.deepEqual(
    keyword.map((item) => item.key),
    [
      'keywordCount',
      'coreKeywords',
      'longTailKeywords',
      'lowCompetitionKeywords',
      'sourceName',
      'available'
    ]
  )
  assert.deepEqual(
    keyword.map((item) => item.value),
    [
      '3',
      'wireless charger',
      'wireless charger fast',
      'wireless charger fast',
      '预设扩展词（兜底）',
      '可用'
    ]
  )

  const supplier = buildStepDataItems({
    step: 'supplier',
    data: {
      supplierCount: 5,
      platform: '1688',
      priceRange: { min: 1.5, max: 3.2 },
      currency: 'CNY',
      suppliers: [],
      sourceName: 'Fake 供应商',
      available: true
    }
  })
  assert.deepEqual(
    supplier.map((item) => item.key),
    [
      'supplierCount',
      'platform',
      'priceRange',
      'currency',
      'supplyChainTier',
      'sourceName',
      'available'
    ]
  )
  assert.deepEqual(
    supplier.map((item) => item.value),
    ['5', '1688', '¥1.50 ~ ¥3.20', 'CNY', '≥5 家（90 分）', 'Fake 供应商', '可用']
  )

  const supplierEmpty = buildStepDataItems({ step: 'supplier', data: {} })
  assert.deepEqual(
    supplierEmpty.map((item) => item.value),
    ['—', '—', '—', '—', '0 家或不可用（0 分）', '—', '—']
  )
  const supplierFromList = buildStepDataItems({
    step: 'supplier',
    data: { suppliers: [{ name: 'A' }, { name: 'B' }, { name: 'C' }] }
  })
  assert.equal(supplierFromList[0].value, '—')
  assert.equal(supplierFromList[4].value, '3–4 家（75 分）')
})

test('buildCategoryRows 展开类目树并容错', () => {
  const rows = buildCategoryRows({
    categoryTree: [
      {
        name: 'Home & Kitchen',
        nodeId: '1055398',
        level: 1,
        bsrBenchmark: 12000,
        marketSizeEstimate: '大',
        children: [
          {
            name: 'Kitchen',
            nodeId: '284507',
            level: 2,
            bsrBenchmark: 8000,
            marketSizeEstimate: '中',
            children: []
          }
        ]
      },
      null,
      { name: '  ', nodeId: null, level: 'bad' }
    ]
  })
  assert.equal(rows.length, 2)
  assert.equal(rows[0].key, '0')
  assert.equal(rows[0].name, 'Home & Kitchen')
  assert.equal(rows[0].nodeId, '1055398')
  assert.equal(rows[0].level, '1')
  assert.equal(rows[0].bsrBenchmark, '12,000')
  assert.equal(rows[0].marketSizeEstimate, '大')
  assert.equal(rows[0].children.length, 1)
  assert.equal(rows[0].children[0].key, '0-0')
  assert.equal(rows[0].children[0].name, 'Kitchen')
  assert.equal(rows[0].children[0].level, '2')
  assert.equal(rows[0].children[0].bsrBenchmark, '8,000')
  assert.deepEqual(rows[0].children[0].children, [])
  assert.equal(rows[1].key, '1')
  assert.equal(rows[1].name, '—')
  assert.equal(rows[1].nodeId, '—')
  assert.equal(rows[1].level, '—')
  assert.equal(rows[1].bsrBenchmark, '—')
  assert.deepEqual(rows[1].children, [])
  assert.deepEqual(buildCategoryRows(null), [])
  assert.deepEqual(buildCategoryRows({ categoryTree: 'bad' }), [])
})

test('评论分析展示行：评分分布、情感占比与要点分组', () => {
  const data = {
    ratingDistribution: { '1': 1, '2': 0, '3': 2, '4': 5, '5': 12 },
    sentimentScores: { positive: 0.65, neutral: 0.2, negative: 0.15 },
    topPraisePoints: ['quiet', '  durable ', '', null],
    topPainPoints: ['weak magnet'],
    improvementSuggestions: ['add stronger magnet']
  }
  const ratingRows = buildReviewRatingRows(data)
  assert.deepEqual(
    ratingRows.map((row) => row.key),
    ['5', '4', '3', '2', '1']
  )
  assert.deepEqual(
    ratingRows.map((row) => row.star),
    ['5 星', '4 星', '3 星', '2 星', '1 星']
  )
  assert.deepEqual(
    ratingRows.map((row) => row.count),
    ['12', '5', '2', '0', '1']
  )

  const sentimentRows = buildReviewSentimentRows(data)
  assert.deepEqual(
    sentimentRows.map((row) => row.key),
    ['positive', 'neutral', 'negative']
  )
  assert.deepEqual(
    sentimentRows.map((row) => row.label),
    ['正面', '中性', '负面']
  )
  assert.deepEqual(
    sentimentRows.map((row) => row.percent),
    ['65%', '20%', '15%']
  )

  const points = buildReviewPoints(data)
  assert.deepEqual(points, {
    praise: ['quiet', 'durable'],
    pain: ['weak magnet'],
    suggestions: ['add stronger magnet']
  })

  assert.deepEqual(buildReviewRatingRows({ ratingDistribution: {} }), [])
  assert.deepEqual(buildReviewRatingRows({ ratingDistribution: 'bad' }), [])
  assert.deepEqual(buildReviewRatingRows(null), [])
  assert.deepEqual(buildReviewSentimentRows({ sentimentScores: {} }), [])
  assert.deepEqual(buildReviewSentimentRows(null), [])
  assert.deepEqual(buildReviewPoints(null), { praise: [], pain: [], suggestions: [] })
})

test('buildReviewPoints 兼容后端 {keyword, count} 要点对象与字符串变体', () => {
  const backendShape = {
    topPraisePoints: [
      { keyword: 'quiet', count: 3 },
      { keyword: ' durable ', count: 2 },
      { keyword: 'easy to clean', count: '2' }
    ],
    topPainPoints: [{ keyword: 'leaks', count: 2 }, { keyword: 'noisy' }],
    improvementSuggestions: ['改进密封与水箱结构，解决漏水问题']
  }
  assert.deepEqual(buildReviewPoints(backendShape), {
    praise: ['quiet（3 次）', 'durable（2 次）', 'easy to clean（2 次）'],
    pain: ['leaks（2 次）', 'noisy'],
    suggestions: ['改进密封与水箱结构，解决漏水问题']
  })

  const mixed = buildReviewPoints({
    topPraisePoints: [
      'durable',
      { keyword: 'quiet', count: 0 },
      { keyword: 'bad', count: -1 },
      { keyword: '', count: 2 },
      { keyword: 'great', count: 'bad' },
      { count: 3 },
      null
    ],
    topPainPoints: 'bad',
    improvementSuggestions: [{ keyword: 'ignored', count: 1 }, '可改进项']
  })
  assert.deepEqual(mixed, {
    praise: ['durable', 'quiet（0 次）', 'bad', 'great'],
    pain: [],
    suggestions: ['可改进项']
  })
})

test('buildKeywordRows 格式化关键词列表并标识竞争度与长尾', () => {
  const rows = buildKeywordRows({
    keywords: [
      {
        keyword: 'wireless charger',
        searchVolume: 5200,
        competition: 'high',
        suggestedCpc: 1.2,
        isLongTail: false
      },
      {
        keyword: 'wireless charger fast',
        searchVolume: 1300,
        competition: 'low',
        suggestedCpc: 0.5,
        isLongTail: true
      },
      { keyword: 'mystery', competition: 'unknown', suggestedCpc: 'bad' },
      null
    ]
  })
  assert.equal(rows.length, 3)
  assert.deepEqual(rows[0], {
    keyword: 'wireless charger',
    searchVolume: '5,200',
    competition: 'high',
    competitionLabel: '高竞争',
    competitionTagType: 'danger',
    suggestedCpc: '$1.20',
    isLongTail: false,
    keywordTypeLabel: '核心词',
    keywordTypeTagType: 'primary'
  })
  assert.equal(rows[1].keyword, 'wireless charger fast')
  assert.equal(rows[1].searchVolume, '1,300')
  assert.equal(rows[1].competitionLabel, '低竞争')
  assert.equal(rows[1].competitionTagType, 'success')
  assert.equal(rows[1].suggestedCpc, '$0.50')
  assert.equal(rows[1].isLongTail, true)
  assert.equal(rows[1].keywordTypeLabel, '长尾词')
  assert.equal(rows[1].keywordTypeTagType, 'warning')
  assert.equal(rows[2].searchVolume, '—')
  assert.equal(rows[2].competitionLabel, '—')
  assert.equal(rows[2].competitionTagType, 'info')
  assert.equal(rows[2].suggestedCpc, '—')
  assert.equal(rows[2].isLongTail, false)
  assert.deepEqual(buildKeywordRows(null), [])
  assert.deepEqual(buildKeywordRows({ keywords: 'bad' }), [])
})

test('buildSupplierRows 格式化供应商列表并标记平台', () => {
  const rows = buildSupplierRows({
    currency: 'CNY',
    suppliers: [
      {
        name: '深圳充电器厂',
        platform: '1688',
        price: 12.5,
        minOrderQuantity: 100,
        shopRating: 4.8,
        revenue: '1000万',
        contact: '13800000000',
        url: 'https://detail.1688.com/offer/1.html',
        currency: 'CNY'
      },
      {
        name: 'Alibaba Supplier',
        platform: 'alibaba',
        price: null,
        minOrderQuantity: null,
        shopRating: null,
        revenue: '',
        contact: '',
        url: '',
        currency: 'USD'
      },
      'bad'
    ]
  })
  assert.equal(rows.length, 2)
  assert.deepEqual(rows[0], {
    name: '深圳充电器厂',
    platform: '1688',
    platformLabel: '1688',
    price: '¥12.50',
    minOrderQuantity: '100',
    shopRating: '4.8',
    revenue: '1000万',
    contact: '13800000000',
    url: 'https://detail.1688.com/offer/1.html',
    hasUrl: true
  })
  assert.equal(rows[1].name, 'Alibaba Supplier')
  assert.equal(rows[1].platformLabel, 'Alibaba')
  assert.equal(rows[1].price, '—')
  assert.equal(rows[1].minOrderQuantity, '—')
  assert.equal(rows[1].shopRating, '—')
  assert.equal(rows[1].revenue, '—')
  assert.equal(rows[1].contact, '—')
  assert.equal(rows[1].url, '')
  assert.equal(rows[1].hasUrl, false)
  assert.deepEqual(buildSupplierRows(null), [])
  assert.deepEqual(buildSupplierRows({ suppliers: 'bad' }), [])
})

test('canManageCache 仅 planner 可管理缓存，表单支持 forceRefresh 载荷', () => {
  assert.equal(canManageCache('planner'), true)
  assert.equal(canManageCache('buyer'), false)
  assert.equal(canManageCache('viewer'), false)
  assert.equal(canManageCache('unknown-role'), false)
  assert.equal(canManageCache(null), false)

  const forced = validateResearchForm({ query: '宠物饮水机', forceRefresh: true })
  assert.equal(forced.valid, true)
  assert.deepEqual(forced.payload, { query: '宠物饮水机', forceRefresh: true })

  const normal = validateResearchForm({ query: '宠物饮水机', forceRefresh: false })
  assert.equal(normal.valid, true)
  assert.equal(Object.prototype.hasOwnProperty.call(normal.payload, 'forceRefresh'), false)

  const missing = validateResearchForm({ query: '宠物饮水机' })
  assert.equal(Object.prototype.hasOwnProperty.call(missing.payload, 'forceRefresh'), false)
})

test('运行摘要与列表行携带缓存命中标识', () => {
  const normal = buildResearchRunSummary(SAMPLE_RUN)
  assert.equal(normal.cached, false)
  assert.equal(normal.cachedLabel, '实时执行')
  assert.equal(normal.cachedTagType, 'info')

  const cached = buildResearchRunSummary({ ...SAMPLE_RUN, cached: true })
  assert.equal(cached.cached, true)
  assert.equal(cached.cachedLabel, '缓存命中')
  assert.equal(cached.cachedTagType, 'warning')

  const rows = buildResearchRunRows([
    SAMPLE_RUN,
    { ...SAMPLE_RUN, runId: 'run-002', cached: true },
    { ...SAMPLE_RUN, runId: 'run-003', cached: 'yes' }
  ])
  assert.deepEqual(rows.map((row) => row.cached), [false, true, false])
  assert.deepEqual(rows.map((row) => row.cachedLabel), ['实时执行', '缓存命中', '实时执行'])
})

test('buildCacheStatsItems 格式化缓存统计并容错', () => {
  const items = buildCacheStatsItems({ entries: 2, hits: 5, misses: 3, ttlHours: 6 })
  assert.deepEqual(items.map((item) => item.key), ['entries', 'hits', 'misses', 'ttlHours'])
  assert.deepEqual(items.map((item) => item.label), [
    '缓存条目数',
    '命中次数',
    '未命中次数',
    '缓存有效期'
  ])
  assert.deepEqual(items.map((item) => item.value), ['2', '5', '3', '6 小时'])

  const fractional = buildCacheStatsItems({ ttlHours: 1.5 })
  assert.equal(fractional[0].value, '—')
  assert.equal(fractional[3].value, '1.5 小时')

  const empty = buildCacheStatsItems(null)
  assert.deepEqual(empty.map((item) => item.value), ['—', '—', '—', '—'])
  const invalid = buildCacheStatsItems({ entries: 'bad', ttlHours: 'bad' })
  assert.deepEqual(invalid.map((item) => item.value), ['—', '—', '—', '—'])
})


test('buildReviewSentimentChartOption 构建情感占比环形图并在无有效占比时返回 null', () => {
  const option = buildReviewSentimentChartOption({
    sentimentScores: { positive: 0.65, neutral: 0.2, negative: 0.15 }
  })
  assert.ok(option)
  assert.equal(option.tooltip.trigger, 'item')
  assert.equal(option.series[0].type, 'pie')
  assert.deepEqual(
    option.series[0].data.map((item) => item.name),
    ['正面', '中性', '负面']
  )
  assert.deepEqual(
    option.series[0].data.map((item) => item.value),
    [0.65, 0.2, 0.15]
  )
  assert.deepEqual(
    option.series[0].data.map((item) => item.itemStyle.color),
    ['#67c23a', '#909399', '#f56c6c']
  )

  const partial = buildReviewSentimentChartOption({
    sentimentScores: { positive: '0.5', neutral: null, negative: 'bad' }
  })
  assert.ok(partial)
  assert.deepEqual(
    partial.series[0].data.map((item) => item.name),
    ['正面']
  )
  assert.equal(partial.series[0].data[0].value, 0.5)

  assert.equal(
    buildReviewSentimentChartOption({ sentimentScores: { positive: 0, neutral: 0 } }),
    null
  )
  assert.equal(
    buildReviewSentimentChartOption({ sentimentScores: { positive: 'bad' } }),
    null
  )
  assert.equal(buildReviewSentimentChartOption({ sentimentScores: {} }), null)
  assert.equal(buildReviewSentimentChartOption({}), null)
  assert.equal(buildReviewSentimentChartOption(null), null)
})

test('validateResearchForm 校验并规范化 additionalParams，仅非空键入载荷', () => {
  const result = validateResearchForm({
    query: '宠物饮水机',
    additionalParams: {
      timeframe: ' 12m ',
      selling_price: '29.99',
      cost_price: 8.5,
      weight_lb: '',
      size_tier: 'Large_Standard',
      storage_fee: '',
      shipping_cost: null,
      duty_rate: '  ',
      commission_rate: '',
      target_margin: '0.25',
      currency: ' usd ',
      product_count: '20',
      keyword_count: 10,
      max_reviews: '30',
      asins: ' B001, B002 ',
      category_name: ' Home & Kitchen ',
      depth: '2',
      platform: 'Alibaba',
      min_price: '1.5',
      max_price: '5',
      min_order_quantity: '50',
      supplier_count: 5
    }
  })
  assert.equal(result.valid, true)
  assert.deepEqual(result.errors, {})
  assert.deepEqual(result.payload, {
    query: '宠物饮水机',
    additionalParams: {
      timeframe: '12m',
      selling_price: 29.99,
      cost_price: 8.5,
      size_tier: 'large_standard',
      target_margin: 0.25,
      currency: 'USD',
      product_count: 20,
      keyword_count: 10,
      max_reviews: 30,
      asins: ['B001', 'B002'],
      category_name: 'Home & Kitchen',
      depth: 2,
      platform: 'alibaba',
      min_price: 1.5,
      max_price: 5,
      min_order_quantity: 50,
      supplier_count: 5
    }
  })

  const empty = validateResearchForm({
    query: '蓝牙耳机',
    additionalParams: {
      selling_price: '',
      timeframe: '   ',
      size_tier: '',
      product_count: null,
      asins: []
    }
  })
  assert.equal(empty.valid, true)
  assert.deepEqual(empty.errors, {})
  assert.deepEqual(empty.payload, { query: '蓝牙耳机' })
  assert.equal(
    Object.prototype.hasOwnProperty.call(empty.payload, 'additionalParams'),
    false
  )

  const arrayAsins = validateResearchForm({
    query: '宠物饮水机',
    additionalParams: { asins: [' B001 ', 'B002'] }
  })
  assert.equal(arrayAsins.valid, true)
  assert.deepEqual(arrayAsins.payload.additionalParams, { asins: ['B001', 'B002'] })
})

test('validateResearchForm 拒绝未知或非法的 additionalParams 并返回字段错误', () => {
  const cases = [
    [{ unknown_key: '1' }, 'unknown_key'],
    [{ selling_price: '-1' }, 'selling_price'],
    [{ selling_price: 'abc' }, 'selling_price'],
    [{ selling_price: true }, 'selling_price'],
    [{ cost_price: 'Infinity' }, 'cost_price'],
    [{ target_margin: '1.2' }, 'target_margin'],
    [{ duty_rate: '-0.1' }, 'duty_rate'],
    [{ commission_rate: '1.5' }, 'commission_rate'],
    [{ product_count: '0' }, 'product_count'],
    [{ product_count: '1.5' }, 'product_count'],
    [{ product_count: 'abc' }, 'product_count'],
    [{ keyword_count: '0' }, 'keyword_count'],
    [{ max_reviews: '1.5' }, 'max_reviews'],
    [{ asins: [''] }, 'asins'],
    [{ asins: 'A,B,C,D,E,F,G,H,I,J,K' }, 'asins'],
    [{ asins: 123 }, 'asins'],
    [{ category_name: 'x'.repeat(101) }, 'category_name'],
    [{ depth: '0' }, 'depth'],
    [{ platform: 'amazon' }, 'platform'],
    [{ min_price: '-0.01' }, 'min_price'],
    [{ max_price: 'bad' }, 'max_price'],
    [{ min_order_quantity: '0' }, 'min_order_quantity'],
    [{ supplier_count: '2.5' }, 'supplier_count'],
    [{ size_tier: 'huge' }, 'size_tier'],
    [{ timeframe: 'x'.repeat(17) }, 'timeframe'],
    [{ currency: 'USDDDDDDD' }, 'currency']
  ]
  for (const [additionalParams, field] of cases) {
    const result = validateResearchForm({ query: '宠物饮水机', additionalParams })
    assert.equal(result.valid, false, field)
    assert.ok(result.errors.additionalParams?.[field], field)
    assert.equal(
      Object.prototype.hasOwnProperty.call(result.payload, 'additionalParams'),
      false,
      field
    )
  }

  for (const bad of [[], 'x', 1]) {
    const result = validateResearchForm({ query: '宠物饮水机', additionalParams: bad })
    assert.equal(result.valid, false)
    assert.ok(result.errors.additionalParams)
  }
})


test('isResearchRunTerminal 仅 completed/stopped/failed 为终态', () => {
  assert.equal(isResearchRunTerminal('completed'), true)
  assert.equal(isResearchRunTerminal('stopped'), true)
  assert.equal(isResearchRunTerminal('failed'), true)
  assert.equal(isResearchRunTerminal('running'), false)
  assert.equal(isResearchRunTerminal(''), false)
  assert.equal(isResearchRunTerminal(null), false)
  assert.equal(isResearchRunTerminal(undefined), false)
  assert.equal(RESEARCH_POLL_INTERVAL_MS, 1500)
})

test('buildResearchPollHint 根据运行状态与步骤进度生成轮询提示', () => {
  assert.equal(buildResearchPollHint({ status: 'completed', steps: [] }), '')
  assert.equal(buildResearchPollHint({ status: 'failed', steps: [] }), '')
  assert.equal(buildResearchPollHint({ status: 'stopped', steps: [] }), '')

  const initial = buildResearchPollHint({ status: 'running', steps: [] })
  assert.ok(initial.includes('执行中'))
  assert.ok(initial.includes('1.5'))

  const withSteps = buildResearchPollHint({
    status: 'running',
    steps: [
      { step: 'market_overview', status: 'completed' },
      { step: 'trend', status: 'failed' },
      { step: 'category', status: 'skipped' }
    ]
  })
  assert.ok(withSteps.includes('已完成 1/3 步'))
  assert.ok(withSteps.includes('失败 1 步'))
  assert.ok(withSteps.includes('跳过 1 步'))
  assert.ok(withSteps.includes('执行中'))

  assert.ok(buildResearchPollHint(null).includes('执行中'))
})


test('evaluateResearchPollTimeout 判定轮询上限、超时文案与恢复重置', () => {
  assert.equal(RESEARCH_POLL_TIMEOUT_MS, 600000)
  assert.ok(RESEARCH_POLL_TIMEOUT_MESSAGE.includes('获取进度超时'))
  assert.ok(RESEARCH_POLL_TIMEOUT_MESSAGE.includes('继续获取进度'))

  const beforeLimit = evaluateResearchPollTimeout(RESEARCH_POLL_TIMEOUT_MS - 1)
  assert.deepEqual(beforeLimit, { timedOut: false, message: '' })

  const atLimit = evaluateResearchPollTimeout(RESEARCH_POLL_TIMEOUT_MS)
  assert.equal(atLimit.timedOut, true)
  assert.equal(atLimit.message, RESEARCH_POLL_TIMEOUT_MESSAGE)

  const overLimit = evaluateResearchPollTimeout(RESEARCH_POLL_TIMEOUT_MS + 1)
  assert.equal(overLimit.timedOut, true)

  // 手动恢复后 elapsed 从 0 重新计时，不立即超时。
  assert.equal(evaluateResearchPollTimeout(0).timedOut, false)
  assert.equal(evaluateResearchPollTimeout('bad').timedOut, false)
  assert.equal(evaluateResearchPollTimeout(-1).timedOut, false)
  assert.equal(evaluateResearchPollTimeout(1000, 0).timedOut, false)
})

test('renderMarkdownToHtml 渲染标题、表格、列表、引用并转义 HTML', () => {
  const html = renderMarkdownToHtml(
    '# 报告\n\n> 说明 **加粗** 与 `code`\n\n- 项一\n- 项二\n\n| 名称 | 值 |\n| --- | --- |\n| A | <script> |\n\n段落'
  )
  assert.ok(html.includes('<h1>报告</h1>'))
  assert.ok(html.includes('<blockquote>说明 <strong>加粗</strong> 与 <code>code</code></blockquote>'))
  assert.ok(html.includes('<ul><li>项一</li><li>项二</li></ul>'))
  assert.ok(html.includes('<table>'))
  assert.ok(html.includes('<th>名称</th>'))
  assert.ok(html.includes('<td>A</td>'))
  assert.ok(html.includes('&lt;script&gt;'))
  assert.ok(!html.includes('<script>'))
  assert.ok(html.includes('<p>段落</p>'))
  assert.equal(renderMarkdownToHtml(''), '')
})

test('运行中占位 qna 显示识别中，完成后显示真实意图', () => {
  const running = buildResearchRunSummary({
    runId: 'run-1',
    query: '竞品问题',
    keyword: '宠物饮水机',
    intent: 'qna',
    status: 'running',
    path: 'qna'
  })
  assert.equal(running.intentLabel, '识别中…')
  assert.equal(running.pathLabel, '识别中…')

  const done = buildResearchRunSummary({
    runId: 'run-1',
    query: '竞品问题',
    keyword: '宠物饮水机',
    intent: 'competitor',
    status: 'completed',
    path: 'single_step'
  })
  assert.notEqual(done.intentLabel, '识别中…')

  const qnaDone = buildResearchRunSummary({
    runId: 'run-2',
    intent: 'qna',
    status: 'completed',
    path: 'qna'
  })
  assert.equal(qnaDone.intentLabel, '通用问答')

  const meta = buildResearchRunMetaItems({
    runId: 'run-1',
    status: 'running',
    intent: 'qna',
    path: 'qna',
    marketplace: 'US'
  })
  const intentItem = meta.find((item) => item.key === 'intent')
  const pathItem = meta.find((item) => item.key === 'path')
  assert.equal(intentItem.value, '识别中…')
  assert.equal(pathItem.value, '识别中…')
})
