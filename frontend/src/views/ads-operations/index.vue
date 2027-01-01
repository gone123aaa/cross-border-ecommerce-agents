<template>
  <div class="ads-page">
    <header class="page-header">
      <div>
        <h2>广告与经营</h2>
        <p>广告经营总览、活动分析与异常诊断；只读分析，不执行任何真实广告修改。</p>
      </div>
      <el-button
        :type="demoMode ? 'warning' : 'default'"
        plain
        @click="toggleDemoMode"
      >
        {{
          demoMode
            ? '当前：演示模拟数据（点击切回真实 ERP）'
            : '当前：真实 ERP（点击切换演示模拟数据）'
        }}
      </el-button>
    </header>

    <el-tabs v-model="activeTab" class="module-tabs">
      <el-tab-pane label="广告经营总览" name="overview">
        <div class="tab-body">
          <el-card shadow="never" class="overview-card">
            <template #header>
              <div class="card-header">
                <strong>广告经营总览</strong>
                <el-button size="small" :loading="overviewLoading" @click="loadOverview">刷新</el-button>
              </div>
            </template>
            <div v-if="overviewError" class="inline-error" role="alert">
              <span>总览加载失败：{{ overviewError }}</span>
              <el-button size="small" @click="loadOverview">重新加载</el-button>
            </div>
            <template v-else>
              <p class="meta-text overview-meta">{{ overviewView.headerText }}</p>
              <div v-loading="overviewLoading" class="overview-cards">
                <div v-for="card in overviewView.cards" :key="card.key" class="overview-card-item">
                  <span class="overview-label">{{ card.label }}</span>
                  <strong class="overview-value">{{ card.value }}</strong>
                  <span v-if="card.note" class="overview-note">{{ card.note }}</span>
                </div>
              </div>
              <el-alert
                v-for="(warning, index) in overviewView.warnings"
                :key="`overview-${index}`"
                :title="warning"
                type="warning"
                :closable="false"
                show-icon
                class="block-gap"
              />
            </template>
          </el-card>
        </div>
      </el-tab-pane>

      <el-tab-pane label="广告活动分析" name="analysis">
        <div class="tab-body">
          <el-card shadow="never" class="campaign-card">
            <template #header>
              <strong>广告活动分析</strong>
            </template>
            <div class="campaign-search-row">
              <el-input
                v-model="campaignQueryId"
                placeholder="精确查询活动 ID"
                clearable
                class="campaign-id-input"
                @keyup.enter="handleCampaignQuery"
              />
              <el-button type="primary" :loading="loading" @click="handleCampaignQuery">
                查询
              </el-button>
            </div>
            <div class="campaign-select-row">
              <span class="meta-text">ERP 广告活动</span>
              <el-select
                v-model="selectedCampaignId"
                :loading="campaignsLoading"
                filterable
                clearable
                placeholder="选择 ERP 广告活动"
                class="campaign-select"
                @change="handleCampaignSelect"
              >
                <el-option
                  v-for="item in campaignOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </div>
            <div v-if="campaignsError" class="inline-error" role="alert">
              <span>活动列表加载失败：{{ campaignsError }}</span>
              <el-button size="small" @click="loadCampaigns">重新加载</el-button>
            </div>
          </el-card>
          <el-collapse class="advanced-collapse">
            <el-collapse-item title="高级筛选与维度分析（可选）" name="advanced">
              <el-card shadow="never" class="filter-card">
                <el-form :model="filters" label-position="top" class="filter-form" @submit.prevent="handleAnalyze">
                  <el-form-item label="维度">
                    <el-select v-model="filters.dimension" class="full-width">
                      <el-option
                        v-for="option in ADS_DIMENSION_OPTIONS"
                        :key="option.value"
                        :label="option.label"
                        :value="option.value"
                      />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="开始日期" :error="errors.dateRange">
                    <el-date-picker
                      v-model="filters.dateFrom"
                      type="date"
                      value-format="YYYY-MM-DD"
                      format="YYYY-MM-DD"
                      placeholder="可选，与结束日期成对"
                      clearable
                      class="full-width"
                    />
                  </el-form-item>
                  <el-form-item label="结束日期" :error="errors.dateRange">
                    <el-date-picker
                      v-model="filters.dateTo"
                      type="date"
                      value-format="YYYY-MM-DD"
                      format="YYYY-MM-DD"
                      placeholder="可选，与开始日期成对"
                      clearable
                      class="full-width"
                    />
                  </el-form-item>
                  <el-form-item label="店铺 ID">
                    <el-input v-model="filters.storeId" placeholder="可选，如 1" clearable />
                  </el-form-item>
                  <el-form-item label="活动 ID">
                    <el-input v-model="filters.campaignId" placeholder="可选" clearable />
                  </el-form-item>
                  <el-form-item label="SKU">
                    <el-input v-model="filters.sku" placeholder="可选" clearable />
                  </el-form-item>
                  <el-form-item label="币种">
                    <el-select
                      v-model="filters.currency"
                      placeholder="全部"
                      clearable
                      class="full-width"
                    >
                      <el-option
                        v-for="option in ADS_CURRENCY_OPTIONS"
                        :key="option.value"
                        :label="option.label"
                        :value="option.value"
                      />
                    </el-select>
                  </el-form-item>
                  <el-form-item label="归因窗口" :error="errors.attributionWindowDays">
                    <el-select v-model="filters.attributionWindowDays" placeholder="全部" clearable class="full-width">
                      <el-option
                        v-for="option in ADS_WINDOW_OPTIONS"
                        :key="option.value"
                        :label="option.label"
                        :value="option.value"
                      />
                    </el-select>
                  </el-form-item>
                  <el-form-item label=" " class="filter-actions">
                    <el-button v-if="canRun" type="primary" native-type="submit" :loading="loading">
                      开始分析
                    </el-button>
                    <el-button :disabled="loading" @click="handleReset">重置</el-button>
                  </el-form-item>
                </el-form>
                <div class="demo-cases">
                  <span class="demo-label">演示案例（点击填入）：</span>
                  <el-button
                    v-for="item in ADS_DEMO_CASES"
                    :key="item.key"
                    size="small"
                    plain
                    :title="item.note"
                    @click="applyDemoCase(item)"
                  >
                    {{ item.label }}
                  </el-button>
                </div>
                <p class="hint">
                  ERP 广告接口当前仅支持按维度、日期范围、店铺、活动、SKU 筛选；币种与归因窗口在拉取后本地分组，不跨币种或跨窗口合并。
                </p>
              </el-card>
            </el-collapse-item>
          </el-collapse>

          <div v-if="errorMessage && !loading" class="inline-error" role="alert">
            <span>广告分析失败：{{ errorMessage }}</span>
            <el-button size="small" @click="retryAnalyze">重新分析</el-button>
          </div>

          <template v-if="result">
            <el-alert
              v-if="result.demoSimulation === true"
              type="warning"
              :closable="false"
              show-icon
              class="demo-banner"
              :title="result.demoSimulationNote || '演示模拟数据（非真实 ERP，仅用于演示）'"
            />
            <el-card shadow="never" class="activity-result-card">
              <template #header>
                <div class="card-header">
                  <strong>{{ activityTitle }}</strong>
                  <span class="meta-text">{{ activityMetaText }}</span>
                </div>
              </template>
              <p class="meta-text">{{ activityQueryText }}</p>
              <div v-for="bucket in activityBuckets" :key="bucket.key" class="activity-bucket">
                <div class="bucket-head">
                  <el-tag type="info" effect="light">{{ bucket.label }}</el-tag>
                </div>
                <div class="bucket-summary">
                  <span v-for="item in bucket.summaryItems" :key="item.label">
                    {{ item.label }} <strong>{{ item.value }}</strong>
                  </span>
                </div>
                <div class="bucket-metrics">
                  <div v-for="item in bucket.metricItems" :key="item.label" class="bucket-metric">
                    <span class="overview-label">{{ item.label }}</span>
                    <strong>{{ item.value }}</strong>
                  </div>
                </div>
                <el-table v-if="bucket.rows.length" :data="bucket.rows" size="small" stripe>
                  <el-table-column prop="keyword" label="关键词" min-width="180" show-overflow-tooltip />
                  <el-table-column prop="matchType" label="匹配方式" min-width="90" />
                  <el-table-column prop="impressions" label="曝光" min-width="90" align="right" />
                  <el-table-column prop="clicks" label="点击" min-width="80" align="right" />
                  <el-table-column prop="attributedOrders" label="归因订单" min-width="90" align="right" />
                  <el-table-column prop="spend" label="花费" min-width="100" align="right" />
                  <el-table-column prop="attributedSales" label="归因销售" min-width="110" align="right" />
                  <el-table-column prop="acos" label="ACOS" min-width="85" align="right" />
                  <el-table-column prop="roas" label="ROAS" min-width="80" align="right" />
                </el-table>
                <el-empty v-else description="当前桶没有可展示的关键词行" :image-size="48" />
              </div>
            </el-card>
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>加权合计（同一币种 + 同一归因窗口）</strong>
                  <span class="meta-text">分析 ID：{{ result.analysisId }} · 类型：{{ kindLabel }}</span>
                </div>
              </template>
              <el-alert
                v-for="(note, index) in result.notes || []"
                :key="`${index}-${note}`"
                :title="note"
                type="info"
                :closable="false"
                class="block-gap"
              />
              <el-alert
                v-if="observationCutoffView.available"
                :title="`观察截点：截至 ${observationCutoffView.dateTo}（归因窗口 ${observationCutoffView.windowLabel}）`"
                :description="observationCutoffView.maturityNote"
                type="warning"
                :closable="false"
                class="block-gap"
              />
              <el-table :data="weightedRows" size="small" stripe>
                <el-table-column prop="currency" label="币种" min-width="70" />
                <el-table-column prop="window" label="归因窗口" min-width="90" />
                <el-table-column prop="groupCount" label="分组数" min-width="80" align="right" />
                <el-table-column prop="impressions" label="曝光" min-width="90" align="right" />
                <el-table-column prop="clicks" label="点击" min-width="80" align="right" />
                <el-table-column prop="attributedOrders" label="归因订单" min-width="90" align="right" />
                <el-table-column prop="spend" label="花费" min-width="100" align="right" />
                <el-table-column prop="attributedSales" label="归因销售" min-width="110" align="right" />
                <el-table-column prop="ctr" label="CTR" min-width="80" align="right" />
                <el-table-column prop="cpc" label="CPC" min-width="80" align="right" />
                <el-table-column prop="cvr" label="CVR" min-width="80" align="right" />
                <el-table-column prop="acos" label="ACOS" min-width="85" align="right" />
                <el-table-column prop="roas" label="ROAS" min-width="80" align="right" />
                <el-table-column prop="rowMeanAcos" label="错误行均值 ACOS" min-width="130" align="right" />
              </el-table>
            </el-card>

            <el-card v-if="spendComparisonView" shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>花费环比对照（ADS-002）</strong>
                  <span class="meta-text">
                    本期 {{ spendComparisonView.currentWindow }} · 前期 {{ spendComparisonView.previousWindow }}
                  </span>
                </div>
              </template>
              <el-alert
                v-if="spendComparisonView.note"
                :title="spendComparisonView.note"
                type="info"
                :closable="false"
                class="block-gap"
              />
              <el-table :data="spendComparisonView.rows" size="small" stripe>
                <el-table-column prop="currency" label="币种" min-width="70" />
                <el-table-column prop="window" label="归因窗口" min-width="90" />
                <el-table-column prop="spendCurrent" label="本期花费" min-width="110" align="right" />
                <el-table-column prop="spendPrevious" label="前期花费" min-width="110" align="right" />
                <el-table-column prop="spendChange" label="花费变化" min-width="100" align="right" />
                <el-table-column
                  prop="attributedSalesCurrent"
                  label="本期归因销售"
                  min-width="120"
                  align="right"
                />
                <el-table-column
                  prop="attributedSalesPrevious"
                  label="前期归因销售"
                  min-width="120"
                  align="right"
                />
                <el-table-column
                  prop="attributedSalesChange"
                  label="归因销售变化"
                  min-width="120"
                  align="right"
                />
              </el-table>
            </el-card>

            <el-card
              v-if="refusalItems.length || qualityItems.length || blockedRows.length"
              shadow="never"
            >
              <template #header>
                <strong>阻断、拒绝与数据质量</strong>
              </template>
              <div v-if="refusalItems.length" class="block-gap">
                <p class="section-label">拒绝/阻断</p>
                <el-alert
                  v-for="item in refusalItems"
                  :key="item.code"
                  :title="`${item.code}：${item.message}`"
                  :description="`替代建议：${item.alternative}`"
                  type="error"
                  :closable="false"
                  class="block-gap"
                />
              </div>
              <div v-if="qualityItems.length" class="block-gap">
                <p class="section-label">数据质量警示</p>
                <div v-for="item in qualityItems" :key="item.code" class="quality-row">
                  <el-tag :type="item.tagType" size="small">{{ item.severityLabel }}</el-tag>
                  <span>{{ item.message }}</span>
                </div>
              </div>
              <div v-if="blockedRows.length">
                <p class="section-label">被阻断记录</p>
                <el-table :data="blockedRows" size="small" stripe>
                  <el-table-column prop="reasonLabel" label="原因" min-width="110" />
                  <el-table-column prop="message" label="说明" min-width="240" />
                  <el-table-column prop="detail" label="记录" min-width="220" show-overflow-tooltip />
                </el-table>
              </div>
            </el-card>

            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>维度明细（{{ groupRows.length }} 组）</strong>
                  <div v-if="canRun && result.kind !== 'decision'" class="inline-actions">
                    <el-select v-model="drilldownDimension" size="small" class="drilldown-select">
                      <el-option
                        v-for="option in ADS_DIMENSION_OPTIONS"
                        :key="option.value"
                        :label="option.label"
                        :value="option.value"
                      />
                    </el-select>
                    <el-button size="small" :loading="drilling" @click="handleDrilldown">
                      异常下钻
                    </el-button>
                  </div>
                </div>
              </template>
              <el-table v-if="groupRows.length" :data="pagedGroupRows" size="small" stripe>
                <el-table-column prop="dimensionLabel" label="维度" min-width="80" />
                <el-table-column prop="groupLabel" label="分组" min-width="240" show-overflow-tooltip />
                <el-table-column prop="storeNames" label="店铺" min-width="110" show-overflow-tooltip />
                <el-table-column prop="skus" label="SKU" min-width="110" show-overflow-tooltip />
                <el-table-column prop="businessDates" label="业务日期" min-width="110" show-overflow-tooltip />
                <el-table-column prop="currency" label="币种" min-width="70" />
                <el-table-column prop="window" label="归因窗口" min-width="90" />
                <el-table-column prop="impressions" label="曝光" min-width="90" align="right" />
                <el-table-column prop="spend" label="花费" min-width="100" align="right" />
                <el-table-column prop="attributedSales" label="归因销售" min-width="110" align="right" />
                <el-table-column prop="ctr" label="CTR" min-width="80" align="right" />
                <el-table-column prop="cpc" label="CPC" min-width="80" align="right" />
                <el-table-column prop="cvr" label="CVR" min-width="80" align="right" />
                <el-table-column prop="acos" label="ACOS" min-width="85" align="right" />
                <el-table-column prop="roas" label="ROAS" min-width="80" align="right" />
                <el-table-column prop="nullFlags" label="零分母项" min-width="130" />
              </el-table>
              <div v-if="groupRows.length > groupPageSize" class="group-pagination">
                <span class="pagination-hint">
                  共 {{ groupRows.length }} 组，每页 {{ groupPageSize }} 组
                </span>
                <el-pagination
                  :current-page="groupPage"
                  :page-size="groupPageSize"
                  :total="groupRows.length"
                  layout="prev, pager, next"
                  @current-change="groupPage = $event"
                />
              </div>
              <el-empty v-if="!groupRows.length" description="当前结果没有可展示的分组" :image-size="60" />
            </el-card>

            <el-card v-if="reportView" shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>ERP 广告汇总报表（{{ reportView.granularityLabel }}）</strong>
                  <span class="meta-text">来源条数：{{ reportView.sourceCount }}</span>
                </div>
              </template>
              <el-table v-if="reportView.rows.length" :data="pagedReportRows" size="small" stripe>
                <el-table-column
                  v-for="(header, index) in reportView.headers"
                  :key="`${index}-${header}`"
                  :label="header"
                  min-width="120"
                  show-overflow-tooltip
                >
                  <template #default="{ row }">{{ row[index] }}</template>
                </el-table-column>
              </el-table>
              <div v-if="reportView.rows.length > reportPageSize" class="group-pagination">
                <span class="pagination-hint">
                  共 {{ reportView.rows.length }} 行，每页 {{ reportPageSize }} 行
                </span>
                <el-pagination
                  :current-page="reportPage"
                  :page-size="reportPageSize"
                  :total="reportView.rows.length"
                  layout="prev, pager, next"
                  @current-change="reportPage = $event"
                />
              </div>
              <p v-if="!reportView.rows.length" class="hint">汇总报表暂无行数据。</p>
            </el-card>
          </template>

          <el-card shadow="never">
            <template #header>
              <div class="card-header">
                <strong>分析历史</strong>
                <el-button size="small" :loading="listLoading" @click="loadList">刷新</el-button>
              </div>
            </template>
            <div v-if="listError" class="inline-error" role="alert">
              <span>加载历史失败：{{ listError }}</span>
              <el-button size="small" @click="loadList">重新加载</el-button>
            </div>
            <template v-else>
              <el-table v-if="historyRows.length" v-loading="listLoading" :data="historyRows" size="small" stripe>
                <el-table-column prop="kindLabel" label="类型" min-width="100" />
                <el-table-column prop="filterText" label="筛选条件" min-width="260" show-overflow-tooltip />
                <el-table-column prop="groupCount" label="分组数" min-width="80" align="right" />
                <el-table-column prop="warningCount" label="警示数" min-width="80" align="right" />
                <el-table-column prop="createdBy" label="创建人" min-width="90" />
                <el-table-column prop="createdAt" label="创建时间" min-width="170" />
                <el-table-column label="操作" min-width="120" fixed="right">
                  <template #default="{ row }">
                    <el-button link type="primary" @click="openAnalysis(row.analysisId)">查看</el-button>
                    <el-button
                      v-if="canDelete"
                      link
                      type="danger"
                      :loading="deletingId === row.analysisId"
                      @click="handleDeleteAnalysis(row)"
                    >
                      删除
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
              <el-empty v-else-if="!listLoading" description="暂无分析历史" :image-size="56" />
              <div v-if="total > 0" class="pagination-bar">
                <el-pagination
                  :current-page="page"
                  :page-size="pageSize"
                  :total="total"
                  layout="total, prev, pager, next"
                  background
                  @current-change="handlePageChange"
                />
              </div>
            </template>
          </el-card>
        </div>
      </el-tab-pane>

      <el-tab-pane label="广告异常诊断" name="anomaly">
        <div class="tab-body">
          <el-card v-if="!result" shadow="never">
            <el-empty description="请先在「广告活动分析」页签选择活动并查询" :image-size="60" />
          </el-card>
          <el-card v-else shadow="never">
            <template #header>
              <strong>{{ anomalyTitle }}</strong>
            </template>
            <p class="meta-text">{{ anomalySubtitle }}</p>
            <template v-if="anomalyView.available">
              <el-alert
                v-if="!anomalyView.anomalies.length"
                :title="anomalyView.message"
                type="info"
                :closable="false"
                show-icon
              />
              <template v-else>
                <el-alert
                  :title="`发现 ${anomalyView.anomalies.length} 条关键词异常线索（以下为调查方向，非因果结论，样本不足时应继续观察）`"
                  type="warning"
                  :closable="false"
                  show-icon
                  class="block-gap"
                />
                <el-table :data="anomalyView.anomalies" size="small" stripe>
                  <el-table-column prop="keyword" label="关键词" min-width="160" show-overflow-tooltip />
                  <el-table-column prop="matchType" label="匹配方式" min-width="90" />
                  <el-table-column prop="anomalyLabel" label="异常项" min-width="90" />
                  <el-table-column prop="currency" label="币种" min-width="70" />
                  <el-table-column prop="window" label="归因窗口" min-width="90" />
                  <el-table-column prop="direction" label="调查方向" min-width="260" show-overflow-tooltip />
                  <el-table-column prop="evidence" label="所需证据" min-width="260" show-overflow-tooltip />
                </el-table>
              </template>
            </template>
            <el-alert
              v-else
              title="当前结果不是关键词维度，无法按关键词做零曝光/零点击/零归因订单诊断；请先在广告活动分析中选择关键词维度分析。"
              type="info"
              :closable="false"
              show-icon
            />
          </el-card>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
