<template>
  <div class="dashboard-page">
    <!-- 页面标题与全局操作 -->
    <section class="dashboard-header">
      <div>
        <h1>供应链计划看板</h1>
        <p>
          汇总补货草稿、待审批单、审批路由分布、最近运行与策略版本；有运行权限的角色可直接发起补货决策。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="overviewLoading || policiesLoading" @click="loadAll">刷新数据</el-button>
        <el-button v-if="canRun" type="primary" @click="dialogVisible = true">
          运行补货决策
        </el-button>
      </div>
    </section>

    <section
      v-loading="overviewLoading"
      element-loading-text="正在加载看板概览..."
      class="dashboard-block"
    >
      <div v-if="overviewError" class="inline-error" role="alert">
        <span>概览加载失败：{{ overviewError }}</span>
        <el-button size="small" @click="loadOverview">重新加载</el-button>
      </div>

      <template v-if="overview">
        <!-- 概览指标卡：点击跳转到对应业务页面 -->
        <div class="metric-grid">
          <router-link
            v-for="metric in metrics"
            :key="metric.key"
            :to="metricPath(metric.key)"
            class="metric-card"
          >
            <div class="metric-head">
              <span class="metric-label">{{ metric.label }}</span>
              <el-tag :type="metric.tagType" effect="light" size="small" disable-transitions>
                查看
              </el-tag>
            </div>
            <div class="metric-value">{{ metric.value }}</div>
            <p class="metric-hint">{{ metric.hint }}</p>
          </router-link>
        </div>

        <div class="dashboard-grid">
          <!-- 审批路由分布饼图：数据来自 overview.approvalRouteDistribution -->
          <el-card shadow="never" class="dash-card chart-card">
            <template #header>
              <div class="card-header">
                <span>审批路由分布</span>
                <span class="card-sub">共 {{ routeData.total }} 条</span>
              </div>
            </template>
            <div
              v-if="routeHasData"
              ref="chartEl"
              class="route-chart"
              role="img"
              aria-label="审批路由分布饼图"
            ></div>
            <el-empty
              v-else
              description="暂无审批路由记录，运行补货决策后将在此汇总"
              :image-size="72"
            />
          </el-card>

          <!-- 策略版本：计划员可回滚到历史版本 -->
          <el-card
            v-loading="policiesLoading"
            element-loading-text="正在加载策略版本..."
            shadow="never"
            class="dash-card policy-card"
          >
            <template #header>
              <div class="card-header">
                <span>策略版本</span>
                <span class="card-sub">当前生效：{{ policyData.activeVersion }}</span>
              </div>
            </template>
            <div v-if="policiesError" class="inline-error" role="alert">
              <span>策略版本加载失败：{{ policiesError }}</span>
              <el-button size="small" @click="loadPolicies">重新加载</el-button>
            </div>
            <el-table v-if="policyData.rows.length" :data="policyData.rows" stripe>
              <el-table-column prop="version" label="版本号" min-width="80" />
              <el-table-column label="状态" min-width="100">
                <template #default="{ row }">
                  <el-tag :type="row.statusTagType" effect="light" size="small" disable-transitions>
                    {{ row.statusLabel }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="autoLimit" label="自动通过上限" min-width="130" />
              <el-table-column prop="approvalLimit" label="审批上限" min-width="130" />
              <el-table-column label="自治档" min-width="100">
                <template #default="{ row }">
                  <el-tag
                    :type="row.autonomyLevelTagType"
                    effect="light"
                    size="small"
                    disable-transitions
                  >
                    {{ row.autonomyLevelLabel }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" min-width="120" fixed="right">
                <template #default="{ row }">
                  <el-button
                    v-if="canRollback(row)"
                    link
                    type="primary"
                    :loading="rollingBackVersion === row.version"
                    :disabled="Boolean(rollingBackVersion)"
                    @click="handleRollback(row)"
                  >
                    回滚至此版本
                  </el-button>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty
              v-else-if="!policiesLoading && !policiesError"
              description="暂无策略版本"
              :image-size="72"
            />
          </el-card>
        </div>

        <!-- 最近运行 -->
        <el-card shadow="never" class="dash-card">
          <template #header>
            <div class="card-header">
              <span>最近运行</span>
              <router-link to="/runs" class="card-link">查看全部运行 →</router-link>
            </div>
          </template>
          <el-table v-if="runRows.length" :data="runRows" stripe class="run-table">
            <el-table-column prop="runId" label="运行 ID" min-width="180" show-overflow-tooltip />
            <el-table-column prop="sku" label="SKU" min-width="120" show-overflow-tooltip />
            <el-table-column prop="asOf" label="决策日期" min-width="110" />
            <el-table-column label="状态" min-width="100">
              <template #default="{ row }">
                <StatusTag kind="runStatus" :value="row.status" fallback="未知" size="small" />
              </template>
            </el-table-column>
            <el-table-column label="审批路由" min-width="110">
              <template #default="{ row }">
                <StatusTag
                  v-if="row.approvalRoute"
                  kind="approvalRoute"
                  :value="row.approvalRoute"
                  fallback="—"
                  size="small"
                />
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>
            <el-table-column label="停止原因" min-width="130">
              <template #default="{ row }">
                <StatusTag
                  v-if="row.stopReason"
                  kind="stopReason"
                  :value="row.stopReason"
                  fallback="—"
                  size="small"
                />
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>
            <el-table-column prop="createdBy" label="创建人" min-width="100" show-overflow-tooltip />
            <el-table-column prop="createdAt" label="创建时间" min-width="170" />
          </el-table>
          <el-empty v-else description="暂无运行记录" :image-size="72" />
        </el-card>
      </template>

      <el-empty
        v-else-if="!overviewLoading && !overviewError"
        description="暂无看板概览数据"
        :image-size="72"
      />
    </section>

    <RunDecisionDialog
      v-model="dialogVisible"
      :role="store.role"
      @created="handleRunCreated"
    />
  </div>
</template>

<script setup>
/**
 * 供应链计划看板页面：展示概览指标、审批路由分布饼图、策略版本列表（计划员可回滚）
 * 与最近运行记录；有 run 权限的角色可打开运行补货决策弹窗并在成功后刷新概览。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import * as echarts from 'echarts/core'
import { PieChart } from 'echarts/charts'
import { LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { useUserStore } from '@/stores/user'
import {
  fetchDashboardOverview,
  fetchPolicyVersions,
  rollbackPolicyVersion
} from '@/api/supplyChain'
import RunDecisionDialog from '@/components/RunDecisionDialog.vue'
import StatusTag from '@/components/StatusTag.vue'
import { buildPolicyVersionRows, buildRouteChartOption } from '@/utils/dashboard'
import {
  buildApprovalRouteRows,
  buildHomeMetrics,
  buildHomeRunRows
} from '@/utils/home'
import { canRollbackPolicyVersion, canRunDecision } from '@/utils/supplyChain'

echarts.use([PieChart, LegendComponent, TooltipComponent, CanvasRenderer])

// 指标卡跳转路径（与指标 key 一一对应）
const METRIC_PATHS = {
  draftCount: '/drafts',
  pendingApprovalCount: '/approvals',
  approvalRouteTotal: '/runs',
  recentRunCount: '/runs'
}

const store = useUserStore()

const overview = ref(null)
const overviewLoading = ref(false)
const overviewError = ref('')
const policies = ref(null)
const policiesLoading = ref(false)
const policiesError = ref('')
const rollingBackVersion = ref('')
const dialogVisible = ref(false)
const chartEl = ref(null)
let chartInstance = null

const canRun = computed(() => canRunDecision(store.role))
const metrics = computed(() => buildHomeMetrics(overview.value))
const routeData = computed(() => buildApprovalRouteRows(overview.value))
const routeHasData = computed(() => routeData.value.total > 0)
const runRows = computed(() => buildHomeRunRows(overview.value?.recentRuns))
const policyData = computed(() => buildPolicyVersionRows(policies.value))

/**
 * 取指标卡对应的跳转路径。
 *
 * @param {string} key 指标 key。
 * @returns {string} 路由路径。
 */
function metricPath(key) {
  return METRIC_PATHS[key] || '/home'
}

/**
 * 判断策略版本行是否显示回滚按钮（仅 planner 且非当前生效版本）。
 *
 * @param {{ active?: boolean }|null|undefined} row 策略版本行。
 * @returns {boolean} 可回滚返回 true。
 */
function canRollback(row) {
  return canRollbackPolicyVersion(store.role, row)
}

/**
 * 加载看板概览：静默请求（错误由页面内联展示并支持重试），失败时保留已有数据。
 *
 * @returns {Promise<void>} 无返回值
 */
async function loadOverview() {
  if (overviewLoading.value) return
  overviewLoading.value = true
  overviewError.value = ''
  try {
    overview.value = await fetchDashboardOverview({ silent: true })
  } catch (err) {
    overviewError.value = err?.message || '请稍后重试'
  } finally {
    overviewLoading.value = false
  }
}

/**
 * 加载策略版本列表：一次取足够条数，静默请求并内联展示错误。
 *
 * @returns {Promise<void>} 无返回值
 */
async function loadPolicies() {
  if (policiesLoading.value) return
  policiesLoading.value = true
  policiesError.value = ''
  try {
    policies.value = await fetchPolicyVersions({ page: 1, pageSize: 100 }, { silent: true })
  } catch (err) {
    policiesError.value = err?.message || '请稍后重试'
  } finally {
    policiesLoading.value = false
  }
}

/**
 * 并行刷新概览与策略版本。
 *
 * @returns {Promise<void>} 无返回值
 */
async function loadAll() {
  await Promise.all([loadOverview(), loadPolicies()])
}

/** 销毁 ECharts 实例，避免路由切换后残留。 */
function disposeChart() {
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
}

/**
 * 按当前路由分布渲染或更新饼图；无数据时销毁实例。
 *
 * @returns {void} 无返回值
 */
function renderChart() {
  const el = chartEl.value
  if (!el || !routeHasData.value) {
    disposeChart()
    return
  }
  if (!chartInstance) {
    chartInstance = echarts.init(el)
  }
  chartInstance.setOption(buildRouteChartOption(routeData.value.rows), true)
  chartInstance.resize()
}

/** 窗口尺寸变化时重绘图表。 */
function handleResize() {
  if (chartInstance) chartInstance.resize()
}

/**
 * 提醒用户确认并回滚策略版本；成功后提示并刷新策略版本列表。
 *
 * @param {{ version: string, active?: boolean }} row 目标策略版本行。
 * @returns {Promise<void>} 无返回值
 */
async function handleRollback(row) {
  if (!canRollback(row) || rollingBackVersion.value) return
  try {
    await ElMessageBox.confirm(
      `确认回滚到策略版本 ${row.version}？回滚后新的补货决策将按该版本的阈值与自治档计算。`,
      '回滚策略版本',
      { type: 'warning', confirmButtonText: '确认回滚', cancelButtonText: '取消' }
    )
  } catch {
    // 用户取消确认框，不执行回滚
    return
  }
  rollingBackVersion.value = row.version
  try {
    await rollbackPolicyVersion(row.version)
    ElMessage.success(`已回滚到策略版本 ${row.version}`)
    await loadPolicies()
  } catch {
    // 请求层已弹出错误提示，保留当前列表等待重试
  } finally {
    rollingBackVersion.value = ''
  }
}

/**
 * 运行补货决策成功后的回调：刷新看板概览（最近运行与指标卡）。
 *
 * @returns {Promise<void>} 无返回值
 */
async function handleRunCreated() {
  await loadOverview()
}

// 概览或路由分布变化后，在 DOM 更新完成时重绘饼图
watch([routeData, routeHasData], async () => {
  await nextTick()
  renderChart()
})

onMounted(() => {
  window.addEventListener('resize', handleResize)
  loadAll()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  disposeChart()
})
</script>

<style scoped>
.dashboard-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.dashboard-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px;
  border-radius: 14px;
  border: 1px solid #e6e8eb;
  background: linear-gradient(120deg, #f5f9ff 0%, #ffffff 62%);
}
.dashboard-header h1 {
  margin: 0;
  color: #1f2d3d;
  font-size: 20px;
  line-height: 1.4;
}
.dashboard-header p {
  margin: 8px 0 0;
  max-width: 720px;
  color: #697483;
  font-size: 13px;
  line-height: 1.7;
}
.header-actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 10px;
}
.dashboard-block {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 140px;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border: 1px solid #fde2e2;
  border-radius: 10px;
  background: #fef0f0;
  color: #c45656;
  font-size: 13px;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.metric-card {
  display: block;
  padding: 16px 18px;
  border: 1px solid #e6e8eb;
  border-radius: 12px;
  background: #ffffff;
  color: inherit;
  text-decoration: none;
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}
.metric-card:hover {
  border-color: #b8d0ff;
  box-shadow: 0 10px 24px rgb(47 111 235 / 10%);
  transform: translateY(-2px);
}
.metric-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.metric-label {
  color: #697483;
  font-size: 13px;
}
.metric-value {
  margin-top: 10px;
  color: #1f2d3d;
  font-size: 28px;
  font-weight: 700;
  line-height: 1.2;
}
.metric-hint {
  margin: 8px 0 0;
  color: #8a94a6;
  font-size: 12px;
  line-height: 1.6;
}
.dashboard-grid {
  display: grid;
  grid-template-columns: minmax(0, 5fr) minmax(0, 7fr);
  gap: 16px;
}
.dash-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-weight: 600;
}
.card-sub {
  color: #697483;
  font-size: 12px;
  font-weight: 400;
}
.card-link {
  color: #2f6feb;
  font-size: 12px;
  font-weight: 400;
  text-decoration: none;
}
.card-link:hover {
  text-decoration: underline;
}
.route-chart {
  width: 100%;
  height: 280px;
}
.muted {
  color: #a0a8b5;
}
@media (max-width: 1100px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .dashboard-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 760px) {
  .dashboard-header {
    flex-direction: column;
  }
  .metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
