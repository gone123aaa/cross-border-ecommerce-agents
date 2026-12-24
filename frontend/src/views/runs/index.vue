<template>
  <div class="runs-page">
    <!-- 页面标题与刷新操作 -->
    <section class="page-header">
      <div>
        <h1>运行记录与检查点</h1>
        <p>
          分页查看补货运行历史，详情抽屉展示运行摘要、决策明细、供应商评分与最新检查点；
          仅计划员可续跑「运行中 / 待审批」的运行，默认使用 FakeErpWriteAdapter，不触达真实 ERP。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="loading" @click="refreshList">刷新列表</el-button>
      </div>
    </section>

    <!-- 运行记录列表 -->
    <el-card shadow="never" class="table-card">
      <template #header>
        <div class="card-header">
          <strong>运行记录</strong>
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
          <el-table-column prop="sku" label="商品 SKU" min-width="120" show-overflow-tooltip />
          <el-table-column prop="asOf" label="决策日期" min-width="110" />
          <el-table-column label="状态" min-width="110">
            <template #default="{ row }">
              <StatusTag kind="runStatus" :value="row.status" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="停止原因" min-width="130">
            <template #default="{ row }">
              <StatusTag kind="stopReason" :value="row.stopReason" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="审批路由" min-width="110">
            <template #default="{ row }">
              <StatusTag kind="approvalRoute" :value="row.approvalRoute" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column
            prop="idempotencyKey"
            label="幂等键"
            min-width="170"
            show-overflow-tooltip
          />
          <el-table-column prop="createdBy" label="创建人" min-width="90" />
          <el-table-column prop="createdAt" label="创建时间" min-width="170" />
          <el-table-column prop="updatedAt" label="更新时间" min-width="170" />
          <el-table-column label="操作" min-width="100" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDetail(row.runId)">查看详情</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-else-if="loading" class="loading-placeholder" aria-hidden="true"></div>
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

    <!-- 运行详情抽屉 -->
    <el-drawer
      v-model="drawerVisible"
      title="运行详情"
      size="720px"
      destroy-on-close
      @closed="handleDrawerClosed"
    >
      <div v-loading="detailLoading" class="drawer-body">
        <div v-if="detailError" class="inline-error" role="alert">
          <span>运行详情加载失败：{{ detailError }}</span>
          <el-button size="small" @click="reloadDetail">重新加载</el-button>
        </div>

        <template v-else-if="detail">
          <!-- 操作区：仅具备 resumeRun 权限且运行处于 running / pending_approval 时可续跑 -->
          <div v-if="canResume" class="drawer-actions">
            <el-button
              type="primary"
              :loading="resuming"
              :disabled="resuming"
              @click="handleResume"
            >
              续跑运行
            </el-button>
            <span class="action-hint">
              仅审批已通过的运行会写入 ERP；审批未通过保持待审批，驳回的运行将终止；终态运行不会重复执行。
            </span>
          </div>

          <el-alert
            v-if="stopAlert.stopped"
            :title="`运行已停止：${stopAlert.label}`"
            type="error"
            show-icon
            :closable="false"
            description="请结合下方决策明细、供应商评分与最新检查点排查停止原因，再决定是否续跑。"
          />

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
                <el-table-column
                  prop="qualityNote"
                  label="质量备注"
                  min-width="120"
                  show-overflow-tooltip
                />
                <el-table-column prop="moq" label="起订量" min-width="80" align="right" />
                <el-table-column prop="priceScore" label="价格分" min-width="80" align="right" />
                <el-table-column prop="leadTimeScore" label="交期分" min-width="80" align="right" />
                <el-table-column prop="qualityScore" label="质量分" min-width="80" align="right" />
                <el-table-column prop="moqScore" label="MOQ 分" min-width="80" align="right" />
                <el-table-column prop="totalScore" label="总分" min-width="80" align="right" />
              </el-table>
            </template>
            <el-empty v-else description="暂无供应商推荐信息" :image-size="64" />
          </el-card>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>决策解释</strong>
            </template>
            <p class="explanation-text">{{ explanationText }}</p>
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
                  <span class="meta-label">所属运行</span>
                  <strong class="meta-value">{{ checkpointView.runId }}</strong>
                </div>
                <div class="meta-item">
                  <span class="meta-label">创建时间</span>
                  <strong class="meta-value">{{ checkpointView.createdAt }}</strong>
                </div>
              </div>
              <div class="payload-block">
                <span class="meta-label">检查点载荷</span>
                <div v-if="checkpointView.payloadItems.length" class="payload-grid">
                  <div
                    v-for="item in checkpointView.payloadItems"
                    :key="item.key"
                    class="payload-item"
                  >
                    <span class="payload-key">{{ item.key }}</span>
                    <pre class="payload-value">{{ item.value }}</pre>
                  </div>
                </div>
                <pre v-else class="payload-text">{{ checkpointView.payloadText }}</pre>
              </div>
            </template>
            <el-empty v-else description="暂无检查点记录" :image-size="64" />
            <p class="hint">详情接口仅返回最新一条检查点，不提供历史检查点列表。</p>
          </el-card>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
