<template>
  <div class="profit-recon">
    <!-- 顶部标题栏 -->
    <header class="page-head">
      <h1>利润与对账分析</h1>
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

    <!-- 三页签入口 -->
    <el-tabs v-model="activeTab" class="profit-tabs" @tab-click="onTabChange">
      <el-tab-pane label="SKU 利润桥" name="bridge" />
      <el-tab-pane label="结算对账" name="reconciliation" />
      <el-tab-pane label="历史与口径版本" name="history" />
    </el-tabs>

    <!-- 利润桥页签 -->
    <section v-if="activeTab === 'bridge'" class="tab-section">
      <div class="section-head">
        <div>
          <h2>SKU 利润桥</h2>
          <p>输入 SKU 与日期区间，计算净销售、贡献利润、贡献率与扣费范围表。</p>
        </div>
        <el-button :loading="bridgeLoading" @click="runBridge">运行利润桥</el-button>
      </div>
      <el-form :model="bridgeForm" :inline="true" class="filter-form">
        <el-form-item label="SKU">
          <el-input
            v-model="bridgeForm.skusInput"
            placeholder="逗号分隔多个 SKU"
            clearable
            style="width: 320px"
          />
        </el-form-item>
        <el-form-item label="起始日">
          <el-date-picker
            v-model="bridgeForm.start"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="留空按默认近 30 天"
          />
        </el-form-item>
        <el-form-item label="截止日">
          <el-date-picker
            v-model="bridgeForm.end"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="留空按默认近 30 天"
          />
        </el-form-item>
      </el-form>
      <div class="demo-cases">
        <div class="demo-row">
          <span class="demo-label">演示案例（点击填入）：</span>
          <el-button
            v-for="item in bridgeDemoCases"
            :key="item.key"
            size="small"
            plain
            :title="item.note"
            @click="applyBridgeDemo(item)"
          >
            {{ item.label }}
          </el-button>
        </div>
      </div>
      <div v-if="bridgeError" class="error-block" role="alert">
        {{ bridgeError }}
      </div>
      <ProfitBridgeResult v-if="bridgeResult" :record="bridgeResult" />
      <div v-else-if="!bridgeLoading" class="empty-block">
        <el-empty description="输入 SKU 与日期后运行利润桥" />
      </div>

      <!-- FR-053 敏感性分析（复用上方 SKU 与日期区间） -->
      <div class="sensitivity-panel">
        <div class="section-head">
          <div>
            <h3>敏感性分析（单因素）</h3>
            <p>复用上方 SKU 与日期区间；正数表示费用/成本增加，负数表示减少，留空不列入对比。</p>
          </div>
          <el-button type="warning" plain :loading="sensitivityLoading" @click="runSensitivity">
            运行敏感性分析
          </el-button>
        </div>
        <el-form :inline="true" class="filter-form">
          <el-form-item label="广告费变动">
            <el-input-number
              v-model="sensitivityForm.advertising"
              :step="10"
              controls-position="right"
              placeholder="如 50"
            />
          </el-form-item>
          <el-form-item label="退款变动">
            <el-input-number
              v-model="sensitivityForm.refund"
              :step="10"
              controls-position="right"
              placeholder="如 50"
            />
          </el-form-item>
          <el-form-item label="成本变动">
            <el-input-number
              v-model="sensitivityForm.cost"
              :step="10"
              controls-position="right"
              placeholder="如 50"
            />
          </el-form-item>
        </el-form>
        <div v-if="sensitivityError" class="error-block" role="alert">
          {{ sensitivityError }}
        </div>
        <SensitivityResult v-if="sensitivityResult" :record="sensitivityResult" />
      </div>
    </section>

    <!-- 结算对账页签 -->
    <section v-if="activeTab === 'reconciliation'" class="tab-section">
      <div class="section-head">
        <div>
          <h2>结算对账</h2>
          <p>输入 SKU 与日期区间，按订单号逐单核对应收，识别差异与未匹配项。</p>
        </div>
        <el-button :loading="reconLoading" @click="runReconciliation">运行对账</el-button>
      </div>
      <el-form :model="reconForm" :inline="true" class="filter-form">
        <el-form-item label="SKU">
          <el-input
            v-model="reconForm.skusInput"
            placeholder="逗号分隔多个 SKU"
            clearable
            style="width: 320px"
          />
        </el-form-item>
        <el-form-item label="起始日">
          <el-date-picker
            v-model="reconForm.start"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="留空按默认当前自然月"
          />
        </el-form-item>
        <el-form-item label="截止日">
          <el-date-picker
            v-model="reconForm.end"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="留空按默认当前自然月"
          />
        </el-form-item>
      </el-form>
      <div class="demo-cases">
        <div class="demo-row">
          <span class="demo-label">演示案例（点击填入）：</span>
          <el-button
            v-for="item in reconDemoCases"
            :key="item.key"
            size="small"
            plain
            :title="item.note"
            @click="applyReconDemo(item)"
          >
            {{ item.label }}
          </el-button>
        </div>
      </div>
      <div v-if="reconError" class="error-block" role="alert">
        {{ reconError }}
      </div>
      <ReconciliationResult v-if="reconResult" :record="reconResult" />
      <div v-else-if="!reconLoading" class="empty-block">
        <el-empty description="输入 SKU 与日期后运行对账" />
      </div>
    </section>

    <!-- 历史与口径版本页签 -->
    <section v-if="activeTab === 'history'" class="tab-section">
      <div class="section-head">
        <div>
          <h2>历史与口径版本</h2>
          <p>按类型筛选，查看版本对比、解释、财务确认与月末回刷。</p>
        </div>
      </div>
      <el-form :inline="true" class="filter-form">
        <el-form-item label="类型">
          <el-select
            v-model="historyQuery.analysisType"
            clearable
            placeholder="全部"
            class="history-type-select"
          >
            <el-option label="利润桥" value="profit_bridge" />
            <el-option label="结算对账" value="reconciliation" />
            <el-option label="敏感性分析" value="sensitivity" />
          </el-select>
        </el-form-item>
        <el-form-item label="每页">
          <el-select v-model.number="historyQuery.pageSize" class="history-size-select">
            <el-option :value="10">10</el-option>
            <el-option :value="20">20</el-option>
            <el-option :value="50">50</el-option>
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="loadHistory">查询</el-button>
          <el-button @click="resetHistory">重置</el-button>
        </el-form-item>
      </el-form>
      <div v-if="historyError" class="error-block" role="alert">
        {{ historyError }}
      </div>
      <HistoryList
        :items="historyItems"
        :total="historyTotal"
        :page="historyQuery.page"
        :page-size="historyQuery.pageSize"
        :loading="historyLoading"
        :can-delete="canDelete"
        @change-page="onHistoryPage"
        @select="onHistorySelect"
        @delete="onHistoryDelete"
      />
      <AnalysisDetail
        v-if="selectedId"
        :id="selectedId"
        @close="selectedId = null"
        @updated="onAnalysisUpdated"
      />
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createAnalysis,
  deleteAnalysis,
  fetchAnalyses
} from '@/api/profitRecon'
import ProfitBridgeResult from './ProfitBridgeResult.vue'
import ReconciliationResult from './ReconciliationResult.vue'
import SensitivityResult from './SensitivityResult.vue'
import HistoryList from './HistoryList.vue'
import AnalysisDetail from './AnalysisDetail.vue'
import { useUserStore } from '@/stores/user'
import {
  PROFIT_DEMO_CASES,
  buildAnalysisRows,
  canDeleteAnalysis
} from '@/utils/profitRecon'

