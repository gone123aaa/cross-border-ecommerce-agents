<template>
  <div class="loop-page">
    <section class="page-header">
      <div>
        <h1>供应链闭环</h1>
        <p>
          选择有决策结果的 SKU 一键执行供应链完整流程：补货决策 → 采购计划（供应商推荐）→
          采购执行（采购单/审批）→ 到货跟踪；需人工审批的运行可在详情中由计划员「审批通过并续跑」直接写入
          ERP（本地 Fake 写，不触达真实 ERP）并生成到货跟踪。
        </p>
      </div>
      <div class="header-actions">
        <el-button
          v-if="canResetDemo"
          type="danger"
          plain
          class="reset-button"
          :loading="resetting"
          @click="handleResetDemoData"
        >
          重置演示数据
        </el-button>
        <el-button :loading="loading" @click="refreshAll">刷新</el-button>
      </div>
    </section>

    <el-card shadow="never" class="run-card">
      <template #header>
        <div class="card-header">
          <strong>运行供应链</strong>
          <span class="muted">
            {{ loopFormOptions.available ? `扫描批次 ${loopFormOptions.scanId} · 观察日 ${loopFormOptions.asOfLabel}` : '暂无可运行的扫描决策结果' }}
          </span>
        </div>
      </template>
      <div v-if="candidateError" class="inline-error" role="alert">
        <span>扫描决策结果加载失败：{{ candidateError }}</span>
        <el-button size="small" :loading="candidatesLoading" @click="loadCandidates">
          重新加载
        </el-button>
      </div>
      <el-form
        v-else
        :inline="true"
        class="run-form"
        @submit.prevent="handleRunSupplyChain"
      >
        <el-form-item label="商品 SKU" :error="runError">
          <el-select
            v-model="form.sku"
            :loading="candidatesLoading"
            :disabled="!canRun || !loopFormOptions.available"
            filterable
            placeholder="选择有决策结果的 SKU"
            class="sku-select"
            aria-label="运行供应链 SKU"
          >
            <el-option
              v-for="option in loopFormOptions.options"
              :key="option.value"
              :label="`${option.label}（${option.statusLabel}）`"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="观察日（取扫描批次）">
          <el-tag type="info" effect="light" disable-transitions>
            {{ loopFormOptions.asOfLabel }}
          </el-tag>
        </el-form-item>
        <el-form-item v-if="canRun">
          <el-button
            type="primary"
            native-type="submit"
            :loading="runningRun"
            :disabled="runningRun || !loopFormOptions.available"
          >
            运行供应链
          </el-button>
        </el-form-item>
        <p v-if="!loopFormOptions.available && !candidatesLoading" class="hint">
          {{ loopEmptyHint }}
        </p>
        <p v-else class="hint">
          按扫描批次已保存的决策与供应商快照创建运行，不重新读取 ERP；审批路由按当前生效策略判定。
        </p>
      </el-form>
    </el-card>

    <el-card shadow="never" class="table-card">
      <template #header>
        <div class="card-header">
          <strong>运行记录与检查点</strong>
          <span class="muted">按创建时间倒序，共 {{ total }} 条</span>
        </div>
      </template>
      <div v-if="errorMessage" class="inline-error" role="alert">
        <span>运行列表加载失败：{{ errorMessage }}</span>
        <el-button size="small" :loading="loading" @click="retryList">重新加载</el-button>
      </div>
      <template v-else>
        <el-table
          v-if="rows.length"
          v-loading="loading"
          :data="rows"
          row-key="runId"
          stripe
          class="run-table"
        >
          <el-table-column prop="runId" label="运行 ID" min-width="180" show-overflow-tooltip />
          <el-table-column prop="sku" label="商品 SKU" min-width="130" show-overflow-tooltip />
          <el-table-column prop="asOf" label="观察日" min-width="100" />
          <el-table-column label="状态" min-width="100">
            <template #default="{ row }">
              <StatusTag kind="runStatus" :value="row.status" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="停止原因" min-width="120">
            <template #default="{ row }">
              <StatusTag kind="stopReason" :value="row.stopReason" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="审批路由" min-width="100">
            <template #default="{ row }">
              <StatusTag kind="approvalRoute" :value="row.approvalRoute" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column prop="createdBy" label="创建人" min-width="80" />
          <el-table-column prop="createdAt" label="创建时间" min-width="160" />
          <el-table-column label="操作" min-width="110" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="isLoopRunTerminal(row)"
                link
                type="primary"
                @click="selectRun(row.runId)"
              >
                查看结果
              </el-button>
              <el-button v-else link type="success" @click="selectRun(row.runId)">
                继续执行
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="暂无运行记录" :image-size="72" />
        <div v-if="total > 0" class="pagination-bar">
          <el-pagination
            :current-page="pagination.page"
            :page-size="pagination.pageSize"
            :page-sizes="PAGE_SIZE_OPTIONS"
            :total="total"
            background
            layout="total, sizes, prev, pager, next, jumper"
            @current-change="handlePageChange"
            @size-change="handleSizeChange"
          />
        </div>
      </template>
    </el-card>

    <el-drawer
      v-model="drawerVisible"
      title="供应链闭环详情"
      size="760px"
      destroy-on-close
      @closed="handleDrawerClosed"
    >
      <div v-loading="detailLoading" class="drawer-body">
        <div v-if="detailError" class="inline-error" role="alert">
          <span>运行详情加载失败：{{ detailError }}</span>
          <el-button size="small" @click="reloadDetail">重新加载</el-button>
        </div>

        <template v-else-if="detail">
          <div v-if="nextActions.length" class="drawer-actions">
            <template v-for="action in nextActions" :key="action.key">
              <el-button
                v-if="action.key === 'approve_and_resume'"
                type="primary"
                :loading="resuming"
                :disabled="resuming"
                @click="handleApproveAndResume"
              >
                {{ action.label }}
              </el-button>
              <el-button
                v-else-if="action.key === 'resume'"
                type="primary"
                :loading="resuming"
                :disabled="resuming"
                @click="handleResume"
              >
                {{ action.label }}
              </el-button>
              <el-button
                v-else-if="action.key === 'approvals'"
                :type="action.type"
                @click="goApprovals"
              >
                {{ action.label }}
              </el-button>
              <el-button
                v-else-if="action.key === 'orders'"
                :type="action.type"
                @click="goOrders(action)"
              >
                {{ action.label }}
              </el-button>
            </template>
            <span class="action-hint">
              计划员可在本页直接审批通过并续跑写入 ERP 与到货跟踪；终态运行不会重复执行。
            </span>
          </div>

          <el-alert
            v-if="stopAlert.stopped"
            :title="`运行已停止：${stopAlert.label}`"
            type="error"
            show-icon
            :closable="false"
            description="请结合下方四步闭环时间线、决策明细与检查点排查停止原因。"
          />

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>供应链闭环进度</strong>
            </template>
            <div class="loop-steps">
              <div
                v-for="(step, index) in timeline.steps"
                :key="step.key"
                class="loop-step"
                :data-step="step.key"
              >
                <div class="loop-step-head">
                  <span class="loop-step-index">{{ index + 1 }}</span>
                  <strong>{{ step.title }}</strong>
                  <el-tag :type="step.statusTagType" effect="light" size="small" disable-transitions>
                    {{ step.statusLabel }}
                  </el-tag>
                </div>
                <p class="loop-step-detail">{{ step.detail }}</p>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>运行摘要</strong>
            </template>
            <div class="meta-grid">
              <div v-for="item in summaryItems" :key="item.key" class="meta-item">
                <span class="meta-label">{{ item.label }}</span>
                <el-tag
                  v-if="item.tagType"
                  :type="item.tagType"
                  effect="light"
                  disable-transitions
                >
                  {{ item.value }}
                </el-tag>
                <strong v-else class="meta-value">{{ item.value }}</strong>
              </div>
            </div>
          </el-card>

          <DecisionDetail
            :decision="detail.decision"
            :stop-reason="detail.stopReason || ''"
            title="决策明细"
          />

          <el-card shadow="never" class="detail-card">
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
            <template v-if="supplierPanel.hasRecommended || supplierPanel.hasRanked">
              <p v-if="supplierPanel.hasRecommended" class="reason-text">
                {{ supplierPanel.reason }}
              </p>
              <el-table
                v-if="supplierPanel.hasRanked"
                :data="supplierPanel.ranked"
                row-key="supplierId"
                stripe
                size="small"
                class="ranked-table"
              >
                <el-table-column label="供应商" min-width="120" fixed="left">
                  <template #default="{ row }">
                    <span>{{ row.supplierId }}</span>
                    <el-tag
                      v-if="row.isRecommended"
                      type="success"
                      size="small"
                      effect="light"
                      disable-transitions
                      class="recommend-tag"
                    >
                      推荐
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="unitPrice" label="单价" min-width="90" align="right" />
                <el-table-column prop="leadTimeDays" label="交期" min-width="80" align="right" />
                <el-table-column prop="qualityNote" label="质量备注" min-width="120" show-overflow-tooltip />
                <el-table-column prop="moq" label="起订量" min-width="80" align="right" />
                <el-table-column prop="totalScore" label="总分" min-width="80" align="right" />
              </el-table>
            </template>
            <el-empty v-else description="暂无供应商推荐信息" :image-size="64" />
          </el-card>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <div class="card-header">
                <strong>决策解释</strong>
                <el-tag type="info" effect="light" disable-transitions>
                  确定性模板
                </el-tag>
              </div>
            </template>
            <p class="explanation-text">{{ explanationText }}</p>
          </el-card>

          <el-card
            v-if="llmExplanationView || canExplainRun"
            shadow="never"
            class="detail-card"
          >
            <template #header>
              <div class="card-header">
                <strong>LLM 解释（可选）</strong>
                <el-button
                  v-if="canExplainRun"
                  type="primary"
                  size="small"
                  :loading="explaining"
                  :disabled="explaining"
                  @click="handleExplain"
                >
                  生成 LLM 解释
                </el-button>
              </div>
            </template>
            <div v-if="explanationError" class="inline-error" role="alert">
              <span>{{ explanationError }}</span>
            </div>
            <template v-if="llmExplanationView">
              <div class="llm-explanation-head">
                <el-tag
                  :type="llmExplanationView.degraded ? 'warning' : 'success'"
                  effect="light"
                  disable-transitions
                >
                  {{ llmExplanationView.modeLabel }}
                </el-tag>
                <span v-if="llmExplanationView.guardedLabel" class="explanation-meta">
                  {{ llmExplanationView.guardedLabel }}
                </span>
                <span v-if="llmExplanationView.model" class="explanation-meta">
                  模型：{{ llmExplanationView.model }}
                </span>
                <span v-if="llmExplanationView.savedAt" class="explanation-meta">
                  保存时间：{{ llmExplanationView.savedAt }}
                </span>
              </div>
              <el-alert
                v-if="llmExplanationView.degraded"
                :title="llmExplanationView.degradedHint"
                type="warning"
                show-icon
                :closable="false"
                class="degraded-alert"
              />
              <p class="explanation-text">{{ llmExplanationView.text }}</p>
              <p v-if="llmExplanationView.message" class="explanation-meta">
                {{ llmExplanationView.message }}
              </p>
            </template>
            <p v-else-if="canExplainRun && !explanationError" class="hint">
              可选：由 LLM 在确定性解释基础上改写为自然语言（只解释不演算、不改数字与结论）；默认关闭，由后端配置控制。
            </p>
          </el-card>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <div class="card-header">
                <strong>最新检查点</strong>
                <el-tag
                  v-if="checkpointView.hasCheckpoint"
                  type="info"
                  effect="light"
                  disable-transitions
                >
                  {{ checkpointView.stepLabel }}
                </el-tag>
              </div>
            </template>
            <template v-if="checkpointView.hasCheckpoint">
              <div class="meta-grid">
                <div class="meta-item">
                  <span class="meta-label">检查点 ID</span>
                  <strong class="meta-value">{{ checkpointView.checkpointId }}</strong>
                </div>
                <div class="meta-item">
                  <span class="meta-label">步骤</span>
                  <strong class="meta-value">{{ checkpointView.stepLabel }}</strong>
                </div>
                <div class="meta-item">
                  <span class="meta-label">创建时间</span>
                  <strong class="meta-value">{{ checkpointView.createdAt }}</strong>
                </div>
              </div>
              <pre class="payload-text">{{ checkpointView.payloadText }}</pre>
            </template>
            <el-empty v-else description="暂无检查点记录" :image-size="64" />
          </el-card>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