/**
 * 广告与经营页：广告分析、诊断与经营模式决策、可选解释、单变量实验单与审批。
 * 只读分析 + 本地审批状态，不执行任何真实广告修改。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  approveAdExperiment,
  createAdAnalysis,
  createAdDecision,
  createAdExperiment,
  deleteAdAnalysis,
  drilldownAdAnalysis,
  executeAdExperiment,
  explainAdAnalysis,
  fetchAdAnalyses,
  fetchAdAnalysis,
  fetchAdCampaigns,
  fetchAdExperiment,
  fetchAdExperiments,
  fetchAdOverview,
  rejectAdExperiment
} from '@/api/adsOperations'
import { fetchDemoDecision } from '@/api/supplyChain'
import { fetchAnalyses, fetchAnalysis } from '@/api/profitRecon'
import { useUserStore } from '@/stores/user'
import { formatDateTime } from '@/utils/format'
import {
  ADS_CHANGE_FACTOR_OPTIONS,
  ADS_CURRENCY_OPTIONS,
  ADS_DIMENSION_LABELS,
  ADS_DIMENSION_OPTIONS,
  ADS_DEMO_CASES,
  ADS_DECISION_DEMO_CASES,
  ADS_EXPERIMENT_DEMO_CASES,
  ADS_OBJECT_TYPE_OPTIONS,
  ADS_OPERATING_MODE_OPTIONS,
  ADS_WINDOW_OPTIONS,
  applyInventoryPrefill,
  buildActivityBuckets,
  buildAnalysisListRows,
  buildBlockedRows,
  buildBrandSeparationView,
  buildBudgetCapRows,
  buildCampaignOptions,
  buildContributionPrefillFromProfit,
  hasInventoryPrefillValues,
  buildDecisionPayload,
  buildDiagnosisRows,
  buildDrilldownPayload,
  buildKeywordAnomalies,
  buildOverviewView,
  buildExperimentRows,
  buildExplanationView,
  buildGroupRows,
  buildInventoryCardView,
  buildInventoryPrefillFromDecision,
  buildObservationCutoffView,
  buildOperatingModeView,
  buildQualityItems,
  buildRefusalItems,
  buildSearchTermReviewView,
  buildSpendPeriodComparisonView,
  buildWeightedRows,
  canApproveAdsExperiment,
  canDeleteAdsAnalysis,
  canRunAdsAnalysis,
  resolveExplainTargetId,
  resolveLoadedSnapshotState,
  validateAdsAnalysisForm,
  validateExperimentForm
} from '@/utils/adsOperations'

const store = useUserStore()
const activeTab = ref('overview')
const demoMode = ref(false)

// 广告经营总览状态
const overviewData = ref(null)
const overviewLoading = ref(false)
const overviewError = ref('')
const overviewView = computed(() => buildOverviewView(overviewData.value))

// 广告活动分析：活动精确查询与 ERP 活动下拉
const campaignQueryId = ref('')
const selectedCampaignId = ref('')
const campaigns = ref([])
const campaignsLoading = ref(false)
const campaignsError = ref('')
const campaignsLoaded = ref(false)
const campaignOptions = computed(() => buildCampaignOptions(campaigns.value))

/** 切换广告分析数据源（真实 ERP / 本地演示模拟数据），并清空当前结果与总览/活动缓存。 */
function toggleDemoMode() {
  demoMode.value = !demoMode.value
  result.value = null
  decisionResult.value = null
  errorMessage.value = ''
  overviewData.value = null
  overviewError.value = ''
  campaigns.value = []
  campaignsError.value = ''
  campaignsLoaded.value = false
  campaignQueryId.value = ''
  selectedCampaignId.value = ''
  loadOverview()
  if (activeTab.value === 'analysis') loadCampaigns()
}

