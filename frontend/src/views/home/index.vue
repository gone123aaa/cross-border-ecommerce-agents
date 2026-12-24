<template>
  <div class="home-page">
    <!-- 大屏主视觉：港口航拍视频铺底 + 深蓝遮罩，右侧为未来物流枢纽图片素材位 -->
    <section class="home-hero">
      <video
        class="hero-media"
        :poster="HOME_POSTER_URL"
        autoplay
        muted
        loop
        playsinline
        preload="metadata"
        aria-hidden="true"
      >
        <source :src="HOME_VIDEO_URL" type="video/mp4" />
      </video>
      <div class="hero-overlay" aria-hidden="true"></div>

      <div class="hero-content">
        <div class="hero-text">
          <span class="hero-eyebrow">首页 · 智能辅助工作台</span>
          <h1>欢迎回来，{{ store.displayName || store.username || '用户' }}</h1>
          <p>
            跨境电商 Agent 平台：覆盖选品调研与供应链计划，辅助你完成从市场洞察、补货决策到采购执行的全链路闭环。
          </p>
          <div class="hero-meta">
            <el-tag type="primary" effect="dark" round>{{ store.roleLabel || store.role || '未知角色' }}</el-tag>
            <span class="hero-user">账号：{{ store.username || '-' }}</span>
          </div>
        </div>

        <div class="hero-visual" aria-hidden="true">
          <img class="hero-visual-img" :src="HOME_POSTER_URL" alt="" />
          <div class="hero-visual-caption">
            <span class="visual-tag">智能辅助</span>
            <p>选品调研 · 补货决策 · 采购执行</p>
          </div>
        </div>
      </div>
    </section>

    <!-- 快速入口：按角色权限过滤，与左侧菜单保持一致 -->
    <section class="home-section">
      <div class="section-head">
        <div>
          <h2>快速入口</h2>
          <p>左侧菜单与以下入口均按当前角色权限过滤，越权请求由后端统一拦截。</p>
        </div>
      </div>
      <div v-if="shortcuts.length" class="shortcut-grid">
        <router-link
          v-for="(shortcut, index) in shortcuts"
          :key="shortcut.path"
          :to="shortcut.path"
          class="shortcut-card"
        >
          <div class="shortcut-top">
            <span class="shortcut-index">{{ String(index + 1).padStart(2, '0') }}</span>
            <span class="shortcut-arrow" aria-hidden="true">→</span>
          </div>
          <h3 class="shortcut-title">{{ shortcut.title }}</h3>
          <p class="shortcut-desc">{{ shortcut.description }}</p>
        </router-link>
      </div>
      <el-empty v-else description="当前角色暂无可访问的业务入口" :image-size="72" />
    </section>

    <!-- 供应链概览：数据来自 GET /supply-chain/dashboard/overview -->
    <section
      v-loading="loading"
      element-loading-text="正在加载概览..."
      class="home-section overview-section"
    >
      <div class="section-head">
        <div>
          <h2>供应链概览</h2>
          <p>汇总补货草稿、待审批单、审批路由分布与最近运行记录。</p>
        </div>
        <el-button :loading="loading" @click="loadOverview">刷新概览</el-button>
      </div>

      <div v-if="errorMessage" class="overview-error" role="alert">
        <span class="overview-error-text">概览加载失败：{{ errorMessage }}</span>
        <el-button size="small" @click="loadOverview">重新加载</el-button>
      </div>

      <template v-if="overview">
        <div class="metric-grid">
          <div v-for="metric in metrics" :key="metric.key" class="metric-card">
            <div class="metric-head">
              <span class="metric-label">{{ metric.label }}</span>
              <el-tag :type="metric.tagType" effect="light" size="small" disable-transitions>
                概览
              </el-tag>
            </div>
            <div class="metric-value">{{ metric.value }}</div>
            <p class="metric-hint">{{ metric.hint }}</p>
          </div>
        </div>

        <div class="overview-grid">
          <el-card shadow="never" class="home-card">
            <template #header>
              <div class="card-header">
                <span>审批路由分布</span>
                <span class="card-sub">共 {{ routeData.total }} 条</span>
              </div>
            </template>
            <div class="route-list">
              <div v-for="row in routeData.rows" :key="row.key" class="route-row">
                <div class="route-head">
                  <el-tag :type="row.tagType" effect="light" size="small">{{ row.label }}</el-tag>
                  <span class="route-count">{{ row.count }} 条 · {{ row.percent }}%</span>
                </div>
                <el-progress
                  :percentage="row.percent"
                  :stroke-width="8"
                  :show-text="false"
                  :color="routeColor(row.tagType)"
                />
              </div>
            </div>
            <p v-if="routeData.total === 0" class="route-empty">
              暂无审批路由记录，运行补货决策后将在此汇总。
            </p>
          </el-card>

          <el-card shadow="never" class="home-card">
            <template #header>
              <div class="card-header">
                <span>当前角色与权限</span>
                <span class="card-sub">{{ permissions.length }} 项权限</span>
              </div>
            </template>
            <div class="role-line">
              <span class="role-label">当前角色</span>
              <el-tag>{{ store.roleLabel || '未知角色' }}</el-tag>
            </div>
            <p class="role-desc">{{ roleDescription }}</p>
            <p class="role-code">角色编码：{{ store.role || '-' }}</p>
            <el-divider class="role-divider" />
            <div class="permission-list">
              <el-tag
                v-for="permission in permissions"
                :key="permission"
                effect="plain"
                class="permission-tag"
              >
                {{ PERMISSION_LABELS[permission] || permission }}
              </el-tag>
            </div>
            <p class="permission-hint">菜单与操作按钮按角色权限展示，越权请求由后端统一拦截。</p>
          </el-card>
        </div>

        <el-card shadow="never" class="home-card">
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
        v-else-if="!loading && !errorMessage"
        description="暂无概览数据"
        :image-size="72"
      />
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useUserStore } from '@/stores/user'
import { fetchDashboardOverview } from '@/api/supplyChain'
import StatusTag from '@/components/StatusTag.vue'
import { PERMISSION_LABELS } from '@/utils/permission'
import {
  buildApprovalRouteRows,
  buildHomeMetrics,
  buildHomeRunRows,
  buildHomeShortcuts
} from '@/utils/home'