/**
 * 供应链闭环页（对应指导文档 Tab4）：从最近成功扫描批次的决策结果选择 SKU
 * 「运行供应链」（按快照创建运行，不重新读取 ERP）；运行列表与详情展示
 * 补货决策 → 采购计划 → 采购执行 → 到货跟踪 四步时间线、检查点与下一步操作
 * （待审批去审批中心、审批通过后续跑写 ERP/到货跟踪、完成后查看采购订单与到货）。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  approveApproval,
  createRunFromScan,
  fetchReplenishmentCandidates,
  fetchRunDetail,
  fetchRuns,
  generateRunExplanation,
  resetSupplyChainDemoData,
  resumeRun
} from '@/api/supplyChain'
import DecisionDetail from '@/components/DecisionDetail.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useUserStore } from '@/stores/user'
import { buildStopAlert, buildSupplierPanel } from '@/utils/decision'
import { formatText } from '@/utils/format'
import {
  buildCheckpointView,
  buildRunList,
  buildRunQuery,
  buildRunSummaryItems,
  resolveQueryRunId
} from '@/utils/runs'
import {
  DEFAULT_PAGE_SIZE,
  PAGE_SIZE_OPTIONS,
  canRunDecision,
  validateScanRunForm
} from '@/utils/supplyChain'
import {
  buildDemoResetSummary,
  buildLoopFormOptions,
  buildLoopNextActions,
  buildLoopTimeline,
  buildRunExplanationError,
  buildRunExplanationView,
  canGenerateRunExplanation,
  canResetDemoData,
  isLoopRunTerminal,
  resolvePendingApprovalId
} from '@/utils/supplyChainLoop'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

const canRun = computed(() => canRunDecision(store.role))
const canResetDemo = computed(() => canResetDemoData(store.role))
const resetting = ref(false)

// 运行供应链表单：SKU 选项来自最近成功扫描批次的有决策结果明细
const candidatesLoading = ref(false)
const candidateError = ref('')
const loopFormOptions = ref(buildLoopFormOptions(null))
const loopEmptyHint = computed(() =>
  loopFormOptions.value.scanId
    ? '最近成功扫描的「建议补货」SKU 均已生成采购订单或暂无可运行项'
    : '先在「补货决策」页完成一次成功扫描后再运行供应链。'
)
const form = reactive({ sku: '' })
const runError = ref('')
const runningRun = ref(false)

// 运行列表分页
const pagination = reactive({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
const listData = ref(null)
const loading = ref(false)
const errorMessage = ref('')
let lastQuery = buildRunQuery({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
let listSeq = 0

const listResult = computed(() => buildRunList(listData.value))
const rows = computed(() => listResult.value.rows)
const total = computed(() => listResult.value.total)

// 详情抽屉
const drawerVisible = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const resuming = ref(false)
const explaining = ref(false)
const explanationError = ref('')
let activeRunId = ''

const summaryItems = computed(() => buildRunSummaryItems(detail.value))
const stopAlert = computed(() => buildStopAlert(detail.value?.stopReason))
const supplierPanel = computed(() => buildSupplierPanel(detail.value))
const explanationText = computed(() => formatText(detail.value?.explanation))
const canExplainRun = computed(() =>
  canGenerateRunExplanation(detail.value, store.role)
)
const llmExplanationView = computed(() =>
  buildRunExplanationView(detail.value?.llmExplanation)
)
const checkpointView = computed(() => buildCheckpointView(detail.value?.checkpoint))
const timeline = computed(() => buildLoopTimeline(detail.value))
const nextActions = computed(() => buildLoopNextActions(detail.value, store.role))

/**
 * 读取最近成功扫描批次的有决策结果明细并构建 SKU 下拉选项。
 *
 * @returns {Promise<void>}
 */
