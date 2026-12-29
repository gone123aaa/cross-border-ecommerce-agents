<template>
  <div class="ads-page">
    <header class="page-header">
      <div>
        <h2>广告与经营</h2>
        <p>广告分析、诊断方向与单变量实验单；只产出建议与审批记录，不执行任何真实广告修改。</p>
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
      <el-tab-pane label="广告分析" name="analysis">
        <div class="tab-body">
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

      <el-tab-pane label="诊断与决策" name="decision">
        <div class="tab-body">
          <el-card v-if="!result" shadow="never">
            <el-empty description="请先在「广告分析」页签执行或查看一次分析" :image-size="60" />
          </el-card>
          <template v-else>
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>诊断方向与经营模式决策</strong>
                  <span class="meta-text">来源分析：{{ decisionSourceId }}</span>
                </div>
              </template>
              <div v-if="canGenerateDecision" class="demo-cases">
                <span class="demo-label">演示案例（点击填入并带入利润桥贡献率）：</span>
                <el-button
                  v-for="item in ADS_DECISION_DEMO_CASES"
                  :key="item.key"
                  size="small"
                  plain
                  :title="item.note"
                  @click="applyDecisionDemo(item)"
                >
                  {{ item.label }}
                </el-button>
              </div>
              <!-- 第 197 轮 G8：前端组合——从供应链只读试算带入库存/销量/覆盖天数/补货 ETA -->
              <div v-if="canGenerateDecision" class="prefill-toolbar">
                <el-input
                  v-model="inventorySku"
                  placeholder="商品 SKU（默认取当前分析筛选，可修改）"
                  clearable
                  class="prefill-sku-input"
                />
                <el-button :loading="prefillLoading" @click="handlePrefillFromSupplyChain">
                  从供应链带入
                </el-button>
              </div>
              <p v-if="prefillNote" class="hint">{{ prefillNote }}</p>
              <div v-if="prefillError" class="inline-error" role="alert">
                <span>{{ prefillError }}</span>
              </div>
              <ul v-if="prefillWarnings.length" class="plain-list prefill-warnings">
                <li v-for="(warning, index) in prefillWarnings" :key="`${index}-${warning}`">
                  {{ warning }}
                </li>
              </ul>
              <el-form
                v-if="canGenerateDecision"
                :model="decisionForm"
                label-position="top"
                class="decision-input-grid"
                @submit.prevent="handleDecision"
              >
                <el-form-item label="广告前贡献率（0~1）" :error="profitPrefillError">
                  <div class="contribution-prefill">
                    <div class="contribution-prefill-row">
                      <el-input v-model="decisionForm.preAdContributionRate" placeholder="如 0.3" clearable />
                      <el-button
                        :loading="profitPrefillLoading"
                        @click="handlePrefillContributionFromProfit"
                      >
                        从利润桥带入
                      </el-button>
                    </div>
                    <p v-if="profitPrefillNote" class="hint">{{ profitPrefillNote }}</p>
                  </div>
                </el-form-item>
                <el-form-item label="可售天数">
                  <el-input v-model="decisionForm.availableDays" placeholder="可选，如 5" clearable />
                </el-form-item>
                <el-form-item label="可售库存">
                  <el-input v-model="decisionForm.availableStock" placeholder="可选" clearable />
                </el-form-item>
                <el-form-item label="日均销量">
                  <el-input v-model="decisionForm.dailySales" placeholder="可选" clearable />
                </el-form-item>
                <el-form-item label="补货 ETA">
                  <el-date-picker
                    v-model="decisionForm.replenishEta"
                    type="date"
                    value-format="YYYY-MM-DD"
                    format="YYYY-MM-DD"
                    placeholder="可选，补货预计到仓日"
                    clearable
                    class="full-width"
                  />
                </el-form-item>
                <el-form-item label="品牌词（逗号分隔）">
                  <el-input v-model="decisionForm.brandTerms" placeholder="可选，如 acme, acme official" clearable />
                </el-form-item>
                <el-form-item label="搜索词（逗号分隔）">
                  <el-input v-model="decisionForm.searchTerms" placeholder="可选，留空则从分组提取" clearable />
                </el-form-item>
                <el-form-item label="竞品商标线索（逗号分隔）">
                  <el-input v-model="decisionForm.competitorTerms" placeholder="可选" clearable />
                </el-form-item>
                <el-form-item label="禁限用表述线索（逗号分隔）">
                  <el-input v-model="decisionForm.restrictedTerms" placeholder="可选" clearable />
                </el-form-item>
                <el-form-item label="商品适配说明（逗号分隔）">
                  <el-input v-model="decisionForm.productFitNotes" placeholder="可选，仅作人工复核参考" clearable />
                </el-form-item>
              </el-form>
              <div v-if="canRun" class="decision-actions">
                <template v-if="canGenerateDecision">
                  <el-select
                    v-model="decisionForm.operatingMode"
                    placeholder="经营模式（可选）"
                    clearable
                    class="decision-select"
                  >
                    <el-option
                      v-for="option in ADS_OPERATING_MODE_OPTIONS"
                      :key="option.value"
                      :label="option.label"
                      :value="option.value"
                    />
                  </el-select>
                  <el-button type="primary" :loading="deciding" @click="handleDecision">
                    生成诊断与决策
                  </el-button>
                </template>
                <el-button :loading="explaining" @click="handleExplain">生成解释</el-button>
              </div>
              <el-alert
                v-if="explanationView"
                :title="`${explanationView.modeLabel}${explanationView.guardedLabel ? `（${explanationView.guardedLabel}）` : ''}`"
                :description="explanationView.text"
                :type="explanationView.degraded ? 'warning' : 'info'"
                :closable="false"
                class="block-gap"
              />
              <p v-if="explanationView?.message" class="hint">{{ explanationView.message }}</p>

              <template v-if="decisionResult">
                <el-alert
                  v-if="decisionResult.demoSimulation === true"
                  type="warning"
                  :closable="false"
                  show-icon
                  class="demo-banner"
                  :title="decisionResult.demoSimulationNote || '演示模拟数据（非真实 ERP，仅用于演示）'"
                />
                <el-alert
                  v-if="decisionCutoffView.available"
                  :title="`观察截点：截至 ${decisionCutoffView.dateTo}（归因窗口 ${decisionCutoffView.windowLabel}）`"
                  :description="decisionCutoffView.maturityNote"
                  type="warning"
                  :closable="false"
                  class="block-gap"
                />
                <p class="section-label">诊断方向（调查线索，不是因果结论）</p>
                <el-table v-if="diagnosisRows.length" :data="diagnosisRows" size="small" stripe>
                  <el-table-column prop="currency" label="币种" min-width="70" />
                  <el-table-column prop="window" label="归因窗口" min-width="90" />
                  <el-table-column prop="stage" label="环节" min-width="100" />
                  <el-table-column prop="direction" label="诊断方向" min-width="320" show-overflow-tooltip />
                  <el-table-column prop="evidence" label="所需证据" min-width="260" show-overflow-tooltip />
                </el-table>
                <el-empty v-else description="暂无诊断方向" :image-size="50" />

                <template v-if="operatingModeView">
                  <p class="section-label">经营模式：{{ operatingModeView.modeLabel }}</p>
                  <ul class="plain-list">
                    <li v-for="item in operatingModeView.suggestions" :key="item">{{ item }}</li>
                  </ul>
                  <p class="section-label">目标差异</p>
                  <ul class="plain-list">
                    <li v-for="item in operatingModeView.goalDifferences" :key="item">{{ item }}</li>
                  </ul>
                  <p class="hint">{{ operatingModeView.note }}</p>
                </template>
                <template v-if="budgetRows.length">
                  <p class="section-label">广告盈亏线与预算上限（简化同口径假设）</p>
                  <el-table :data="budgetRows" size="small" stripe>
                    <el-table-column prop="currency" label="币种" min-width="70" />
                    <el-table-column prop="rate" label="广告前贡献率" min-width="110" align="right" />
                    <el-table-column prop="attributedSales" label="归因销售" min-width="120" align="right" />
                    <el-table-column prop="budgetCap" label="预算上限" min-width="120" align="right" />
                    <el-table-column prop="assumptions" label="口径说明" min-width="360" show-overflow-tooltip />
                  </el-table>
                </template>

                <template v-if="inventoryCardView">
                  <p class="section-label">库存与广告联合决策卡</p>
                  <el-descriptions :column="3" border size="small">
                    <el-descriptions-item label="可售天数">
                      {{ inventoryCardView.availableDays }}
                    </el-descriptions-item>
                    <el-descriptions-item label="补货 ETA">
                      {{ inventoryCardView.replenishEta }}
                    </el-descriptions-item>
                    <el-descriptions-item label="距离 ETA">
                      {{ inventoryCardView.daysUntilEta }}
                    </el-descriptions-item>
                    <el-descriptions-item label="断货风险">
                      <el-tag :type="inventoryCardView.stockoutRiskTagType" size="small">
                        {{ inventoryCardView.stockoutRiskLabel }}
                      </el-tag>
                    </el-descriptions-item>
                    <el-descriptions-item label="负责人">
                      {{ inventoryCardView.owner }}
                    </el-descriptions-item>
                    <el-descriptions-item label="口径">
                      {{ inventoryCardView.notes.join('；') }}
                    </el-descriptions-item>
                  </el-descriptions>
                  <el-table :data="inventoryCardView.options" size="small" stripe class="block-gap-top">
                    <el-table-column prop="action" label="备选动作" min-width="200" />
                    <el-table-column prop="impact" label="影响说明" min-width="300" />
                    <el-table-column prop="owner" label="负责人" min-width="110" />
                  </el-table>
                </template>

                <template v-if="brandView">
                  <p class="section-label">品牌词与非品牌词分离</p>
                  <el-alert
                    v-if="!brandView.applicable"
                    :title="brandView.note"
                    type="info"
                    :closable="false"
                    class="block-gap"
                  />
                  <template v-else>
                    <el-alert :title="brandView.note" type="info" :closable="false" class="block-gap" />
                    <ul class="plain-list">
                      <li v-for="item in brandView.interpretation" :key="item">{{ item }}</li>
                    </ul>
                    <p class="hint">所需补充证据：{{ brandView.evidenceRequired.join('、') }}</p>
                    <el-table :data="brandView.rows" size="small" stripe>
                      <el-table-column prop="currency" label="币种" min-width="70" />
                      <el-table-column prop="window" label="归因窗口" min-width="90" />
                      <el-table-column prop="segment" label="分组" min-width="90" />
                      <el-table-column prop="groupCount" label="分组数" min-width="80" align="right" />
                      <el-table-column prop="spend" label="花费" min-width="100" align="right" />
                      <el-table-column prop="attributedSales" label="归因销售" min-width="110" align="right" />
                      <el-table-column prop="acos" label="ACOS" min-width="85" align="right" />
                      <el-table-column prop="roas" label="ROAS" min-width="80" align="right" />
                      <el-table-column prop="rowMeanAcos" label="错误行均值 ACOS" min-width="130" align="right" />
                    </el-table>
                  </template>
                </template>

                <template v-if="searchTermView">
                  <p class="section-label">搜索词审核边界</p>
                  <el-alert
                    :title="`${searchTermView.statusLabel}：${searchTermView.note}`"
                    :description="searchTermView.escalation"
                    :type="searchTermView.statusTagType === 'warning' ? 'warning' : 'info'"
                    :closable="false"
                    class="block-gap"
                  />
                  <el-table :data="searchTermView.rows" size="small" stripe>
                    <el-table-column prop="term" label="搜索词" min-width="180" />
                    <el-table-column prop="statusLabel" label="审核结论" min-width="130" />
                    <el-table-column prop="flags" label="合规线索" min-width="220" />
                    <el-table-column prop="note" label="说明" min-width="280" show-overflow-tooltip />
                  </el-table>
                </template>

                <el-alert
                  v-for="(note, index) in decisionResult.notes || []"
                  :key="`${index}-${note}`"
                  :title="note"
                  type="info"
                  :closable="false"
                  class="block-gap"
                />
              </template>
              <el-empty
                v-else
                description="点击「生成诊断与决策」查看诊断方向与经营模式决策"
                :image-size="56"
              />
              <p class="hint decision-explain-hint">
                解释优先调用 LLM 生成；未启用、调用失败、空结果或数字校验不通过时降级为确定性模板兜底，不改数字。
              </p>
            </el-card>
          </template>
        </div>
      </el-tab-pane>

      <el-tab-pane label="实验单" name="experiments">
        <div class="tab-body">
          <el-card v-if="canRun" shadow="never">
            <template #header>
              <strong>新建单变量实验单（只生成建议与审批记录，平台不执行广告修改）</strong>
            </template>
            <div v-if="experimentError" class="inline-error" role="alert">
              <span>提交实验单失败：{{ experimentError }}</span>
            </div>
            <div class="demo-cases">
              <span class="demo-label">演示案例（点击填入）：</span>
              <el-button
                v-for="item in ADS_EXPERIMENT_DEMO_CASES"
                :key="item.key"
                size="small"
                plain
                @click="applyExperimentDemo(item)"
              >
                {{ item.label }}
              </el-button>
            </div>
            <el-form
              :model="experimentForm"
              label-position="top"
              class="experiment-form"
              @submit.prevent="handleCreateExperiment"
            >
              <el-form-item label="实验对象类型" :error="experimentErrors.objectType">
                <el-select v-model="experimentForm.objectType" class="full-width">
                  <el-option
                    v-for="option in ADS_OBJECT_TYPE_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item label="实验对象" :error="experimentErrors.objectKey">
                <el-input v-model="experimentForm.objectKey" placeholder="如关键词/活动/搜索词" />
              </el-form-item>
              <el-form-item label="活动 ID（可选）">
                <el-input v-model="experimentForm.campaignId" placeholder="可选" clearable />
              </el-form-item>
              <el-form-item label="现状" :error="experimentErrors.currentState">
                <el-input v-model="experimentForm.currentState" placeholder="如 ACOS 24%，点击 120" />
              </el-form-item>
              <el-form-item label="唯一主因素" :error="experimentErrors.changeFactor">
                <el-select v-model="experimentForm.changeFactor" class="full-width">
                  <el-option
                    v-for="option in ADS_CHANGE_FACTOR_OPTIONS"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </el-form-item>
              <el-form-item label="唯一主改动" :error="experimentErrors.primaryChange">
                <el-input v-model="experimentForm.primaryChange" placeholder="一次只改一个主因素" />
              </el-form-item>
              <el-form-item label="主指标" :error="experimentErrors.primaryMetric">
                <el-input v-model="experimentForm.primaryMetric" placeholder="如 acos / roas" />
              </el-form-item>
              <el-form-item label="守护指标（逗号分隔）" :error="experimentErrors.guardrailMetrics">
                <el-input v-model="experimentForm.guardrailMetrics" placeholder="clicks, attributed_orders" />
              </el-form-item>
              <el-form-item label="预算上限（分）" :error="experimentErrors.budgetCapCents">
                <el-input-number v-model="experimentForm.budgetCapCents" :min="0" :step="1000" class="full-width" />
              </el-form-item>
              <el-form-item label="停止线" :error="experimentErrors.stopLine">
                <el-input v-model="experimentForm.stopLine" placeholder="如点击连续 3 天下降 30%" />
              </el-form-item>
              <el-form-item label="负责人" :error="experimentErrors.owner">
                <el-input v-model="experimentForm.owner" placeholder="负责人" />
              </el-form-item>
              <el-form-item label="回退动作" :error="experimentErrors.rollbackAction">
                <el-input v-model="experimentForm.rollbackAction" placeholder="如恢复原竞价" />
              </el-form-item>
              <el-form-item label="为什么改" :error="experimentErrors.reason">
                <el-input
                  v-model="experimentForm.reason"
                  placeholder="如降低无效花费，提升 ACOS 表现"
                />
              </el-form-item>
              <el-form-item label="观察多久" :error="experimentErrors.observationWindow">
                <el-input
                  v-model="experimentForm.observationWindow"
                  placeholder="如观察 7 天，期间不做其他改动"
                />
              </el-form-item>
              <el-form-item label="干扰说明（逗号分隔，可选）">
                <el-input v-model="experimentForm.interferenceNotes" placeholder="如 大促, 缺货" />
              </el-form-item>
              <el-form-item label="观察限制（逗号分隔，可选）">
                <el-input v-model="experimentForm.observationLimits" placeholder="留空使用默认观察限制" />
              </el-form-item>
              <el-form-item label=" " class="filter-actions">
                <el-button type="primary" native-type="submit" :loading="experimentSubmitting">
                  提交实验单
                </el-button>
              </el-form-item>
            </el-form>
          </el-card>

          <el-card shadow="never">
            <template #header>
              <div class="card-header">
                <strong>实验单列表</strong>
                <el-button size="small" :loading="experimentLoading" @click="loadExperiments">
                  刷新
                </el-button>
              </div>
            </template>
            <div v-if="experimentListError" class="inline-error" role="alert">
              <span>加载实验单失败：{{ experimentListError }}</span>
              <el-button size="small" @click="loadExperiments">重新加载</el-button>
            </div>
            <template v-else>
              <el-table
                v-if="experimentRows.length"
                v-loading="experimentLoading"
                :data="experimentRows"
                size="small"
                stripe
              >
                <el-table-column prop="experimentId" label="实验单" min-width="150" show-overflow-tooltip />
                <el-table-column prop="objectLabel" label="对象" min-width="170" show-overflow-tooltip />
                <el-table-column prop="factorLabel" label="主因素" min-width="80" />
                <el-table-column prop="primaryChange" label="唯一主改动" min-width="200" show-overflow-tooltip />
                <el-table-column label="状态" min-width="90">
                  <template #default="{ row }">
                    <el-tag :type="row.statusTagType" size="small">{{ row.statusLabel }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="owner" label="负责人" min-width="90" />
                <el-table-column prop="createdBy" label="创建人" min-width="80" />
                <el-table-column prop="createdAt" label="创建时间" min-width="160" />
                <el-table-column label="操作" min-width="230" fixed="right">
                  <template #default="{ row }">
                    <el-button link type="primary" @click="openExperiment(row.experimentId)">查看</el-button>
                    <el-button
                      v-if="canApprove && row.status === 'pending_approval'"
                      link
                      type="success"
                      :loading="actingId === row.experimentId"
                      @click="decideExperiment(row, true)"
                    >
                      通过
                    </el-button>
                    <el-button
                      v-if="canApprove && row.status === 'pending_approval'"
                      link
                      type="danger"
                      :loading="actingId === row.experimentId"
                      @click="decideExperiment(row, false)"
                    >
                      驳回
                    </el-button>
                    <el-button link type="warning" @click="attemptExecute(row)">尝试执行</el-button>
                  </template>
                </el-table-column>
              </el-table>
              <el-empty v-else-if="!experimentLoading" description="暂无实验单" :image-size="56" />
              <div v-if="experimentTotal > 0" class="pagination-bar">
                <el-pagination
                  :current-page="experimentPage"
                  :page-size="experimentPageSize"
                  :total="experimentTotal"
                  layout="total, prev, pager, next"
                  background
                  @current-change="handleExperimentPageChange"
                />
              </div>
              <el-alert
                title="平台不执行真实广告修改：未审批的实验单尝试执行会被拒绝；审批通过后仍需外部人工在广告平台操作。"
                type="info"
                :closable="false"
                class="block-gap"
              />
            </template>
          </el-card>

          <el-card v-if="selectedExperiment" shadow="never">
            <template #header>
              <strong>实验单详情：{{ selectedExperiment.experimentId }}</strong>
            </template>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item label="对象">
                {{ selectedExperiment.objectType }} / {{ selectedExperiment.objectKey }}
              </el-descriptions-item>
              <el-descriptions-item label="活动 ID">{{ selectedExperiment.campaignId || '—' }}</el-descriptions-item>
              <el-descriptions-item label="现状">{{ selectedExperiment.currentState }}</el-descriptions-item>
              <el-descriptions-item label="唯一主因素">
                {{ selectedExperiment.changeFactor }}
              </el-descriptions-item>
              <el-descriptions-item label="唯一主改动">{{ selectedExperiment.primaryChange }}</el-descriptions-item>
              <el-descriptions-item label="主指标">{{ selectedExperiment.primaryMetric }}</el-descriptions-item>
              <el-descriptions-item label="守护指标">
                {{ (selectedExperiment.guardrailMetrics || []).join('、') || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="预算上限（分）">
                {{ selectedExperiment.budgetCapCents }}
              </el-descriptions-item>
              <el-descriptions-item label="停止线">{{ selectedExperiment.stopLine }}</el-descriptions-item>
              <el-descriptions-item label="负责人">{{ selectedExperiment.owner }}</el-descriptions-item>
              <el-descriptions-item label="回退动作">{{ selectedExperiment.rollbackAction }}</el-descriptions-item>
              <el-descriptions-item label="为什么改">
                {{ selectedExperiment.reason || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="观察多久">
                {{ selectedExperiment.observationWindow || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="状态">
                {{ selectedExperiment.status }}
              </el-descriptions-item>
              <el-descriptions-item label="干扰说明">
                {{ (selectedExperiment.interferenceNotes || []).join('、') || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="观察限制" :span="2">
                {{ (selectedExperiment.observationLimits || []).join('；') || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="创建人">{{ selectedExperiment.createdBy }}</el-descriptions-item>
              <el-descriptions-item label="审批人">
                {{ selectedExperiment.decidedBy || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="审批备注" :span="2">
                {{ selectedExperiment.decisionNote || '—' }}
              </el-descriptions-item>
            </el-descriptions>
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
  fetchAdExperiment,
  fetchAdExperiments,
  rejectAdExperiment
} from '@/api/adsOperations'
import { fetchDemoDecision } from '@/api/supplyChain'
import { fetchAnalyses, fetchAnalysis } from '@/api/profitRecon'
import { useUserStore } from '@/stores/user'
import { formatDateTime } from '@/utils/format'
import {
  ADS_CHANGE_FACTOR_OPTIONS,
  ADS_CURRENCY_OPTIONS,
  ADS_DIMENSION_OPTIONS,
  ADS_DEMO_CASES,
  ADS_DECISION_DEMO_CASES,
  ADS_EXPERIMENT_DEMO_CASES,
  ADS_OBJECT_TYPE_OPTIONS,
  ADS_OPERATING_MODE_OPTIONS,
  ADS_WINDOW_OPTIONS,
  applyInventoryPrefill,
  buildAnalysisListRows,
  buildBlockedRows,
  buildBrandSeparationView,
  buildBudgetCapRows,
  buildContributionPrefillFromProfit,
  hasInventoryPrefillValues,
  buildDecisionPayload,
  buildDiagnosisRows,
  buildDrilldownPayload,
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
const activeTab = ref('analysis')
const demoMode = ref(false)

/** 切换广告分析数据源（真实 ERP / 本地演示模拟数据），并清空当前结果。 */
function toggleDemoMode() {
  demoMode.value = !demoMode.value
  result.value = null
  decisionResult.value = null
  errorMessage.value = ''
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

onMounted(() => {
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