const filters = reactive({
  dimension: 'keywords',
  dateFrom: '',
  dateTo: '',
  storeId: '',
  campaignId: '',
  sku: '',
  currency: '',
  attributionWindowDays: null
})
const errors = ref({})
const loading = ref(false)
const errorMessage = ref('')
const result = ref(null)
const drilldownDimension = ref('search-terms')
const drilling = ref(false)
const listLoading = ref(false)
const listError = ref('')
const historyRows = ref([])
const page = ref(1)
const pageSize = 10
const total = ref(0)
let lastPayload = {}

const decisionForm = reactive({
  operatingMode: '',
  preAdContributionRate: '',
  availableDays: '',
  availableStock: '',
  dailySales: '',
  replenishEta: '',
  brandTerms: '',
  searchTerms: '',
  competitorTerms: '',
  restrictedTerms: '',
  productFitNotes: ''
})
const deciding = ref(false)
const explaining = ref(false)
const decisionResult = ref(null)
const explanation = ref(null)

// 第 197 轮 G8：从供应链试算带入库存与补货字段（可手工修改，失败不覆盖已有输入）
const inventorySku = ref('')
const prefillLoading = ref(false)
const prefillError = ref('')
const prefillNote = ref('')
const prefillWarnings = ref([])
watch(
  () => result.value?.query?.sku ?? '',
  (sku) => {
    inventorySku.value = typeof sku === 'string' ? sku : ''
  }
)

