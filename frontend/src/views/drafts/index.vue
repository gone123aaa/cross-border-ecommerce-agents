<template>
  <div class="drafts-page">
    <!-- 页面标题与刷新操作 -->
    <section class="page-header">
      <div>
        <h1>采购计划</h1>
        <p>
          查看运行生成的采购方案草稿、关联补货决策与推荐供应商评分；有运行权限且草稿处于「草稿」状态时，可生成采购订单。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="loading" @click="refreshList">刷新列表</el-button>
      </div>
    </section>

    <!-- 状态过滤 -->
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="草稿状态">
          <el-select
            v-model="filters.status"
            placeholder="全部状态"
            class="status-select"
            aria-label="草稿状态过滤"
            @change="handleSearch"
          >
            <el-option
              v-for="option in DRAFT_STATUS_OPTIONS"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit" :loading="loading">查询</el-button>
          <el-button :disabled="loading" @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 草稿列表 -->
    <el-card shadow="never" class="table-card">
      <div v-if="errorMessage" class="inline-error" role="alert">
        <span>草稿列表加载失败：{{ errorMessage }}</span>
        <el-button size="small" :loading="loading" @click="retryList">重新加载</el-button>
      </div>
      <template v-else>
        <el-table
          v-if="rows.length"
          v-loading="loading"
          :data="rows"
          row-key="draftId"
          stripe
          class="draft-table"
        >
          <el-table-column prop="draftId" label="草稿 ID" min-width="190" show-overflow-tooltip />
          <el-table-column prop="sku" label="商品 SKU" min-width="120" show-overflow-tooltip />
          <el-table-column prop="supplierId" label="供应商" min-width="100" show-overflow-tooltip />
          <el-table-column prop="quantity" label="补货数量" min-width="100" align="right" />
          <el-table-column prop="unitCost" label="采购单价" min-width="110" align="right" />
          <el-table-column prop="cargoValue" label="货值" min-width="120" align="right" />
          <el-table-column label="状态" min-width="130">
            <template #default="{ row }">
              <StatusTag kind="draftStatus" :value="row.status" fallback="—" size="small" />
            </template>
          </el-table-column>
          <el-table-column prop="createdBy" label="创建人" min-width="90" />
          <el-table-column prop="createdAt" label="创建时间" min-width="170" />
          <el-table-column label="操作" min-width="100" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDetail(row.draftId)">查看详情</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-else-if="loading" class="loading-placeholder" aria-hidden="true"></div>
        <el-empty v-else description="暂无补货草稿" :image-size="72" />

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

    <!-- 草稿详情抽屉 -->
    <el-drawer
      v-model="drawerVisible"
      title="草稿详情"
      size="720px"
      destroy-on-close
      @closed="resetDetail"
    >
      <div v-loading="detailLoading" class="drawer-body">
        <div v-if="detailError" class="inline-error" role="alert">
          <span>草稿详情加载失败：{{ detailError }}</span>
          <el-button size="small" @click="reloadDetail">重新加载</el-button>
        </div>

        <template v-else-if="detail">
          <el-alert
            v-if="isDeniedDraft"
            title="策略拒绝"
            type="error"
            show-icon
            :closable="false"
            description="关联运行已被当前策略拒绝，未生成采购订单，也不能由该草稿生成采购订单。"
          />
          <!-- 操作区：仅在具备 run 权限且草稿仍为 draft 时可生成采购单 -->
          <div v-if="canCreate || createdOrder" class="drawer-actions">
            <el-button
              v-if="canCreate"
              type="primary"
              :loading="creating"
              :disabled="creating"
              @click="handleCreateOrder"
            >
              生成采购订单
            </el-button>
            <el-button v-if="createdOrder" type="success" plain @click="goToOrder">
              查看采购订单{{ createdOrder.poId ? ` ${createdOrder.poId}` : '' }}
            </el-button>
          </div>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>草稿信息</strong>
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

          <DecisionDetail :decision="detail.decision" title="关联决策明细" />

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>决策解释</strong>
            </template>
            <p class="explanation-text">{{ explanationText }}</p>
          </el-card>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
