<template>
  <div class="history-page">
    <!-- 页面标题与操作 -->
    <section class="page-header">
      <div>
        <h1>选品调研历史记录</h1>
        <p>
          查看历次选品调研运行记录与缓存命中状态。相同参数在缓存有效期（默认 6 小时）内复用结果，
          不重复调用外部数据源与 LLM；计划员可清理缓存，缓存命中记录仍保留在历史中。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="loading" @click="refreshAll">刷新</el-button>
        <router-link to="/product-research" class="back-link">发起新调研</router-link>
      </div>
    </section>

    <!-- 运行级缓存状态与管理 -->
    <el-card shadow="never" class="cache-card">
      <template #header>
        <div class="card-header">
          <strong>运行级缓存状态</strong>
          <el-button
            v-if="canManage"
            type="danger"
            plain
            size="small"
            :loading="clearing"
            @click="handleClearCache"
          >
            清除缓存
          </el-button>
          <span v-else class="muted">缓存清理仅计划员可操作</span>
        </div>
      </template>
      <div v-if="statsError" class="inline-error" role="alert">
        <span>缓存状态加载失败：{{ statsError }}</span>
        <el-button size="small" @click="loadStats">重试</el-button>
      </div>
      <div v-else class="meta-grid">
        <div v-for="item in statsItems" :key="item.key" class="meta-item">
          <span class="meta-label">{{ item.label }}</span>
          <strong class="meta-value">{{ item.value }}</strong>
        </div>
      </div>
    </el-card>

    <!-- 运行历史列表 -->
    <el-card shadow="never" class="list-card">
      <template #header>
        <div class="card-header">
          <strong>调研运行记录</strong>
          <span class="muted">共 {{ total }} 条</span>
        </div>
      </template>

      <div v-if="errorMessage" class="inline-error" role="alert">
        <span>历史记录加载失败：{{ errorMessage }}</span>
        <el-button size="small" :loading="loading" @click="loadList">重新加载</el-button>
      </div>

      <el-table
        v-loading="loading"
        :data="rows"
        row-key="runId"
        stripe
        size="small"
        class="history-table"
        empty-text="暂无调研历史记录"
      >
        <el-table-column prop="runId" label="运行 ID" min-width="170" show-overflow-tooltip />
        <el-table-column prop="query" label="调研问题" min-width="180" show-overflow-tooltip />
        <el-table-column prop="keyword" label="关键词" min-width="120" show-overflow-tooltip />
        <el-table-column prop="intentLabel" label="识别意图" min-width="100" />
        <el-table-column prop="marketplaceLabel" label="亚马逊站点" min-width="100" />
        <el-table-column label="状态" min-width="90">
          <template #default="{ row }">
            <el-tag
              :type="row.statusTagType"
              effect="light"
              size="small"
              disable-transitions
            >
              {{ row.statusLabel }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="pathLabel" label="执行路径" min-width="110" />
        <el-table-column label="缓存状态" min-width="100">
          <template #default="{ row }">
            <el-tag
              :type="row.cachedTagType"
              effect="light"
              size="small"
              disable-transitions
            >
              {{ row.cachedLabel }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="createdBy" label="发起人" min-width="90" />
        <el-table-column prop="createdAt" label="创建时间" min-width="150" />
        <el-table-column label="操作" min-width="150" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.runId !== '—'"
              link
              type="primary"
              size="small"
              @click="openDetail(row.runId)"
            >
              查看结果
            </el-button>
            <el-button
              v-if="canManage && row.runId !== '—'"
              link
              type="danger"
              size="small"
              :loading="deletingId === row.runId"
              :disabled="row.status === 'running'"
              @click="handleDeleteRun(row)"
            >
              删除
            </el-button>
            <span v-if="row.runId === '—'" class="muted">—</span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        class="pagination"
        background
        layout="total, sizes, prev, pager, next"
        :total="total"
        :current-page="pagination.page"
        :page-size="pagination.pageSize"
        :page-sizes="[10, 20, 50, 100]"
        @current-change="handlePageChange"
        @size-change="handleSizeChange"
      />
    </el-card>
  </div>
</template>

<script setup>
/**
 * 选品调研历史记录页：分页展示运行记录（含意图、站点、状态、缓存命中标识），
 * 展示运行级缓存统计并允许计划员清理缓存（二次确认）；点击查看结果跳转详情页。
 * 接口错误均内联展示，不伪造数据。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  clearResearchCache,
  deleteResearchRun,
  fetchResearchCacheStats,
  fetchResearchRuns
} from '@/api/productResearch'
import { useUserStore } from '@/stores/user'
import {
  buildCacheStatsItems,
  buildResearchRunQuery,
  buildResearchRunRows,
  buildRunDetailPath,
  canManageCache
} from '@/utils/productResearch'

const router = useRouter()
const store = useUserStore()

const canManage = computed(() => canManageCache(store.role))

// 历史记录分页与列表状态
const pagination = reactive({ page: 1, pageSize: 20 })
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
// 请求序号：防止慢请求覆盖新结果
let listSeq = 0

// 缓存统计与清理状态
const stats = ref(null)
const statsItems = computed(() => buildCacheStatsItems(stats.value))
const statsError = ref('')
const clearing = ref(false)
const deletingId = ref('')

/**
 * 加载当前页历史记录；失败时清空旧数据并记录内联错误。
 *
 * @returns {Promise<void>} 无返回值
 */
async function loadList() {
  const seq = ++listSeq
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchResearchRuns(
      buildResearchRunQuery({ page: pagination.page, pageSize: pagination.pageSize }),
      { silent: true }
    )
    if (seq !== listSeq) return
    const list = buildResearchRunRows(data?.items)
    rows.value = list
    const rawTotal = Number(data?.total)
    total.value =
      Number.isFinite(rawTotal) && rawTotal >= 0 ? Math.floor(rawTotal) : list.length
  } catch (err) {
    if (seq !== listSeq) return
    rows.value = []
    total.value = 0
    errorMessage.value = err?.message || '请稍后重试'
  } finally {
    if (seq === listSeq) loading.value = false
  }
}

/**
 * 加载缓存统计；失败时保留占位并展示内联错误。
 *
 * @returns {Promise<void>} 无返回值
 */
async function loadStats() {
  statsError.value = ''
  try {
    stats.value = await fetchResearchCacheStats({ silent: true })
  } catch (err) {
    stats.value = null
    statsError.value = err?.message || '请稍后重试'
  }
}

/**
 * 并行刷新历史列表与缓存统计。
 *
 * @returns {Promise<void>} 无返回值
 */
function refreshAll() {
  return Promise.all([loadList(), loadStats()])
}

/**
 * 页码变化：更新页码后重新加载当前页。
 *
 * @param {number} page 新页码。
 * @returns {void}
 */
function handlePageChange(page) {
  pagination.page = page
  loadList()
}

/**
 * 每页条数变化：重置到第 1 页后重新加载。
 *
 * @param {number} size 新每页条数。
 * @returns {void}
 */
function handleSizeChange(size) {
  pagination.pageSize = size
  pagination.page = 1
  loadList()
}

/**
 * 清除全部缓存（仅 planner）：二次确认后调用清理接口并刷新统计与列表。
 *
 * @returns {Promise<void>} 无返回值
 */
async function handleClearCache() {
  if (clearing.value || !canManage.value) return
  try {
    await ElMessageBox.confirm(
      '将清除全部选品调研运行级缓存；后续相同参数的调研会重新执行外部查询与 LLM 分析。',
      '清除缓存',
      { type: 'warning', confirmButtonText: '确认清除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  clearing.value = true
  try {
    const result = await clearResearchCache({ silent: true })
    const cleared = Number(result?.cleared)
    ElMessage.success(`已清除 ${Number.isFinite(cleared) && cleared >= 0 ? cleared : 0} 条缓存`)
    await refreshAll()
  } catch (err) {
    ElMessage.error(err?.message || '清除缓存失败')
  } finally {
    clearing.value = false
  }
}

/**
 * 删除指定调研运行记录（仅 planner）：二次确认后调用删除接口并刷新列表。
 *
 * @param {{ runId: string, status?: string }} row 历史记录行。
 * @returns {Promise<void>} 无返回值。
 */
async function handleDeleteRun(row) {
  const runId = row?.runId
  if (!runId || runId === '—' || !canManage.value || deletingId.value) return
  try {
    await ElMessageBox.confirm(
      `确认删除调研运行记录 ${runId}？对应的步骤快照会一并删除，且不可恢复。`,
      '删除调研记录',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  deletingId.value = runId
  try {
    await deleteResearchRun(runId, { silent: true })
    ElMessage.success('调研记录已删除')
    if (rows.value.length === 1 && pagination.page > 1) pagination.page -= 1
    await loadList()
  } catch (err) {
    ElMessage.error(err?.message || '删除失败')
  } finally {
    deletingId.value = ''
  }
}

/**
 * 跳转到指定运行的调研结果详情页；非法运行 ID 不跳转。
 *
 * @param {string} runId 运行 ID。
 * @returns {void}
 */
function openDetail(runId) {
  const path = buildRunDetailPath(runId)
  if (path) router.push(path)
}

onMounted(() => {
  refreshAll()
})
</script>

<style scoped>
.history-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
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
  display: flex;
  flex: none;
  align-items: center;
  gap: 10px;
}
.header-actions .el-button {
  color: #1f5bd8;
}
.back-link {
  padding: 7px 14px;
  border-radius: 8px;
  background: rgb(255 255 255 / 16%);
  color: #ffffff;
  font-size: 13px;
  text-decoration: none;
}
.back-link:hover {
  background: rgb(255 255 255 / 26%);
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
.meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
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
  font-size: 15px;
  overflow-wrap: anywhere;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  padding: 10px 14px;
  border: 1px solid #fbc4c4;
  border-radius: 10px;
  background: #fef0f0;
  color: #c45656;
  font-size: 13px;
}
.history-table {
  width: 100%;
}
.pagination {
  margin-top: 14px;
  justify-content: flex-end;
}
@media (max-width: 760px) {
  .page-header {
    flex-direction: column;
  }
}
</style>
