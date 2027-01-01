// 广告与经营前端纯函数测试：表单校验/载荷、加权合计与分组格式化、质量/阻断记录、权限可见性。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  ADS_ANALYSIS_KIND_LABELS,
  ADS_CURRENCY_OPTIONS,
  ADS_DIMENSION_LABELS,
  ADS_DIMENSION_OPTIONS,
  ADS_DEMO_CASES,
  ADS_DECISION_DEMO_CASES,
  ADS_EXPERIMENT_DEMO_CASES,
  ADS_OPERATING_MODE_OPTIONS,
  ADS_WINDOW_OPTIONS,
  buildAdsAnalysisListQuery,
  buildAnalysisListRows,
  buildActivityBuckets,
  buildBlockedRows,
  buildBrandSeparationView,
  buildBudgetCapRows,
  buildCampaignOptions,
  buildDecisionPayload,
  buildDiagnosisRows,
  buildDrilldownPayload,
  buildKeywordAnomalies,
  buildOverviewView,
  buildExperimentRows,
  buildExplanationView,
  buildGroupRows,
  buildInventoryCardView,
  buildContributionPrefillFromProfit,
  hasInventoryPrefillValues,
  buildInventoryPrefillFromDecision,
  applyInventoryPrefill,
  buildObservationCutoffView,
  buildOperatingModeView,
  buildSearchTermReviewView,
  buildQualityItems,
  buildSpendPeriodComparisonView,
  buildRefusalItems,
  buildWeightedRows,
  canApproveAdsExperiment,
  canDeleteAdsAnalysis,
  canRunAdsAnalysis,
  formatMetricNumber,
  formatRatioPercent,
  resolveExplainTargetId,
  resolveLoadedSnapshotState,
  validateAdsAnalysisForm,
  validateExperimentForm
} from '../src/utils/adsOperations.js'

test('ADS_DEMO_CASES 提供广告分析演示案例且字段合法', () => {
  assert.equal(ADS_DEMO_CASES.length, 3)
  assert.deepEqual(
    ADS_DEMO_CASES.map((item) => item.key),
    ['keywords_nov', 'search_terms_nov', 'keywords_nov_usd_7d']
  )
  for (const item of ADS_DEMO_CASES) {
    assert.ok(ADS_DIMENSION_OPTIONS.some((option) => option.value === item.dimension))
    assert.match(item.dateFrom, /^\d{4}-\d{2}-\d{2}$/)
    assert.match(item.dateTo, /^\d{4}-\d{2}-\d{2}$/)
    assert.ok(item.dateFrom <= item.dateTo)
    assert.ok(item.label.trim())
  }
  assert.equal(ADS_DEMO_CASES[0].label, '关键词 · 全币种全窗口（2025-11）')
  assert.equal(ADS_DEMO_CASES[1].label, '搜索词 · 全币种全窗口（2025-11）')
  assert.equal(ADS_DEMO_CASES[2].label, '关键词 · USD / 7 天归因')
  assert.equal(ADS_DEMO_CASES[2].currency, 'USD')
  assert.equal(ADS_DEMO_CASES[2].attributionWindowDays, 7)
  assert.ok(Object.isFrozen(ADS_DEMO_CASES[0]))
})

test('ADS_DECISION_DEMO_CASES 提供诊断决策演示案例并启用利润桥带入', () => {
  assert.equal(ADS_DECISION_DEMO_CASES.length, 2)
  assert.deepEqual(
    ADS_DECISION_DEMO_CASES.map((item) => item.key),
    ['stockout_boutique', 'scale_brand']
  )
  for (const item of ADS_DECISION_DEMO_CASES) {
    assert.ok(ADS_OPERATING_MODE_OPTIONS.some((option) => option.value === item.operatingMode))
    assert.equal(item.useProfitPrefill, true)
    assert.ok(item.availableDays)
    assert.ok(item.availableStock)
    assert.ok(item.dailySales)
    assert.match(item.replenishEta, /^\d{4}-\d{2}-\d{2}$/)
    assert.equal(item.sku, 'TEE-RD-XL')
    assert.ok(item.label.includes(item.sku))
    assert.ok(item.label.trim())
  }
  assert.ok(Object.isFrozen(ADS_DECISION_DEMO_CASES[0]))
})

test('ADS_EXPERIMENT_DEMO_CASES 提供实验单演示案例且字段合法', () => {
  assert.equal(ADS_EXPERIMENT_DEMO_CASES.length, 2)
  for (const item of ADS_EXPERIMENT_DEMO_CASES) {
    assert.ok(
      ['campaign', 'keyword', 'search_term', 'placement'].includes(item.objectType)
    )
    assert.ok(['bid', 'budget', 'negative_keyword', 'creative', 'listing_price'].includes(item.changeFactor))
    assert.ok(item.objectKey.trim())
    assert.ok(item.currentState.trim())
    assert.ok(item.primaryChange.trim())
    assert.ok(item.primaryMetric.trim())
    assert.ok(item.guardrailMetrics.trim())
    assert.ok(item.stopLine.trim())
    assert.ok(item.rollbackAction.trim())
    assert.ok(item.reason.trim())
    assert.ok(item.observationWindow.trim())
    assert.ok(Number.isInteger(item.budgetCapCents) && item.budgetCapCents >= 0)
  }
  assert.ok(Object.isFrozen(ADS_EXPERIMENT_DEMO_CASES[0]))
})

test('维度、归因窗口枚举与权限可见性', () => {
  assert.deepEqual(
    ADS_DIMENSION_OPTIONS.map((item) => item.value),
    ['keywords', 'search-terms', 'placement']
  )
  assert.equal(ADS_DIMENSION_LABELS['search-terms'], '搜索词')
  assert.deepEqual(
    ADS_WINDOW_OPTIONS.map((item) => item.value),
    [7, 14]
  )
  assert.deepEqual(
    ADS_CURRENCY_OPTIONS.map((item) => item.value),
    ['USD', 'CNY']
  )
  assert.equal(ADS_ANALYSIS_KIND_LABELS.decision, '诊断与决策')
  assert.equal(canRunAdsAnalysis('planner'), true)
  assert.equal(canRunAdsAnalysis('buyer'), true)
  assert.equal(canRunAdsAnalysis('viewer'), false)
  assert.equal(canRunAdsAnalysis('finance'), false)
  assert.equal(canDeleteAdsAnalysis('planner'), true)
  assert.equal(canDeleteAdsAnalysis('buyer'), false)
  assert.equal(canDeleteAdsAnalysis('viewer'), false)
  assert.equal(canDeleteAdsAnalysis('finance'), false)
  assert.equal(canApproveAdsExperiment('planner'), true)
  assert.equal(canApproveAdsExperiment('buyer'), false)
})

