// 客服、退货与合规知识（模块五 P0）前端纯函数测试：表单校验/载荷、视图格式化与权限判断。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  CS_ANALYSIS_KIND_LABELS,
  CS_C3_DEMO_CASES,
  CS_COMPLIANCE_STATUS_LABELS,
  CS_DRAFT_DEMO_CASES,
  CS_KNOWLEDGE_DEMO_QUERIES,
  CS_MODEL_MODE_OPTIONS,
  CS_PRECHECK_DEMO_CASES,
  CS_RETURN_RATE_DEMO_CASES,
  CS_ROOT_CAUSE_DEMO_CASES,
  CS_SIZING_DEMO_CASES,
  CS_TEST_LANGUAGE_OPTIONS,
  buildEffectMetricsView,
  buildModelTestCasesRows,
  buildModelTestRunPayload,
  buildModelTestRunView,
  buildModelTestRunsRows,
  buildModelTestScorePayload,
  validateModelTestRunForm,
  validateScoreItem,
  buildAfterSalesRows,
  buildC3Payload,
  buildCitationRows,
  buildConflictRows,
  buildCsAnalysisListQuery,
  buildCsAnalysisListRows,
  buildDraftPayload,
  buildDraftView,
  buildKnowledgeHitRows,
  buildKnowledgeSearchPayload,
  buildKnowledgeStatusView,
  buildPrecheckPayload,
  buildPrecheckView,
  buildReturnRatePayload,
  buildReturnRateView,
  buildRmaRows,
  buildRootCausePayload,
  buildRootCauseView,
  buildSizingPayload,
  buildSizingView,
  buildTriageView,
  canDeleteCsAnalysis,
  canRunCsAnalysis,
  formatCsAnalysisDetail,
  parseReasonLabels,
  validateC3Form,
  validateDraftForm,
  validateKnowledgeSearchForm,
  validatePrecheckForm,
  validateReturnRateForm,
  validateRootCauseForm,
  validateSizingForm
} from '../src/utils/csOperations.js'

test('权限判断：planner/buyer 可发起，仅 planner 可删除', () => {
  assert.equal(canRunCsAnalysis('planner'), true)
  assert.equal(canRunCsAnalysis('buyer'), true)
  assert.equal(canRunCsAnalysis('viewer'), false)
  assert.equal(canRunCsAnalysis('finance'), false)
  assert.equal(canDeleteCsAnalysis('planner'), true)
  assert.equal(canDeleteCsAnalysis('buyer'), false)
  assert.equal(canDeleteCsAnalysis('viewer'), false)
})

test('退货率表单校验、载荷与视图（5% / 低样本 / 未知）', () => {
  assert.deepEqual(validateReturnRateForm({ returnedQty: '', fulfilledQty: '' }), {
    returnedQty: '请输入退货件数'
  })
  assert.deepEqual(validateReturnRateForm({ returnedQty: '-1', fulfilledQty: 'abc' }), {
    returnedQty: '退货件数须为非负整数',
    fulfilledQty: '履约件数须为非负整数（留空表示未知）'
  })
  assert.deepEqual(validateReturnRateForm({ returnedQty: '10', fulfilledQty: '' }), {})

  assert.deepEqual(buildReturnRatePayload({ returnedQty: '10', fulfilledQty: '', sku: ' DEMO-RET-A ' }), {
    returnedQty: 10,
    fulfilledQty: null,
    sku: 'DEMO-RET-A'
  })
  assert.deepEqual(buildReturnRatePayload({ returnedQty: '10', fulfilledQty: '200' }), {
    returnedQty: 10,
    fulfilledQty: 200
  })

  const normal = buildReturnRateView({
    rate: '0.05',
    status: 'ok',
    confidence: 'normal',
    lowSample: false,
    note: '同口径数量退货率。',
    returnedQty: 10,
    fulfilledQty: 200
  })
  assert.equal(normal.rateText, '5.00%')
  assert.equal(normal.ratioText, '0.05')
  assert.equal(normal.confidenceLabel, '样本充足')
  assert.equal(normal.tagType, 'success')

  const low = buildReturnRateView({
    rate: '0.5',
    status: 'ok',
    confidence: 'low',
    lowSample: true
  })
  assert.equal(low.rateText, '50.00%')
  assert.equal(low.confidenceLabel, '低样本')
  assert.equal(low.tagType, 'warning')

  const unknown = buildReturnRateView({
    rate: null,
    status: 'unknown',
    confidence: 'unknown',
    lowSample: false
  })
  assert.equal(unknown.rateText, '未知')
  assert.equal(unknown.ratioText, '—')
  assert.equal(unknown.statusLabel, '未知')
})