const route = useRoute()
const store = useUserStore()
const activeTab = ref('bridge')
const selectedId = ref(null)
const demoMode = ref(false)
const canDelete = computed(() => canDeleteAnalysis(store.role))

/** 切换利润与对账数据源（真实 ERP / 本地演示模拟数据），并清空当前页面旧结果。 */
function toggleDemoMode() {
  demoMode.value = !demoMode.value
  bridgeResult.value = null
  bridgeError.value = ''
  reconResult.value = null
  reconError.value = ''
  sensitivityResult.value = null
  sensitivityError.value = ''
}

// 支持通过查询参数或路径参数打开详情
watch(
  () => route.query.id || route.params.analysisId,
  (id) => { if (id) { selectedId.value = String(id); activeTab.value = 'history' } },
  { immediate: true }
)

// 利润桥
const bridgeForm = ref({ skusInput: '', start: null, end: null })
const bridgeResult = ref(null)
const bridgeLoading = ref(false)
const bridgeError = ref('')
const bridgeDemoCases = PROFIT_DEMO_CASES.filter((item) => item.tab === 'bridge')

/**
 * 填入利润桥演示案例（SKU 与日期区间），清空当前错误和旧结果。
 *
 * @param {{ sku: string, start: string, end: string }} item 演示案例。
 * @returns {void}
 */