/**
 * 运行记录与检查点页：分页展示运行历史（按创建时间倒序，接口无状态过滤）；
 * 详情抽屉展示运行摘要、停止提示、决策明细、推荐供应商与评分、决策解释与最新检查点；
 * 支持路由 query.runId 自动定位打开，关闭后清除 query；仅具备 resumeRun 权限且运行
 * 处于 running / pending_approval 时可经二次确认续跑，并刷新详情与列表。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { fetchRunDetail, fetchRuns, resumeRun } from '@/api/supplyChain'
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
import { DEFAULT_PAGE_SIZE, PAGE_SIZE_OPTIONS, canResumeRun } from '@/utils/supplyChain'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

// 列表分页状态
const pagination = reactive({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
const listData = ref(null)
const loading = ref(false)
const errorMessage = ref('')
// 记录最近一次查询参数，供错误内联重试复用
let lastQuery = buildRunQuery({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
// 列表请求序号，避免慢请求覆盖新结果
let listSeq = 0

const listResult = computed(() => buildRunList(listData.value))
const rows = computed(() => listResult.value.rows)
const total = computed(() => listResult.value.total)

// 详情抽屉状态
const drawerVisible = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const resuming = ref(false)
// 当前打开的运行 ID，用于重试与丢弃过期响应
let activeRunId = ''

const summaryItems = computed(() => buildRunSummaryItems(detail.value))
const stopAlert = computed(() => buildStopAlert(detail.value?.stopReason))
const supplierPanel = computed(() => buildSupplierPanel(detail.value))
const explanationText = computed(() => formatText(detail.value?.explanation))
const checkpointView = computed(() => buildCheckpointView(detail.value?.checkpoint))
const canResume = computed(() => canResumeRun(store.role, detail.value))

/**
 * 加载运行列表；失败时清空旧列表并记录错误，由页内内联错误区展示与重试。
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
 * 刷新当前页运行列表（保留分页）。
 *
 * @returns {Promise<void>}
 */
function refreshList() {
  return loadList()
}

/**
 * 按最近一次查询条件重试加载列表。
 *
 * @returns {Promise<void>}
 */
function retryList() {
  return loadList(lastQuery)
}

/**
 * 页码变化后加载对应页。
 *
 * @param {number} page 新页码。
 * @returns {Promise<void>}
 */
function handlePageChange(page) {
  pagination.page = page
  return loadList({ page, pageSize: pagination.pageSize })
}

/**
 * 每页条数变化后回到第 1 页加载。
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
 * 加载指定运行详情；失败时清空详情并记录错误，由抽屉内联错误区展示与重试。
 *
 * @param {string} runId 运行 ID。
 * @returns {Promise<void>}
 */