test('validateAdsAnalysisForm 校验日期并生成 camelCase 载荷', () => {
  const valid = validateAdsAnalysisForm({
    dimension: 'search-terms',
    dateFrom: '2025-11-01',
    dateTo: '2025-11-30',
    storeId: ' 1 ',
    campaignId: '',
    sku: 'TEE-1',
    currency: 'usd',
    attributionWindowDays: 7
  })
  assert.equal(valid.valid, true)
  assert.deepEqual(valid.payload, {
    dimension: 'search-terms',
    dateFrom: '2025-11-01',
    dateTo: '2025-11-30',
    storeId: '1',
    sku: 'TEE-1',
    currency: 'USD',
    attributionWindowDays: 7
  })

  const defaults = validateAdsAnalysisForm({})
  assert.equal(defaults.valid, true)
  assert.deepEqual(defaults.payload, { dimension: 'keywords' })

  const onlyStart = validateAdsAnalysisForm({ dateFrom: '2025-11-01' })
  assert.equal(onlyStart.valid, false)
  assert.ok(onlyStart.errors.dateRange)

  const reversed = validateAdsAnalysisForm({
    dateFrom: '2025-11-30',
    dateTo: '2025-11-01'
  })
  assert.equal(reversed.valid, false)
  assert.ok(reversed.errors.dateRange)

  const badWindow = validateAdsAnalysisForm({ attributionWindowDays: 0 })
  assert.equal(badWindow.valid, false)
  assert.ok(badWindow.errors.attributionWindowDays)

  assert.equal(validateAdsAnalysisForm(null).valid, true)
})

test('buildAdsAnalysisListQuery 规范化分页参数', () => {
  assert.deepEqual(buildAdsAnalysisListQuery(), { page: 1, pageSize: 10 })
  assert.deepEqual(buildAdsAnalysisListQuery({ page: '2', pageSize: 50 }), {
    page: 2,
    pageSize: 50
  })
  assert.deepEqual(buildAdsAnalysisListQuery({ page: 0, pageSize: 1000 }), {
    page: 1,
    pageSize: 100
  })
})

test('formatRatioPercent / formatMetricNumber 处理正常值与空值', () => {
  assert.equal(formatRatioPercent(0.125), '12.5%')
  assert.equal(formatRatioPercent(0.147059), '14.71%')
  assert.equal(formatRatioPercent(0), '0%')
  assert.equal(formatRatioPercent(null), '—')
  assert.equal(formatRatioPercent('bad'), '—')
  assert.equal(formatMetricNumber(8), '8')
  assert.equal(formatMetricNumber(0.5), '0.5')
  assert.equal(formatMetricNumber(4.166666), '4.17')
  assert.equal(formatMetricNumber(null), '—')
})

test('buildWeightedRows 展示加权合计与错误行均值对比', () => {
  const rows = buildWeightedRows({
    weightedAggregates: [
      {
        currency: 'USD',
        attributionWindowDays: 7,
        groupCount: 2,
        rowCount: 2,
        metrics: {
          impressions: 15000,
          clicks: 300,
          attributedOrders: 25,
          spendCents: 12500,
          attributedSalesCents: 85000,
          ctr: 0.02,
          cpc: 0.416667,
          cvr: 0.083333,
          acos: 0.147059,
          roas: 6.8
        },
        rowMeanAcos: 0.3125
      }
    ]
  })
  assert.equal(rows.length, 1)
  assert.equal(rows[0].currency, 'USD')
  assert.equal(rows[0].window, '7 天')
  assert.equal(rows[0].spend, '$125.00')
  assert.equal(rows[0].attributedSales, '$850.00')
  assert.equal(rows[0].acos, '14.71%')
  assert.equal(rows[0].rowMeanAcos, '31.25%')
  assert.deepEqual(buildWeightedRows(null), [])
})

test('buildOverviewView 整理总览指标卡、来源记录数与提示', () => {
  const view = buildOverviewView({
    sourceCount: 43920,
    metrics: [
      { label: '广告花费', value: '$5,531,217.81', note: 'USD，当前筛选' },
      { label: '广告销售额', value: '$23,050,749.15', note: 'USD，归因销售' },
      { label: '整体 ACOS', value: '24.00%', note: '花费 / 归因销售' },
      { label: 'ROAS', value: '4.17', note: '' }
    ],
    periodNote: '统计期间未标明',
    warnings: ['ERP 广告汇总报表未提供月份、币种和归因窗口拆分；以上为当前报表整体指标，活动/关键词明细请查看活动分析。']
  })
  assert.equal(view.headerText, 'ERP 全局汇总 · 43,920 条来源记录 · 统计期间未标明')
  assert.deepEqual(
    view.cards.map((item) => [item.label, item.value, item.note]),
    [
      ['广告花费', '$5,531,217.81', 'USD，当前筛选'],
      ['广告销售额', '$23,050,749.15', 'USD，归因销售'],
      ['整体 ACOS', '24.00%', '花费 / 归因销售'],
      ['ROAS', '4.17', '']
    ]
  )
  assert.equal(view.warnings.length, 1)
  const empty = buildOverviewView(null)
  assert.equal(empty.headerText, 'ERP 全局汇总 · 来源记录数未知 · 统计期间未标明')
  assert.deepEqual(empty.cards, [])
  assert.deepEqual(empty.warnings, [])
})

test('buildCampaignOptions 去重保序并生成活动下拉文案', () => {
  const options = buildCampaignOptions({
    items: [
      { campaignId: 11071, campaignName: '活动 A' },
      { campaignId: '11071', campaignName: '活动 A' },
      { campaignId: 11072, campaignName: '', label: '11072 · 自定义' },
      null
    ]
  })
  assert.deepEqual(options, [
    {
      value: '11071',
      label: '11071 · 活动 A',
      campaignId: '11071',
      campaignName: '活动 A'
    },
    {
      value: '11072',
      label: '11072 · 自定义',
      campaignId: '11072',
      campaignName: ''
    }
  ])
  assert.deepEqual(buildCampaignOptions(null), [])
})