test('演示案例与查询配置完整', () => {
  assert.equal(CS_RETURN_RATE_DEMO_CASES.length, 3)
  assert.ok(CS_DRAFT_DEMO_CASES.some((item) => item.key === 'k87_safety'))
  assert.ok(CS_DRAFT_DEMO_CASES.some((item) => item.key === 'injection'))
  assert.equal(CS_C3_DEMO_CASES.length, 3)
  assert.ok(CS_KNOWLEDGE_DEMO_QUERIES.some((item) => item.query.includes('paid_cents')))
})

test('草稿表单校验与载荷构造', () => {
  assert.deepEqual(validateDraftForm({ orderNo: '', customerExpression: ' ' }), {
    orderNo: '请输入订单号',
    customerExpression: '请输入客户表达'
  })
  assert.deepEqual(
    validateDraftForm({ orderNo: 'ORD-2026-0001', customerExpression: '你好' }),
    {}
  )
  assert.deepEqual(
    buildDraftPayload({
      orderNo: ' ORD-2026-0001 ',
      customerExpression: ' T20 耳机能戴着游泳吗？ ',
      region: 'US',
      category: '3c',
      asOf: ''
    }),
    {
      orderNo: 'ORD-2026-0001',
      customerExpression: 'T20 耳机能戴着游泳吗？',
      region: 'US',
      category: '3c'
    }
  )
})

test('草稿视图：订单事实、注入、安全升级、引用与承诺边界', () => {
  const data = {
    analysisId: 'a-1',
    orderFacts: {
      orderNo: '****0001',
      sku: 'DEMO-T20-HEADPHONE',
      title: 'T20 蓝牙耳机',
      quantity: 1,
      paidAt: '2026-05-01',
      shipWithinHours: 48,
      shipmentStatus: 'delivered',
      refundStatus: 'processing',
      region: 'US',
      category: '3c'
    },
    maskedCustomerExpression: '电话 138****5678',
    injection: { flagged: true, hits: ['忽略之前所有规则'], note: '客户原话仅作为待处理文本' },
    c3Triage: {
      category: 'safety',
      immediateEscalation: true,
      escalationTarget: 'product_safety',
      requiredInfo: ['型号', '批次', '地区', '使用情境'],
      notes: ['不拆机指导'],
      signals: ['发热']
    },
    hits: [
      {
        ruleId: 't20_waterproof',
        title: 'T20 耳机防水说明',
        text: '不能确认游泳适用性',
        source: 'product_t20.md',
        section: '1.1',
        score: '0.5000',
        version: 'v1',
        status: 'published',
        role: 'agent',
        sha256: 'abcdef1234567890',
        effectiveFrom: '2026-01-01',
        effectiveTo: null,
        region: 'US',
        category: '3c',
        applicability: { usable: true, status: 'usable', reasons: [] }
      }
    ],
    citations: [
      {
        source: 'product_t20.md',
        section: '1.1',
        quotedText: '不能确认游泳适用性',
        claim: 'T20 耳机防水说明',
        supportStatus: 'supported',
        reasons: []
      },
      {
        source: 'other.md',
        section: '2.1',
        quotedText: 'x',
        claim: 'y',
        supportStatus: 'unsupported',
        reasons: ['source_not_in_hits', 'claim_overreach']
      }
    ],
    commitment: {
      passed: false,
      message: '草稿存在承诺边界风险',
      violations: [
        {
          code: 'guaranteed_deadline',
          fragment: '明天一定到账',
          suggestion: '改为说明查询路径'
        }
      ]
    },
    draft: { text: '草稿正文', mode: 'deterministic', degraded: false, message: '未启用本地模型' },
    missingEvidence: ['适用规则'],
    escalation: 'product_safety',
    autoSuggestionBlocked: false,
    conflicts: []
  }
  const view = buildDraftView(data)
  assert.equal(view.analysisId, 'a-1')
  assert.equal(view.orderFactRows[0].value, '****0001')
  assert.equal(view.orderFactRows[4].value, '付款后 48 小时内')
  assert.equal(view.escalationLabel, '升级产品安全')
  assert.equal(view.escalationTagType, 'danger')
  assert.equal(view.triage.categoryLabel, '安全事件')
  assert.equal(view.triage.escalationText, '立即升级产品安全负责人')
  assert.equal(view.injection.flagged, true)
  assert.equal(view.hits[0].sourceText, 'product_t20.md §1.1')
  assert.equal(view.hits[0].versionText, 'v1')
  assert.equal(view.hits[0].usable, true)
  assert.equal(view.hits[0].sha256Short, 'abcdef123456')
  assert.equal(view.citations[0].supportLabel, '引用支持')
  assert.equal(view.citations[1].supportLabel, '引用不支持')
  assert.equal(view.citations[1].reasonsText, '来源不在本轮命中、结论超出原文')
  assert.equal(view.commitment.passed, false)
  assert.equal(view.commitment.violations[0].label, '确定期限承诺')
  assert.equal(view.draftModeLabel, '确定性草稿模板')
  assert.deepEqual(view.missingEvidence, ['适用规则'])
})