// 第 199 轮 4②：从最新利润桥快照带入广告前贡献率（仅覆盖该单字段，失败不覆盖手工值）
const profitPrefillLoading = ref(false)
const profitPrefillError = ref('')
const profitPrefillNote = ref('')

const experimentForm = reactive({
  objectType: 'keyword',
  objectKey: '',
  campaignId: '',
  currentState: '',
  changeFactor: 'bid',
  primaryChange: '',
  primaryMetric: '',
  guardrailMetrics: 'clicks, attributed_orders',
  budgetCapCents: 0,
  stopLine: '',
  owner: '广告运营',
  rollbackAction: '',
  reason: '',
  observationWindow: '',
  interferenceNotes: '',
  observationLimits: ''
})
const experimentErrors = ref({})
const experimentSubmitting = ref(false)
const experimentError = ref('')
const experimentLoading = ref(false)
const experimentListError = ref('')
const experimentRows = ref([])
const experimentPage = ref(1)
const experimentPageSize = 10
const experimentTotal = ref(0)
const selectedExperiment = ref(null)
const actingId = ref('')

const canRun = computed(() => canRunAdsAnalysis(store.role))
const canApprove = computed(() => canApproveAdsExperiment(store.role))
const canDelete = computed(() => canDeleteAdsAnalysis(store.role))
const deletingId = ref('')
const activityBuckets = computed(() => buildActivityBuckets(result.value))
const anomalyView = computed(() => buildKeywordAnomalies(result.value))
const activityCampaignId = computed(() => {
  const queryId = result.value?.query?.campaignId
  if (queryId) return String(queryId)
  const groupId = result.value?.groups?.[0]?.group?.campaignId
  return groupId ? String(groupId) : ''
})
const activityDimensionLabel = computed(() => {
  const dimension = result.value?.query?.dimension || 'keywords'
  return ADS_DIMENSION_LABELS[dimension] || dimension
})
const activityTitle = computed(() =>
  activityCampaignId.value
    ? `活动 ${activityCampaignId.value} · ${activityDimensionLabel.value}汇总`
    : `分析结果 · ${activityDimensionLabel.value}`
)
const activityMetaText = computed(() => {
  const createdAt = result.value?.createdAt
  if (typeof createdAt === 'string' && createdAt.trim()) {
    const text = createdAt.trim().replace('T', ' ')
    const utcText = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(text) ? text.slice(0, 16) : text
    return `查询时间 ${utcText} UTC`
  }
  return ''
})
const activityQueryText = computed(() => {
  const campaignName = result.value?.groups?.[0]?.group?.campaignName || ''
  const parts = []
  if (activityCampaignId.value) parts.push(`活动 ${activityCampaignId.value}`)
  if (campaignName) parts.push(campaignName)
  if (result.value?.analysisId) parts.push(`分析 ID ${result.value.analysisId}`)
  return parts.join(' · ')
})
const anomalyTitle = computed(() =>
  activityCampaignId.value
    ? `活动 ${activityCampaignId.value} · 以下为调查方向，样本不足时应继续观察。`
    : '广告异常诊断 · 以下为调查方向，样本不足时应继续观察。'
)
const anomalySubtitle = computed(() => {
  const summary = anomalyView.value
  if (!result.value) return ''
  const count = Array.isArray(result.value?.groups) ? result.value.groups.length : 0
  const base = `来源分析 ${result.value?.analysisId || '—'} · 关键词 ${count} 组`
  if (!summary.available) return base
  if (!summary.anomalies.length) return base
  return `${base} · 异常线索 ${summary.anomalies.length} 条`
})
const canGenerateDecision = computed(
  () => canRun.value && result.value?.kind !== 'decision'
)
const kindLabel = computed(() => {
  const kind = result.value?.kind
  if (kind === 'drilldown') return '异常下钻'
  if (kind === 'decision') return '诊断与决策'
  return '广告分析'
})
const weightedRows = computed(() => buildWeightedRows(result.value))
const groupRows = computed(() => buildGroupRows(result.value))
const groupPage = ref(1)
const groupPageSize = 10
const pagedGroupRows = computed(() => {
  const start = (groupPage.value - 1) * groupPageSize
  return groupRows.value.slice(start, start + groupPageSize)
})
watch(groupRows, () => {
  groupPage.value = 1
})
const qualityItems = computed(() => buildQualityItems(result.value))
const refusalItems = computed(() => buildRefusalItems(result.value))
const blockedRows = computed(() => buildBlockedRows(result.value))
const reportView = computed(() => {
  const report = result.value?.report
  if (!report || typeof report !== 'object') return null
  const rows = Array.isArray(report.rows) ? report.rows : []
  return {
    granularityLabel: report.granularity === 'day' ? '按日' : '按月',
    sourceCount: report.sourceCount ?? '—',
    headers: Array.isArray(report.headers) ? report.headers : [],
    rows
  }
})
const reportPage = ref(1)
const reportPageSize = 10
const pagedReportRows = computed(() => {
  const rows = reportView.value?.rows || []
  const start = (reportPage.value - 1) * reportPageSize
  return rows.slice(start, start + reportPageSize)
})
watch(reportView, () => {
  reportPage.value = 1
})
const diagnosisRows = computed(() => buildDiagnosisRows(decisionResult.value))
const observationCutoffView = computed(() => buildObservationCutoffView(result.value))
const spendComparisonView = computed(() => buildSpendPeriodComparisonView(result.value))
const decisionCutoffView = computed(() => buildObservationCutoffView(decisionResult.value))
const decisionSourceId = computed(
  () =>
    decisionResult.value?.sourceAnalysisId ||
    decisionResult.value?.parentId ||
    result.value?.analysisId ||
    ''
)
const operatingModeView = computed(() =>
  buildOperatingModeView(decisionResult.value?.operatingMode)
)
const explanationView = computed(() => buildExplanationView(explanation.value))
const budgetRows = computed(() => buildBudgetCapRows(decisionResult.value))
const inventoryCardView = computed(() => buildInventoryCardView(decisionResult.value))
const brandView = computed(() => buildBrandSeparationView(decisionResult.value))
const searchTermView = computed(() => buildSearchTermReviewView(decisionResult.value))