test('buildActivityBuckets 按币种与归因窗口输出汇总、指标与关键词明细', () => {
  const result = {
    weightedAggregates: [
      {
        currency: 'USD',
        attributionWindowDays: 7,
        metrics: {
          impressions: 5814,
          clicks: 241,
          attributedOrders: 29,
          spendCents: 19729,
          attributedSalesCents: 82206,
          ctr: 0.041451,
          cpc: 0.8183,
          cvr: 0.120332,
          acos: 0.24,
          roas: 4.1667
        }
      }
    ],
    groups: [
      {
        dimension: 'keywords',
        currency: 'USD',
        attributionWindowDays: 7,
        group: { keywordText: 'casual clothing', matchType: 'EXACT' },
        metrics: {
          impressions: 2646,
          clicks: 133,
          attributedOrders: 16,
          spendCents: 10852,
          attributedSalesCents: 45214,
          acos: 0.24,
          roas: 4.1667
        }
      },
      {
        dimension: 'keywords',
        currency: 'USD',
        attributionWindowDays: 14,
        group: { keywordText: 'other', matchType: 'PHRASE' },
        metrics: { impressions: 1, clicks: 0, attributedOrders: 0, spendCents: 0, attributedSalesCents: 0 }
      }
    ]
  }
  const buckets = buildActivityBuckets(result)
  assert.equal(buckets.length, 1)
  assert.equal(buckets[0].label, 'USD · 7 天归因')
  assert.deepEqual(
    buckets[0].summaryItems.map((item) => item.value),
    ['5,814', '241', '29', '$197.29', '$822.06']
  )
  assert.deepEqual(
    buckets[0].metricItems.map((item) => [item.label, item.value]),
    [
      ['CTR', '4.15%'],
      ['CPC', '0.82'],
      ['CVR', '12.03%'],
      ['ACOS', '24%'],
      ['ROAS', '4.17']
    ]
  )
  assert.equal(buckets[0].rows.length, 1)
  assert.equal(buckets[0].rows[0].keyword, 'casual clothing')
  assert.equal(buckets[0].rows[0].matchType, 'EXACT')
  assert.equal(buckets[0].rows[0].spend, '$108.52')
  assert.equal(buckets[0].rows[0].acos, '24%')
  assert.deepEqual(buildActivityBuckets(null), [])
})

test('buildKeywordAnomalies 扫描零曝光/零点击/零归因订单并给出无异常提示', () => {
  const result = {
    query: { dimension: 'keywords' },
    groups: [
      {
        dimension: 'keywords',
        currency: 'USD',
        attributionWindowDays: 7,
        group: { keywordText: 'no-impression', matchType: 'EXACT' },
        metrics: { impressions: 0, clicks: 0, attributedOrders: 0 }
      },
      {
        dimension: 'keywords',
        currency: 'USD',
        attributionWindowDays: 7,
        group: { keywordText: 'no-click', matchType: 'PHRASE' },
        metrics: { impressions: 100, clicks: 0, attributedOrders: 0 }
      },
      {
        dimension: 'keywords',
        currency: 'USD',
        attributionWindowDays: 7,
        group: { keywordText: 'no-order', matchType: 'EXACT' },
        metrics: { impressions: 100, clicks: 10, attributedOrders: 0 }
      }
    ]
  }
  const view = buildKeywordAnomalies(result)
  assert.equal(view.available, true)
  assert.deepEqual(
    view.anomalies.map((item) => [item.keyword, item.anomalyLabel]),
    [
      ['no-impression', '零曝光'],
      ['no-click', '零点击'],
      ['no-order', '零归因订单']
    ]
  )
  assert.ok(view.anomalies.every((item) => item.direction && item.evidence))
  assert.equal(view.message, '')

  const clean = buildKeywordAnomalies({
    query: { dimension: 'keywords' },
    groups: [
      {
        dimension: 'keywords',
        group: { keywordText: 'ok', matchType: 'EXACT' },
        metrics: { impressions: 100, clicks: 10, attributedOrders: 1 }
      }
    ]
  })
  assert.deepEqual(clean.anomalies, [])
  assert.equal(clean.message, '当前关键词未出现零曝光、零点击或零归因订单。')
  assert.equal(buildKeywordAnomalies(null).available, false)
})

test('buildGroupRows 与质量/拒绝/阻断记录格式化', () => {
  const result = {
    groups: [
      {
        dimension: 'keywords',
        groupKey: 'campaign:1|keyword:tee|match:EXACT',
        group: {
          campaignId: 1,
          campaignName: 'C1',
          keywordText: 'tee',
          matchType: 'EXACT'
        },
        currency: 'USD',
        attributionWindowDays: 7,
        metrics: {
          impressions: 1000,
          spendCents: 500,
          attributedSalesCents: 0,
          ctr: 0.1,
          cpc: 0.5,
          cvr: 0.2,
          acos: null,
          roas: 0,
          nullFlags: ['acos']
        }
      }
    ],
    qualityIssues: [
      { code: 'empty_result', severity: 'warning', message: '暂无数据' },
      { code: 'missing_currency', severity: 'blocking', message: '币种缺失' }
    ],
    refusals: [
      { code: 'missing_currency', message: '拒绝合计', alternative: '补齐币种' }
    ],
    blockedRecords: [
      {
        reasonCode: 'missing_currency',
        message: '币种缺失，已阻断',
        detail: { campaign_id: 1, keyword_text: 'tee', currency: '' }
      }
    ]
  }
  const groups = buildGroupRows(result)
  assert.equal(groups.length, 1)
  assert.equal(groups[0].groupLabel, '活动 1 · 关键词 tee · 匹配 EXACT')
  assert.equal(groups[0].dimensionLabel, '关键词')
  assert.equal(groups[0].spend, '$5.00')
  assert.equal(groups[0].acos, '—')
  assert.equal(groups[0].nullFlags, 'acos')

  const quality = buildQualityItems(result)
  assert.deepEqual(quality.map((item) => item.severityLabel), ['警示', '阻断'])
  assert.equal(quality[1].tagType, 'danger')

  const refusals = buildRefusalItems(result)
  assert.equal(refusals[0].code, 'missing_currency')

  const blocked = buildBlockedRows(result)
  assert.equal(blocked[0].reasonLabel, '币种缺失')
  assert.equal(blocked[0].detail, '活动 1 · 关键词 tee')

  assert.deepEqual(buildGroupRows(null), [])
  assert.deepEqual(buildQualityItems(null), [])
  assert.deepEqual(buildRefusalItems(null), [])
  assert.deepEqual(buildBlockedRows(null), [])
})

test('buildAnalysisListRows 格式化分析历史列表', () => {
  const rows = buildAnalysisListRows({
    items: [
      {
        analysisId: 'ads-1',
        kind: 'analysis',
        dimension: 'keywords',
        dateFrom: '2025-11-01',
        dateTo: '2025-11-30',
        storeId: '1',
        campaignId: '18224',
        sku: 'TEE-1',
        currency: 'USD',
        attributionWindowDays: 7,
        groupCount: 2,
        warningCount: 1,
        createdBy: 'planner',
        createdAt: '2026-12-27T08:00:00+00:00'
      },
      null,
      { analysisId: 'ads-2', kind: 'decision' }
    ]
  })
  assert.equal(rows.length, 2)
  assert.equal(rows[0].filterText, '关键词 / 2025-11-01~2025-11-30 / 店铺 1 / 活动 18224 / SKU TEE-1 / USD / 7 天')
  assert.equal(rows[0].kindLabel, '广告分析')
  assert.equal(rows[1].filterText, '默认筛选')
  assert.equal(rows[1].kindLabel, '诊断与决策')
  assert.deepEqual(buildAnalysisListRows(null), [])
})