function applyBridgeDemo(item) {
  bridgeForm.value = { skusInput: item.sku, start: item.start, end: item.end }
  bridgeError.value = ''
  bridgeResult.value = null
}

function runBridge() {
  const skus = splitSkus(bridgeForm.value.skusInput)
  if (!skus.length) {
    bridgeError.value = '至少输入 1 个 SKU'
    return
  }
  bridgeError.value = ''
  bridgeLoading.value = true
  const payload = {
    analysisType: 'profit_bridge',
    skus,
    start: bridgeForm.value.start,
    end: bridgeForm.value.end,
    demoData: demoMode.value
  }
  createAnalysis(payload)
    .then((data) => { bridgeResult.value = data; ElMessage.success('利润桥已生成') })
    .catch((err) => { bridgeError.value = err?.message || '利润桥运行失败' })
    .finally(() => { bridgeLoading.value = false })
}

// 对账
const reconForm = ref({ skusInput: '', start: null, end: null })
const reconResult = ref(null)
const reconLoading = ref(false)
const reconError = ref('')
const reconDemoCases = PROFIT_DEMO_CASES.filter((item) => item.tab === 'reconciliation')

/**
 * 填入对账演示案例（SKU 与日期区间），清空当前错误和旧结果。
 *
 * @param {{ sku: string, start: string, end: string }} item 演示案例。
 * @returns {void}
 */
function applyReconDemo(item) {
  reconForm.value = { skusInput: item.sku, start: item.start, end: item.end }
  reconError.value = ''
  reconResult.value = null
}

function runReconciliation() {
  const skus = splitSkus(reconForm.value.skusInput)
  if (!skus.length) {
    reconError.value = '至少输入 1 个 SKU'
    return
  }
  reconError.value = ''
  reconLoading.value = true
  const payload = {
    analysisType: 'reconciliation',
    skus,
    start: reconForm.value.start,
    end: reconForm.value.end,
    demoData: demoMode.value
  }
  createAnalysis(payload)
    .then((data) => { reconResult.value = data; ElMessage.success('对账已生成') })
    .catch((err) => { reconError.value = err?.message || '对账运行失败' })
    .finally(() => { reconLoading.value = false })
}

// 历史
const historyQuery = ref({ analysisType: null, page: 1, pageSize: 20 })
const historyItems = ref([])
const historyTotal = ref(0)
const historyLoading = ref(false)
const historyError = ref('')

function loadHistory() {
  historyError.value = ''
  historyLoading.value = true
  const params = {
    page: historyQuery.value.page,
    pageSize: historyQuery.value.pageSize
  }
  if (historyQuery.value.analysisType) params.analysisType = historyQuery.value.analysisType
  fetchAnalyses(params)
    .then((page) => {
      historyItems.value = buildAnalysisRows(page.items || [])
      historyTotal.value = page.total ?? 0
    })
    .catch((err) => { historyError.value = err?.message || '加载历史失败' })
    .finally(() => { historyLoading.value = false })
}

function onHistoryPage(page) {
  historyQuery.value.page = page
  loadHistory()
}

function resetHistory() {
  historyQuery.value = { analysisType: null, page: 1, pageSize: 20 }
  loadHistory()
}

function onHistorySelect(id) {
  selectedId.value = id
}

/**
 * 删除一条利润分析历史及其整条回刷版本链（仅 planner，二次确认）。
 *
 * @param {{ id: string }} row 历史列表行。
 * @returns {Promise<void>}
 */