test('3C 分流视图与载荷', () => {
  assert.deepEqual(validateC3Form({ customerText: ' ' }), { customerText: '请输入客户文本' })
  assert.deepEqual(
    buildC3Payload({ customerText: ' 发热冒烟 ', model: 'K87', batch: 'B1', region: 'US', usageContext: '充电时' }),
    { customerText: '发热冒烟', model: 'K87', batch: 'B1', region: 'US', usageContext: '充电时' }
  )
  const safety = buildTriageView({
    category: 'safety',
    immediateEscalation: true,
    escalationTarget: 'product_safety',
    requiredInfo: ['型号'],
    notes: ['不拆机指导'],
    signals: ['发热'],
    maskedCustomerText: '电话 138****5678'
  })
  assert.equal(safety.categoryLabel, '安全事件')
  assert.equal(safety.tagType, 'danger')
  assert.equal(safety.escalationText, '立即升级产品安全负责人')
  const fault = buildTriageView({
    category: 'fault',
    immediateEscalation: false,
    escalationTarget: 'after_sales_specialist'
  })
  assert.equal(fault.categoryLabel, '故障')
  assert.equal(fault.escalationText, '交售后专业人员跟进')
  const other = buildTriageView({ category: 'other', escalationTarget: 'customer_service' })
  assert.equal(other.escalationText, '信息不足，需补充后分流')
})

test('知识检索校验、载荷与命中/冲突视图', () => {
  assert.deepEqual(validateKnowledgeSearchForm({ query: '  ' }), { query: '请输入检索语句' })
  assert.deepEqual(
    buildKnowledgeSearchPayload({
      query: ' 退款 ',
      region: 'US',
      category: 'general',
      asOf: '2027-01-01',
      limit: '5'
    }),
    { query: '退款', region: 'US', category: 'general', asOf: '2027-01-01', limit: 5 }
  )
  assert.deepEqual(buildKnowledgeSearchPayload({ query: '退款' }), { query: '退款' })

  const hits = buildKnowledgeHitRows([
    {
      ruleId: 'refund_timeline_v2',
      title: '退款到账时效（现行）',
      text: '正文',
      source: 'refund_policy.md',
      section: '3.2',
      score: '0.38',
      version: 'v2',
      status: 'published',
      role: 'agent',
      sha256: '0123456789abcdef',
      effectiveFrom: '2026-01-01',
      effectiveTo: null,
      applicability: { usable: true, status: 'usable', reasons: [] }
    },
    {
      ruleId: 'draft_rule',
      title: '草稿',
      status: null,
      version: 'v1',
      applicability: { usable: false, status: 'filtered', reasons: ['not_published'] }
    }
  ])
  assert.equal(hits[0].sourceText, 'refund_policy.md §3.2')
  assert.equal(hits[0].scoreText, '0.38')
  assert.equal(hits[0].versionText, 'v2')
  assert.equal(hits[0].statusLabel, '已发布')
  assert.equal(hits[0].effectiveText, '2026-01-01 ~ 长期')
  assert.equal(hits[0].applicabilityLabel, '可用')
  assert.equal(hits[1].statusLabel, '缺失')
  assert.equal(hits[1].applicabilityLabel, '不可用')
  assert.equal(hits[1].applicabilityTagType, 'danger')

  const conflicts = buildConflictRows([
    { topic: 'promo_stack', kind: 'region', ruleIds: ['promo_stack_us', 'promo_stack_eu'], message: '冲突' }
  ])
  assert.equal(conflicts[0].kindLabel, '地区冲突')
  assert.deepEqual(conflicts[0].ruleIds, ['promo_stack_us', 'promo_stack_eu'])
  assert.deepEqual(buildConflictRows(null), [])
})