async function loadDetail(runId) {
  activeRunId = runId
  detailLoading.value = true
  detailError.value = ''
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
 * 打开详情抽屉并加载运行详情。
 *
 * @param {unknown} rawRunId 运行 ID。
 */
function openDetail(rawRunId) {
  const runId = resolveQueryRunId(rawRunId)
  if (!runId) return
  detail.value = null
  detailError.value = ''
  drawerVisible.value = true
  loadDetail(runId)
}

/**
 * 重试加载当前抽屉对应的运行详情。
 */
function reloadDetail() {
  if (activeRunId) loadDetail(activeRunId)
}

/**
 * 抽屉关闭动画结束后清理详情状态；若地址栏仍带 runId 查询参数则移除，
 * 避免关闭后刷新或切换时反复自动打开。
 */
function handleDrawerClosed() {
  activeRunId = ''
  detail.value = null
  detailError.value = ''
  detailLoading.value = false
  resuming.value = false
  if (route.query.runId !== undefined) {
    const nextQuery = { ...route.query }
    delete nextQuery.runId
    router.replace({ path: '/runs', query: nextQuery })
  }
}

/**
 * 二次确认后调用续跑接口；成功后提示并刷新详情与列表。
 * 仅 planner 且运行处于 running / pending_approval 时按钮可见；提交中禁用防重复。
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
      `确认续跑运行 ${runId}？仅审批已通过的运行会写入 ERP；审批未通过将保持待审批，驳回的运行将终止；终态运行不会重复执行；默认使用 FakeErpWriteAdapter，不会触达真实 ERP。`,
      '续跑运行',
      { type: 'warning', confirmButtonText: '确认续跑', cancelButtonText: '取消' }
    )
  } catch {
    // 用户取消确认框，不执行续跑
    return
  }
  resuming.value = true
  try {
    await resumeRun(runId)
    ElMessage.success('已执行续跑并刷新最新状态')
    await Promise.all([loadDetail(runId), loadList()])
  } catch {
    // 请求层已弹出错误提示，保留当前详情等待重试
  } finally {
    resuming.value = false
  }
}

// 支持由决策页运行成功后跳转 /runs?runId=xxx 自动定位并打开详情
watch(
  () => route.query.runId,
  (raw) => {
    const runId = resolveQueryRunId(raw)
    if (runId) openDetail(runId)
  },
  { immediate: true }
)

onMounted(() => {
  loadList()
})
</script>

<style scoped>
.runs-page {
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
  max-width: 760px;
  color: rgb(255 255 255 / 82%);
  font-size: 13px;
  line-height: 1.7;
}
.header-actions {
  flex-shrink: 0;
}
.header-actions .el-button {
  color: #1f5bd8;
}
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
.loading-placeholder {
  min-height: 180px;
}
.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 160px;
}
.drawer-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.action-hint {
  flex: 1;
  min-width: 220px;
  color: #697483;
  font-size: 12px;
  line-height: 1.6;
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
.reason-text,
.explanation-text {
  margin: 0;
  color: #24292f;
  font-size: 14px;
  line-height: 1.8;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.reason-text {
  margin-bottom: 12px;
}
.recommend-tag {
  margin-left: 6px;
}
.payload-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}
.payload-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
}
.payload-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid #eceff4;
  border-radius: 8px;
  background: #fafbfc;
  min-width: 0;
}
.payload-key {
  color: #697483;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.payload-value,
.payload-text {
  margin: 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f5f7fa;
  color: #24292f;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.payload-item .payload-value {
  padding: 0;
  background: transparent;
}
.hint {
  margin: 10px 0 0;
  color: #8a94a6;
  font-size: 12px;
  line-height: 1.6;
}
@media (max-width: 760px) {
  .page-header {
    flex-direction: column;
  }
}
</style>