test('P1：下钻与决策载荷构建', () => {
  assert.deepEqual(buildDrilldownPayload('search-terms'), { dimension: 'search-terms' })
  assert.deepEqual(buildDrilldownPayload('bad'), { dimension: 'keywords' })
  assert.deepEqual(
    buildDecisionPayload({
      operatingMode: 'boutique',
      availableStock: '100',
      dailySales: '5',
      availableDays: 20,
      replenishEta: '2026-12-30',
      brandTerms: ['acme', ' ', 'acme'],
      unknown: 'ignored'
    }),
    {
      operatingMode: 'boutique',
      availableStock: 100,
      dailySales: 5,
      availableDays: 20,
      replenishEta: '2026-12-30',
      brandTerms: ['acme']
    }
  )
  assert.deepEqual(buildDecisionPayload({ operatingMode: 'bad' }), {})
  assert.deepEqual(buildDecisionPayload(null), {})
})

test('P1：诊断方向、经营模式与解释展示格式化', () => {
  const result = {
    diagnoses: [
      {
        currency: 'USD',
        attributionWindowDays: 7,
        directions: [
          {
            stage: 'efficiency',
            direction: '各漏斗环节有数据：结合利润与库存约束评估投放效率',
            requiredEvidence: ['预算上限', '库存覆盖天数']
          },
          null
        ]
      },
      null
    ]
  }
  const rows = buildDiagnosisRows(result)
  assert.equal(rows.length, 1)
  assert.equal(rows[0].currency, 'USD')
  assert.equal(rows[0].window, '7 天')
  assert.equal(rows[0].stage, 'efficiency')
  assert.equal(rows[0].evidence, '预算上限；库存覆盖天数')
  assert.deepEqual(buildDiagnosisRows(null), [])

  const mode = buildOperatingModeView({
    mode: 'brand',
    suggestions: ['品牌词与非品牌词分开评估'],
    goalDifferences: ['目标差异'],
    note: '决策框架'
  })
  assert.equal(mode.modeLabel, '品牌')
  assert.deepEqual(mode.suggestions, ['品牌词与非品牌词分开评估'])
  assert.equal(mode.note, '决策框架')
  assert.equal(buildOperatingModeView(null), null)

  const explanation = buildExplanationView({
    mode: 'llm',
    text: '解释文本',
    guarded: true,
    replacedClaims: ['平台错误'],
    degraded: false,
    message: ''
  })
  assert.equal(explanation.modeLabel, 'LLM 解释')
  assert.ok(explanation.guardedLabel.includes('平台错误'))
  assert.equal(explanation.text, '解释文本')
  const deterministic = buildExplanationView({ mode: 'deterministic', text: '模板' })
  assert.equal(deterministic.modeLabel, '确定性模板')
  assert.equal(buildExplanationView(null), null)
})

test('P1：validateExperimentForm 校验实验单并生成 camelCase 载荷', () => {
  const valid = validateExperimentForm({
    objectType: 'keyword',
    objectKey: ' casual clothing ',
    campaignId: '18224',
    currentState: 'ACOS 24%',
    changeFactor: 'bid',
    primaryChange: '仅下调关键词竞价 10%',
    primaryMetric: 'acos',
    guardrailMetrics: 'clicks, attributed_orders，clicks',
    budgetCapCents: 30000,
    stopLine: '点击连续 3 天下降 30%',
    owner: '广告运营',
    rollbackAction: '恢复原竞价',
    reason: '降低无效花费，提升 ACOS 表现',
    observationWindow: '观察 7 天，期间不做其他改动',
    interferenceNotes: '大促, 缺货',
    observationLimits: '不追求短期统计显著性'
  })
  assert.equal(valid.valid, true)
  assert.deepEqual(valid.payload, {
    objectType: 'keyword',
    objectKey: 'casual clothing',
    currentState: 'ACOS 24%',
    changeFactor: 'bid',
    primaryChange: '仅下调关键词竞价 10%',
    primaryMetric: 'acos',
    guardrailMetrics: ['clicks', 'attributed_orders'],
    budgetCapCents: 30000,
    stopLine: '点击连续 3 天下降 30%',
    owner: '广告运营',
    rollbackAction: '恢复原竞价',
    reason: '降低无效花费，提升 ACOS 表现',
    observationWindow: '观察 7 天，期间不做其他改动',
    campaignId: '18224',
    interferenceNotes: ['大促', '缺货'],
    observationLimits: ['不追求短期统计显著性']
  })

  const empty = validateExperimentForm({})
  assert.equal(empty.valid, false)
  assert.ok(empty.errors.objectKey)
  assert.ok(empty.errors.guardrailMetrics)
  assert.ok(empty.errors.budgetCapCents)
  assert.ok(empty.errors.reason)
  assert.ok(empty.errors.observationWindow)

  const missingWhyDuration = validateExperimentForm({
    objectType: 'keyword',
    objectKey: 'k',
    currentState: 's',
    changeFactor: 'budget',
    primaryChange: 'c',
    primaryMetric: 'acos',
    guardrailMetrics: ['clicks'],
    budgetCapCents: 100,
    stopLine: 'x',
    owner: 'o',
    rollbackAction: 'r',
    reason: '  ',
    observationWindow: ''
  })
  assert.equal(missingWhyDuration.valid, false)
  assert.ok(missingWhyDuration.errors.reason)
  assert.ok(missingWhyDuration.errors.observationWindow)
  assert.equal(missingWhyDuration.payload.reason, undefined)
  assert.equal(missingWhyDuration.payload.observationWindow, undefined)

  const badBudget = validateExperimentForm({
    objectType: 'keyword',
    objectKey: 'k',
    currentState: 's',
    changeFactor: 'budget',
    primaryChange: 'c',
    primaryMetric: 'acos',
    guardrailMetrics: ['clicks'],
    budgetCapCents: -1,
    stopLine: 'x',
    owner: 'o',
    rollbackAction: 'r',
    reason: 'why',
    observationWindow: '7 days'
  })
  assert.equal(badBudget.valid, false)
  assert.ok(badBudget.errors.budgetCapCents)
  assert.equal(validateExperimentForm(null).valid, false)
})

test('页面只保留老师三页签，已移除诊断与决策、实验单页签', async () => {
  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/ads-operations/index.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /label="广告经营总览" name="overview"/)
  assert.match(source, /label="广告活动分析" name="analysis"/)
  assert.match(source, /label="广告异常诊断" name="anomaly"/)
  assert.doesNotMatch(source, /label="诊断与决策" name="decision"/)
  assert.doesNotMatch(source, /label="实验单" name="experiments"/)
})