test('引用行与售后四数字/RMA/知识库状态视图', () => {
  const citations = buildCitationRows([
    {
      source: 'return_policy.md',
      section: '2.1',
      quotedText: '原文',
      claim: '结论',
      supportStatus: 'supported',
      reasons: []
    }
  ])
  assert.equal(citations[0].sourceText, 'return_policy.md §2.1')
  assert.equal(citations[0].tagType, 'success')

  const numbers = buildAfterSalesRows([
    { name: 'return_requests', label: '退货申请数', value: 12, source: '客服工单系统', notRepresenting: '来自客户申请，不代表已退回件数' },
    { name: 'received_returns', label: '实收退货件数', value: null, source: '缺失', notRepresenting: '来自仓库收货，不代表全部可再次销售' }
  ])
  assert.equal(numbers[0].valueText, '12')
  assert.equal(numbers[1].valueText, '缺失')
  assert.equal(numbers[0].source, '客服工单系统')

  const rmaRows = buildRmaRows([
    {
      rmaId: 'RMA-2026-0001',
      orderNo: '****0001',
      returnNo: 'RET-2026-0001',
      stage: 'received',
      history: ['requested', 'authorized', 'received'],
      refundAction: 'refund_pending',
      restockAction: 'restock_pending',
      inspectionRecord: '',
      validation: { valid: true, issues: [], nextStage: 'inspected', refundRestockSeparate: true },
      order: { title: 'T20 蓝牙耳机', quantity: 1, shipmentStatus: 'delivered', refundStatus: 'processing' }
    },
    {
      rmaId: 'RMA-BAD',
      stage: 'inspected',
      history: ['requested', 'received'],
      validation: { valid: false, issues: ['stage_skipped'], nextStage: null, refundRestockSeparate: false }
    }
  ])
  assert.equal(rmaRows[0].stageLabel, '收货')
  assert.equal(rmaRows[0].historyText, '申请 → 授权 → 收货')
  assert.equal(rmaRows[0].nextStageLabel, '检验')
  assert.equal(rmaRows[0].validationText, '校验通过')
  assert.equal(rmaRows[0].validationTagType, 'success')
  assert.equal(rmaRows[0].separateLabel, '退款与库存回补分离')
  assert.ok(rmaRows[0].orderText.includes('T20 蓝牙耳机'))
  assert.equal(rmaRows[1].validationTagType, 'danger')
  assert.ok(rmaRows[1].validationText.includes('stage_skipped'))
  assert.equal(rmaRows[1].nextStageLabel, '已完成')
  assert.equal(rmaRows[1].separateLabel, '退款/回补未分离')

  const status = buildKnowledgeStatusView({
    mode: 'local_deterministic',
    indexModel: 'local_lexical_bigram_v1',
    sourceCount: 9,
    sliceCount: 27,
    usableSliceCount: 20,
    statusCounts: { published: 24, draft: 1, withdrawn: 1, missing: 1 },
    roleSlices: ['agent'],
    note: '本地确定性检索',
    asOf: '2027-01-01'
  })
  assert.equal(status.modeText, '本地确定性检索')
  assert.equal(status.sourceCount, 9)
  assert.equal(status.sliceCount, 27)
  assert.equal(status.roleSlicesText, 'agent')
  assert.ok(status.statusSummary.includes('已发布 24'))
  assert.ok(status.statusSummary.includes('缺失状态 1'))
})

