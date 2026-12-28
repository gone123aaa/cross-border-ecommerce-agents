// 广告与经营前端纯函数测试：表单校验/载荷、加权合计与分组格式化、质量/阻断记录、权限可见性。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  ADS_ANALYSIS_KIND_LABELS,
  ADS_DIMENSION_LABELS,
  ADS_DIMENSION_OPTIONS,
  ADS_WINDOW_OPTIONS,
  buildAdsAnalysisListQuery,
  buildAnalysisListRows,
  buildBlockedRows,
  buildBrandSeparationView,
  buildBudgetCapRows,
  buildDecisionPayload,
  buildDiagnosisRows,
  buildDrilldownPayload,
  buildExperimentRows,
  buildExplanationView,
  buildGroupRows,
  buildInventoryCardView,
  buildOperatingModeView,
  buildSearchTermReviewView,
  buildQualityItems,
  buildRefusalItems,
  buildWeightedRows,
  canApproveAdsExperiment,
  canRunAdsAnalysis,
  formatMetricNumber,
  formatRatioPercent,
  resolveExplainTargetId,
  resolveLoadedSnapshotState,
  validateAdsAnalysisForm,
  validateExperimentForm
} from '../src/utils/adsOperations.js'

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
  assert.equal(ADS_ANALYSIS_KIND_LABELS.decision, '诊断与决策')
  assert.equal(canRunAdsAnalysis('planner'), true)
  assert.equal(canRunAdsAnalysis('buyer'), true)
  assert.equal(canRunAdsAnalysis('viewer'), false)
  assert.equal(canRunAdsAnalysis('finance'), false)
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
    campaignId: '18224',
    interferenceNotes: ['大促', '缺货'],
    observationLimits: ['不追求短期统计显著性']
  })

  const empty = validateExperimentForm({})
  assert.equal(empty.valid, false)
  assert.ok(empty.errors.objectKey)
  assert.ok(empty.errors.guardrailMetrics)
  assert.ok(empty.errors.budgetCapCents)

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
    rollbackAction: 'r'
  })
  assert.equal(badBudget.valid, false)
  assert.ok(badBudget.errors.budgetCapCents)
  assert.equal(validateExperimentForm(null).valid, false)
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
