<template>
  <div class="decision-page">
    <header class="page-header">
      <h2>补货决策</h2>
    </header>

    <el-card shadow="never" class="query-card">
      <el-form :model="form" label-position="top" class="query-form" @submit.prevent="handlePreview">
        <el-form-item label="商品 SKU">
          <el-input v-model="form.sku" placeholder="留空使用后端默认 SKU" clearable />
        </el-form-item>
        <el-form-item label="观察日">
          <el-date-picker
            v-model="form.asOf"
            type="date"
            value-format="YYYY-MM-DD"
            format="YYYY-MM-DD"
            placeholder="选择观察日（可选历史日期）"
            clearable
            class="full-width"
          />
        </el-form-item>
        <el-form-item label=" " class="query-actions">
          <el-button type="primary" native-type="submit" :loading="loading">试算</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never" class="candidate-card">
      <template #header>
        <div class="card-header candidate-header">
          <div class="candidate-heading">
            <strong>待补货 SKU 推荐</strong>
          </div>
          <div class="candidate-actions">
            <el-button @click="openHistory">扫描历史</el-button>
            <el-button :loading="candidatesLoading" :disabled="scanning" @click="loadCandidates">
              刷新
            </el-button>
            <el-button
              v-if="canRun"
              type="primary"
              :loading="scanning"
              :disabled="scanning || candidatesLoading"
              @click="startScan"
            >
              立即扫描
            </el-button>
          </div>
        </div>
      </template>
      <div class="schedule-bar">
        <div class="schedule-info">
          <span class="schedule-title">定时扫描</span>
          <template v-if="scheduleError">
            <span class="schedule-error">定时配置加载失败：{{ scheduleError }}</span>
            <el-button link type="primary" size="small" @click="loadSchedule">重新加载</el-button>
          </template>
          <template v-else-if="scheduleView">
            <el-tag :type="scheduleView.statusTagType" size="small">{{ scheduleView.statusLabel }}</el-tag>
            <span>每日 {{ scheduleView.dailyTime }}</span>
            <span>观察日：{{ scheduleView.asOfLabel }}</span>
            <span>下次执行：{{ scheduleView.nextRunAtLabel }}</span>
            <span class="schedule-updated">
              最近修改：{{ scheduleView.updatedBy }} · {{ scheduleView.updatedAt }}
            </span>
          </template>
          <span v-else class="candidate-hint">正在读取定时扫描配置...</span>
        </div>
        <el-button v-if="canManageSchedule" size="small" @click="openScheduleDialog">设置</el-button>
      </div>
      <div v-if="candidateError" class="inline-error" role="alert">
        <span>获取待补货 SKU 失败：{{ candidateError }}</span>
        <el-button size="small" @click="loadCandidates">重新加载</el-button>
      </div>
      <template v-else>
        <div class="candidate-filter-row">
          <span class="candidate-hint">仅展示有决策结果的 SKU（建议补货 / 无需补货 / 已停止）</span>
          <el-select
            v-model="candidateStatusFilter"
            size="small"
            class="candidate-status-select"
            placeholder="全部状态"
            aria-label="推荐状态筛选"
            @change="handleCandidateStatusChange"
          >
            <el-option
              v-for="option in CANDIDATE_STATUS_OPTIONS"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </div>
        <el-table
          v-if="candidateRows.length"
          v-loading="candidatesLoading"
          :data="candidateRows"
          size="small"
          stripe
        >
          <el-table-column prop="sku" label="商品 SKU" min-width="140" show-overflow-tooltip />
          <el-table-column label="状态" min-width="100">
            <template #default="{ row }">
              <el-tag :type="row.statusTagType" size="small" disable-transitions>
                {{ row.statusLabel }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="补货决策" min-width="100">
            <template #default="{ row }">
              <el-tag :type="row.decisionTagType" size="small" effect="plain" disable-transitions>
                {{ row.decisionLabel }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column
            prop="reasonText"
            label="停止/失败原因"
            min-width="150"
            show-overflow-tooltip
          />
          <el-table-column prop="suggestedQty" label="建议补货量" min-width="100" align="right" />
          <el-table-column prop="dailyAvg" label="日均销量" min-width="90" align="right" />
          <el-table-column prop="netGap" label="净缺口" min-width="90" align="right" />
          <el-table-column prop="cargoValue" label="货值" min-width="100" align="right" />
          <el-table-column prop="riskLevel" label="风险等级" min-width="80" show-overflow-tooltip />
          <el-table-column prop="approvalRoute" label="审批路由" min-width="100" show-overflow-tooltip />
          <el-table-column
            prop="recommendedSupplier"
            label="推荐供应商"
            min-width="120"
            show-overflow-tooltip
          />
          <el-table-column prop="statusText" label="ERP 状态" min-width="100" show-overflow-tooltip />
          <el-table-column
            prop="suggestedPurchaseDate"
            label="建议补货日期"
            min-width="120"
            show-overflow-tooltip
          />
          <el-table-column label="操作" min-width="190" align="center">
            <template #default="{ row }">
              <el-button link type="primary" title="填入 SKU 与观察日" @click="fillCandidate(row)">
                填入
              </el-button>
              <el-button
                v-if="row.decisionGenerated"
                link
                type="primary"
                title="查看已生成的供应链闭环"
                @click="viewCandidateRun(row)"
              >
                查看闭环
              </el-button>
              <el-button
                v-else-if="canRun"
                link
                type="success"
                :loading="generatingSku === row.sku"
                :disabled="Boolean(generatingSku) || scanning"
                title="按扫描快照生成补货决策并进入供应链闭环"
                @click="generateRunFromCandidate(row)"
              >
                生成补货决策
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty
          v-else-if="candidatesLoaded && !candidatesLoading && !scanning"
          :description="candidateEmptyText"
          :image-size="60"
        />
        <p v-else-if="candidatesLoading || scanning" class="candidate-hint">
          {{
            scanning
              ? '正在执行补货扫描，后台可能需要数分钟，请稍候...'
              : '正在读取最近一次扫描结果...'
          }}
        </p>
        <p v-else class="candidate-hint">页面打开后自动读取最近一次成功扫描结果。</p>
        <div v-if="candidateTotal > 0" class="pagination-bar candidate-pagination">
          <el-pagination
            :current-page="candidatePage"
            :page-size="candidatePageSize"
            :page-sizes="PAGE_SIZE_OPTIONS"
            :total="candidateTotal"
            layout="total, sizes, prev, pager, next"
            background
            @current-change="handleCandidatePageChange"
            @size-change="handleCandidateSizeChange"
          />
        </div>
        <div v-if="candidateScan" class="candidate-meta-row">
          <p class="candidate-meta">
            最近成功扫描：{{ candidateScan.finishedAt }}（观察日 {{ candidateScan.asOf }}）；扫描
            {{ candidateScan.scannedCount }} 个 SKU，生成建议 {{ candidateScan.suggestedCount }} 个，无补货
            {{ candidateScan.noReplenishmentCount }} 个，停止 {{ candidateScan.stoppedCount }} 个，失败
            {{ candidateScan.failedCount }} 个；有决策结果 {{ candidateTotal }} 个，已生成补货决策
            {{ candidateGeneratedCount }} 个
          </p>
          <div class="candidate-meta-actions">
            <el-button link type="primary" size="small" @click="openHistory">查看历史</el-button>
            <el-button
              v-if="canRun && candidateScan.failedCount > 0"
              link
              type="warning"
              size="small"
              :disabled="scanning"
              :loading="scanning && retryingScanId === candidateScan.scanId"
              @click="retryFailedScan(candidateScan)"
            >
              重试失败项
            </el-button>
          </div>
        </div>
        <p v-if="scanning && activeScan" class="candidate-meta">
          当前扫描批次 {{ activeScan.scanId }}（观察日 {{ activeScan.asOf }}，{{
            activeScan.statusLabel
          }}）
        </p>
      </template>
    </el-card>

    <el-drawer v-model="historyVisible" title="补货扫描历史" size="75%" class="scan-history-drawer">
      <div class="history-toolbar">
        <el-button size="small" :loading="historyLoading" @click="loadHistory">刷新</el-button>
      </div>
      <div v-if="historyError" class="inline-error" role="alert">
        <span>加载扫描历史失败：{{ historyError }}</span>
        <el-button size="small" @click="loadHistory">重新加载</el-button>
      </div>
      <template v-else>
        <el-table
          v-if="historyRows.length"
          v-loading="historyLoading"
          :data="historyRows"
          size="small"
          stripe
        >
          <el-table-column prop="asOf" label="观察日" min-width="100" />
          <el-table-column prop="finishedAt" label="时间" min-width="160" />
          <el-table-column prop="triggerLabel" label="触发来源" min-width="90" />
          <el-table-column label="状态" min-width="80">
            <template #default="{ row }">
              <el-tag :type="row.statusTagType" size="small">{{ row.statusLabel }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="scannedCount" label="扫描" min-width="60" align="right" />
          <el-table-column prop="suggestedCount" label="建议" min-width="60" align="right" />
          <el-table-column prop="noReplenishmentCount" label="无补货" min-width="70" align="right" />
          <el-table-column prop="stoppedCount" label="停止" min-width="60" align="right" />
          <el-table-column prop="failedCount" label="失败" min-width="60" align="right" />
          <el-table-column label="操作" min-width="240">
            <template #default="{ row }">
              <el-button link type="primary" @click="viewScanItems(row)">查看明细</el-button>
              <el-button
                v-if="canRun && row.failedCount > 0"
                link
                type="warning"
                :disabled="scanning"
                :loading="scanning && retryingScanId === row.scanId"
                @click="retryFailedScan(row)"
              >
                重试失败项
              </el-button>
              <el-button
                v-if="canDeleteScanRole"
                link
                type="danger"
                :disabled="deletingScanId === row.scanId || row.status === 'running'"
                :loading="deletingScanId === row.scanId"
                @click="deleteScanRecord(row)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else-if="!historyLoading" description="暂无扫描批次" :image-size="56" />
        <div v-if="historyTotal > 0" class="pagination-bar">
          <el-pagination
            :current-page="historyPage"
            :page-size="historyPageSize"
            :total="historyTotal"
            layout="total, prev, pager, next"
            background
            @current-change="handleHistoryPageChange"
          />
        </div>
      </template>

      <div v-if="selectedScan" class="history-detail">
        <div class="history-detail-header">
          <div>
            <strong>批次明细：{{ selectedScan.scanId }}</strong>
            <p class="candidate-meta">
              观察日 {{ selectedScan.asOf }} · 触发 {{ selectedScan.triggerLabel }} · 失败
              {{ selectedScan.failedCount }} 个
            </p>
          </div>
          <div class="history-detail-actions">
            <el-select
              v-model="itemStatusFilter"
              size="small"
              class="item-status-select"
              placeholder="全部状态"
              @change="handleItemStatusChange"
            >
              <el-option
                v-for="option in SCAN_ITEM_STATUS_OPTIONS"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-button
              v-if="canRun && selectedScan.failedCount > 0"
              size="small"
              type="warning"
              :disabled="scanning"
              :loading="scanning && retryingScanId === selectedScan.scanId"
              @click="retryFailedScan(selectedScan)"
            >
              重试失败项
            </el-button>
            <el-button size="small" :loading="itemsLoading" @click="loadScanItems">刷新</el-button>
          </div>
        </div>
        <div v-if="itemsError" class="inline-error" role="alert">
          <span>加载明细失败：{{ itemsError }}</span>
          <el-button size="small" @click="loadScanItems">重新加载</el-button>
        </div>
        <template v-else>
          <el-table v-if="itemRows.length" v-loading="itemsLoading" :data="itemRows" size="small" stripe>
            <el-table-column prop="sku" label="商品 SKU" min-width="140" show-overflow-tooltip />
            <el-table-column label="状态" min-width="100">
              <template #default="{ row }">
                <el-tag :type="row.statusTagType" size="small">{{ row.statusLabel }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="suggestedQty" label="建议补货量" min-width="90" align="right" />
            <el-table-column
              prop="recommendedSupplier"
              label="推荐供应商"
              min-width="120"
              show-overflow-tooltip
            />
            <el-table-column prop="reasonText" label="停止/失败原因" min-width="240" show-overflow-tooltip />
          </el-table>
          <p v-else-if="!itemsLoading" class="candidate-hint">该筛选条件下暂无明细。</p>
          <div v-if="itemsTotal > 0" class="pagination-bar">
            <el-pagination
              :current-page="itemsPage"
              :page-size="itemsPageSize"
              :page-sizes="PAGE_SIZE_OPTIONS"
              :total="itemsTotal"
              layout="total, sizes, prev, pager, next"
              background
              @current-change="handleItemsPageChange"
              @size-change="handleItemsSizeChange"
            />
          </div>
        </template>
      </div>
    </el-drawer>

    <el-dialog v-model="scheduleDialogVisible" title="定时扫描设置" width="480px">
      <el-form label-position="top" class="schedule-form" @submit.prevent="saveSchedule">
        <el-form-item label="启用定时扫描">
          <el-switch
            v-model="scheduleForm.enabled"
            active-text="启用"
            inactive-text="暂停"
            inline-prompt
          />
        </el-form-item>
        <el-form-item label="每日执行时间" :error="scheduleErrors.dailyTime">
          <el-input
            v-model="scheduleForm.dailyTime"
            placeholder="HH:MM，如 08:00"
            maxlength="5"
            clearable
          />
        </el-form-item>
        <el-form-item label="定时扫描观察日" :error="scheduleErrors.asOf">
          <el-date-picker
            v-model="scheduleForm.asOf"
            type="date"
            value-format="YYYY-MM-DD"
            format="YYYY-MM-DD"
            placeholder="留空使用配置默认观察日"
            clearable
            class="full-width"
          />
        </el-form-item>
        <p class="hint">暂停期间定时触发会自动跳过且不调用 ERP；手动「立即扫描」不受影响。</p>
        <div v-if="scheduleErrorText" class="inline-error" role="alert">
          <span>{{ scheduleErrorText }}</span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="scheduleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="scheduleSaving" @click="saveSchedule">保存</el-button>
      </template>
    </el-dialog>

    <div v-loading="loading" class="result-area">
      <div v-if="errorMessage && !loading" class="inline-error">
        <span>试算失败：{{ errorMessage }}</span>
        <el-button size="small" @click="retryPreview">重新试算</el-button>
      </div>

      <template v-else-if="preview">
        <el-alert
          v-if="stopAlert.stopped"
          :title="`触发停止条件：${stopAlert.label}`"
          type="error"
          show-icon
          :closable="false"
          description="本次试算未生成补货建议，请根据下方决策明细与解释检查数据后重试。"
          class="stop-alert"
        />

        <DecisionDetail
          :decision="preview"
          :stop-reason="preview.stopCondition || ''"
          title="补货决策明细"
        />

        <el-card shadow="never" class="info-card">
          <template #header>
            <strong>策略判定</strong>
          </template>
          <div class="meta-grid">
            <div class="meta-item">
              <span class="meta-label">策略决策</span>
              <el-tag :type="policySummary.policyDecisionTagType" effect="light" disable-transitions>
                {{ policySummary.policyDecisionLabel }}
              </el-tag>
            </div>
            <div class="meta-item">
              <span class="meta-label">自治档</span>
              <el-tag :type="policySummary.autonomyLevelTagType" effect="light" disable-transitions>
                {{ policySummary.autonomyLevelLabel }}
              </el-tag>
            </div>
            <div class="meta-item">
              <span class="meta-label">策略版本</span>
              <strong class="meta-value">{{ policySummary.policyVersion }}</strong>
            </div>
          </div>
        </el-card>

        <div class="result-grid">
          <el-card shadow="never" class="info-card">
            <template #header>
              <div class="card-header">
                <strong>推荐供应商</strong>
                <el-tag
                  v-if="supplierPanel.hasRecommended"
                  type="success"
                  effect="light"
                  disable-transitions
                >
                  {{ supplierPanel.recommended }}
                </el-tag>
              </div>
            </template>
            <template v-if="supplierPanel.hasRecommended">
              <p class="reason-text">{{ supplierPanel.reason }}</p>
              <p class="hint">
                试算预览仅返回推荐供应商与推荐理由；完整候选供应商评分排名请在运行详情中查看。
              </p>
            </template>
            <el-empty v-else description="未推荐供应商" :image-size="64" />
          </el-card>

          <el-card shadow="never" class="info-card">
            <template #header>
              <strong>决策解释</strong>
            </template>
            <p class="explanation-text">{{ explanationText }}</p>
          </el-card>
        </div>
      </template>

      <el-empty v-else-if="!loading" description="暂无试算结果，请填写条件后点击「试算」" />
    </div>
  </div>
</template>

<script setup>
/**
 * 补货决策页：查询表单调用只读试算接口，展示 19 项决策指标、
 * 策略判定、推荐供应商与理由、决策解释与停止条件高亮；
 * 待补货 SKU 推荐（最近成功批次有决策结果明细：状态筛选/分页/填入/按快照生成补货决策）、
 * 扫描历史（删除/失败重试）与定时扫描配置、手动扫描。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createReplenishmentScan,
  createRunFromScan,
  deleteReplenishmentScan,
  fetchDemoDecision,
  fetchReplenishmentCandidates,
  fetchReplenishmentScan,
  fetchReplenishmentScanItems,
  fetchReplenishmentScans,
  fetchReplenishmentScanSchedule,
  fetchRuns,
  retryFailedReplenishmentScan,
  updateReplenishmentScanSchedule
} from '@/api/supplyChain'
import { useUserStore } from '@/stores/user'
import DecisionDetail from '@/components/DecisionDetail.vue'
import { formatText, todayDateString } from '@/utils/format'
import {
  CANDIDATE_PAGE_SIZE,
  PAGE_SIZE_OPTIONS,
  buildReplenishmentScanPayload,
  canRunDecision,
  validateScanRunForm
} from '@/utils/supplyChain'
import {
  CANDIDATE_STATUS_OPTIONS,
  SCAN_ITEM_STATUS_OPTIONS,
  buildCandidateRows,
  buildPolicySummary,
  applyCandidateDecisionState,
  buildScanHistoryRows,
  buildScanItemRows,
  buildScanScheduleView,
  buildScanSummary,
  buildStopAlert,
  buildSupplierPanel,
  canDeleteScan,
  canManageScanSchedule,
  resolveCandidateFill,
  validateScanScheduleForm
} from '@/utils/decision'

/** 扫描状态轮询间隔（毫秒）。 */
const SCAN_POLL_INTERVAL_MS = 2000

const router = useRouter()
const store = useUserStore()

const form = reactive({
  sku: '',
  asOf: todayDateString()
})
const preview = ref(null)
const loading = ref(false)
const errorMessage = ref('')
// 待补货 SKU 推荐：分页读取最近成功批次中有决策结果的明细（纯数据库查询，页面打开即加载）
const candidatesLoading = ref(false)
const candidateError = ref('')
const candidateRows = ref([])
const candidatesLoaded = ref(false)
const candidateScan = ref(null)
const candidateStatusFilter = ref('')
const candidatePage = ref(1)
const candidatePageSize = ref(CANDIDATE_PAGE_SIZE)
const candidateTotal = ref(0)
// 推荐行「生成补货决策」与历史批次「删除」进行中标识
const generatingSku = ref('')
const deletingScanId = ref('')
// 手动扫描：后台异步执行，轮询批次详情直到完成或失败
const scanning = ref(false)
const activeScan = ref(null)
const retryingScanId = ref('')
// 扫描历史抽屉：批次列表 + 批次明细分页
const historyVisible = ref(false)
const historyLoading = ref(false)
const historyError = ref('')
const historyRows = ref([])
const historyPage = ref(1)
const historyPageSize = 10
const historyTotal = ref(0)
const selectedScan = ref(null)
const itemsLoading = ref(false)
const itemsError = ref('')
const itemRows = ref([])
const itemStatusFilter = ref('')
const itemsPage = ref(1)
const itemsPageSize = ref(10)
const itemsTotal = ref(0)
// 定时扫描配置（GET/PUT）
const schedule = ref(null)
const scheduleLoading = ref(false)
const scheduleError = ref('')
const scheduleDialogVisible = ref(false)
const scheduleSaving = ref(false)
const scheduleForm = reactive({ enabled: false, dailyTime: '08:00', asOf: '' })
const scheduleErrors = ref({})
const scheduleErrorText = ref('')
let unmounted = false
// 记录最近一次试算参数，供失败重试复用
let lastParams = {}

const canRun = computed(() => canRunDecision(store.role))
const canManageSchedule = computed(() => canManageScanSchedule(store.role))
const canDeleteScanRole = computed(() => canDeleteScan(store.role))
const scheduleView = computed(() => buildScanScheduleView(schedule.value))
const stopAlert = computed(() => buildStopAlert(preview.value?.stopCondition))
const policySummary = computed(() => buildPolicySummary(preview.value))
const supplierPanel = computed(() => buildSupplierPanel(preview.value))
const explanationText = computed(() => formatText(preview.value?.explanation))
const candidateEmptyText = computed(() =>
  candidateScan.value
    ? candidateStatusFilter.value
      ? '当前状态筛选下暂无补货决策结果'
      : '最近一次成功扫描未生成补货决策结果'
    : '暂无成功扫描批次，点击「立即扫描」生成补货决策'
)
const candidateGeneratedCount = computed(
  () => candidateRows.value.filter((row) => row.decisionGenerated).length
)

/**
 * 分页读取最近一次成功扫描批次中有决策结果的明细（纯数据库查询，秒开），
 * 并结合已有运行记录标注「补货决策已生成/未生成」；失败时内联展示错误。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function loadCandidates() {
  if (candidatesLoading.value) return
  candidatesLoading.value = true
  candidateError.value = ''
  try {
    const data = await fetchReplenishmentCandidates(
      {
        status: candidateStatusFilter.value,
        page: candidatePage.value,
        pageSize: candidatePageSize.value
      },
      { silent: true }
    )
    let runsData = null
    try {
      runsData = await fetchRuns({ page: 1, pageSize: 100 }, { silent: true })
    } catch {
      runsData = null
    }
    const rows = buildCandidateRows(data)
    const scanSummary = buildScanSummary(data?.scan)
    candidateRows.value = applyCandidateDecisionState(rows, runsData, scanSummary)
    candidateTotal.value = Number(data?.total) || 0
    candidateScan.value = scanSummary
    candidatesLoaded.value = true
  } catch (err) {
    candidateRows.value = []
    candidateTotal.value = 0
    candidateScan.value = null
    candidatesLoaded.value = false
    candidateError.value = err?.message || '请稍后重试'
  } finally {
    candidatesLoading.value = false
  }
}

/**
 * 推荐状态筛选变化：回到第 1 页重新加载。
 *
 * @returns {void}
 */
function handleCandidateStatusChange() {
  candidatePage.value = 1
  loadCandidates()
}

/**
 * 推荐列表翻页。
 *
 * @param {number} nextPage 目标页码。
 * @returns {void}
 */
function handleCandidatePageChange(nextPage) {
  candidatePage.value = nextPage
  loadCandidates()
}

/**
 * 推荐列表每页条数变化：回到第 1 页重新加载。
 *
 * @param {number} size 新每页条数。
 * @returns {void}
 */
function handleCandidateSizeChange(size) {
  candidatePageSize.value = Number(size) || CANDIDATE_PAGE_SIZE
  candidatePage.value = 1
  loadCandidates()
}

/**
 * 以当前观察日手动触发补货扫描（planner/buyer）；创建成功后轮询批次状态并在完成后刷新推荐列表。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function startScan() {
  if (!canRun.value || scanning.value) return
  scanning.value = true
  candidateError.value = ''
  try {
    const payload = buildReplenishmentScanPayload({ asOf: form.asOf })
    const created = await createReplenishmentScan(payload, { silent: true })
    activeScan.value = buildScanSummary(created)
    ElMessage.info('已开始补货扫描，正在后台执行...')
    await waitForScan(created?.scanId)
  } catch (err) {
    candidateError.value = err?.message || '启动扫描失败'
    scanning.value = false
    activeScan.value = null
  }
}

/**
 * 轮询补货扫描批次直到完成或失败；完成后刷新推荐列表。
 *
 * @param {string|undefined} scanId 扫描批次 ID。
 * @returns {Promise<void>} 无返回值。
 */
async function waitForScan(scanId) {
  if (!scanId) {
    scanning.value = false
    return
  }
  try {
    while (!unmounted) {
      const detail = await fetchReplenishmentScan(scanId, { silent: true })
      activeScan.value = buildScanSummary(detail)
      if (detail?.status === 'completed') {
        ElMessage.success('补货扫描完成，已刷新推荐列表')
        candidatePage.value = 1
        await loadCandidates()
        await refreshHistoryAfterScan()
        return
      }
      if (detail?.status === 'failed') {
        ElMessage.error(
          detail?.errorMessage ? `补货扫描失败：${detail.errorMessage}` : '补货扫描失败'
        )
        await refreshHistoryAfterScan()
        return
      }
      await new Promise((resolve) => setTimeout(resolve, SCAN_POLL_INTERVAL_MS))
    }
  } catch (err) {
    ElMessage.error(err?.message || '获取扫描状态失败')
  } finally {
    scanning.value = false
    activeScan.value = null
  }
}

/**
 * 扫描/重试完成后刷新已打开的历史抽屉与批次明细。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function refreshHistoryAfterScan() {
  if (historyVisible.value) await loadHistory()
  if (selectedScan.value) await loadScanItems()
}

/**
 * 重试指定扫描批次的失败 SKU：新建 retry 批次并轮询直至完成，随后刷新推荐/历史。
 *
 * @param {{ scanId?: string, failedCount?: number }|null|undefined} scan 来源扫描批次摘要。
 * @returns {Promise<void>} 无返回值。
 */
async function retryFailedScan(scan) {
  if (!canRun.value || scanning.value) return
  if (!scan || !scan.scanId || !(Number(scan.failedCount) > 0)) {
    ElMessage.info('该扫描批次没有失败 SKU')
    return
  }
  scanning.value = true
  retryingScanId.value = scan.scanId
  try {
    const created = await retryFailedReplenishmentScan(scan.scanId, { silent: true })
    activeScan.value = buildScanSummary(created)
    ElMessage.info('已开始重试失败 SKU，正在后台执行...')
    await waitForScan(created?.scanId)
  } catch (err) {
    ElMessage.error(err?.message || '重试失败项失败')
    scanning.value = false
    activeScan.value = null
  } finally {
    retryingScanId.value = ''
  }
}

/**
 * 查看推荐行已生成的补货决策运行：跳转到供应链闭环页并打开对应运行详情。
 *
 * @param {{ generatedRunId?: string }} row 推荐行。
 * @returns {void}
 */
function viewCandidateRun(row) {
  const runId = formatText(row?.generatedRunId, '')
  if (!runId) return
  router.push({ path: '/supply-chain-loop', query: { runId } })
}

/**
 * 按扫描快照为推荐行生成补货决策并跳转供应链闭环页：二次确认后调用快照创建运行接口。
 * 幂等键自动生成，不向用户展示。
 *
 * @param {{ sku?: string }} row 推荐行。
 * @returns {Promise<void>} 无返回值。
 */
async function generateRunFromCandidate(row) {
  if (!canRun.value || generatingSku.value || scanning.value) return
  const sku = formatText(row?.sku, '')
  const scanId = candidateScan.value?.scanId || ''
  if (!sku) return
  if (!scanId) {
    ElMessage.warning('缺少扫描批次，请先完成一次补货扫描')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认按扫描批次快照为 ${sku} 生成补货决策？将创建补货决策、采购计划（供应商推荐）与采购执行（采购单/审批或自动执行）；不重新读取 ERP，观察日取扫描批次观察日。`,
      '生成补货决策',
      { type: 'warning', confirmButtonText: '确认生成', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  const idempotencyKey = `scan-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  const checked = validateScanRunForm({ sku, idempotencyKey })
  if (!checked.valid) {
    ElMessage.warning(checked.errors.sku || '参数不完整')
    return
  }
  generatingSku.value = sku
  try {
    const created = await createRunFromScan(scanId, checked.payload, { silent: true })
    ElMessage.success(`已生成补货决策运行 ${created?.runId || ''}`)
    if (created?.runId) {
      router.push({
        path: '/supply-chain-loop',
        query: { runId: String(created.runId) }
      })
    }
  } catch (err) {
    ElMessage.error(err?.message || '生成补货决策失败')
  } finally {
    generatingSku.value = ''
  }
}

/**
 * 删除扫描批次及其明细（仅 planner，二次确认）；成功后刷新历史与推荐列表，
 * 若删除的是当前选中批次则清空明细，当前页删空时回退上一页。
 *
 * @param {{ scanId?: string, status?: string }} row 扫描历史行。
 * @returns {Promise<void>} 无返回值。
 */
async function deleteScanRecord(row) {
  if (!canDeleteScanRole.value || deletingScanId.value) return
  const scanId = row?.scanId || ''
  if (!scanId) return
  if (row.status === 'running') {
    ElMessage.warning('扫描正在进行中，无法删除')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认删除扫描批次 ${scanId}？将同时删除该批次全部明细且不可恢复。`,
      '删除扫描记录',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  deletingScanId.value = scanId
  try {
    await deleteReplenishmentScan(scanId, { silent: true })
    ElMessage.success('扫描记录已删除')
    if (selectedScan.value?.scanId === scanId) {
      selectedScan.value = null
      itemRows.value = []
      itemsTotal.value = 0
      itemsError.value = ''
    }
    if (historyRows.value.length === 1 && historyPage.value > 1) {
      historyPage.value -= 1
    }
    candidatePage.value = 1
    await Promise.all([loadHistory(), loadCandidates()])
  } catch (err) {
    ElMessage.error(err?.message || '删除扫描记录失败')
  } finally {
    deletingScanId.value = ''
  }
}

/**
 * 加载扫描批次历史分页列表。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function loadHistory() {
  if (historyLoading.value) return
  historyLoading.value = true
  historyError.value = ''
  try {
    const data = await fetchReplenishmentScans(
      { page: historyPage.value, pageSize: historyPageSize },
      { silent: true }
    )
    historyRows.value = buildScanHistoryRows(data)
    historyTotal.value = Number(data?.total) || 0
  } catch (err) {
    historyRows.value = []
    historyTotal.value = 0
    historyError.value = err?.message || '请稍后重试'
  } finally {
    historyLoading.value = false
  }
}

/**
 * 打开扫描历史抽屉并加载最新批次列表。
 *
 * @returns {void}
 */
function openHistory() {
  historyVisible.value = true
  selectedScan.value = null
  itemRows.value = []
  itemStatusFilter.value = ''
  itemsPage.value = 1
  itemsTotal.value = 0
  itemsError.value = ''
  historyPage.value = 1
  loadHistory()
}

/**
 * 扫描历史列表翻页。
 *
 * @param {number} nextPage 目标页码。
 * @returns {void}
 */
function handleHistoryPageChange(nextPage) {
  historyPage.value = nextPage
  loadHistory()
}

/**
 * 查看指定扫描批次的明细（重置筛选与分页后加载）。
 *
 * @param {{ scanId?: string }} row 历史批次行。
 * @returns {void}
 */
function viewScanItems(row) {
  selectedScan.value = row
  itemStatusFilter.value = ''
  itemsPage.value = 1
  loadScanItems()
}

/**
 * 加载当前选中批次的明细分页（支持状态筛选）。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function loadScanItems() {
  if (!selectedScan.value?.scanId || itemsLoading.value) return
  itemsLoading.value = true
  itemsError.value = ''
  try {
    const data = await fetchReplenishmentScanItems(
      selectedScan.value.scanId,
      { page: itemsPage.value, pageSize: itemsPageSize.value, status: itemStatusFilter.value },
      { silent: true }
    )
    itemRows.value = buildScanItemRows(data)
    itemsTotal.value = Number(data?.total) || 0
  } catch (err) {
    itemRows.value = []
    itemsTotal.value = 0
    itemsError.value = err?.message || '请稍后重试'
  } finally {
    itemsLoading.value = false
  }
}

/**
 * 明细状态筛选变化：回到第一页重新加载。
 *
 * @returns {void}
 */
function handleItemStatusChange() {
  itemsPage.value = 1
  loadScanItems()
}

/**
 * 批次明细翻页。
 *
 * @param {number} nextPage 目标页码。
 * @returns {void}
 */
function handleItemsPageChange(nextPage) {
  itemsPage.value = nextPage
  loadScanItems()
}

/**
 * 扫描明细每页条数变化：回到第 1 页重新加载。
 *
 * @param {number} size 新每页条数。
 * @returns {void}
 */
function handleItemsSizeChange(size) {
  itemsPageSize.value = Number(size) || 10
  itemsPage.value = 1
  loadScanItems()
}

/**
 * 加载应用内定时扫描配置（只读）。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function loadSchedule() {
  if (scheduleLoading.value) return
  scheduleLoading.value = true
  scheduleError.value = ''
  try {
    schedule.value = await fetchReplenishmentScanSchedule({ silent: true })
  } catch (err) {
    scheduleError.value = err?.message || '请稍后重试'
  } finally {
    scheduleLoading.value = false
  }
}

/**
 * 打开定时扫描设置弹窗（仅 planner）并回填当前配置。
 *
 * @returns {void}
 */
function openScheduleDialog() {
  if (!canManageSchedule.value) return
  scheduleErrors.value = {}
  scheduleErrorText.value = ''
  scheduleForm.enabled = Boolean(schedule.value?.enabled)
  scheduleForm.dailyTime = formatText(schedule.value?.dailyTime, '08:00')
  scheduleForm.asOf = typeof schedule.value?.asOf === 'string' ? schedule.value.asOf : ''
  scheduleDialogVisible.value = true
}

/**
 * 校验并保存定时扫描配置（仅 planner）。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function saveSchedule() {
  if (!canManageSchedule.value || scheduleSaving.value) return
  const checked = validateScanScheduleForm(scheduleForm)
  scheduleErrors.value = checked.errors
  if (!checked.valid) return
  scheduleSaving.value = true
  scheduleErrorText.value = ''
  try {
    schedule.value = await updateReplenishmentScanSchedule(checked.payload, { silent: true })
    scheduleDialogVisible.value = false
    ElMessage.success('定时扫描设置已保存')
  } catch (err) {
    scheduleErrorText.value = err?.message || '保存定时扫描设置失败'
  } finally {
    scheduleSaving.value = false
  }
}

/**
 * 把推荐行的 SKU 与扫描批次观察日填入试算表单，等待用户点击「试算」。
 *
 * @param {{ sku?: string }} row 推荐行。
 * @returns {void}
 */
function fillCandidate(row) {
  const { sku, asOf } = resolveCandidateFill(row, candidateScan.value)
  if (!sku) return
  form.sku = sku
  if (asOf) form.asOf = asOf
  ElMessage.success(
    asOf
      ? `已填入 SKU ${sku} 与观察日 ${asOf}，点击「试算」查看补货决策`
      : `已填入 SKU ${sku}（当前扫描未提供观察日）`
  )
}

/**
 * 调用只读试算接口加载决策预览；静默请求，失败时记录内联错误并清空旧结果。
 *
 * @param {{ sku?: string, asOf?: string, idempotencyKey?: string }} params 试算参数（驼峰）。
 * @returns {Promise<void>} 无返回值。
 */
async function loadPreview(params) {
  lastParams = { ...(params || {}) }
  loading.value = true
  errorMessage.value = ''
  try {
    preview.value = await fetchDemoDecision(lastParams, { silent: true })
  } catch (err) {
    preview.value = null
    errorMessage.value = err?.message || '加载试算结果失败'
  } finally {
    loading.value = false
  }
}

/**
 * 按当前查询表单发起试算。
 *
 * @returns {Promise<void>} 无返回值。
 */
function handlePreview() {
  return loadPreview({
    sku: form.sku,
    asOf: form.asOf
  })
}

/**
 * 使用最近一次查询参数重试试算。
 *
 * @returns {Promise<void>} 无返回值。
 */
function retryPreview() {
  return loadPreview(lastParams)
}

// 页面打开时自动读取最近一次成功扫描结果（纯 DB 秒开）与定时扫描配置。
onMounted(() => {
  loadCandidates()
  loadSchedule()
})
onBeforeUnmount(() => {
  unmounted = true
})
</script>

<style scoped>
.decision-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px 24px;
  border-radius: 14px;
  background: linear-gradient(120deg, #0f2a5c 0%, #1f5bd8 60%, #3a8dff 100%);
  color: #ffffff;
  text-align: center;
  box-shadow: 0 10px 24px rgb(15 42 92 / 16%);
}
.page-header h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
}
.query-card,
.candidate-card,
.info-card,
.stop-alert {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.candidate-header {
  align-items: flex-start;
}
.candidate-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}
.candidate-heading {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.candidate-sub {
  color: #697483;
  font-size: 12px;
  font-weight: 400;
  line-height: 1.6;
}
.candidate-hint,
.candidate-meta {
  margin: 0;
  color: #8a94a3;
  font-size: 12px;
  line-height: 1.6;
}
.candidate-meta {
  margin-top: 10px;
}
.candidate-failed {
  margin: 6px 0 0;
  color: #b88230;
  font-size: 12px;
  line-height: 1.6;
}
.query-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr)) auto;
  gap: 0 16px;
  align-items: end;
}
.query-actions :deep(.el-form-item__label) {
  visibility: hidden;
}
.full-width {
  width: 100%;
}
.result-area {
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-height: 120px;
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
.stop-alert {
  border-color: #fbc4c4;
  background: #fef0f0;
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
  padding: 12px 14px;
  border: 1px solid #eceff4;
  border-radius: 10px;
  background: #fafbfc;
  min-width: 0;
}
.meta-label {
  color: #697483;
  font-size: 12px;
}
.meta-value {
  color: #24292f;
  font-size: 15px;
  overflow-wrap: anywhere;
}
.result-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.reason-text,
.explanation-text {
  margin: 0;
  color: #24292f;
  font-size: 14px;
  line-height: 1.8;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.hint {
  margin: 12px 0 0;
  color: #697483;
  font-size: 12px;
  line-height: 1.6;
}
.schedule-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid #eceff4;
  border-radius: 10px;
  background: #fafbfc;
}
.schedule-info {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
  color: #24292f;
  font-size: 13px;
}
.schedule-title {
  color: #697483;
  font-size: 12px;
}
.schedule-updated,
.schedule-error {
  color: #697483;
  font-size: 12px;
}
.schedule-error {
  color: #c45656;
}
.candidate-filter-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.candidate-status-select {
  width: 150px;
}
.candidate-pagination {
  margin-top: 10px;
}
.candidate-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 10px;
}
.candidate-meta-row .candidate-meta {
  margin-top: 0;
}
.candidate-meta-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.history-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 10px;
}
.history-detail {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid #eceff4;
}
.history-detail-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.history-detail-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.item-status-select {
  width: 150px;
}
.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
.schedule-form :deep(.el-form-item) {
  margin-bottom: 14px;
}
@media (max-width: 1100px) {
  .query-form {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .query-form,
  .result-grid {
    grid-template-columns: 1fr;
  }
}
</style>