async function onHistoryDelete(row) {
  if (!canDelete.value) return
  const id = String(row?.id || '')
  if (!id) return
  try {
    await ElMessageBox.confirm(
      `确认删除分析记录 ${id}？会一并删除同一回刷版本链上的全部版本。`,
      '删除分析历史',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    const res = await deleteAnalysis(id, { silent: true })
    const deletedIds = Array.isArray(res?.deletedIds) ? res.deletedIds : [id]
    if (selectedId.value && deletedIds.includes(selectedId.value)) {
      selectedId.value = null
    }
    if (historyQuery.value.page > 1 && historyItems.value.length === 1) {
      historyQuery.value.page -= 1
    }
    loadHistory()
    ElMessage.success(`已删除分析记录（共 ${res?.deletedCount ?? deletedIds.length} 条）`)
  } catch (err) {
    ElMessage.error(err?.message || '删除分析记录失败')
  }
}

function onAnalysisUpdated(updated) {
  // 历史列表同步刷新（保持列表行已格式化）
  const idx = historyItems.value.findIndex((i) => i.id === updated.id)
  if (idx >= 0) historyItems.value.splice(idx, 1, buildAnalysisRows([updated])[0])
}

function onTabChange(tab) {
  if (tab.paneName === 'history' && !historyItems.value.length) loadHistory()
}

function splitSkus(input) {
  if (!input) return []
  return input
    .split(',')
    .map((s) => String(s).trim())
    .filter((s) => s.length)
}

// 敏感性分析
const sensitivityForm = ref({ advertising: 50, refund: 50, cost: 50 })
const sensitivityResult = ref(null)
const sensitivityLoading = ref(false)
const sensitivityError = ref('')
const SENSITIVITY_FACTORS = ['advertising', 'refund', 'cost']

function runSensitivity() {
  const skus = splitSkus(bridgeForm.value.skusInput)
  if (!skus.length) {
    sensitivityError.value = '至少输入 1 个 SKU'
    return
  }
  const adjustments = SENSITIVITY_FACTORS.filter(
    (factor) =>
      sensitivityForm.value[factor] !== null &&
      sensitivityForm.value[factor] !== undefined &&
      sensitivityForm.value[factor] !== ''
  ).map((factor) => ({ factor, delta: String(sensitivityForm.value[factor]) }))
  if (!adjustments.length) {
    sensitivityError.value = '至少填写 1 个单因素变动量'
    return
  }
  sensitivityError.value = ''
  sensitivityLoading.value = true
  const payload = {
    analysisType: 'sensitivity',
    skus,
    start: bridgeForm.value.start,
    end: bridgeForm.value.end,
    adjustments,
    demoData: demoMode.value
  }
  createAnalysis(payload)
    .then((data) => {
      sensitivityResult.value = data
      ElMessage.success('敏感性分析已生成')
    })
    .catch((err) => {
      sensitivityError.value = err?.message || '敏感性分析运行失败'
    })
    .finally(() => {
      sensitivityLoading.value = false
    })
}

onMounted(() => {})
</script>

<style scoped>
.profit-recon {
  padding: 24px;
  min-height: 100vh;
  background: #f5f7fa;
}
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}
.page-head h1 {
  font-size: 22px;
  margin: 0 0 4px;
  color: #1f2430;
}
.page-head p {
  font-size: 13px;
  color: #7c879b;
  margin: 0;
}
.profit-tabs :deep(.el-tabs__header) {
  margin-bottom: 16px;
}
.tab-section {
  background: #fff;
  border-radius: 8px;
  padding: 20px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}
.demo-cases {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 4px 0 14px;
}
.demo-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.demo-label {
  color: #7c879b;
  font-size: 12px;
}
.demo-row :deep(.el-button + .el-button) {
  margin-left: 0;
}
.section-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 16px;
  gap: 16px;
}
.section-head h2 {
  font-size: 17px;
  margin: 0 0 4px;
  color: #1f2430;
}
.section-head p {
  font-size: 13px;
  color: #7c879b;
  margin: 0;
}
.filter-form {
  margin-bottom: 16px;
}
.history-type-select {
  width: 180px;
}
.history-size-select {
  width: 100px;
}
.error-block {
  padding: 10px 14px;
  border-radius: 6px;
  background: #fef0f0;
  color: #f56c6c;
  font-size: 13px;
  margin-bottom: 12px;
  border: 1px solid #fbc4c4;
}
.empty-block {
  padding: 40px 0;
}
.sensitivity-panel {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px dashed #dcdfe6;
}
.sensitivity-panel h3 {
  font-size: 16px;
  margin: 0 0 4px;
  color: #1f2430;
}
</style>