/**
 * 提交广告分析并刷新历史列表；失败时内联展示错误。
 * @param {Record<string, unknown>} payload 请求载荷。
 * @returns {Promise<void>} 无返回值。
 */
async function runAnalyze(payload) {
  loading.value = true
  errorMessage.value = ''
  try {
    result.value = await createAdAnalysis(payload, { silent: true })
    decisionResult.value = null
    explanation.value = null
    await loadList()
  } catch (err) {
    errorMessage.value = err?.message || '请稍后重试'
  } finally {
    loading.value = false
  }
}

/**
 * 加载广告经营总览（ERP 全局汇总）。
 * @returns {Promise<void>} 无返回值。
 */
async function loadOverview() {
  if (overviewLoading.value) return
  overviewLoading.value = true
  overviewError.value = ''
  try {
    overviewData.value = await fetchAdOverview(
      { demoData: demoMode.value },
      { silent: true }
    )
  } catch (err) {
    overviewData.value = null
    overviewError.value = err?.message || '请稍后重试'
  } finally {
    overviewLoading.value = false
  }
}

/**
 * 加载 ERP 广告活动下拉列表（第一页去重）。
 * @returns {Promise<void>} 无返回值。
 */
async function loadCampaigns() {
  if (campaignsLoading.value) return
  campaignsLoading.value = true
  campaignsError.value = ''
  try {
    const data = await fetchAdCampaigns(
      { limit: 100, demoData: demoMode.value },
      { silent: true }
    )
    campaigns.value = Array.isArray(data?.items) ? data.items : []
    campaignsLoaded.value = true
  } catch (err) {
    campaigns.value = []
    campaignsError.value = err?.message || '请稍后重试'
  } finally {
    campaignsLoading.value = false
  }
}

/**
 * 按活动 ID 发起关键词汇总分析（清空日期/其他筛选，保留关键词维度）。
 * @param {string} campaignId 活动 ID。
 * @returns {Promise<void>} 无返回值。
 */
async function runCampaignAnalysis(campaignId) {
  if (!canRun.value || loading.value) return
  Object.assign(filters, {
    dimension: 'keywords',
    dateFrom: '',
    dateTo: '',
    storeId: '',
    campaignId: String(campaignId),
    sku: '',
    currency: '',
    attributionWindowDays: null
  })
  errors.value = {}
  await handleAnalyze()
}

/**
 * 点击「查询」按钮：使用输入的活动 ID 精确查询。
 * @returns {Promise<void>} 无返回值。
 */
