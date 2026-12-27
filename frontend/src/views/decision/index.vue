<template>
  <div class="decision-page">
    <header class="page-header">
      <div>
        <h2>补货决策</h2>
        <p>调用只读试算接口展示补货决策结果、供应商推荐与解释（不落库）；查询条件留空时使用后端默认参数。</p>
      </div>
      <el-button
        v-if="canRun"
        type="primary"
        :disabled="!preview || loading"
        @click="dialogVisible = true"
      >
        运行补货决策（落库）
      </el-button>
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
      <div v-if="candidateError" class="inline-error" role="alert">
        <span>获取待补货 SKU 失败：{{ candidateError }}</span>
        <el-button size="small" @click="loadCandidates">重新加载</el-button>
      </div>
      <template v-else>
        <el-table
          v-if="candidateRows.length"
          v-loading="candidatesLoading"
          :data="candidateRows"
          size="small"
          stripe
        >
          <el-table-column prop="sku" label="商品 SKU" min-width="140" show-overflow-tooltip />
          <el-table-column prop="suggestedQty" label="建议补货量" min-width="100" align="right" />
          <el-table-column prop="dailyAvg" label="日均销量" min-width="90" align="right" />
          <el-table-column prop="netGap" label="净缺口" min-width="90" align="right" />
          <el-table-column prop="cargoValue" label="货值" min-width="100" align="right" />
          <el-table-column prop="riskLevel" label="风险等级" min-width="80" />
          <el-table-column prop="approvalRoute" label="审批路由" min-width="100" />
          <el-table-column prop="recommendedSupplier" label="推荐供应商" min-width="100" />
          <el-table-column prop="urgency" label="紧急度" min-width="80" />
          <el-table-column prop="statusText" label="ERP 状态" min-width="100" />
          <el-table-column prop="suggestedPurchaseDate" label="建议补货日期" min-width="120" />
          <el-table-column label="操作" min-width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="fillCandidate(row)">填入 SKU 与观察日</el-button>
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
        <p v-if="candidateScan" class="candidate-meta">
          最近成功扫描：{{ candidateScan.finishedAt }}（观察日 {{ candidateScan.asOf }}）；扫描
          {{ candidateScan.scannedCount }} 个 SKU，生成建议 {{ candidateScan.suggestedCount }} 个，无补货
          {{ candidateScan.noReplenishmentCount }} 个，停止 {{ candidateScan.stoppedCount }} 个，失败
          {{ candidateScan.failedCount }} 个
        </p>
        <p v-if="scanning && activeScan" class="candidate-meta">
          当前扫描批次 {{ activeScan.scanId }}（观察日 {{ activeScan.asOf }}，{{
            activeScan.statusLabel
          }}）
        </p>
      </template>
    </el-card>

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

    <RunDecisionDialog
      v-model="dialogVisible"
      :role="store.role"
      :defaults="runDefaults"
      @created="handleRunCreated"
    />
  </div>
</template>

<script setup>
/**
 * 补货决策页：查询表单调用只读试算接口，展示 19 项决策指标、
 * 策略判定、推荐供应商与理由、决策解释与停止条件高亮；
 * 有 run 权限时可发起实际运行（落库），成功后跳转运行记录页携带 runId。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  createReplenishmentScan,
  fetchDemoDecision,
  fetchReplenishmentCandidates,
  fetchReplenishmentScan
} from '@/api/supplyChain'
import { useUserStore } from '@/stores/user'
import DecisionDetail from '@/components/DecisionDetail.vue'
import RunDecisionDialog from '@/components/RunDecisionDialog.vue'
import { formatText, todayDateString } from '@/utils/format'
import {
  CANDIDATE_RESULT_LIMIT,
  buildReplenishmentScanPayload,
  canRunDecision
} from '@/utils/supplyChain'
import {
  buildCandidateRows,
  buildPolicySummary,
  buildScanSummary,
  buildStopAlert,
  buildSupplierPanel,
  resolveCandidateFill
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
const dialogVisible = ref(false)
// 待补货 SKU 推荐：读取最近一次成功扫描批次（纯数据库查询，页面打开即加载）
const candidatesLoading = ref(false)
const candidateError = ref('')
const candidateRows = ref([])
const candidatesLoaded = ref(false)
const candidateScan = ref(null)
// 手动扫描：后台异步执行，轮询批次详情直到完成或失败
const scanning = ref(false)
const activeScan = ref(null)
let unmounted = false
// 记录最近一次试算参数，供失败重试复用
let lastParams = {}

const canRun = computed(() => canRunDecision(store.role))
const stopAlert = computed(() => buildStopAlert(preview.value?.stopCondition))
const policySummary = computed(() => buildPolicySummary(preview.value))
const supplierPanel = computed(() => buildSupplierPanel(preview.value))
const explanationText = computed(() => formatText(preview.value?.explanation))
const candidateEmptyText = computed(() =>
  candidateScan.value
    ? '最近一次成功扫描未生成补货建议'
    : '暂无成功扫描批次，点击「立即扫描」生成补货建议'
)
const runDefaults = computed(() => ({
  sku: preview.value?.sku || '',
  asOf: preview.value?.asOf || ''
}))

/**
 * 读取最近一次成功扫描批次的待补货建议（纯数据库查询，秒开）；失败时内联展示错误。
 *
 * @returns {Promise<void>} 无返回值。
 */
async function loadCandidates() {
  if (candidatesLoading.value) return
  candidatesLoading.value = true
  candidateError.value = ''
  try {
    const data = await fetchReplenishmentCandidates(
      { limit: CANDIDATE_RESULT_LIMIT },
      { silent: true }
    )
    candidateRows.value = buildCandidateRows(data)
    candidateScan.value = buildScanSummary(data?.scan)
    candidatesLoaded.value = true
  } catch (err) {
    candidateRows.value = []
    candidateScan.value = null
    candidatesLoaded.value = false
    candidateError.value = err?.message || '请稍后重试'
  } finally {
    candidatesLoading.value = false
  }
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
        await loadCandidates()
        return
      }
      if (detail?.status === 'failed') {
        ElMessage.error(
          detail?.errorMessage ? `补货扫描失败：${detail.errorMessage}` : '补货扫描失败'
        )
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

/**
 * 运行补货决策成功后跳转运行记录页并携带 runId 定位详情。
 *
 * @param {Record<string, unknown>} detail 运行详情。
 * @returns {void}
 */
function handleRunCreated(detail) {
  const runId = detail && detail.runId
  if (!runId) {
    ElMessage.info('运行已创建，请在运行记录中查看')
    return
  }
  router.push({ path: '/runs', query: { runId: String(runId) } })
}

// 页面打开时自动读取最近一次成功扫描结果（纯 DB 秒开）。
onMounted(loadCandidates)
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
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px;
  border-radius: 14px;
  background: linear-gradient(120deg, #0f2a5c 0%, #1f5bd8 60%, #3a8dff 100%);
  color: #ffffff;
  box-shadow: 0 10px 24px rgb(15 42 92 / 16%);
}
.page-header h2 {
  margin: 0 0 6px;
  font-size: 20px;
}
.page-header p {
  margin: 0;
  max-width: 720px;
  color: rgb(255 255 255 / 82%);
  font-size: 13px;
  line-height: 1.7;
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
@media (max-width: 1100px) {
  .query-form {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .page-header {
    flex-direction: column;
  }
  .query-form,
  .result-grid {
    grid-template-columns: 1fr;
  }
}
</style>