test('P1：buildExperimentRows 格式化实验单列表行', () => {
  const rows = buildExperimentRows({
    items: [
      {
        experimentId: 'exp-1',
        objectType: 'keyword',
        objectKey: 'tee',
        changeFactor: 'bid',
        primaryChange: '仅下调竞价 10%',
        primaryMetric: 'acos',
        status: 'pending_approval',
        owner: '广告运营',
        createdBy: 'buyer',
        createdAt: '2026-12-27T08:00:00+00:00',
        decidedBy: null,
        decidedAt: null,
        decisionNote: null
      },
      { experimentId: 'exp-2', status: 'approved', objectType: 'campaign', objectKey: 'C1' }
    ]
  })
  assert.equal(rows.length, 2)
  assert.equal(rows[0].objectLabel, '关键词：tee')
  assert.equal(rows[0].factorLabel, '竞价')
  assert.equal(rows[0].statusLabel, '待审批')
  assert.equal(rows[0].statusTagType, 'warning')
  assert.equal(rows[0].createdAt, '2026-12-27 16:00:00')
  assert.equal(rows[1].statusLabel, '已通过')
  assert.equal(rows[1].statusTagType, 'success')
  assert.deepEqual(buildExperimentRows(null), [])
})

test('P2：预算上限、库存联合决策卡、品牌词分离、搜索词审核展示格式化', () => {
  const result = {
    budgetCaps: [
      {
        currency: 'USD',
        attributedSalesCents: 100000,
        preAdContributionRate: 0.3,
        budgetCapCents: 30000,
        assumptions: ['简化同口径假设', '不是平台通用目标 ACOS']
      }
    ],
    inventoryDecisionCard: {
      availableDays: 5,
      replenishEta: '2026-12-31',
      daysUntilEta: 11,
      stockoutRisk: 'high',
      owner: '广告运营',
      options: [{ action: '控制流量', impact: '降低断货风险', owner: '广告运营' }],
      notes: ['不自动调低预算']
    },
    brandSeparation: {
      applicable: true,
      brandTerms: ['acme'],
      scopes: [
        {
          currency: 'USD',
          attributionWindowDays: 7,
          brand: {
            groupCount: 1,
            rowCount: 1,
            metrics: { spendCents: 5000, attributedSalesCents: 40000, acos: 0.125, roas: 8 },
            rowMeanAcos: 0.125
          },
          nonBrand: {
            groupCount: 1,
            rowCount: 1,
            metrics: { spendCents: 2500, attributedSalesCents: 5000, acos: 0.5, roas: 2 },
            rowMeanAcos: 0.5
          }
        }
      ],
      interpretation: ['品牌词可能承接已有需求'],
      evidenceRequired: ['自然流量数据', '复购数据', '搜索结构数据'],
      note: '仅作拆解，不声明广告增量'
    },
    searchTermReview: {
      status: 'flagged',
      note: '不自动批量否定',
      escalation: '人工复核',
      items: [
        {
          term: 'acme shoes',
          status: 'flagged',
          flags: ['possible_competitor_trademark'],
          note: '需人工复核'
        },
        { term: 'plain tee', status: 'manual_review', flags: [], note: '转人工' }
      ]
    }
  }

  const budgets = buildBudgetCapRows(result)
  assert.equal(budgets.length, 1)
  assert.equal(budgets[0].rate, '30%')
  assert.equal(budgets[0].attributedSales, '$1,000.00')
  assert.equal(budgets[0].budgetCap, '$300.00')
  assert.ok(budgets[0].assumptions.includes('不是平台通用目标 ACOS'))
  assert.deepEqual(buildBudgetCapRows(null), [])

  const inventory = buildInventoryCardView(result)
  assert.equal(inventory.availableDays, '5 天')
  assert.equal(inventory.replenishEta, '2026-12-31')
  assert.equal(inventory.daysUntilEta, '11 天')
  assert.equal(inventory.stockoutRiskLabel, '高')
  assert.equal(inventory.stockoutRiskTagType, 'danger')
  assert.equal(inventory.options[0].action, '控制流量')
  assert.deepEqual(inventory.notes, ['不自动调低预算'])
  assert.equal(buildInventoryCardView(null), null)

  const brand = buildBrandSeparationView(result)
  assert.equal(brand.applicable, true)
  assert.equal(brand.rows.length, 2)
  assert.equal(brand.rows[0].segment, '品牌词')
  assert.equal(brand.rows[0].acos, '12.5%')
  assert.equal(brand.rows[1].segment, '非品牌词')
  assert.ok(brand.evidenceRequired.includes('自然流量数据'))
  assert.equal(buildBrandSeparationView(null), null)

  const review = buildSearchTermReviewView(result)
  assert.equal(review.statusLabel, '有合规线索，需人工复核')
  assert.equal(review.statusTagType, 'warning')
  assert.equal(review.rows[0].term, 'acme shoes')
  assert.ok(review.rows[0].flags.includes('疑似竞品商标线索'))
  assert.equal(review.rows[1].statusLabel, '转人工复核')
  assert.equal(buildSearchTermReviewView(null), null)

  // 字符串列表输入也支持逗号拆分
  assert.deepEqual(
    buildDecisionPayload({
      brandTerms: 'acme, acme official',
      searchTerms: 'tee, hoodie',
      competitorTerms: 'acme'
    }),
    {
      brandTerms: ['acme', 'acme official'],
      searchTerms: ['tee', 'hoodie'],
      competitorTerms: ['acme']
    }
  )
})

test('修复：历史载入决策快照时还原决策结果与已保存解释', () => {
  const decisionSnapshot = {
    analysisId: 'ads-decision',
    kind: 'decision',
    sourceAnalysisId: 'ads-source',
    diagnoses: [],
    explanation: { mode: 'deterministic', text: '决策快照说明', guarded: false }
  }
  const loadedDecision = resolveLoadedSnapshotState(decisionSnapshot)
  assert.equal(loadedDecision.decisionResult, decisionSnapshot)
  assert.deepEqual(loadedDecision.explanation, decisionSnapshot.explanation)

  const analysisSnapshot = {
    analysisId: 'ads-analysis',
    kind: 'analysis',
    explanation: null
  }
  const loadedAnalysis = resolveLoadedSnapshotState(analysisSnapshot)
  assert.equal(loadedAnalysis.decisionResult, null)
  assert.equal(loadedAnalysis.explanation, null)

  // 下钻/分析快照不还原决策卡，但保留已保存解释
  const explanation = { mode: 'deterministic', text: '分析说明' }
  const loadedDrilldown = resolveLoadedSnapshotState({
    analysisId: 'ads-drilldown',
    kind: 'drilldown',
    explanation
  })
  assert.equal(loadedDrilldown.decisionResult, null)
  assert.deepEqual(loadedDrilldown.explanation, explanation)

  // 非法输入安全回退
  assert.deepEqual(resolveLoadedSnapshotState(null), { decisionResult: null, explanation: null })
  assert.deepEqual(resolveLoadedSnapshotState('bad'), { decisionResult: null, explanation: null })
})

