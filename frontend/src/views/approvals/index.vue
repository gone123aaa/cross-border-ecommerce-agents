<template>
  <div class="approvals-page">
    <!-- 页面标题与刷新操作（嵌入采购执行页签时隐藏） -->
    <section v-if="!embedded" class="page-header">
      <div>
        <h1>审批中心</h1>
        <p>
          查看人工审批与多级审批路由生成的审批单；仅计划员可对待审批单据执行通过或驳回，驳回将终止关联运行。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="loading" @click="refreshList">刷新列表</el-button>
      </div>
    </section>

    <!-- 状态过滤 -->
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="审批状态">
          <el-select
            v-model="filters.status"
            placeholder="全部状态"
            class="status-select"
            aria-label="审批状态过滤"
          >
            <el-option
              v-for="option in APPROVAL_STATUS_OPTIONS"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit" :loading="loading">查询</el-button>
          <el-button :disabled="loading" @click="handleReset">重置</el-button>
          <el-button v-if="embedded" :loading="loading" @click="refreshList">刷新</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 审批单列表 -->
    <el-card shadow="never" class="table-card">
      <div v-if="errorMessage" class="inline-error" role="alert">
        <span>审批单列表加载失败：{{ errorMessage }}</span>
        <el-button size="small" :loading="loading" @click="retryList">重新加载</el-button>
      </div>
      <template v-else>
        <el-table
          v-if="rows.length"
          v-loading="loading"
          :data="rows"
          row-key="approvalId"
          stripe
          class="approval-table"
        >
          <el-table-column prop="approvalId" label="审批单 ID" min-width="190" show-overflow-tooltip />
          <el-table-column prop="poId" label="采购单 ID" min-width="170" show-overflow-tooltip />
          <el-table-column label="审批路由" min-width="110">
            <template #default="{ row }">
              <StatusTag kind="approvalRoute" :value="row.route" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column prop="policyVersion" label="策略版本" min-width="90" />
          <el-table-column label="状态" min-width="100">
            <template #default="{ row }">
              <StatusTag kind="approvalStatus" :value="row.status" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column
            prop="requiredApprovers"
            label="所需审批人"
            min-width="140"
            show-overflow-tooltip
          />
          <el-table-column prop="createdAt" label="创建时间" min-width="170" />
          <el-table-column prop="decidedBy" label="决策人" min-width="90" />
          <el-table-column prop="decidedAt" label="决策时间" min-width="170" />
          <el-table-column label="操作" min-width="140" fixed="right">
            <template #default="{ row }">
              <template v-if="canDecideApproval(store.role, row, 'approve')">
                <el-button
                  link
                  type="success"
                  :loading="actingId === row.approvalId && actingAction === 'approve'"
                  :disabled="acting"
                  @click="handleDecision(row, 'approve')"
                >
                  通过
                </el-button>
                <el-button
                  link
                  type="danger"
                  :loading="actingId === row.approvalId && actingAction === 'reject'"
                  :disabled="acting"
                  @click="handleDecision(row, 'reject')"
                >
                  驳回
                </el-button>
              </template>
              <el-button
                v-else-if="canResumeApproval(store.role, row)"
                link
                type="primary"
                :loading="actingId === row.approvalId && actingAction === 'resume'"
                :disabled="acting"
                @click="handleResumeApproval(row)"
              >
                续跑写 ERP
              </el-button>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
        </el-table>
        <div v-else-if="loading" class="loading-placeholder" aria-hidden="true"></div>
        <el-empty v-else description="暂无审批单" :image-size="72" />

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
  </div>
</template>

<script setup>
/**
 * 审批中心页：按状态过滤分页展示审批单（审批单 ID、采购单 ID、审批路由、策略版本、
 * 状态、所需审批人、创建/决策时间与决策人）；仅计划员对待审批单据可二次确认后
 * 通过或驳回，成功后刷新列表。接口无审批单详情端点，列表行即全部展示信息。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { approveApproval, fetchApprovals, rejectApproval, resumeRun } from '@/api/supplyChain'
import StatusTag from '@/components/StatusTag.vue'
import { useUserStore } from '@/stores/user'
import {
  APPROVAL_STATUS_OPTIONS,
  buildApprovalList,
  buildApprovalQuery,
  canResumeApproval
} from '@/utils/approvals'
import {
  DEFAULT_PAGE_SIZE,
  PAGE_SIZE_OPTIONS,
  canDecideApproval
} from '@/utils/supplyChain'

const store = useUserStore()

defineProps({
  /** 是否嵌入采购执行页签（隐藏页面头） */
  embedded: { type: Boolean, default: false }
})