const store = useUserStore()

// 首页视觉素材：默认港口航拍视频 + 未来物流枢纽图片（来源与切换见 public/media/home/README.md）。
const HOME_VIDEO_URL = '/media/home/home-video-port-aerial.mp4'
const HOME_POSTER_URL = '/media/home/home-poster-future-logistics-hub.jpg'

// 审批路由进度条颜色（与 Element Plus 标签色系保持一致）
const ROUTE_COLORS = {
  primary: '#409eff',
  success: '#67c23a',
  warning: '#e6a23c',
  danger: '#f56c6c',
  info: '#909399'
}

// 各角色职责说明（与后端 RBAC 权限矩阵保持一致）
const ROLE_DESCRIPTIONS = {
  planner: '计划员拥有全部权限：可查看数据、运行补货决策、恢复运行、审批通过/驳回，并调整审批策略与自治档位。',
  buyer: '采购员可查看数据、运行补货决策并生成采购订单草稿；不可审批、恢复运行或修改策略。',
  viewer: '查看者仅可查看各页面数据，不可运行决策或执行任何写操作。'
}

const overview = ref(null)
const loading = ref(false)
const errorMessage = ref('')

const roleDescription = computed(
  () => ROLE_DESCRIPTIONS[store.role] || '当前账号角色未识别，请联系管理员确认账号配置。'
)
const permissions = computed(() => store.permissions)
const shortcuts = computed(() => buildHomeShortcuts(store.role))
const metrics = computed(() => buildHomeMetrics(overview.value))
const routeData = computed(() => buildApprovalRouteRows(overview.value))
const runRows = computed(() => buildHomeRunRows(overview.value?.recentRuns))

/**
 * 取审批路由标签色对应的进度条颜色。
 *
 * @param {string} tagType 标签色类型。
 * @returns {string} 颜色值。
 */
function routeColor(tagType) {
  return ROUTE_COLORS[tagType] || ROUTE_COLORS.info
}

/**
 * 加载看板概览：静默请求（错误由页面内联展示并支持重试），失败时保留已有数据。
 *
 * @returns {Promise<void>} 无返回值
 */
async function loadOverview() {
  if (loading.value) return
  loading.value = true
  errorMessage.value = ''
  try {
    overview.value = await fetchDashboardOverview({ silent: true })
  } catch (err) {
    errorMessage.value = err?.message || '请稍后重试'
  } finally {
    loading.value = false
  }
}

onMounted(loadOverview)
</script>