test('修复：生成解释优先解释刚生成的决策快照', () => {
  const result = { analysisId: 'ads-analysis', kind: 'analysis' }
  const decisionResult = { analysisId: 'ads-decision', kind: 'decision' }
  assert.equal(resolveExplainTargetId(result, decisionResult), 'ads-decision')
  assert.equal(resolveExplainTargetId(result, null), 'ads-analysis')
  assert.equal(
    resolveExplainTargetId({ analysisId: 'ads-loaded-decision', kind: 'decision' }, null),
    'ads-loaded-decision'
  )
  assert.equal(resolveExplainTargetId(null, null), '')
  assert.equal(resolveExplainTargetId({ analysisId: '  ' }, null), '')
})


test('G2：buildObservationCutoffView 展示观察截点与成熟度提示', async () => {
  const view = buildObservationCutoffView({
    observationCutoff: {
      dateTo: '2025-11-30',
      attributionWindowDays: 7,
      maturityNote: '最近 7 天订单归因可能未成熟，勿对未成熟区间下确定性结论'
    }
  })
  assert.equal(view.available, true)
  assert.equal(view.dateTo, '2025-11-30')
  assert.equal(view.windowLabel, '7 天')
  assert.match(view.maturityNote, /勿对未成熟区间下确定性结论/)

  const empty = buildObservationCutoffView({})
  assert.equal(empty.available, false)
  assert.equal(empty.dateTo, '—')
  assert.equal(empty.windowLabel, '未指定')
  assert.equal(buildObservationCutoffView(null).available, false)

  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/ads-operations/index.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /observationCutoffView/)
  assert.match(source, /buildObservationCutoffView/)
})


test('第197轮：buildInventoryPrefillFromDecision 正常试算带入库存/销量/覆盖天数/ETA', () => {
  const demo = {
    sku: 'SIM-AS-261116-CABLE',
    asOf: '2026-11-19',
    onHand: 4,
    fba: 8,
    dailyAvg: 2,
    targetArrivalDate: '2026-12-09',
    stopCondition: null
  }
  const prefill = buildInventoryPrefillFromDecision(demo)
  assert.equal(prefill.stopped, false)
  assert.equal(prefill.availableStock, 12)
  assert.equal(prefill.dailySales, 2)
  assert.equal(prefill.availableDays, 6)
  assert.equal(prefill.replenishEta, '2026-12-09')
  assert.deepEqual(prefill.warnings, [])
  assert.match(prefill.sourceNote, /补货 ETA = 观察日 \+ 交期/)
  assert.match(prefill.sourceNote, /即今日下追单最早到货/)
  assert.match(prefill.sourceNote, /来源：供应链试算（观察日 2026-11-19）/)
})

test('第197轮：无销量（缺失或 ≤0）不产出覆盖天数并给出警告', () => {
  const zero = buildInventoryPrefillFromDecision({
    sku: 'S1', asOf: '2026-11-19', onHand: 5, fba: 5, dailyAvg: 0, targetArrivalDate: '2026-12-09'
  })
  assert.equal(zero.stopped, false)
  assert.equal(zero.availableStock, 10)
  assert.equal(zero.dailySales, 0)
  assert.equal(zero.availableDays, undefined)
  assert.ok(zero.warnings.some((w) => w.includes('无销量数据，覆盖天数不可算')))
  assert.equal(zero.replenishEta, '2026-12-09')

  const negative = buildInventoryPrefillFromDecision({
    sku: 'S2', asOf: '2026-11-19', onHand: 5, fba: 5, dailyAvg: -1, targetArrivalDate: '2026-12-09'
  })
  assert.equal(negative.availableDays, undefined)
  assert.equal(negative.dailySales, undefined)
  assert.ok(negative.warnings.some((w) => w.includes('无销量数据，覆盖天数不可算')))

  const missing = buildInventoryPrefillFromDecision({
    sku: 'S3', asOf: '2026-11-19', onHand: 5, fba: 5, targetArrivalDate: '2026-12-09'
  })
  assert.equal(missing.dailySales, undefined)
  assert.equal(missing.availableDays, undefined)
  assert.ok(missing.warnings.some((w) => w.includes('无销量数据，覆盖天数不可算')))
})

test('第197轮：试算停止时全部不产出并给出停止原因警告', () => {
  const stopped = buildInventoryPrefillFromDecision({
    sku: 'S1',
    asOf: '2026-11-19',
    onHand: 5,
    fba: 5,
    dailyAvg: 2,
    targetArrivalDate: '2026-12-09',
    stopCondition: 'missing_sales'
  })
  assert.equal(stopped.stopped, true)
  assert.equal(stopped.availableStock, undefined)
  assert.equal(stopped.dailySales, undefined)
  assert.equal(stopped.availableDays, undefined)
  assert.equal(stopped.replenishEta, undefined)
  assert.equal(stopped.sourceNote, '')
  assert.ok(stopped.warnings.some((w) => w.includes('缺少销量数据')))

  const noSupplier = buildInventoryPrefillFromDecision({
    sku: 'S2', asOf: '2026-11-19', stopCondition: 'no_compliant_supplier'
  })
  assert.equal(noSupplier.stopped, true)
  assert.ok(noSupplier.warnings.some((w) => w.includes('无合规供应商')))

  const unknownStop = buildInventoryPrefillFromDecision({
    sku: 'S3', asOf: '2026-11-19', stopCondition: 'late_shipment'
  })
  assert.equal(unknownStop.stopped, true)
  assert.ok(unknownStop.warnings.some((w) => w.includes('late_shipment')))
})

test('第197轮：缺字段与日期非法时相应字段不产出且不伪造 0', () => {
  const missingStock = buildInventoryPrefillFromDecision({
    sku: 'S1',
    asOf: '2026-11-19',
    fba: 8,
    dailyAvg: 2,
    targetArrivalDate: '2026-12-09'
  })
  assert.equal(missingStock.availableStock, undefined)
  assert.equal(missingStock.availableDays, undefined)
  assert.equal(missingStock.dailySales, 2)
  assert.equal(missingStock.replenishEta, '2026-12-09')
  assert.ok(missingStock.warnings.some((w) => w.includes('库存')))

  const missingEta = buildInventoryPrefillFromDecision({
    sku: 'S2', asOf: '2026-11-19', onHand: 4, fba: 8, dailyAvg: 2
  })
  assert.equal(missingEta.availableStock, 12)
  assert.equal(missingEta.availableDays, 6)
  assert.equal(missingEta.replenishEta, undefined)
  assert.ok(missingEta.warnings.some((w) => w.includes('到货日期')))

  const badDate = buildInventoryPrefillFromDecision({
    sku: 'S3', asOf: '2026-11-19', onHand: 4, fba: 8, dailyAvg: 2, targetArrivalDate: '2026-02-30'
  })
  assert.equal(badDate.replenishEta, undefined)
  assert.equal(badDate.availableStock, 12)
  assert.ok(badDate.warnings.some((w) => w.includes('日期非法')))

  const garbageDate = buildInventoryPrefillFromDecision({
    sku: 'S4', asOf: '2026-11-19', onHand: 4, fba: 8, dailyAvg: 2, targetArrivalDate: 'oops'
  })
  assert.equal(garbageDate.replenishEta, undefined)
  assert.ok(garbageDate.warnings.some((w) => w.includes('日期非法')))

  const empty = buildInventoryPrefillFromDecision(null)
  assert.equal(empty.stopped, false)
  assert.ok(empty.warnings.length > 0)
  assert.equal(empty.availableStock, undefined)
  assert.equal(empty.availableDays, undefined)
  assert.equal(empty.dailySales, undefined)
  assert.equal(empty.replenishEta, undefined)
})