// 列表过滤与分页状态
const filters = reactive({ status: '' })
const pagination = reactive({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
const listData = ref(null)
const loading = ref(false)
const errorMessage = ref('')
// 记录最近一次查询参数，供错误内联重试复用
let lastQuery = buildApprovalQuery({ status: '', page: 1, pageSize: DEFAULT_PAGE_SIZE })
// 列表请求序号，避免慢请求覆盖新结果
let listSeq = 0

// 审批操作进行中状态：记录目标审批单与动作，用于按钮 loading 与防重复
const actingId = ref('')
const actingAction = ref('')
const acting = computed(() => Boolean(actingId.value))

const listResult = computed(() => buildApprovalList(listData.value))
const rows = computed(() => listResult.value.rows)
const total = computed(() => listResult.value.total)

/**
 * 加载审批单列表；失败时清空旧列表并记录错误，由页内内联错误区展示与重试。
 *
 * @param {{ status?: string, page?: number, pageSize?: number }} [rawQuery] 过滤与分页条件。
 * @returns {Promise<void>}
 */
async function loadList(rawQuery) {
  const query =
    rawQuery || { status: filters.status, page: pagination.page, pageSize: pagination.pageSize }
  const built = buildApprovalQuery(query)
  lastQuery = built
  const seq = ++listSeq
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchApprovals(built, { silent: true })
    if (seq !== listSeq) return
    listData.value = data
  } catch (err) {
    if (seq !== listSeq) return
    listData.value = null
    errorMessage.value = err?.message || '加载审批单列表失败'
  } finally {
    if (seq === listSeq) loading.value = false
  }
}

/**
 * 按当前过滤条件回到第 1 页查询。
 *
 * @returns {Promise<void>}
 */
function handleSearch() {
  pagination.page = 1
  return loadList({ status: filters.status, page: 1, pageSize: pagination.pageSize })
}

/**
 * 重置过滤条件并回到第 1 页。
 *
 * @returns {Promise<void>}
 */
function handleReset() {
  filters.status = ''
  pagination.page = 1
  return loadList({ status: '', page: 1, pageSize: pagination.pageSize })
}

/**
 * 刷新当前页列表（保留过滤与分页）。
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
  return loadList({ status: filters.status, page, pageSize: pagination.pageSize })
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
  return loadList({ status: filters.status, page: 1, pageSize: size })
}

/**
 * 二次确认后对待审批审批单执行通过或驳回；成功后提示并刷新列表，
 * 失败由请求层提示并保留当前列表。
 *
 * @param {{ approvalId: string }} row 审批单行数据。
 * @param {'approve'|'reject'} decision 审批动作。
 * @returns {Promise<void>}
 */
async function handleDecision(row, decision) {
  if (acting.value || !row?.approvalId) return
  const approvalId = row.approvalId
  const isApprove = decision === 'approve'
  const title = isApprove ? '审批通过' : '审批驳回'
  const message = isApprove
    ? `确认通过审批单 ${approvalId}？通过后将自动续跑写入 ERP（本地 Fake 写，不触达真实 ERP）并生成到货跟踪。`
    : `确认驳回审批单 ${approvalId}？驳回后将终止关联运行，且不可恢复。`
  try {
    await ElMessageBox.confirm(message, title, {
      type: 'warning',
      confirmButtonText: isApprove ? '确认通过' : '确认驳回',
      cancelButtonText: '取消'
    })
  } catch {
    // 用户取消确认框，不执行审批
    return
  }
  actingId.value = approvalId
  actingAction.value = decision
  try {
    if (isApprove) {
      const approved = await approveApproval(approvalId)
      if (approved?.runId) {
        try {
          await resumeRun(approved.runId, {}, { silent: true })
          ElMessage.success('审批已通过并已续跑写入 ERP（Fake）与到货跟踪')
        } catch (resumeError) {
          ElMessage.warning(
            `审批已通过，但续跑失败：${resumeError?.message || '可在列表点击「续跑写 ERP」重试'}`
          )
        }
      } else {
        ElMessage.success('审批已通过')
      }
    } else {
      await rejectApproval(approvalId)
      ElMessage.success('审批已驳回')
    }
    await loadList()
  } catch {
    // 请求层已弹出错误提示，保留当前列表等待重试
  } finally {
    actingId.value = ''
    actingAction.value = ''
  }
}

/**
 * 对已通过的审批单手动续跑写入 ERP（Fake）并生成到货跟踪；仅 planner 可见可用。
 *
 * @param {{ approvalId?: string, runId?: string }} row 审批单行。
 * @returns {Promise<void>}
 */
async function handleResumeApproval(row) {
  if (acting.value || !row?.approvalId || !row?.runId) return
  const { approvalId, runId } = row
  try {
    await ElMessageBox.confirm(
      `确认续跑运行 ${runId}？将写入本地 Fake ERP 并生成到货跟踪（不触达真实 ERP），完成后审批单置为已执行。`,
      '续跑写 ERP',
      { type: 'warning', confirmButtonText: '确认续跑', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  actingId.value = approvalId
  actingAction.value = 'resume'
  try {
    await resumeRun(runId, {}, { silent: true })
    ElMessage.success('已续跑写入 ERP（Fake）并生成到货跟踪')
    await loadList()
  } catch (error) {
    ElMessage.error(error?.message || '续跑失败')
  } finally {
    actingId.value = ''
    actingAction.value = ''
  }
}

onMounted(() => {
  loadList()
})
</script>

<style scoped>
.approvals-page {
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
.filter-card,
.table-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.filter-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 0;
}
.filter-form :deep(.el-form-item) {
  margin-bottom: 0;
  margin-right: 16px;
}
.status-select {
  width: 180px;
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
.muted {
  color: #97a1af;
}
.loading-placeholder {
  min-height: 180px;
}
.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
@media (max-width: 760px) {
  .page-header {
    flex-direction: column;
  }
  .status-select {
    width: 100%;
  }
}
</style>
