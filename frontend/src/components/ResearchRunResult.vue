<template>
  <div class="research-result">
    <!-- 运行摘要：状态、停止原因、提问内容、提示信息与元信息 -->
    <el-card shadow="never" class="detail-card">
      <template #header>
        <div class="card-header">
          <strong>运行摘要</strong>
          <span class="status-tags">
            <el-tag :type="summary.statusTagType" effect="light" disable-transitions>
              {{ summary.statusLabel }}
            </el-tag>
            <el-tag
              v-if="summary.cached"
              type="warning"
              effect="light"
              disable-transitions
            >
              缓存命中
            </el-tag>
            <el-tag
              v-if="summary.stopReason"
              :type="summary.stopReasonTagType"
              effect="light"
              disable-transitions
            >
              停止原因：{{ summary.stopReasonLabel }}
            </el-tag>
          </span>
        </div>
      </template>

      <p v-if="summary.query !== '—'" class="run-query">{{ summary.query }}</p>
      <p v-if="summary.cached" class="cache-note">
        本次结果命中运行级缓存（有效期内复用），未重复调用外部数据源与 LLM。
      </p>

      <el-alert
        v-if="stoppedAlert"
        :type="stoppedAlert.type"
        :title="stoppedAlert.title"
        :description="runMessage"
        show-icon
        :closable="false"
        class="summary-alert"
      />
      <p v-else-if="runMessage" class="run-message">{{ runMessage }}</p>

      <div class="meta-grid">
        <div v-for="item in metaItems" :key="item.key" class="meta-item">
          <span class="meta-label">{{ item.label }}</span>
          <strong class="meta-value">{{ item.value }}</strong>
        </div>
      </div>
    </el-card>

    <!-- 意图识别结果与附加参数 -->
    <el-card v-if="hasIntentResult" shadow="never" class="detail-card">
      <template #header>
        <strong>意图识别结果</strong>
      </template>
      <div class="meta-grid">
        <div class="meta-item">
          <span class="meta-label">识别意图</span>
          <strong class="meta-value">{{ summary.intentLabel }}</strong>
        </div>
        <div class="meta-item">
          <span class="meta-label">识别关键词</span>
          <strong class="meta-value">{{ intentView.keyword }}</strong>
        </div>
        <div class="meta-item">
          <span class="meta-label">目标站点</span>
          <strong class="meta-value">{{ summary.marketplaceLabel }}</strong>
        </div>
      </div>
      <div v-if="intentParams.length" class="param-block">
        <span class="meta-label">附加参数</span>
        <div class="param-grid">
          <div v-for="item in intentParams" :key="item.key" class="param-item">
            <span class="param-label">{{ item.label }}</span>
            <strong class="param-value">{{ item.value }}</strong>
          </div>
        </div>
      </div>
      <p v-else class="muted param-empty">无附加参数</p>
    </el-card>

    <!-- 步骤进度：状态、来源、置信度、降级标识、关键指标与图表 -->
    <el-card shadow="never" class="detail-card">
      <template #header>
        <div class="card-header">
          <strong>步骤进度</strong>
          <span class="muted">
            已完成 {{ progress.completed }} / {{ progress.total }}，失败 {{ progress.failed }}，跳过
            {{ progress.skipped }}
          </span>
        </div>
      </template>

      <el-alert
        v-if="progress.total === 0"
        title="本次执行路径未产生步骤明细（如通用问答）"
        type="info"
        :closable="false"
        show-icon
      />
      <template v-else>
        <el-progress
          :percentage="progress.percent"
          :stroke-width="10"
          class="step-progress"
          aria-label="步骤完成占比"
        />
        <el-alert
          v-if="degradedText"
          type="warning"
          show-icon
          :closable="false"
          class="degraded-alert"
          :title="`以下步骤存在降级来源或低置信度：${degradedText}`"
          description="兜底/混合来源表示部分或全部外部数据不可用，结论可信度已降低，请结合步骤说明审慎参考。"
        />

        <div class="step-list">
          <div
            v-for="step in stepViews"
            :key="`${step.index}-${step.step}`"
            class="step-card"
            :class="{ 'is-degraded': step.isDegraded }"
          >
            <div class="step-head">
              <span class="step-index">{{ step.index }}</span>
              <strong class="step-name">{{ step.label }}</strong>
              <el-tag
                :type="step.statusTagType"
                effect="light"
                size="small"
                disable-transitions
              >
                {{ step.statusLabel }}
              </el-tag>
              <el-tag
                v-if="step.source && step.source !== 'none'"
                :type="step.sourceTagType"
                effect="light"
                size="small"
                disable-transitions
              >
                {{ step.sourceLabel }}
              </el-tag>
              <el-tag
                v-if="step.confidence"
                :type="step.confidenceTagType"
                effect="light"
                size="small"
                disable-transitions
              >
                {{ step.confidenceLabel }}
              </el-tag>
              <el-tag
                v-if="step.isDegraded"
                type="warning"
                effect="plain"
                size="small"
                disable-transitions
              >
                降级
              </el-tag>
              <span class="step-calls">LLM 调用 {{ step.llmCalls }} 次</span>
            </div>

            <p v-if="step.sourceName" class="step-source">
              数据来源：{{ step.sourceName }}
              <span v-if="step.fetchedAt"> · 获取时间 {{ step.fetchedAt }}</span>
            </p>
            <p v-if="step.message" class="step-message">{{ step.message }}</p>

            <div v-if="step.items.length" class="metric-grid">
              <div v-for="item in step.items" :key="item.key" class="metric-item">
                <span class="metric-label">{{ item.label }}</span>
                <el-tag
                  v-if="item.tagType"
                  :type="item.tagType"
                  effect="light"
                  size="small"
                  disable-transitions
                >
                  {{ item.value }}
                </el-tag>
                <strong v-else class="metric-value">{{ item.value }}</strong>
              </div>
            </div>

            <!-- 趋势步骤：折线图 -->
            <div v-if="step.step === 'trend' && trendOption" class="chart-block">
              <ResearchChart :option="trendOption" label="趋势折线图" height="300px" />
            </div>

            <!-- 趋势步骤：峰值月份明细、证据区间与公式 -->
            <template v-if="step.step === 'trend'">
              <el-table
                v-if="trendPeakRows.length"
                :data="trendPeakRows"
                size="small"
                class="p1-table"
              >
                <el-table-column prop="rank" label="排名" min-width="70" align="right" />
                <el-table-column prop="month" label="峰值月份" min-width="110" />
                <el-table-column
                  prop="value"
                  label="月度热度值"
                  min-width="110"
                  align="right"
                />
              </el-table>
              <div v-if="trendEvidence" class="trend-evidence">
                <template v-if="trendEvidence.hasEvidence">
                  <div class="evidence-item">
                    <span class="evidence-label">前半段</span>
                    <strong class="evidence-period">{{ trendEvidence.earlierPeriod }}</strong>
                    <span class="evidence-avg">均值 {{ trendEvidence.earlierAvg }}</span>
                  </div>
                  <div class="evidence-item">
                    <span class="evidence-label">后半段</span>
                    <strong class="evidence-period">{{ trendEvidence.recentPeriod }}</strong>
                    <span class="evidence-avg">均值 {{ trendEvidence.recentAvg }}</span>
                  </div>
                </template>
                <p v-if="trendEvidence.formula" class="trend-formula">
                  公式：{{ trendEvidence.formula }}
                </p>
              </div>
            </template>

            <!-- 竞品步骤：价格条形图与竞品明细表 -->
            <template v-if="step.step === 'competitor'">
              <div v-if="competitorPriceOption" class="chart-block">
                <ResearchChart
                  :option="competitorPriceOption"
                  label="竞品价格条形图"
                  height="300px"
                />
              </div>
              <el-table
                v-if="competitorRows.length"
                :data="competitorRows"
                row-key="asin"
                stripe
                size="small"
                class="competitor-table"
              >
                <el-table-column prop="asin" label="ASIN" min-width="100" show-overflow-tooltip />
                <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
                <el-table-column prop="price" label="价格" min-width="80" align="right" />
                <el-table-column prop="rating" label="评分" min-width="70" align="right" />
                <el-table-column prop="reviewCount" label="评论数" min-width="90" align="right" />
                <el-table-column prop="bsr" label="BSR" min-width="80" align="right" />
                <el-table-column prop="estimatedSales" label="预估月销" min-width="90" align="right" />
                <el-table-column prop="estimatedSalesBasis" label="估算依据" min-width="110" />
                <el-table-column prop="brand" label="品牌" min-width="100" show-overflow-tooltip />
                <el-table-column prop="listingQualityScore" label="Listing 分" min-width="100" align="right" />
                <el-table-column label="详情状态" min-width="110">
                  <template #default="{ row }">
                    <el-tag
                      :type="row.detailTagType"
                      effect="light"
                      size="small"
                      disable-transitions
                    >
                      {{ row.detailLabel }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="数据来源" min-width="100">
                  <template #default="{ row }">
                    <el-tag
                      :type="row.sourceTagType"
                      effect="light"
                      size="small"
                      disable-transitions
                    >
                      {{ row.sourceLabel }}
                    </el-tag>
                  </template>
                </el-table-column>
              </el-table>
            </template>

            <!-- 类目穿透步骤：类目树明细表 -->
            <el-table
              v-if="step.step === 'category' && categoryRows.length"
              :data="categoryRows"
              row-key="key"
              default-expand-all
              stripe
              size="small"
              class="p1-table"
            >
              <el-table-column prop="name" label="类目名称" min-width="200" show-overflow-tooltip />
              <el-table-column prop="level" label="层级" min-width="70" align="right" />
              <el-table-column prop="bsrBenchmark" label="BSR 基准线" min-width="110" align="right" />
              <el-table-column
                prop="marketSizeEstimate"
                label="类目规模估计"
                min-width="150"
                show-overflow-tooltip
              />
              <el-table-column prop="nodeId" label="节点 ID" min-width="120" show-overflow-tooltip />
            </el-table>

            <!-- 评论分析步骤：情感占比环形图、评分分布、情感占比与要点/改进建议 -->
            <template v-if="step.step === 'review'">
              <div v-if="reviewSentimentOption" class="chart-block">
                <ResearchChart
                  :option="reviewSentimentOption"
                  label="评论情感占比环形图"
                  height="260px"
                />
              </div>
              <div v-if="reviewRatingRows.length || reviewSentimentRows.length" class="review-tables">
                <el-table
                  v-if="reviewRatingRows.length"
                  :data="reviewRatingRows"
                  size="small"
                  class="p1-table"
                >
                  <el-table-column prop="star" label="星级" min-width="80" />
                  <el-table-column prop="count" label="评论数" min-width="80" align="right" />
                </el-table>
                <el-table
                  v-if="reviewSentimentRows.length"
                  :data="reviewSentimentRows"
                  size="small"
                  class="p1-table"
                >
                  <el-table-column prop="label" label="情感倾向" min-width="80" />
                  <el-table-column prop="percent" label="占比" min-width="80" align="right" />
                </el-table>
              </div>
              <div v-if="reviewPointGroups.length" class="review-points">
                <div v-for="group in reviewPointGroups" :key="group.key" class="point-group">
                  <span class="point-title">{{ group.label }}</span>
                  <ul class="point-list">
                    <li v-for="(item, index) in group.items" :key="`${group.key}-${index}`">
                      {{ item }}
                    </li>
                  </ul>
                </div>
              </div>
            </template>

            <!-- 关键词研究步骤：关键词明细表 -->
            <el-table
              v-if="step.step === 'keyword' && keywordRows.length"
              :data="keywordRows"
              size="small"
              class="p1-table"
            >
              <el-table-column prop="keyword" label="关键词" min-width="200" show-overflow-tooltip />
              <el-table-column prop="searchVolume" label="月搜索量" min-width="130" align="right" />
              <el-table-column label="竞争度" min-width="100">
                <template #default="{ row }">
                  <el-tag
                    :type="row.competitionTagType"
                    effect="light"
                    size="small"
                    disable-transitions
                  >
                    {{ row.competitionLabel }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column
                prop="suggestedCpc"
                label="建议 CPC（估计）"
                min-width="130"
                align="right"
              />
              <el-table-column label="关键词类型" min-width="100">
                <template #default="{ row }">
                  <el-tag
                    :type="row.keywordTypeTagType"
                    effect="light"
                    size="small"
                    disable-transitions
                  >
                    {{ row.keywordTypeLabel }}
                  </el-tag>
                </template>
              </el-table-column>
            </el-table>

            <!-- 供应商寻源步骤：供应商明细表 -->
            <el-table
              v-if="step.step === 'supplier' && supplierRows.length"
              :data="supplierRows"
              size="small"
              class="p1-table"
            >
              <el-table-column prop="name" label="供应商" min-width="180" show-overflow-tooltip />
              <el-table-column prop="platformLabel" label="平台" min-width="80" />
              <el-table-column prop="price" label="报价" min-width="100" align="right" />
              <el-table-column
                prop="minOrderQuantity"
                label="MOQ"
                min-width="80"
                align="right"
              />
              <el-table-column prop="shopRating" label="店铺评分" min-width="90" align="right" />
              <el-table-column prop="revenue" label="营收" min-width="100" show-overflow-tooltip />
              <el-table-column
                prop="contact"
                label="联系方式"
                min-width="130"
                show-overflow-tooltip
              />
              <el-table-column label="链接" min-width="160" show-overflow-tooltip>
                <template #default="{ row }">
                  <el-link
                    v-if="row.hasUrl"
                    :href="row.url"
                    target="_blank"
                    rel="noopener noreferrer"
                    type="primary"
                  >
                    {{ row.url }}
                  </el-link>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
            </el-table>

            <!-- 综合评分步骤：供应链分档说明、雷达图与维度明细表 -->
            <p v-if="step.step === 'score'" class="tier-note">{{ supplyChainTierNote }}</p>
            <div v-if="step.step === 'score' && scoreData" class="score-layout">
              <div v-if="scoreOption" class="chart-block score-chart">
                <ResearchChart :option="scoreOption" label="综合评分雷达图" height="300px" />
              </div>
              <el-table :data="scoreRows" size="small" class="score-table">
                <el-table-column prop="label" label="维度" min-width="100" />
                <el-table-column prop="score" label="得分" min-width="80" align="right" />
                <el-table-column prop="weight" label="权重" min-width="80" align="right" />
                <el-table-column label="数据状态" min-width="100">
                  <template #default="{ row }">
                    <el-tag
                      v-if="row.missing"
                      type="warning"
                      effect="light"
                      size="small"
                      disable-transitions
                    >
                      缺失数据
                    </el-tag>
                    <span v-else class="muted">完整</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </div>
        </div>
      </template>
    </el-card>

    <!-- 海外补充数据（OKData：Walmart / eBay / TikTok Shop） -->
    <el-card v-if="overseasBlocks.length" shadow="never" class="detail-card overseas-card">
      <template #header>
        <strong>海外补充数据</strong>
        <span class="muted">来源：OKData（Walmart / eBay / TikTok Shop）</span>
      </template>
      <div v-for="block in overseasBlocks" :key="block.key" class="overseas-block">
        <div class="overseas-head">
          <strong>{{ block.label }}</strong>
          <el-tag :type="block.sourceTagType" effect="light" size="small" disable-transitions>
            {{ block.sourceLabel }}
          </el-tag>
          <span v-if="block.sourceName" class="muted">{{ block.sourceName }}</span>
          <span v-if="block.fetchedAt" class="muted">· 获取时间 {{ block.fetchedAt }}</span>
        </div>
        <p v-if="block.message" class="step-message">{{ block.message }}</p>
        <el-table v-if="block.items.length" :data="block.items" size="small" class="p1-table">
          <el-table-column prop="title" label="商品" min-width="200" show-overflow-tooltip />
          <el-table-column prop="price" label="价格" min-width="100" align="right" />
          <el-table-column prop="rating" label="评分" min-width="80" align="right" />
          <el-table-column prop="reviews" label="评价数" min-width="90" align="right" />
          <el-table-column prop="sold" label="销量" min-width="90" align="right" />
          <el-table-column prop="shop" label="店铺" min-width="120" show-overflow-tooltip />
          <el-table-column label="链接" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <el-link
                v-if="row.hasUrl"
                :href="row.url"
                target="_blank"
                rel="noopener noreferrer"
                type="primary"
              >
                {{ row.url }}
              </el-link>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="该数据源暂无可用数据" :image-size="48" />
      </div>
    </el-card>

    <!-- 报告 / 问答回答：保留换行的文本展示 -->
    <el-card shadow="never" class="detail-card">
      <template #header>
        <strong>{{ resultText.label }}</strong>
      </template>
      <!-- eslint-disable vue/no-v-html -->
      <div
        v-if="resultText.hasContent"
        class="markdown-report"
        v-html="reportHtml"
      ></div>
      <!-- eslint-enable vue/no-v-html -->
      <el-empty v-else :description="resultText.emptyText" :image-size="64" />
    </el-card>
  </div>
</template>

<script setup>
/**
 * 选品调研结果展示组件：输入运行详情（list/detail 接口返回结构），
 * 统一展示运行摘要、意图识别与附加参数、步骤进度（状态/来源/置信度/降级标识）、
 * 各步骤关键指标与趋势/竞品价格/评分雷达图表，以及报告或问答回答文本。
 * 发起页与独立结果详情页复用本组件，所有展示逻辑来自 utils/productResearch.js 纯函数。
 */
import { computed } from 'vue'
import ResearchChart from '@/components/ResearchChart.vue'
import { formatText } from '@/utils/format'
import {
  SUPPLY_CHAIN_TIER_NOTE,
  buildCategoryRows,
  buildCompetitorPriceOption,
  buildCompetitorRows,
  buildKeywordRows,
  buildOverseasBlocks,
  buildResearchIntentParamRows,
  buildResearchResultText,
  buildResearchRunMetaItems,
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
  findStepData,
  renderMarkdownToHtml
} from '@/utils/productResearch'

const props = defineProps({
  /** 运行详情对象（包含 runId、status、steps、report/answer、intentResult 等字段）。 */
  run: {
    type: Object,
    default: null
  }
})

const summary = computed(() => buildResearchRunSummary(props.run))
const metaItems = computed(() => buildResearchRunMetaItems(props.run))
const runMessage = computed(() => formatText(props.run?.message, ''))

// 运行已停止或失败时展示醒目的原因提示
const stoppedAlert = computed(() => {
  const status = summary.value.status
  if (status !== 'stopped' && status !== 'failed') return null
  return {
    type: status === 'failed' ? 'error' : 'warning',
    title:
      status === 'stopped'
        ? `运行已停止：${summary.value.stopReasonLabel}`
        : '运行失败，请查看下方步骤说明与报告'
  }
})

// 意图识别结果：仅当后端返回 intentResult 对象时展示
const hasIntentResult = computed(() => {
  const raw = props.run?.intentResult
  return Boolean(raw && typeof raw === 'object' && !Array.isArray(raw))
})
const intentView = computed(() => {
  const raw = props.run?.intentResult
  const source = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
  return {
    keyword: formatText(source.keyword)
  }
})
const intentParams = computed(() =>
  buildResearchIntentParamRows(props.run?.intentResult?.additionalParams)
)

const progress = computed(() => buildStepProgress(props.run?.steps))

// 预先提取每个步骤的关键指标，避免模板中重复计算
const stepViews = computed(() =>
  progress.value.rows.map((row) => ({
    ...row,
    items: buildStepDataItems(row)
  }))
)

// 存在兜底/混合来源或低置信度的已完成步骤，顶部集中提示
const degradedText = computed(() =>
  progress.value.rows
    .filter((row) => row.isDegraded && row.status === 'completed')
    .map((row) => {
      const extras = []
      if (row.isFallback) extras.push(row.sourceLabel)
      if (row.isMixed) extras.push(row.sourceLabel)
      if (row.confidence === 'low') extras.push(row.confidenceLabel)
      return `${row.label}（${extras.join(' · ')}）`
    })
    .join('；')
)

const trendData = computed(() => findStepData(props.run?.steps, 'trend'))
const trendOption = computed(() => buildTrendChartOption(trendData.value))
const trendPeakRows = computed(() => buildTrendPeakRows(trendData.value))
const trendEvidence = computed(() => buildTrendEvidence(trendData.value))
const competitorData = computed(() => findStepData(props.run?.steps, 'competitor'))
const competitorRows = computed(() => buildCompetitorRows(competitorData.value))
const competitorPriceOption = computed(() =>
  buildCompetitorPriceOption(competitorData.value)
)
const scoreData = computed(() => findStepData(props.run?.steps, 'score'))
const scoreOption = computed(() => buildScoreChartOption(scoreData.value))
const scoreRows = computed(() => buildScoreRows(scoreData.value))
const supplyChainTierNote = SUPPLY_CHAIN_TIER_NOTE

// P1 四步：类目树、评论汇总与要点、关键词明细、供应商明细
const categoryData = computed(() => findStepData(props.run?.steps, 'category'))
const categoryRows = computed(() => buildCategoryRows(categoryData.value))
const reviewData = computed(() => findStepData(props.run?.steps, 'review'))
const reviewRatingRows = computed(() => buildReviewRatingRows(reviewData.value))
const reviewSentimentRows = computed(() => buildReviewSentimentRows(reviewData.value))
const reviewSentimentOption = computed(() =>
  buildReviewSentimentChartOption(reviewData.value)
)
const reviewPoints = computed(() => buildReviewPoints(reviewData.value))
const reviewPointGroups = computed(() =>
  [
    { key: 'praise', label: '好评要点', items: reviewPoints.value.praise },
    { key: 'pain', label: '差评要点', items: reviewPoints.value.pain },
    { key: 'suggestions', label: '改进建议', items: reviewPoints.value.suggestions }
  ].filter((group) => group.items.length > 0)
)
const keywordData = computed(() => findStepData(props.run?.steps, 'keyword'))
const keywordRows = computed(() => buildKeywordRows(keywordData.value))
const supplierData = computed(() => findStepData(props.run?.steps, 'supplier'))
const supplierRows = computed(() => buildSupplierRows(supplierData.value))
const marketOverviewData = computed(() => findStepData(props.run?.steps, 'market_overview'))
const overseasBlocks = computed(() => buildOverseasBlocks(marketOverviewData.value))

const resultText = computed(() => buildResearchResultText(props.run))
const reportHtml = computed(() =>
  resultText.value.hasContent ? renderMarkdownToHtml(resultText.value.content) : ''
)
</script>

<style scoped>
.research-result {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.detail-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.status-tags {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 8px;
}
.run-query {
  margin: 0 0 12px;
  color: #1f2d3d;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
.summary-alert {
  margin-bottom: 14px;
}
.cache-note {
  margin: 0 0 12px;
  padding: 8px 12px;
  border-radius: 8px;
  background: #fff8e6;
  color: #8a5a00;
  font-size: 12px;
  line-height: 1.6;
}
.run-message {
  margin: 0 0 14px;
  padding: 10px 14px;
  border-radius: 10px;
  background: #f5f8ff;
  color: #2b4a7a;
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 12px;
}
.meta-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-width: 0;
  padding: 12px 14px;
  border: 1px solid #eceff4;
  border-radius: 10px;
  background: #fafbfc;
}
.meta-label {
  color: #697483;
  font-size: 12px;
}
.meta-value {
  color: #24292f;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.muted {
  color: #8a94a6;
  font-size: 12px;
}
.param-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}
.param-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 10px;
}
.param-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid #eceff4;
  border-radius: 8px;
  background: #fafbfc;
}
.param-label {
  color: #697483;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.param-value {
  color: #24292f;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.param-empty {
  margin: 12px 0 0;
}
.step-progress {
  margin-bottom: 14px;
}
.degraded-alert {
  margin-bottom: 14px;
}
.step-source {
  margin: 6px 0 0;
  color: #4b5563;
  font-size: 12px;
}
.overseas-block {
  margin-bottom: 16px;
}
.overseas-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.step-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.step-card {
  padding: 14px 16px;
  border: 1px solid #e6e8eb;
  border-radius: 12px;
  background: #ffffff;
}
.step-card.is-degraded {
  border-color: #f3d19e;
  background: #fffaf2;
}
.step-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.step-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #eef3ff;
  color: #1f5bd8;
  font-size: 12px;
  font-weight: 700;
}
.step-name {
  color: #1f2d3d;
  font-size: 15px;
}
.step-calls {
  margin-left: auto;
  color: #8a94a6;
  font-size: 12px;
}
.step-message {
  margin: 10px 0 0;
  color: #4b5563;
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
  margin-top: 12px;
}
.metric-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid #eceff4;
  border-radius: 8px;
  background: #fafbfc;
}
.metric-label {
  color: #697483;
  font-size: 12px;
}
.metric-value {
  color: #1f2d3d;
  font-size: 15px;
  overflow-wrap: anywhere;
}
.chart-block {
  margin-top: 14px;
  padding: 8px 4px 0;
  border-top: 1px dashed #eceff4;
}
.competitor-table {
  margin-top: 12px;
}
.p1-table {
  margin-top: 12px;
}
.trend-evidence {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px 24px;
  margin-top: 12px;
  padding: 10px 14px;
  border: 1px solid #eceff4;
  border-radius: 8px;
  background: #fafbfc;
}
.evidence-item {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  color: #4b5563;
  font-size: 13px;
}
.evidence-label {
  color: #697483;
  font-size: 12px;
}
.evidence-period {
  color: #1f2d3d;
  font-weight: 600;
}
.trend-formula {
  flex-basis: 100%;
  margin: 0;
  color: #697483;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.review-tables {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.review-points {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.point-group {
  padding: 10px 14px;
  border: 1px solid #eceff4;
  border-radius: 8px;
  background: #fafbfc;
}
.point-title {
  color: #697483;
  font-size: 12px;
}
.point-list {
  margin: 6px 0 0;
  padding-left: 18px;
  color: #24292f;
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.tier-note {
  margin: 12px 0 0;
  color: #697483;
  font-size: 12px;
}
.score-layout {
  display: grid;
  grid-template-columns: minmax(0, 6fr) minmax(0, 5fr);
  gap: 14px;
  align-items: start;
}
.score-chart {
  min-width: 0;
}
.score-table {
  margin-top: 14px;
}
.result-text {
  margin: 0;
  color: #24292f;
  font-family: inherit;
  font-size: 14px;
  line-height: 1.85;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.markdown-report {
  color: #24292f;
  font-size: 14px;
  line-height: 1.8;
  overflow-wrap: anywhere;
}
.markdown-report :deep(h1),
.markdown-report :deep(h2),
.markdown-report :deep(h3),
.markdown-report :deep(h4) {
  margin: 18px 0 8px;
  color: #1f2430;
  font-weight: 600;
  line-height: 1.4;
}
.markdown-report :deep(h1) {
  font-size: 20px;
}
.markdown-report :deep(h2) {
  font-size: 17px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
.markdown-report :deep(h3) {
  font-size: 15px;
}
.markdown-report :deep(p) {
  margin: 8px 0;
}
.markdown-report :deep(ul),
.markdown-report :deep(ol) {
  margin: 8px 0;
  padding-left: 22px;
}
.markdown-report :deep(blockquote) {
  margin: 10px 0;
  padding: 8px 12px;
  border-left: 3px solid #409eff;
  background: #ecf5ff;
  color: #4b5563;
}
.markdown-report :deep(code) {
  padding: 1px 4px;
  border-radius: 4px;
  background: #f2f3f5;
  font-size: 12px;
}
.markdown-report :deep(.md-table-wrap) {
  width: 100%;
  overflow-x: auto;
  margin: 10px 0;
}
.markdown-report :deep(table) {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.markdown-report :deep(th),
.markdown-report :deep(td) {
  border: 1px solid #e5e7eb;
  padding: 6px 8px;
  text-align: left;
  vertical-align: top;
}
.markdown-report :deep(th) {
  background: #f5f7fa;
  font-weight: 600;
  white-space: nowrap;
}
.markdown-report :deep(hr) {
  border: none;
  border-top: 1px solid #e5e7eb;
  margin: 14px 0;
}
@media (max-width: 1100px) {
  .score-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