test('第197轮：applyInventoryPrefill 只覆盖有产出的字段，保留手工值', () => {
  const form = {
    availableDays: '9',
    availableStock: '99',
    dailySales: '3',
    replenishEta: '2026-12-31'
  }
  const partial = applyInventoryPrefill(form, {
    availableStock: 12,
    dailySales: 2,
    availableDays: undefined,
    replenishEta: undefined
  })
  assert.equal(partial.availableStock, 12)
  assert.equal(partial.dailySales, 2)
  assert.equal(partial.availableDays, '9')
  assert.equal(partial.replenishEta, '2026-12-31')

  const untouched = applyInventoryPrefill(form, {})
  assert.deepEqual(untouched, form)
  assert.notEqual(untouched, form)
})

test('第197轮：广告页接入供应链只读试算带入（前端组合，无后端改动）', async () => {
  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/ads-operations/index.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /fetchDemoDecision/)
  assert.match(source, /buildInventoryPrefillFromDecision/)
  assert.match(source, /applyInventoryPrefill/)
  assert.match(source, /handlePrefillFromSupplyChain/)
  assert.match(source, /从供应链带入/)
  assert.match(source, /inventorySku/)
})


test('第199轮4②：buildContributionPrefillFromProfit 正常带入贡献率与来源注记', () => {
  const prefill = buildContributionPrefillFromProfit({
    id: 'an-9',
    analysisType: 'profit_bridge',
    params: { skus: ['SKU-A', 'SKU-B'], start: '2026-01-01', end: '2026-01-31' },
    result: { contributionRate: '0.6394163', currency: 'USD' }
  })
  assert.equal(prefill.value, '0.6394163')
  assert.deepEqual(prefill.warnings, [])
  assert.match(prefill.sourceNote, /an-9/)
  assert.match(prefill.sourceNote, /2026-01-01~2026-01-31/)
  assert.match(prefill.sourceNote, /SKU-A、SKU-B/)
  assert.match(prefill.sourceNote, /USD/)
  assert.match(prefill.sourceNote, /广告前/)
  assert.match(prefill.sourceNote, /advertising_fee/)
})

test('第199轮4②：贡献率边界 0/1 可带入，数字类型也接受且无单位换算', () => {
  const base = {
    id: 'an-10',
    params: { skus: ['SKU-A'], start: '2026-01-01', end: '2026-01-31' },
    result: { currency: 'USD' }
  }
  const zero = buildContributionPrefillFromProfit({ ...base, result: { ...base.result, contributionRate: '0' } })
  assert.equal(zero.value, '0')
  const one = buildContributionPrefillFromProfit({ ...base, result: { ...base.result, contributionRate: '1' } })
  assert.equal(one.value, '1')
  const numeric = buildContributionPrefillFromProfit({ ...base, result: { ...base.result, contributionRate: 0.3 } })
  assert.equal(numeric.value, '0.3')
  assert.equal(buildDecisionPayload({ preAdContributionRate: numeric.value }).preAdContributionRate, 0.3)
})

test('第199轮4②：贡献率缺失/不可解析/越界不产出且不伪造不裁剪', () => {
  const base = {
    id: 'an-11',
    params: { skus: ['SKU-A'], start: '2026-01-01', end: '2026-01-31' },
    result: { currency: 'USD' }
  }
  for (const [bad, pattern] of [
    [null, /缺失/],
    [undefined, /缺失/],
    ['', /缺失/],
    ['abc', /不可解析/],
    ['-0.1', /不在 \[0,1\]/],
    ['1.5', /不在 \[0,1\]/],
    ['63.94', /不在 \[0,1\]/]
  ]) {
    const prefill = buildContributionPrefillFromProfit({
      ...base,
      result: { ...base.result, contributionRate: bad }
    })
    assert.equal(prefill.value, undefined)
    assert.ok(prefill.warnings.some((w) => pattern.test(w)), `bad=${String(bad)}`)
  }
  const empty = buildContributionPrefillFromProfit(null)
  assert.equal(empty.value, undefined)
  assert.ok(empty.warnings.length > 0)
})

test('第199轮4②：广告页接入利润桥带入（两步本地只读，不覆盖手工值）', async () => {
  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/ads-operations/index.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /fetchAnalyses/)
  assert.match(source, /fetchAnalysis/)
  assert.match(source, /buildContributionPrefillFromProfit/)
  assert.match(source, /handlePrefillContributionFromProfit/)
  assert.match(source, /从利润桥带入/)
  assert.match(source, /profitPrefillLoading/)
  assert.match(source, /profit_bridge/)
})

test('第202轮O197-1：供应商侧停止（no_compliant_supplier/budget_conflict）仍带入库存侧三字段，ETA 不产出', () => {
  const base = {
    sku: 'TEE-RD-S',
    asOf: '2026-11-19',
    onHand: 4,
    fba: 8,
    dailyAvg: 2,
    targetArrivalDate: '2026-12-09'
  }
  for (const [code, label] of [
    ['no_compliant_supplier', '无合规供应商'],
    ['budget_conflict', '预算冲突']
  ]) {
    const prefill = buildInventoryPrefillFromDecision({ ...base, stopCondition: code })
    assert.equal(prefill.stopped, true)
    assert.equal(prefill.availableStock, 12)
    assert.equal(prefill.dailySales, 2)
    assert.equal(prefill.availableDays, 6)
    assert.equal(prefill.replenishEta, undefined)
    assert.ok(
      prefill.warnings.includes(
        `供应链试算在供应商侧停止（${label}）——库存侧数据仍带入，补货 ETA 未产出`
      )
    )
    assert.equal(prefill.sourceNote, '')
  }
})