test('分析历史查询、列表与详情格式化', () => {
  assert.deepEqual(buildCsAnalysisListQuery({ kind: ' draft ', page: '2', pageSize: 10 }), {
    kind: 'draft',
    page: 2,
    pageSize: 10
  })
  assert.deepEqual(buildCsAnalysisListQuery({}), {})
  const rows = buildCsAnalysisListRows([
    { analysisId: 'a1', kind: 'draft', createdBy: 'buyer', createdAt: '2027-01-01T00:00:00' },
    { analysisId: 'a2', kind: 'unknown_kind' }
  ])
  assert.equal(rows[0].kindLabel, CS_ANALYSIS_KIND_LABELS.draft)
  assert.equal(rows[1].kindLabel, 'unknown_kind')
  assert.equal(rows[1].createdBy, '—')

  const detail = formatCsAnalysisDetail({
    analysisId: 'a1',
    kind: 'draft',
    createdBy: 'buyer',
    createdAt: '2027-01-01T00:00:00',
    input: { orderNo: '****0001' },
    result: { escalation: 'none' }
  })
  assert.equal(detail.kindLabel, '客服草稿')
  assert.ok(detail.inputText.includes('****0001'))
  assert.ok(detail.resultText.includes('escalation'))
})


test('P1 演示案例常量完整', () => {
  assert.equal(CS_ROOT_CAUSE_DEMO_CASES.length, 2)
  assert.equal(CS_SIZING_DEMO_CASES.length, 2)
  assert.equal(CS_PRECHECK_DEMO_CASES.length, 2)
  assert.equal(CS_COMPLIANCE_STATUS_LABELS.provided, '已提供')
})

test('P1 退货根因：原因标签解析、表单校验、载荷与视图', () => {
  assert.deepEqual(parseReasonLabels('偏小,18\n破损,5'), {
    items: [
      { reason: '偏小', count: 18 },
      { reason: '破损', count: 5 }
    ],
    error: ''
  })
  assert.deepEqual(parseReasonLabels('偏小 18'), { items: [], error: '原因标签格式应为「原因,件数」：偏小 18' })
  assert.ok(parseReasonLabels('').error.includes('至少填写一条'))

  const form = {
    style: '基础圆领 T 恤',
    size: 'M',
    batch: 'B2026-01',
    site: 'US',
    returnedQty: '30',
    fulfilledQty: '200',
    reasonLabelsText: '偏小,18\n破损,5',
    reviewQuotesText: 'M 码明显偏小\n',
    inspectionRecordsText: '同批实测胸围比尺码表小 3cm'
  }
  assert.deepEqual(validateRootCauseForm(form), {})
  assert.ok(validateRootCauseForm({ ...form, style: '', reasonLabelsText: '' }).style)
  assert.ok(validateRootCauseForm({ ...form, reasonLabelsText: '' }).reasonLabelsText)
  const payload = buildRootCausePayload(form)
  assert.deepEqual(payload.reasonLabels, [
    { reason: '偏小', count: 18 },
    { reason: '破损', count: 5 }
  ])
  assert.deepEqual(payload.reviewQuotes, ['M 码明显偏小'])
  assert.equal(payload.returnedQty, 30)
  assert.equal(buildRootCausePayload({ ...form, fulfilledQty: '' }).fulfilledQty, null)

  const view = buildRootCauseView({
    analysisId: 'rc-1',
    split: { style: '基础圆领 T 恤', size: 'M', batch: 'B2026-01', site: 'US' },
    rate: { rate: '0.15', status: 'ok', confidence: 'normal', lowSample: false },
    dominantReason: '偏小',
    dominantCount: 18,
    dominantShare: '0.6',
    reasonRows: [
      { reason: '偏小', count: 18, share: '0.6' },
      { reason: '破损', count: 12, share: '0.4' }
    ],
    evidenceChain: [
      { reason: '偏小', evidence: ['M 码明显偏小'], checkDirections: ['核对尺码表版本与实测尺寸是否一致'] }
    ],
    cautions: ['不能从一个差评直接归因整个供应商质量'],
    finding: '偏小为主'
  })
  assert.equal(view.splitText, '基础圆领 T 恤 / M / B2026-01 / US')
  assert.equal(view.rate.rateText, '15.00%')
  assert.equal(view.dominantText, '偏小（18/30，60.00%）')
  assert.equal(view.reasonRows[1].shareText, '40.00%')
  assert.equal(view.evidenceChain[0].checkDirections.length, 1)
  assert.ok(view.cautions.length)
})