async function loadCandidates() {
  if (candidatesLoading.value) return
  candidatesLoading.value = true
  candidateError.value = ''
  try {
    const data = await fetchReplenishmentCandidates(
      { page: 1, pageSize: 200 },
      { silent: true }
    )
    let runsData = null
    try {
      runsData = await fetchRuns({ page: 1, pageSize: 100 }, { silent: true })
    } catch {
      runsData = null
    }
    loopFormOptions.value = buildLoopFormOptions(data, runsData)
    const values = loopFormOptions.value.options.map((item) => item.value)
    if (!values.includes(form.sku)) {
      form.sku = values[0] || ''
    }
  } catch (err) {
    loopFormOptions.value = buildLoopFormOptions(null)
    form.sku = ''
    candidateError.value = err?.message || '请稍后重试'
  } finally {
    candidatesLoading.value = false
  }
}

/**
 * 生成前端幂等键（时间戳 + 随机串）。
 *
 * @returns {string} 幂等键。
 */
function createIdempotencyKey() {
  return `loop-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

/**
 * 按扫描快照运行供应链：调用快照创建运行接口，成功后刷新列表并打开闭环详情。
 *
 * @returns {Promise<void>}
 */
async function handleRunSupplyChain() {
  if (!canRun.value || runningRun.value) return
  runError.value = ''
  const checked = validateScanRunForm({
    sku: form.sku,
    idempotencyKey: createIdempotencyKey()
  })
  if (!checked.valid) {
    runError.value = checked.errors.sku || '请选择商品 SKU'
    return
  }
  if (!loopFormOptions.value.scanId) {
    ElMessage.warning('缺少扫描批次，请先在补货决策页完成扫描')
    return
  }
  runningRun.value = true
  try {
    const created = await createRunFromScan(
      loopFormOptions.value.scanId,
      checked.payload,
      { silent: true }
    )
    const runId = resolveQueryRunId(created?.runId)
    ElMessage.success(runId ? `已生成运行 ${runId}` : '已生成运行')
    await Promise.all([loadList(), loadCandidates()])
    if (runId) selectRun(runId)
  } catch (err) {
    ElMessage.error(err?.message || '运行供应链失败')
  } finally {
    runningRun.value = false
  }
}

/**
 * 一键重置供应链演示数据（仅 planner）：二次确认后清空运行链路数据并复位本地 Fake ERP 序号，
 * 成功后关闭已删除运行的详情并刷新列表与 SKU 下拉选项。
 *
 * @returns {Promise<void>}
 */
async function handleResetDemoData() {
  if (resetting.value || !canResetDemo.value) return
  try {
    await ElMessageBox.confirm(
      '确认重置供应链演示数据？将清空运行记录、草稿、审批单、采购单、动作账本、检查点与幂等键，并复位本地 Fake ERP 采购单序号；补货扫描批次、策略版本、定时配置与平台控制台账本不受影响。',
      '重置演示数据',
      { type: 'warning', confirmButtonText: '确认重置', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  resetting.value = true
  try {
    const result = await resetSupplyChainDemoData({ silent: true })
    activeRunId = ''
    detail.value = null
    detailError.value = ''
    drawerVisible.value = false
    if (route.query.runId) {
      await router.replace({ path: '/supply-chain-loop' })
    }
    pagination.page = 1
    await refreshAll()
    ElMessage.success(buildDemoResetSummary(result))
  } catch (err) {
    ElMessage.error(err?.message || '重置演示数据失败')
  } finally {
    resetting.value = false
  }
}

/**
 * 加载运行列表分页。
 *
 * @param {{ page?: number, pageSize?: number }} [rawQuery] 分页条件。
 * @returns {Promise<void>}
 */
async function loadList(rawQuery) {
  const query = rawQuery || { page: pagination.page, pageSize: pagination.pageSize }
  const built = buildRunQuery(query)
  lastQuery = built
  const seq = ++listSeq
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchRuns(built, { silent: true })
    if (seq !== listSeq) return
    listData.value = data
  } catch (err) {
    if (seq !== listSeq) return
    listData.value = null
    errorMessage.value = err?.message || '加载运行列表失败'
  } finally {
    if (seq === listSeq) loading.value = false
  }
}

/**
 * 按最近一次分页条件重试加载列表。
 *
 * @returns {Promise<void>}
 */
function retryList() {
  return loadList(lastQuery)
}

/**
 * 刷新列表、选项与当前详情。
 *
 * @returns {Promise<void>}
 */
async function refreshAll() {
  await Promise.all([loadCandidates(), loadList()])
  if (activeRunId) await loadDetail(activeRunId)
}

/**
 * 运行列表翻页。
 *
 * @param {number} page 新页码。
 * @returns {Promise<void>}
 */
function handlePageChange(page) {
  pagination.page = page
  return loadList({ page, pageSize: pagination.pageSize })
}

/**
 * 每页条数变化后回到第 1 页。
 *
 * @param {number} size 新每页条数。
 * @returns {Promise<void>}
 */
function handleSizeChange(size) {
  pagination.pageSize = size
  pagination.page = 1
  return loadList({ page: 1, pageSize: size })
}

/**
 * 加载指定运行详情。
 *
 * @param {string} runId 运行 ID。
 * @returns {Promise<void>}
 */
async function loadDetail(runId) {
  activeRunId = runId
  detailLoading.value = true
  detailError.value = ''
  explanationError.value = ''
  try {
    const data = await fetchRunDetail(runId, { silent: true })
    if (activeRunId !== runId) return
    detail.value = data
  } catch (err) {
    if (activeRunId !== runId) return
    detail.value = null
    detailError.value = err?.message || '加载运行详情失败'
  } finally {
    if (activeRunId === runId) detailLoading.value = false
  }
}

/**
 * 打开指定运行的闭环详情（同步路由 query.runId）。
 *
 * @param {unknown} rawRunId 运行 ID。
 * @returns {void}
 */
function selectRun(rawRunId) {
  const runId = resolveQueryRunId(rawRunId)
  if (!runId) return
  if (route.query.runId === runId) {
    drawerVisible.value = true
    loadDetail(runId)
    return
  }
  router.replace({ path: '/supply-chain-loop', query: { ...route.query, runId } })
}

/**
 * 重试加载当前详情。
 *
 * @returns {void}
 */
function reloadDetail() {
  if (activeRunId) loadDetail(activeRunId)
}

/**
 * 为当前终态运行生成并保存可选 LLM 解释；失败时内联展示 409 或降级/请求错误。
 *
 * @returns {Promise<void>}
 */
async function handleExplain() {
  if (explaining.value || !detail.value || !canExplainRun.value) return
  const runId = resolveQueryRunId(detail.value.runId)
  if (!runId) {
    explanationError.value = '缺少运行 ID，无法生成 LLM 解释'
    return
  }
  explaining.value = true
  explanationError.value = ''
  try {
    const explanation = await generateRunExplanation(runId, { silent: true })
    if (activeRunId === runId) {
      detail.value = { ...detail.value, llmExplanation: explanation }
    }
    if (explanation?.degraded) {
      ElMessage.warning('LLM 解释已降级为确定性解释')
    } else {
      ElMessage.success('已生成 LLM 解释')
    }
  } catch (err) {
    explanationError.value = buildRunExplanationError(err)
  } finally {
    explaining.value = false
  }
}

/**
 * 抽屉关闭：清理详情状态并移除路由 query.runId。
 *
 * @returns {void}
 */
function handleDrawerClosed() {
  activeRunId = ''
  detail.value = null
  detailError.value = ''
  detailLoading.value = false
  resuming.value = false
  explaining.value = false
  explanationError.value = ''
  if (route.query.runId !== undefined) {
    const nextQuery = { ...route.query }
    delete nextQuery.runId
    router.replace({ path: '/supply-chain-loop', query: nextQuery })
  }
}

/**
 * 审批通过并续跑（仅 planner 对待审批运行）：先调用审批通过（若审批单已通过则忽略冲突），
 * 再续跑写入本地 Fake ERP 并生成到货跟踪；根据最终运行状态提示结果并刷新详情与列表。
 *
 * @returns {Promise<void>}
 */
async function handleApproveAndResume() {
  if (resuming.value || !detail.value) return
  const runId = resolveQueryRunId(detail.value.runId)
  if (!runId) {
    ElMessage.warning('缺少运行 ID，无法执行')
    return
  }
  const approvalId = resolvePendingApprovalId(detail.value)
  try {
    await ElMessageBox.confirm(
      `确认审批通过并续跑运行 ${runId}？将先通过审批单，再写入本地 Fake ERP 并生成到货跟踪（不触达真实 ERP）。`,
      '审批通过并续跑',
      { type: 'warning', confirmButtonText: '确认执行', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  resuming.value = true
  try {
    let approveError = null
    if (approvalId) {
      try {
        await approveApproval(approvalId, { silent: true })
      } catch (err) {
        // 审批单可能已在审批中心通过（再审批会报状态冲突），继续尝试续跑并以其结果为准。
        approveError = err
      }
    }
    const resumed = await resumeRun(runId, {}, { silent: true })
    if (resumed?.status === 'completed') {
      ElMessage.success('已审批通过并续跑写入 ERP（Fake）与到货跟踪')
    } else if (resumed?.status === 'stopped') {
      ElMessage.warning(
        `运行已停止：${buildStopAlert(resumed?.stopReason).label || resumed?.explanation || '请查看详情'}`
      )
    } else if (resumed?.status === 'pending_approval') {
      ElMessage.warning(
        approveError?.message
          ? `审批未完成：${approveError.message}`
          : '审批尚未通过，运行保持待审批，请确认审批状态后重试'
      )
    } else {
      ElMessage.info('已执行续跑，请查看最新状态')
    }
    await Promise.all([loadDetail(runId), loadList()])
  } catch (err) {
    ElMessage.error(err?.message || '审批并续跑失败')
  } finally {
    resuming.value = false
  }
}

/**
 * 二次确认后续跑运行（仅 planner；审批未通过保持待审批）。
 *
 * @returns {Promise<void>}
 */
async function handleResume() {
  if (resuming.value || !detail.value) return
  const runId = resolveQueryRunId(detail.value.runId)
  if (!runId) {
    ElMessage.warning('缺少运行 ID，无法续跑')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认续跑运行 ${runId}？仅审批已通过的运行会写入 ERP 并生成到货跟踪；审批未通过将保持待审批；默认使用 FakeErpWriteAdapter，不会触达真实 ERP。`,
      '续跑运行',
      { type: 'warning', confirmButtonText: '确认续跑', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  resuming.value = true
  try {
    await resumeRun(runId)
    ElMessage.success('已执行续跑并刷新最新状态')
    await Promise.all([loadDetail(runId), loadList()])
  } catch {
    // 请求层已提示错误，保留当前详情等待重试
  } finally {
    resuming.value = false
  }
}

/**
 * 跳转采购执行页的审批中心页签。
 *
 * @returns {void}
 */
function goApprovals() {
  router.push({ path: '/purchase-execution', query: { tab: 'approvals' } })
}

/**
 * 跳转采购执行页的采购订单与到货页签（带 poId 自动定位订单详情）。
 *
 * @param {{ poId?: string }} action 下一步操作。
 * @returns {void}
 */
function goOrders(action) {
  const query = { tab: 'orders' }
  if (action?.poId) query.poId = String(action.poId)
  router.push({ path: '/purchase-execution', query })
}

// 支持路由 query.runId 深链自动定位并打开闭环详情
watch(
  () => route.query.runId,
  (raw) => {
    const runId = resolveQueryRunId(raw)
    if (runId) {
      drawerVisible.value = true
      loadDetail(runId)
    } else if (!route.query.runId) {
      drawerVisible.value = false
    }
  },
  { immediate: true }
)

onMounted(() => {
  loadCandidates()
  loadList()
})
</script>

<style scoped>
.loop-page {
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
.page-header h1 {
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
.header-actions {
  flex-shrink: 0;
  display: flex;
  gap: 8px;
}
.header-actions .el-button {
  color: #1f5bd8;
}
.header-actions .reset-button {
  color: #d03050;
}
.run-card,
.table-card,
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
.muted {
  color: #8a94a6;
  font-size: 12px;
}
.run-form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 0 16px;
}
.sku-select {
  width: 280px;
}
.hint {
  width: 100%;
  margin: 0;
  color: #8a94a3;
  font-size: 12px;
  line-height: 1.6;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border: 1px solid #f5c2c0;
  border-radius: 8px;
  background: #fef3f2;
  color: #b42318;
  font-size: 13px;
}
.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.drawer-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.action-hint {
  width: 100%;
  color: #8a94a6;
  font-size: 12px;
  line-height: 1.6;
}
.loop-steps {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.loop-step {
  padding: 12px;
  border: 1px solid #e6e8eb;
  border-radius: 10px;
  background: #fafbfc;
}
.loop-step-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.loop-step-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #1f5bd8;
  color: #ffffff;
  font-size: 12px;
}
.loop-step-detail {
  margin: 8px 0 0;
  color: #4b5563;
  font-size: 12px;
  line-height: 1.6;
  word-break: break-word;
}
.meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 12px;
}
.meta-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.meta-label {
  color: #8a94a6;
  font-size: 12px;
}
.meta-value {
  font-size: 13px;
  color: #1f2937;
  word-break: break-all;
}
.reason-text,
.explanation-text {
  margin: 0;
  color: #374151;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
}
.llm-explanation-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.explanation-meta {
  margin: 0;
  color: #6b7280;
  font-size: 12px;
  line-height: 1.6;
}
.degraded-alert {
  margin-bottom: 10px;
}
.payload-text {
  margin: 10px 0 0;
  padding: 12px;
  border-radius: 8px;
  background: #f6f8fa;
  color: #374151;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
@media (max-width: 960px) {
  .loop-steps {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