/**
 * 补货建议页：按状态过滤分页展示补货草稿；详情抽屉复用草稿摘要、
 * 供应商候选评分表（buildSupplierPanel）与关联决策明细；有 run 权限且草稿为
 * draft 状态时，经二次确认由草稿生成采购订单，并刷新详情与列表。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createPurchaseOrderFromDraft,
  fetchDraftDetail,
  fetchDrafts
} from '@/api/supplyChain'
import DecisionDetail from '@/components/DecisionDetail.vue'
import StatusTag from '@/components/StatusTag.vue'
import { useUserStore } from '@/stores/user'
import { buildSupplierPanel } from '@/utils/decision'
import {
  DRAFT_STATUS_OPTIONS,
  buildDraftList,
  buildDraftQuery,
  buildDraftSummaryItems
} from '@/utils/drafts'
import { formatText } from '@/utils/format'
import {
  DEFAULT_PAGE_SIZE,
  PAGE_SIZE_OPTIONS,
  canCreatePurchaseOrder
} from '@/utils/supplyChain'

const store = useUserStore()
const router = useRouter()

// 列表过滤与分页状态
const filters = reactive({ status: '' })
const pagination = reactive({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
const listData = ref(null)
const loading = ref(false)
const errorMessage = ref('')
// 记录最近一次查询参数，供错误内联重试复用
let lastQuery = buildDraftQuery({ status: '', page: 1, pageSize: DEFAULT_PAGE_SIZE })
// 列表请求序号，避免慢请求覆盖新结果
let listSeq = 0

const listResult = computed(() => buildDraftList(listData.value))
const rows = computed(() => listResult.value.rows)
const total = computed(() => listResult.value.total)

// 详情抽屉状态
const drawerVisible = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const creating = ref(false)
const createdOrder = ref(null)
// 当前打开的草稿 ID，用于重试与丢弃过期响应
let activeDraftId = ''

const summaryItems = computed(() => buildDraftSummaryItems(detail.value))
const supplierPanel = computed(() => buildSupplierPanel(detail.value))
const explanationText = computed(() => formatText(detail.value?.explanation))
const canCreate = computed(() => canCreatePurchaseOrder(store.role, detail.value))
// 关联决策被策略拒绝（approvalRoute=deny）的草稿不允许生成采购订单
const isDeniedDraft = computed(
  () => detail.value?.decision?.approvalRoute === 'deny'
)

/**
 * 加载草稿列表；失败时清空旧列表并记录错误，由页内内联错误区展示与重试。
 *
 * @param {{ status?: string, page?: number, pageSize?: number }} [rawQuery] 过滤与分页条件。
 * @returns {Promise<void>}
 */
async function loadList(rawQuery) {
  const query =
    rawQuery || { status: filters.status, page: pagination.page, pageSize: pagination.pageSize }
  const built = buildDraftQuery(query)
  lastQuery = built
  const seq = ++listSeq
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchDrafts(built, { silent: true })
    if (seq !== listSeq) return
    listData.value = data
  } catch (err) {
    if (seq !== listSeq) return
    listData.value = null
    errorMessage.value = err?.message || '加载草稿列表失败'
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
 * 加载指定草稿详情；失败时清空详情并记录错误，由抽屉内联错误区展示与重试。
 *
 * @param {string} draftId 草稿 ID。
 * @returns {Promise<void>}
 */
async function loadDetail(draftId) {
  activeDraftId = draftId
  detailLoading.value = true
  detailError.value = ''
  try {
    const data = await fetchDraftDetail(draftId, { silent: true })
    if (activeDraftId !== draftId) return
    detail.value = data
  } catch (err) {
    if (activeDraftId !== draftId) return
    detail.value = null
    detailError.value = err?.message || '加载草稿详情失败'
  } finally {
    if (activeDraftId === draftId) detailLoading.value = false
  }
}

/**
 * 打开详情抽屉并加载草稿详情。
 *
 * @param {string} draftId 草稿 ID。
 */
function openDetail(draftId) {
  if (!draftId || draftId === '—') return
  createdOrder.value = null
  detail.value = null
  detailError.value = ''
  drawerVisible.value = true
  loadDetail(draftId)
}

/**
 * 重试加载当前抽屉对应的草稿详情。
 */
function reloadDetail() {
  if (activeDraftId) loadDetail(activeDraftId)
}

/**
 * 抽屉关闭动画结束后清理详情状态，避免下次打开闪现旧数据。
 */
function resetDetail() {
  activeDraftId = ''
  detail.value = null
  detailError.value = ''
  detailLoading.value = false
  creating.value = false
  createdOrder.value = null
}

/**
 * 二次确认后由当前草稿生成采购订单；成功后刷新详情与列表，
 * 并保留生成结果以便跳转查看采购订单。
 *
 * @returns {Promise<void>}
 */
async function handleCreateOrder() {
  if (creating.value || !detail.value) return
  const draftId = detail.value.draftId
  try {
    await ElMessageBox.confirm(
      `确认由草稿 ${draftId} 生成采购订单？生成后将进入采购订单/审批流程，草稿状态变为「已生成采购单」。`,
      '生成采购订单',
      { type: 'warning', confirmButtonText: '确认生成', cancelButtonText: '取消' }
    )
  } catch {
    // 用户取消确认框，不执行生成
    return
  }
  creating.value = true
  try {
    const order = await createPurchaseOrderFromDraft(draftId)
    createdOrder.value = order && typeof order === 'object' ? order : {}
    ElMessage.success('采购订单已生成')
    await Promise.all([loadDetail(draftId), loadList()])
  } catch {
    // 请求层已弹出错误提示，保留当前详情等待重试
  } finally {
    creating.value = false
  }
}

/**
 * 跳转到采购订单页面并携带新生成的 poId（供后续订单页定位）。
 */
function goToOrder() {
  const poId = createdOrder.value?.poId
  if (!poId) {
    ElMessage.warning('未返回采购订单编号，请前往采购订单页查看')
    return
  }
  router.push({ path: '/purchase-execution', query: { tab: 'orders', poId: String(poId) } })
}

onMounted(() => {
  loadList()
})
</script>

<style scoped>
.drafts-page {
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
.table-card,
.detail-card {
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
  gap: 10px;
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
.reason-text {
  margin-bottom: 12px;
}
.recommend-tag {
  margin-left: 6px;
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