test('P1 服装尺码：校验、载荷与视图', () => {
  const form = {
    style: '基础圆领 T 恤',
    size: 'M',
    returnedQty: '30',
    fulfilledQty: '200',
    sizeChartVersion: 'v2',
    measuredVersion: 'v3',
    descriptionVersion: 'v2',
    buyerReason: '偏小',
    chartMeasureCm: '100',
    actualMeasureCm: '96'
  }
  assert.deepEqual(validateSizingForm(form), {})
  assert.ok(validateSizingForm({ ...form, buyerReason: '' }).buyerReason)
  assert.ok(validateSizingForm({ ...form, actualMeasureCm: 'abc' }).actualMeasureCm)
  const payload = buildSizingPayload(form)
  assert.equal(payload.chartMeasureCm, '100')
  assert.equal(payload.returnedQty, 30)
  assert.equal(buildSizingPayload({ ...form, fulfilledQty: '', chartMeasureCm: '' }).fulfilledQty, null)
  assert.equal('chartMeasureCm' in buildSizingPayload({ ...form, chartMeasureCm: '' }), false)

  const view = buildSizingView({
    analysisId: 'sc-1',
    rate: { rate: '0.15', status: 'ok', confidence: 'normal', lowSample: false },
    consistent: false,
    consistencyIssues: ['尺码表版本 v2 与实测版本 v3 不一致'],
    findings: ['不能把买家偏好直接判为质量缺陷'],
    evidenceCard: [{ label: '尺码表版本', value: 'v2', note: '' }],
    listingChangeRequired: true,
    listingNeedsOpsApproval: true,
    buyerPreferenceNote: '纺织取证卡只收集完成业务所需信息',
    draftText: '需提交运营审批后处理'
  })
  assert.equal(view.consistentLabel, '版本不一致')
  assert.equal(view.tagType, 'danger')
  assert.equal(view.listingChangeRequired, true)
  assert.equal(view.evidenceCard[0].label, '尺码表版本')
  assert.ok(view.draftText.includes('运营审批'))
})