async function handleCampaignQuery() {
  const id = String(campaignQueryId.value || '').trim()
  if (!id) {
    ElMessage.warning('请输入活动 ID')
    return
  }
  selectedCampaignId.value = campaignOptions.value.some((item) => item.value === id)
    ? id
    : ''
  await runCampaignAnalysis(id)
}

/**
 * 选择 ERP 广告活动下拉项后立即查询。
 * @param {string} campaignId 活动 ID。
 * @returns {Promise<void>} 无返回值。
 */
async function handleCampaignSelect(campaignId) {
  if (!campaignId) return
  campaignQueryId.value = String(campaignId)
  await runCampaignAnalysis(String(campaignId))
}

/**
 * 校验表单后发起广告分析。
 * @returns {Promise<void>} 无返回值。
 */
async function handleAnalyze() {
  if (!canRun.value || loading.value) return
  const checked = validateAdsAnalysisForm(filters)
  errors.value = checked.errors
  if (!checked.valid) return
  lastPayload = { ...checked.payload, demoData: demoMode.value }
  await runAnalyze(lastPayload)
}

/**
 * 使用最近一次表单载荷重试分析。
 * @returns {Promise<void>} 无返回值。
 */
async function retryAnalyze() {
  if (!Object.keys(lastPayload).length) return handleAnalyze()
  await runAnalyze(lastPayload)
}

/**
 * 点击演示案例后填入分析筛选条件，并清空旧结果和错误。
 *
 * @param {{ dimension: string, dateFrom: string, dateTo: string, currency?: string, attributionWindowDays?: number|null }} item 演示案例。
 * @returns {void}
 */
function applyDemoCase(item) {
  Object.assign(filters, {
    dimension: item.dimension,
    dateFrom: item.dateFrom,
    dateTo: item.dateTo,
    storeId: '',
    campaignId: '',
    sku: '',
    currency: item.currency || '',
    attributionWindowDays: item.attributionWindowDays ?? null
  })
  errors.value = {}
  errorMessage.value = ''
  result.value = null
}

/**
 * 重置筛选表单与校验错误。
 * @returns {void}
 */
function handleReset() {
  Object.assign(filters, {
    dimension: 'keywords',
    dateFrom: '',
    dateTo: '',
    storeId: '',
    campaignId: '',
    sku: '',
    currency: '',
    attributionWindowDays: null
  })
  errors.value = {}
}

/**
 * 加载分析历史列表。
 * @returns {Promise<void>} 无返回值。
 */
async function loadList() {
  listLoading.value = true
  listError.value = ''
  try {
    const data = await fetchAdAnalyses({ page: page.value, pageSize }, { silent: true })
    historyRows.value = buildAnalysisListRows(data).map((row) => ({
      ...row,
      createdAt: formatDateTime(row.createdAt)
    }))
    total.value = Number(data?.total) || 0
  } catch (err) {
    historyRows.value = []
    total.value = 0
    listError.value = err?.message || '请稍后重试'
  } finally {
    listLoading.value = false
  }
}

/**
 * 查看指定历史分析详情。
 * @param {string} analysisId 分析 ID。
 * @returns {Promise<void>} 无返回值。
 */
async function openAnalysis(analysisId) {
  loading.value = true
  errorMessage.value = ''
  try {
    const snapshot = await fetchAdAnalysis(analysisId, { silent: true })
    result.value = snapshot
    const loaded = resolveLoadedSnapshotState(snapshot)
    decisionResult.value = loaded.decisionResult
    explanation.value = loaded.explanation
    const campaignId = snapshot?.query?.campaignId
    if (campaignId) {
      campaignQueryId.value = String(campaignId)
      selectedCampaignId.value = String(campaignId)
    }
    ElMessage.success(`已载入分析 ${analysisId}`)
  } catch (err) {
    errorMessage.value = err?.message || '加载分析详情失败'
  } finally {
    loading.value = false
  }
}

/**
 * 删除一条广告分析历史及其下钻/决策子记录（仅 planner，二次确认）；
 * 若当前查看结果被删则清空，并刷新历史列表。
 *
 * @param {{ analysisId: string }} row 历史列表行。
 * @returns {Promise<void>} 无返回值。
 */