<style scoped>
.home-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.home-hero {
  position: relative;
  overflow: hidden;
  border-radius: 14px;
  background: #1a2440;
  color: #fff;
  box-shadow: 0 10px 28px rgb(31 60 136 / 18%);
}
/* 背景视频铺满主视觉，内容区位于遮罩之上 */
.hero-media {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.hero-overlay {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    120deg,
    rgb(12 22 48 / 92%) 0%,
    rgb(22 48 104 / 82%) 48%,
    rgb(31 60 136 / 62%) 100%
  );
}
.hero-content {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 28px;
  padding: 32px 36px;
}
.hero-text {
  min-width: 0;
  flex: 1;
}
.hero-eyebrow {
  display: inline-block;
  margin-bottom: 10px;
  padding: 2px 10px;
  border-radius: 10px;
  background: #ffffff24;
  font-size: 12px;
  letter-spacing: 0.08em;
}
.hero-text h1 {
  margin: 0;
  font-size: 26px;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.hero-text p {
  margin: 12px 0 0;
  max-width: 640px;
  color: #e6efff;
  font-size: 14px;
  line-height: 1.7;
}
.hero-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 18px;
}
.hero-meta :deep(.el-tag) {
  border: none;
  background: #ffffff;
  color: #1f3c88;
  font-weight: 600;
}
.hero-user {
  color: #dbe8ff;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.hero-visual {
  position: relative;
  flex: none;
  width: 230px;
  height: 184px;
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid #ffffff38;
  box-shadow: 0 12px 30px rgb(6 14 34 / 35%);
}
.hero-visual-img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.hero-visual-caption {
  position: absolute;
  inset: auto 0 0;
  padding: 12px 14px;
  background: linear-gradient(180deg, rgb(10 20 44 / 0%) 0%, rgb(10 20 44 / 86%) 100%);
}
.visual-tag {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 8px;
  background: #ffffff2e;
  font-size: 11px;
  letter-spacing: 0.06em;
}
.hero-visual-caption p {
  margin: 6px 0 0;
  color: #e6efff;
  font-size: 12px;
  line-height: 1.5;
}
.home-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.overview-section {
  position: relative;
  min-height: 140px;
}
.section-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
}
.section-head h2 {
  margin: 0;
  color: #1f2430;
  font-size: 18px;
  line-height: 1.4;
}
.section-head p {
  margin: 4px 0 0;
  color: #697483;
  font-size: 13px;
  line-height: 1.6;
}
.shortcut-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
.shortcut-card {
  display: flex;
  flex-direction: column;
  padding: 16px 18px;
  border: 1px solid #e6e8eb;
  border-radius: 12px;
  background: #fff;
  color: inherit;
  text-decoration: none;
  box-shadow: 0 4px 18px #1a365808;
  transition:
    transform 0.18s ease,
    border-color 0.18s ease,
    box-shadow 0.18s ease;
}
.shortcut-card:hover,
.shortcut-card:focus-visible {
  transform: translateY(-2px);
  border-color: #9fc3ff;
  box-shadow: 0 10px 24px rgb(47 111 235 / 14%);
  outline: none;
}
.shortcut-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.shortcut-index {
  color: #2f6feb;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
}
.shortcut-arrow {
  color: #9aa5b4;
  font-size: 15px;
  transition: color 0.18s ease;
}
.shortcut-card:hover .shortcut-arrow {
  color: #2f6feb;
}
.shortcut-title {
  margin: 0;
  color: #1f2430;
  font-size: 15px;
  line-height: 1.4;
}
.shortcut-desc {
  margin: 6px 0 0;
  color: #697483;
  font-size: 12px;
  line-height: 1.7;
}
.overview-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border: 1px solid #fbc4c4;
  border-radius: 10px;
  background: #fef0f0;
}
.overview-error-text {
  color: #c45656;
  font-size: 13px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.metric-card {
  padding: 16px 18px;
  border: 1px solid #e6e8eb;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 4px 18px #1a365808;
}
.metric-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.metric-label {
  color: #4b5563;
  font-size: 13px;
}
.metric-value {
  margin-top: 10px;
  color: #1f2430;
  font-size: 28px;
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: 0.01em;
}
.metric-hint {
  margin: 8px 0 0;
  color: #8a94a3;
  font-size: 12px;
  line-height: 1.6;
}
.overview-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.home-card {
  border-radius: 12px;
  border-color: #e6e8eb;
  box-shadow: 0 4px 18px #1a365808;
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
.route-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.route-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
}
.route-count {
  color: #4b5563;
  font-size: 12px;
}
.route-empty {
  margin: 14px 0 0;
  color: #697483;
  font-size: 12px;
  line-height: 1.7;
}
.role-line {
  display: flex;
  align-items: center;
  gap: 10px;
}
.role-label {
  color: #4b5563;
  font-size: 13px;
}
.role-desc {
  margin: 10px 0 0;
  color: #3c414b;
  font-size: 14px;
  line-height: 1.8;
}
.role-code {
  margin: 10px 0 0;
  color: #697483;
  font-size: 12px;
}
.role-divider {
  margin: 14px 0;
}
.permission-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.permission-tag {
  margin: 0;
}
.permission-hint {
  margin: 14px 0 0;
  color: #697483;
  font-size: 12px;
  line-height: 1.7;
}
.run-table {
  width: 100%;
}
.muted {
  color: #9aa5b4;
}
@media (max-width: 1100px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .shortcut-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 900px) {
  .overview-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .hero-visual {
    width: 190px;
    height: 152px;
  }
}
@media (max-width: 760px) {
  .hero-content {
    padding: 24px 20px;
  }
  .hero-visual {
    display: none;
  }
  .shortcut-grid,
  .metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .section-head {
    flex-direction: column;
    align-items: flex-start;
  }
}
/* 用户偏好减少动效时隐藏视频，仅保留渐变遮罩与右侧图片素材 */
@media (prefers-reduced-motion: reduce) {
  .hero-media {
    display: none;
  }
  .shortcut-card {
    transition: none;
  }
}
</style>