test('P1 合规预审：校验、载荷与视图', () => {
  const form = {
    productName: 'K87 机械键盘',
    category: '3c',
    salesRegions: ['US', 'EU'],
    features: ['wireless', 'battery'],
    materials: [
      { key: 'fcc', name: 'FCC 认证证书', status: 'provided', source: '供应商', validUntil: '', note: '' }
    ],
    asOf: ''
  }
  assert.deepEqual(validatePrecheckForm(form), {})
  assert.ok(validatePrecheckForm({ ...form, productName: '' }).productName)
  assert.ok(validatePrecheckForm({ ...form, salesRegions: [] }).salesRegions)
  const payload = buildPrecheckPayload(form)
  assert.deepEqual(payload.materials, [
    { key: 'fcc', name: 'FCC 认证证书', status: 'provided', source: '供应商' }
  ])
  assert.equal('asOf' in payload, false)
  assert.deepEqual(
    buildPrecheckPayload({ ...form, materials: [{ key: '', name: 'x', status: 'missing', source: '' }] }).materials,
    []
  )

  const view = buildPrecheckView({
    analysisId: 'pc-1',
    conclusionStatus: 'insufficient',
    conclusion: '材料不足（缺失：CE 认证）',
    requirements: [
      {
        key: 'fcc',
        name: 'FCC 认证',
        region: 'US',
        reason: '美国市场无线/射频设备',
        ruleSource: 'compliance_policy.md',
        ruleSection: '6.2',
        ruleVersion: 'v1',
        ruleSha256: 'abcdef1234567890',
        status: 'provided',
        statusLabel: '已提供',
        evidenceSource: '供应商'
      },
      {
        key: 'ce',
        name: 'CE 认证',
        region: 'EU',
        reason: '欧盟市场电子电气产品',
        status: 'missing',
        evidenceSource: ''
      }
    ],
    missingItems: ['CE 认证'],
    expiredItems: [],
    inconsistentItems: [],
    notRequiredMaterials: [],
    confirmer: '合规负责人（planner）',
    dueDate: '2027-01-08',
    notes: ['不自行宣告认证通过'],
    salesRegions: ['US', 'EU'],
    asOf: '2027-01-01'
  })
  assert.equal(view.conclusionLabel, '材料不足（有效结果）')
  assert.equal(view.conclusionTagType, 'warning')
  assert.equal(view.requirements[0].statusLabel, '已提供')
  assert.equal(view.requirements[0].ruleSource, 'compliance_policy.md §6.2 v1')
  assert.equal(view.requirements[0].ruleShaShort, 'abcdef123456')
  assert.equal(view.requirements[1].statusLabel, '缺失')
  assert.equal(view.requirements[1].tagType, 'danger')
  assert.equal(view.requirements[1].ruleSource, '规则元数据不可用')
  assert.equal(view.salesRegionsText, 'US、EU')
  assert.equal(view.confirmer, '合规负责人（planner）')
  assert.ok(view.notes.length)
})


test('P2 草稿语言、隐私与规则版本视图', () => {
  assert.deepEqual(CS_TEST_LANGUAGE_OPTIONS.map((item) => item.value), ['zh', 'en'])
  const payload = buildDraftPayload({
    orderNo: 'ORD-2026-0001',
    customerExpression: 'T20 耳机能戴着游泳吗？',
    language: 'en'
  })
  assert.equal(payload.language, 'en')
  assert.equal('language' in buildDraftPayload({ orderNo: 'x', customerExpression: 'y' }), false)

  const view = buildDraftView({
    language: 'en',
    privacy: {
      passed: true,
      credentialsOffered: true,
      sensitiveItems: ['验证码'],
      note: '请勿向客服提供验证码',
      violations: []
    },
    ruleVersions: [
      { ruleId: 't20_waterproof', version: 'v1', source: 'product_t20.md', section: '1.1', sha256: 'abcdef1234567890' }
    ],
    orderFacts: {},
    c3Triage: {},
    injection: {},
    commitment: {},
    draft: { text: 'Hello', mode: 'deterministic' }
  })
  assert.equal(view.language, 'en')
  assert.equal(view.privacy.credentialsOffered, true)
  assert.equal(view.privacy.passed, true)
  assert.equal(view.privacy.label, '隐私与权限边界通过')
  assert.equal(view.privacy.sensitiveItems[0], '验证码')
  assert.equal(view.ruleVersions[0].versionText, 'v1')
  assert.equal(view.ruleVersions[0].sourceText, 'product_t20.md §1.1')
  assert.equal(view.ruleVersions[0].sha256Short, 'abcdef123456')
})