async function handleDeleteAnalysis(row) {
  if (!canDelete.value || deletingId.value) return
  const analysisId = String(row?.analysisId || '')
  if (!analysisId) return
  try {
    await ElMessageBox.confirm(
      `确认删除分析记录 ${analysisId}？会一并删除由它产生的下钻/决策子记录，实验单不受影响。`,
      '删除分析历史',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  deletingId.value = analysisId
  try {
    const res = await deleteAdAnalysis(analysisId, { silent: true })
    const deletedIds = Array.isArray(res?.deletedIds) ? res.deletedIds : [analysisId]
    const affected = [result.value?.analysisId, decisionResult.value?.analysisId].filter(Boolean)
    if (affected.some((id) => deletedIds.includes(id))) {
      result.value = null
      decisionResult.value = null
      explanation.value = null
    }
    if (page.value > 1 && historyRows.value.length === 1) page.value -= 1
    await loadList()
    ElMessage.success(`已删除分析记录（共 ${res?.deletedCount ?? deletedIds.length} 条）`)
  } catch (err) {
    ElMessage.error(err?.message || '删除分析记录失败')
  } finally {
    deletingId.value = ''
  }
}

/**
 * 历史列表翻页。
 * @param {number} nextPage 目标页码。
 * @returns {Promise<void>} 无返回值。
 */
async function handlePageChange(nextPage) {
  page.value = nextPage
  await loadList()
}

/**
 * 保持当前筛选条件切换维度下钻。
 * @returns {Promise<void>} 无返回值。
 */
async function handleDrilldown() {
  if (!canRun.value || !result.value || drilling.value) return
  const parentId = result.value.analysisId
  if (result.value.kind === 'decision') {
    ElMessage.warning('决策快照不支持异常下钻')
    return
  }
  drilling.value = true
  try {
    const child = await drilldownAdAnalysis(
      parentId,
      buildDrilldownPayload(drilldownDimension.value),
      { silent: true }
    )
    result.value = child
    decisionResult.value = null
    explanation.value = null
    await loadList()
    ElMessage.success('已按原筛选条件完成下钻')
  } catch (err) {
    ElMessage.error(err?.message || '异常下钻失败')
  } finally {
    drilling.value = false
  }
}

/**
 * 第 197 轮 G8：调用供应链只读试算接口，把可售库存/日均销量/覆盖天数/补货 ETA
 * 带入诊断与决策表单（只填有产出的字段，失败或停止不覆盖用户已填值）。
 * @returns {Promise<void>} 无返回值。
 */
async function handlePrefillFromSupplyChain() {
  if (prefillLoading.value) return
  const sku = String(inventorySku.value || '').trim()
  if (!sku) {
    prefillError.value = '请先输入商品 SKU'
    prefillWarnings.value = []
    prefillNote.value = ''
    return
  }
  prefillLoading.value = true
  prefillError.value = ''
  prefillWarnings.value = []
  prefillNote.value = ''
  try {
    const params = { sku }
    const asOf = result.value?.query?.dateTo
    if (typeof asOf === 'string' && asOf.trim()) params.asOf = asOf.trim()
    const demo = await fetchDemoDecision(params, { silent: true })
    const prefill = buildInventoryPrefillFromDecision(demo)
    // 第 202 轮 O197-1：供应商侧停止（库存侧仍有效）时可产出三字段；其余停止或全缺仍不应用
    const hasProduced = hasInventoryPrefillValues(prefill)
    if (prefill.stopped && !hasProduced) {
      prefillError.value = prefill.warnings.join('；') || '供应链试算已停止，未带入数据'
      return
    }
    Object.assign(decisionForm, applyInventoryPrefill(decisionForm, prefill))
    prefillNote.value = prefill.sourceNote
    if (prefill.stopped) {
      prefillError.value = prefill.warnings.join('；') || '供应链试算在供应商侧停止'
      prefillWarnings.value = []
      return
    }
    prefillWarnings.value = prefill.warnings
    if (prefill.warnings.length) {
      ElMessage.warning('部分字段未带入，请查看提示')
    } else {
      ElMessage.success('已从供应链带入库存与补货信息')
    }
  } catch (err) {
    prefillError.value = err?.message || '从供应链带入失败'
  } finally {
    prefillLoading.value = false
  }
}

/**
 * 点击诊断决策演示案例：填入决策表单，并自动从最新利润桥快照带入广告前贡献率。
 *
 * @param {Record<string, unknown>} item 演示案例配置。
 * @returns {Promise<void>} 无返回值。
 */
async function applyDecisionDemo(item) {
  if (item?.sku) inventorySku.value = String(item.sku)
  Object.assign(decisionForm, {
    operatingMode: item.operatingMode || '',
    preAdContributionRate: '',
    availableDays: item.availableDays || '',
    availableStock: item.availableStock || '',
    dailySales: item.dailySales || '',
    replenishEta: item.replenishEta || '',
    brandTerms: item.brandTerms || '',
    searchTerms: item.searchTerms || '',
    competitorTerms: item.competitorTerms || '',
    restrictedTerms: item.restrictedTerms || '',
    productFitNotes: item.productFitNotes || ''
  })
  prefillError.value = ''
  prefillNote.value = ''
  prefillWarnings.value = []
  profitPrefillError.value = ''
  profitPrefillNote.value = ''
  if (item.useProfitPrefill) {
    await handlePrefillContributionFromProfit()
  }
}

/**
 * 第 199 轮 4②：两步读取最新利润桥快照（本地接口，零 ERP 调用）并带入广告前贡献率；
 * 只覆盖 preAdContributionRate 单字段且可手工编辑，失败/无快照仅内联提示不改已填值。
 * @returns {Promise<void>} 无返回值。
 */
async function handlePrefillContributionFromProfit() {
  if (profitPrefillLoading.value) return
  profitPrefillLoading.value = true
  profitPrefillError.value = ''
  profitPrefillNote.value = ''
  try {
    const listing = await fetchAnalyses(
      { analysisType: 'profit_bridge', page: 1, pageSize: 1 },
      { silent: true }
    )
    const items = Array.isArray(listing?.items) ? listing.items : []
    if (!items.length) {
      profitPrefillError.value = '暂无利润桥快照，请先在「利润与对账」执行一次利润桥分析'
      return
    }
    const detail = await fetchAnalysis(items[0].id, { silent: true })
    const prefill = buildContributionPrefillFromProfit(detail)
    if (!prefill.value) {
      profitPrefillError.value = prefill.warnings.join('；') || '最新利润桥快照不可用，未带入'
      return
    }
    decisionForm.preAdContributionRate = prefill.value
    profitPrefillNote.value = prefill.sourceNote
  } catch (err) {
    profitPrefillError.value = err?.message || '从利润桥带入失败'
  } finally {
    profitPrefillLoading.value = false
  }
}

/**
 * 基于当前分析生成诊断方向与经营模式决策。
 * @returns {Promise<void>} 无返回值。
 */
async function handleDecision() {
  if (!canRun.value || !result.value || deciding.value) return
  if (result.value.kind === 'decision') {
    ElMessage.warning('决策快照不能再次生成决策')
    return
  }
  deciding.value = true
  try {
    decisionResult.value = await createAdDecision(
      result.value.analysisId,
      buildDecisionPayload(decisionForm),
      { silent: true }
    )
    explanation.value = null
    ElMessage.success('已生成诊断与决策')
  } catch (err) {
    ElMessage.error(err?.message || '生成诊断与决策失败')
  } finally {
    deciding.value = false
  }
}

/**
 * 生成并保存当前分析/决策快照的解释（LLM 优先，失败/未启用时降级确定性模板）。
 * @returns {Promise<void>} 无返回值。
 */
async function handleExplain() {
  if (!canRun.value || !result.value || explaining.value) return
  const targetId = resolveExplainTargetId(result.value, decisionResult.value)
  if (!targetId) return
  explaining.value = true
  try {
    explanation.value = await explainAdAnalysis(targetId, { silent: true })
    ElMessage.success('已生成解释')
  } catch (err) {
    ElMessage.error(err?.message || '生成解释失败')
  } finally {
    explaining.value = false
  }
}

/**
 * 点击实验单演示案例：填入实验单表单并清空错误提示。
 *
 * @param {Record<string, unknown>} item 演示案例配置。
 * @returns {void}
 */
function applyExperimentDemo(item) {
  Object.assign(experimentForm, {
    objectType: item.objectType || 'keyword',
    objectKey: item.objectKey || '',
    campaignId: item.campaignId || '',
    currentState: item.currentState || '',
    changeFactor: item.changeFactor || 'bid',
    primaryChange: item.primaryChange || '',
    primaryMetric: item.primaryMetric || '',
    guardrailMetrics: item.guardrailMetrics || '',
    budgetCapCents: item.budgetCapCents ?? 0,
    stopLine: item.stopLine || '',
    owner: item.owner || '广告运营',
    rollbackAction: item.rollbackAction || '',
    reason: item.reason || '',
    observationWindow: item.observationWindow || '',
    interferenceNotes: item.interferenceNotes || '',
    observationLimits: item.observationLimits || ''
  })
  experimentErrors.value = {}
  experimentError.value = ''
}

/**
 * 校验并提交实验单。
 * @returns {Promise<void>} 无返回值。
 */
async function handleCreateExperiment() {
  if (!canRun.value || experimentSubmitting.value) return
  const checked = validateExperimentForm(experimentForm)
  experimentErrors.value = checked.errors
  if (!checked.valid) return
  experimentSubmitting.value = true
  experimentError.value = ''
  try {
    selectedExperiment.value = await createAdExperiment(checked.payload, { silent: true })
    ElMessage.success('实验单已提交，等待审批')
    await loadExperiments()
  } catch (err) {
    experimentError.value = err?.message || '提交实验单失败'
  } finally {
    experimentSubmitting.value = false
  }
}

/**
 * 加载实验单列表。
 * @returns {Promise<void>} 无返回值。
 */
async function loadExperiments() {
  experimentLoading.value = true
  experimentListError.value = ''
  try {
    const data = await fetchAdExperiments(
      { page: experimentPage.value, pageSize: experimentPageSize },
      { silent: true }
    )
    experimentRows.value = buildExperimentRows(data)
    experimentTotal.value = Number(data?.total) || 0
  } catch (err) {
    experimentRows.value = []
    experimentTotal.value = 0
    experimentListError.value = err?.message || '请稍后重试'
  } finally {
    experimentLoading.value = false
  }
}

/**
 * 查看实验单详情。
 * @param {string} experimentId 实验单 ID。
 * @returns {Promise<void>} 无返回值。
 */
async function openExperiment(experimentId) {
  try {
    selectedExperiment.value = await fetchAdExperiment(experimentId, { silent: true })
  } catch (err) {
    ElMessage.error(err?.message || '加载实验单详情失败')
  }
}

/**
 * planner 审批通过或驳回实验单。
 * @param {{ experimentId: string }} row 实验单行。
 * @param {boolean} approve 是否通过。
 * @returns {Promise<void>} 无返回值。
 */
async function decideExperiment(row, approve) {
  if (!canApprove.value || actingId.value) return
  actingId.value = row.experimentId
  try {
    const updated = approve
      ? await approveAdExperiment(row.experimentId, '', { silent: true })
      : await rejectAdExperiment(row.experimentId, '', { silent: true })
    selectedExperiment.value = updated
    ElMessage.success(approve ? '实验单已审批通过' : '实验单已驳回')
    await loadExperiments()
  } catch (err) {
    ElMessage.error(err?.message || '审批实验单失败')
  } finally {
    actingId.value = ''
  }
}

/**
 * 尝试执行实验单：平台一律拒绝，仅展示拒绝原因。
 * @param {{ experimentId: string }} row 实验单行。
 * @returns {Promise<void>} 无返回值。
 */
async function attemptExecute(row) {
  try {
    await executeAdExperiment(row.experimentId, { silent: true })
  } catch (err) {
    ElMessage.error(err?.message || '平台不执行真实广告修改')
  }
}

/**
 * 实验单列表翻页。
 * @param {number} nextPage 目标页码。
 * @returns {Promise<void>} 无返回值。
 */
async function handleExperimentPageChange(nextPage) {
  experimentPage.value = nextPage
  await loadExperiments()
}

watch(activeTab, (tab) => {
  if (tab === 'overview' && !overviewData.value && !overviewLoading.value) {
    loadOverview()
  }
  if (tab === 'analysis' && !campaignsLoaded.value && !campaignsLoading.value) {
    loadCampaigns()
  }
})

onMounted(() => {
  loadOverview()
  loadList()
  loadExperiments()
})
</script>

<style scoped>
.ads-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px;
  border-radius: 14px;
  background: linear-gradient(120deg, #0f2a5c 0%, #1f5bd8 60%, #3a8dff 100%);
  color: #ffffff;
  box-shadow: 0 10px 24px rgb(15 42 92 / 16%);
}
.page-header > .el-button {
  flex: none;
}
.page-header h2 {
  margin: 0 0 6px;
  font-size: 20px;
}
.page-header p {
  margin: 0;
  max-width: 820px;
  color: rgb(255 255 255 / 82%);
  font-size: 13px;
  line-height: 1.7;
}
.module-tabs :deep(.el-tabs__content) {
  overflow: visible;
}
.tab-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.filter-card,
.ads-page .el-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.overview-meta {
  margin: 0 0 14px;
}
.overview-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}
.overview-card-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 14px 16px;
  border: 1px solid #e6e8eb;
  border-radius: 10px;
  background: #fafbfc;
}
.overview-label {
  color: #697483;
  font-size: 12px;
}
.overview-value {
  font-size: 22px;
  font-weight: 600;
  color: #1f2d3d;
}
.overview-note {
  color: #8a94a6;
  font-size: 11px;
}
.campaign-search-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.campaign-id-input {
  max-width: 420px;
}
.campaign-select-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}
.campaign-select {
  flex: 1;
  max-width: 560px;
}
.advanced-collapse {
  margin-bottom: 4px;
}
.activity-bucket {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid #eef0f3;
}
.bucket-head {
  margin-bottom: 8px;
}
.bucket-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  margin-bottom: 10px;
  color: #4e5d6c;
  font-size: 13px;
}
.bucket-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 16px 28px;
  margin-bottom: 12px;
}
.bucket-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.bucket-metric strong {
  font-size: 18px;
  color: #1f2d3d;
}
.filter-form {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) auto;
  gap: 0 16px;
  align-items: end;
}
.filter-actions :deep(.el-form-item__label) {
  visibility: hidden;
}
.full-width {
  width: 100%;
}
.demo-cases {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 4px 0 8px;
}
.demo-label {
  color: #7c879b;
  font-size: 12px;
}
.demo-cases :deep(.el-button + .el-button) {
  margin-left: 0;
}
.demo-banner {
  margin-bottom: 12px;
}
.hint {
  margin: 4px 0 0;
  color: #697483;
  font-size: 12px;
  line-height: 1.6;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.inline-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.drilldown-select {
  width: 160px;
}
.decision-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.decision-select {
  width: 170px;
}
.prefill-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin: 0 0 10px;
}
.prefill-sku-input {
  width: 280px;
}
.prefill-warnings {
  margin-bottom: 10px;
  color: #b88230;
}
.contribution-prefill {
  width: 100%;
}
.contribution-prefill-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.contribution-prefill-row .el-input {
  flex: 1;
}
.contribution-prefill .hint {
  margin: 4px 0 0;
}
.decision-input-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0 16px;
  align-items: end;
  margin-bottom: 10px;
}
.block-gap-top {
  margin-top: 10px;
}
.experiment-form {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0 16px;
  align-items: end;
}
.meta-text {
  color: #697483;
  font-size: 12px;
}
.section-label {
  margin: 0 0 8px;
  color: #24292f;
  font-size: 13px;
  font-weight: 600;
}
.block-gap {
  margin-bottom: 10px;
}
.quality-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 13px;
  color: #24292f;
}
.plain-list {
  margin: 0 0 12px;
  padding-left: 18px;
  color: #24292f;
  font-size: 13px;
  line-height: 1.8;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border: 1px solid #fbc4c4;
  border-radius: 10px;
  background: #fef0f0;
  color: #c45656;
  font-size: 13px;
}
.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
.group-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 10px;
}
.pagination-hint {
  color: #7c879b;
  font-size: 12px;
}
@media (max-width: 1100px) {
  .filter-form,
  .experiment-form,
  .decision-input-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .filter-form,
  .experiment-form,
  .decision-input-grid {
    grid-template-columns: 1fr;
  }
}
</style>