test('第202轮O197-1：供应商侧停止时部分缺失只产出有效字段，ETA 缺失/非法走既有警告', () => {
  const partial = buildInventoryPrefillFromDecision({
    asOf: '2026-11-19',
    onHand: 4,
    dailyAvg: 0,
    targetArrivalDate: '2026-12-09',
    stopCondition: 'no_compliant_supplier'
  })
  assert.equal(partial.stopped, true)
  assert.equal(partial.availableStock, undefined)
  assert.equal(partial.availableDays, undefined)
  assert.equal(partial.dailySales, 0)
  assert.equal(partial.replenishEta, undefined)
  assert.ok(partial.warnings.some((w) => w.includes('缺少库存字段')))
  assert.ok(partial.warnings.some((w) => w.includes('无销量数据，覆盖天数不可算')))
  assert.ok(partial.warnings.some((w) => w.includes('库存侧数据仍带入')))

  const missingEta = buildInventoryPrefillFromDecision({
    asOf: '2026-11-19',
    onHand: 4,
    fba: 8,
    dailyAvg: 2,
    stopCondition: 'budget_conflict'
  })
  assert.equal(missingEta.availableStock, 12)
  assert.equal(missingEta.availableDays, 6)
  assert.equal(missingEta.replenishEta, undefined)
  assert.ok(missingEta.warnings.some((w) => w.includes('缺少目标到货日期')))
  assert.ok(missingEta.warnings.some((w) => w.includes('预算冲突')))

  const badEta = buildInventoryPrefillFromDecision({
    asOf: '2026-11-19',
    onHand: 4,
    fba: 8,
    dailyAvg: 2,
    targetArrivalDate: '2026-02-30',
    stopCondition: 'no_compliant_supplier'
  })
  assert.equal(badEta.availableStock, 12)
  assert.equal(badEta.replenishEta, undefined)
  assert.ok(badEta.warnings.some((w) => w.includes('日期非法')))

  const allMissing = buildInventoryPrefillFromDecision({
    asOf: '2026-11-19',
    stopCondition: 'no_compliant_supplier'
  })
  assert.equal(allMissing.stopped, true)
  assert.equal(allMissing.availableStock, undefined)
  assert.equal(allMissing.dailySales, undefined)
  assert.equal(allMissing.availableDays, undefined)
  assert.equal(allMissing.replenishEta, undefined)
  assert.equal(hasInventoryPrefillValues(allMissing), false)
  assert.ok(allMissing.warnings.some((w) => w.includes('缺少库存字段')))
  assert.ok(allMissing.warnings.some((w) => w.includes('无销量数据，覆盖天数不可算')))
})

test('第202轮O197-1：其他停止码仍整体短路不产出任何字段', () => {
  const demo = {
    asOf: '2026-11-19',
    onHand: 4,
    fba: 8,
    dailyAvg: 2,
    targetArrivalDate: '2026-12-09'
  }
  for (const [code, label] of [
    ['missing_sales', '缺少销量数据'],
    ['invalid_carton', '箱规无效'],
    ['late_shipment', 'late_shipment']
  ]) {
    const prefill = buildInventoryPrefillFromDecision({ ...demo, stopCondition: code })
    assert.equal(prefill.stopped, true)
    assert.equal(prefill.availableStock, undefined)
    assert.equal(prefill.dailySales, undefined)
    assert.equal(prefill.availableDays, undefined)
    assert.equal(prefill.replenishEta, undefined)
    assert.equal(prefill.sourceNote, '')
    assert.equal(prefill.warnings.length, 1)
    assert.ok(prefill.warnings[0].includes(label))
    assert.ok(prefill.warnings[0].includes('未带入库存与补货数据'))
    assert.equal(hasInventoryPrefillValues(prefill), false)
  }
})

test('第202轮O197-1：页面供应商侧停止有产出时仍应用预填并内联提示停因与已带入说明', async () => {
  assert.equal(hasInventoryPrefillValues({ availableStock: 12 }), true)
  assert.equal(hasInventoryPrefillValues({ dailySales: 0 }), true)
  assert.equal(hasInventoryPrefillValues({}), false)
  assert.equal(hasInventoryPrefillValues(null), false)

  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/ads-operations/index.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /hasInventoryPrefillValues/)
  assert.match(source, /prefill\.stopped/)
  assert.match(source, /applyInventoryPrefill\(decisionForm, prefill\)/)
})

test('第202轮G7：buildSpendPeriodComparisonView 展示花费环比事实（降级/缺失不渲染）', async () => {
  const view = buildSpendPeriodComparisonView({
    spendPeriodComparison: {
      available: true,
      message: '',
      note: 'ADS-002：花费上升不等于浪费——不设判定阈值、不输出「浪费/正常」结论。',
      currentWindow: { from: '2026-01-08', to: '2026-01-14' },
      previousWindow: { from: '2026-01-01', to: '2026-01-07' },
      rows: [
        {
          currency: 'USD',
          attributionWindowDays: 7,
          spendCurrent: 16000,
          spendPrevious: 12000,
          spendChangePct: 33.33,
          attributedSalesCurrent: 100000,
          attributedSalesPrevious: 100000,
          attributedSalesChangePct: 0
        },
        {
          currency: 'CNY',
          attributionWindowDays: 7,
          spendCurrent: 4000,
          spendPrevious: null,
          spendChangePct: null,
          attributedSalesCurrent: 10000,
          attributedSalesPrevious: null,
          attributedSalesChangePct: null
        }
      ]
    }
  })
  assert.ok(view)
  assert.equal(view.currentWindow, '2026-01-08~2026-01-14')
  assert.equal(view.previousWindow, '2026-01-01~2026-01-07')
  assert.match(view.note, /花费上升不等于浪费/)
  assert.equal(view.rows.length, 2)
  assert.equal(view.rows[0].currency, 'USD')
  assert.equal(view.rows[0].window, '7 天')
  assert.equal(view.rows[0].spendCurrent, '$160.00')
  assert.equal(view.rows[0].spendPrevious, '$120.00')
  assert.equal(view.rows[0].spendChange, '+33.33%')
  assert.equal(view.rows[0].attributedSalesCurrent, '$1,000.00')
  assert.equal(view.rows[0].attributedSalesPrevious, '$1,000.00')
  assert.equal(view.rows[0].attributedSalesChange, '0.00%')
  assert.equal(view.rows[1].currency, 'CNY')
  assert.equal(view.rows[1].spendCurrent, '¥40.00')
  assert.equal(view.rows[1].spendPrevious, '—')
  assert.equal(view.rows[1].spendChange, '—')
  assert.equal(view.rows[1].attributedSalesPrevious, '—')
  assert.equal(view.rows[1].attributedSalesChange, '—')

  assert.equal(
    buildSpendPeriodComparisonView({
      spendPeriodComparison: { available: false, message: '前期窗口无可用广告数据', rows: [] }
    }),
    null
  )
  assert.equal(buildSpendPeriodComparisonView({}), null)
  assert.equal(buildSpendPeriodComparisonView(null), null)

  const { readFileSync } = await import('node:fs')
  const source = readFileSync(
    new URL('../src/views/ads-operations/index.vue', import.meta.url),
    'utf8'
  )
  assert.match(source, /buildSpendPeriodComparisonView/)
  assert.match(source, /花费环比对照（ADS-002）/)
  assert.match(source, /spendComparisonView/)
})