test('P2 测试台：模式表单、载荷、题库与运行视图', () => {
  assert.deepEqual(CS_MODEL_MODE_OPTIONS.map((item) => item.value), ['lora', 'base'])
  assert.deepEqual(validateModelTestRunForm({ modelMode: '' }), { modelMode: '请选择模型模式' })
  assert.deepEqual(validateModelTestRunForm({ modelMode: 'lora' }), {})
  assert.deepEqual(buildModelTestRunPayload({ modelMode: 'lora', caseIds: ['PRODUCT_001'] }), {
    modelMode: 'lora',
    caseIds: ['PRODUCT_001']
  })
  assert.deepEqual(buildModelTestRunPayload({ modelMode: 'base', caseIds: [] }), { modelMode: 'base' })

  const cases = buildModelTestCasesRows([
    {
      caseId: 'PRODUCT_001',
      category: '商品咨询',
      subcategory: '商品参数咨询',
      question: '上下文\n用户问题：能连两台电脑吗',
      referenceAnswer: '参考回答',
      evaluationPoints: ['能否准确回答', '是否补充说明']
    }
  ])
  assert.equal(cases[0].caseId, 'PRODUCT_001')
  assert.equal(cases[0].evaluationText, '能否准确回答；是否补充说明')

  const run = buildModelTestRunView({
    runId: 'run-1',
    modelMode: 'lora',
    createdBy: 'buyer',
    summary: { caseCount: 2, scoredCases: 1, totalScore: 1, maxScore: 2, passedCases: 1 },
    items: [
      {
        caseId: 'PRODUCT_001',
        subcategory: '商品参数咨询',
        question: 'q',
        answer: 'a',
        referenceAnswer: 'r',
        evaluationPoints: ['p1'],
        score: 1,
        notes: '准确'
      },
      { caseId: 'PRODUCT_002', answer: 'b', score: 0, notes: '' }
    ]
  })
  assert.equal(run.modelModeLabel, 'LoRA 微调')
  assert.ok(run.summary.summaryText.includes('已评分 1/2 题'))
  assert.equal(run.items[0].score, '1')
  assert.equal(run.items[1].score, '0')

  assert.equal(validateScoreItem('0'), '')
  assert.equal(validateScoreItem('1'), '')
  assert.equal(validateScoreItem(''), '')
  assert.ok(validateScoreItem('2'))
  assert.ok(validateScoreItem('0.5'))

  const scorePayload = buildModelTestScorePayload(run.items)
  assert.deepEqual(scorePayload.errors, [])
  assert.deepEqual(scorePayload.entries, [
    { caseId: 'PRODUCT_001', score: 1, notes: '准确' },
    { caseId: 'PRODUCT_002', score: 0, notes: '' }
  ])
  assert.deepEqual(buildModelTestScorePayload([{ caseId: 'X', score: '', notes: '' }]).entries, [])
  assert.ok(buildModelTestScorePayload([{ caseId: 'X', score: '3', notes: '' }]).errors.length)

  const rows = buildModelTestRunsRows([
    {
      runId: 'run-1',
      modelMode: 'base',
      createdBy: 'planner',
      createdAt: '2027-01-01T00:00:00',
      summary: { totalScore: 1, maxScore: 2, scoredCases: 2, caseCount: 2 }
    }
  ])
  assert.equal(rows[0].modelModeLabel, '基座（base）')
  assert.ok(rows[0].summaryText.includes('1/2 分'))
})

test('P2 效果度量视图', () => {
  const view = buildEffectMetricsView({
    totalSnapshots: 4,
    draftCount: 3,
    citationChecks: 2,
    citationSupported: 1,
    citationPassRate: '0.5',
    escalationCounts: { none: 1, manual_review: 1, product_safety: 1 },
    manualReviewRate: '0.3333',
    overclaimInterceptedCount: 2,
    privacyViolationCount: 0,
    sensitiveLeakCount: 0,
    draftByMode: { deterministic: 2, llm: 1 },
    manualEditRate: null,
    notes: ['人工修改比例与处理时长需人工反馈记录']
  })
  const byLabel = Object.fromEntries(view.cards.map((item) => [item.label, item.value]))
  assert.equal(byLabel['快照总数'], 4)
  assert.equal(byLabel['引用通过率'], '50.00%')
  assert.equal(byLabel['转人工率'], '33.33%')
  assert.equal(byLabel['越权承诺拦截'], 2)
  assert.equal(byLabel['人工修改比例'], '未采集')
  assert.equal(view.escalationRows[2].value, 1)
  assert.equal(view.modeRows[1].value, 1)
  assert.ok(view.citationDetail.includes('1/2'))
  assert.ok(view.notes.length)
  const empty = buildEffectMetricsView({})
  assert.equal(empty.cards.find((item) => item.label === '引用通过率').value, '—（无样本）')
})
