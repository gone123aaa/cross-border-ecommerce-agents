<template>
  <div class="research-page">
    <!-- 页面标题 -->
    <section class="page-header">
      <div>
        <h1>选品调研发起</h1>
        <p>
          输入选品问题或关键词，系统识别意图后同步执行九步 Pipeline、单工具分析或通用问答；
          相同参数在 6 小时缓存有效期内复用结果（命中时新建历史记录并标记缓存命中）。
          返回后展示步骤进度、来源与置信度标识、关键图表与调研报告。不展示伪造的实时进度。
        </p>
      </div>
    </section>

    <!-- 调研表单 -->
    <el-card shadow="never" class="form-card">
      <template #header>
        <div class="card-header">
          <strong>调研输入</strong>
          <span class="muted">站点与语言可选，留空由后端按问题推断或使用默认值</span>
        </div>
      </template>

      <el-alert
        v-if="!canRun"
        title="当前角色为只读，不能发起调研"
        type="info"
        show-icon
        :closable="false"
        description="发起选品调研需要运行权限（计划员 / 采购员）；查看者仅可浏览已生成的结果。"
        class="readonly-alert"
      />

      <el-form label-position="top" class="research-form" @submit.prevent>
        <el-form-item label="调研问题 / 关键词" :error="errors.query">
          <el-input
            v-model="form.query"
            type="textarea"
            :rows="4"
            :maxlength="RESEARCH_QUERY_MAX_LENGTH"
            show-word-limit
            resize="vertical"
            placeholder="例如：评估美国站无线充电器市场是否值得进入，关注趋势、竞品和利润"
          />
        </el-form-item>

        <div class="form-row">
          <el-form-item label="目标站点" :error="errors.marketplace" class="form-col">
            <el-select
              v-model="form.marketplace"
              clearable
              placeholder="可选，留空自动识别"
              class="full-width"
            >
              <el-option
                v-for="option in MARKETPLACE_OPTIONS"
                :key="option.value"
                :label="`${option.label}（${option.value}）`"
                :value="option.value"
              />
            </el-select>
          </el-form-item>

          <el-form-item label="输出语言" :error="errors.language" class="form-col">
            <el-input
              v-model="form.language"
              :maxlength="RESEARCH_LANGUAGE_MAX_LENGTH"
              show-word-limit
              clearable
              placeholder="可选，如 zh / en，留空由后端默认"
            />
          </el-form-item>
        </div>

        <div class="form-row">
          <el-form-item label="数据源" :error="errors.dataSource" class="form-col">
            <el-select v-model="form.dataSource" class="full-width">
              <el-option
                v-for="option in RESEARCH_DATA_SOURCE_OPTIONS"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
        </div>

        <el-form-item label="分析维度（未勾选的步骤将跳过，利润 / 评分 / 报告始终执行）" :error="errors.steps">
          <el-checkbox-group v-model="form.steps">
            <el-checkbox
              v-for="option in RESEARCH_STEP_OPTIONS"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>

        <el-form-item
          label="海外补充数据（通过 OKData 获取，按需勾选；需要市场概览）"
          :error="errors.overseasSources"
        >
          <el-checkbox-group v-model="form.overseasSources">
            <el-checkbox
              v-for="option in OVERSEAS_SOURCE_OPTIONS"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>

        <el-form-item v-if="canManageCacheFlag" label="缓存控制">
          <el-checkbox v-model="form.forceRefresh">
            强制刷新（跳过 6 小时缓存并覆盖写入，仅计划员可用）
          </el-checkbox>
        </el-form-item>
      </el-form>

      <div class="form-actions">
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="!canRun || submitting"
          @click="handleSubmit"
        >
          {{ submitting ? '正在执行调研...' : '发起调研' }}
        </el-button>
        <el-button :disabled="submitting" @click="handleReset">清空重置</el-button>
        <span v-if="submitting" class="action-hint">
          调研请求正在同步执行（可能包含多次外部数据查询与 LLM 分析），请耐心等待完成后查看结果。
        </span>
      </div>

      <div v-if="submitError" class="inline-error" role="alert">
        <span>调研执行失败：{{ submitError }}</span>
        <el-button size="small" :loading="submitting" @click="handleRetry">重试</el-button>
      </div>
    </el-card>

    <!-- 按运行 ID 查看结果详情 -->
    <section ref="lookupCardRef" class="lookup-section">
      <el-card shadow="never" class="lookup-card">
        <template #header>
          <div class="card-header">
            <strong>按运行 ID 查看结果</strong>
            <span class="muted">
              历史记录列表可在
              <router-link to="/product-research/history" class="history-link">
                历史记录页
              </router-link>
              查看；输入运行 ID 可直接打开结果详情页
            </span>
          </div>
        </template>
        <div class="lookup-row">
          <el-input
            ref="lookupInputRef"
            v-model="lookupRunId"
            clearable
            placeholder="请输入运行 ID（发起成功后可在结果顶部查看）"
            class="lookup-input"
            @keyup.enter="handleLookup"
          />
          <el-button type="primary" plain @click="handleLookup">查看结果</el-button>
        </div>
        <p v-if="lookupError" class="lookup-error" role="alert">{{ lookupError }}</p>
      </el-card>
    </section>

    <!-- 执行中占位（同步请求，不伪造步骤进度） -->
    <div
      v-if="submitting"
      v-loading="true"
      element-loading-text="正在同步执行选品调研，完成后将展示步骤明细与报告..."
      class="running-placeholder"
      aria-live="polite"
    ></div>

    <!-- 本次调研结果 -->
    <template v-if="runResult">
      <div class="result-toolbar">
        <strong>本次调研结果</strong>
        <router-link v-if="detailPath" :to="detailPath" class="detail-link">
          在独立结果页查看 →
        </router-link>
      </div>
      <ResearchRunResult :run="runResult" />
    </template>
  </div>
</template>

<script setup>
/**
 * 选品调研发起页：填写问题/站点/语言并调用 POST /product-research/runs 同步执行调研；
 * 提交期间展示加载占位，返回后内联展示完整结果（步骤进度、降级来源标识、图表与报告），
 * 并提供按运行 ID 查看结果详情与跳转到独立结果详情页的入口；只读角色禁用提交并由后端 403 兜底。
 */
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { createResearchRun } from '@/api/productResearch'
import ResearchRunResult from '@/components/ResearchRunResult.vue'
import { useUserStore } from '@/stores/user'
import {
  MARKETPLACE_OPTIONS,
  OVERSEAS_SOURCE_OPTIONS,
  RESEARCH_DATA_SOURCE_OPTIONS,
  RESEARCH_LANGUAGE_MAX_LENGTH,
  RESEARCH_QUERY_MAX_LENGTH,
  RESEARCH_STEP_OPTIONS,
  buildRunDetailPath,
  canManageCache,
  canRunResearch,
  validateResearchForm
} from '@/utils/productResearch'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

// 表单状态：marketplace 与 language 留空表示不传，由后端默认处理；forceRefresh 仅计划员可选
const form = reactive({
  query: '',
  marketplace: '',
  language: '',
  forceRefresh: false,
  dataSource: 'auto',
  steps: RESEARCH_STEP_OPTIONS.map((option) => option.value),
  overseasSources: []
})
const errors = ref({})
const submitting = ref(false)
const submitError = ref('')
const runResult = ref(null)
// 最近一次校验通过的载荷，供失败重试复用
let lastPayload = null

// 「结果详情」菜单入口状态：按运行 ID 跳转到独立结果详情页
const lookupRunId = ref('')
const lookupError = ref('')
const lookupInputRef = ref(null)
const lookupCardRef = ref(null)

const canRun = computed(() => canRunResearch(store.role))
const canManageCacheFlag = computed(() => canManageCache(store.role))
const detailPath = computed(() => buildRunDetailPath(runResult.value?.runId))

// 通过侧边栏「结果详情」进入（?lookup=1）时聚焦运行 ID 输入框并滚动到查询卡片
watch(
  () => route.query.lookup,
  async (value) => {
    if (!value) return
    await nextTick()
    lookupInputRef.value?.focus?.()
    lookupCardRef.value?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
  },
  { immediate: true }
)

/**
 * 校验运行 ID 并跳转到选品调研结果详情页；空值仅内联提示，不发起跳转。
 *
 * @returns {void}
 */
function handleLookup() {
  const path = buildRunDetailPath(lookupRunId.value)
  if (!path) {
    lookupError.value = '请输入运行 ID'
    return
  }
  lookupError.value = ''
  router.push(path)
}

/**
 * 校验表单并发起调研；成功后展示本次结果，失败时内联展示错误并支持重试。
 *
 * @returns {Promise<void>} 无返回值
 */
async function handleSubmit() {
  if (submitting.value || !canRun.value) return
  const checked = validateResearchForm(form)
  errors.value = checked.errors
  if (!checked.valid) return
  lastPayload = checked.payload
  await executeRun(checked.payload)
}

/**
 * 执行调研请求：静默请求（错误在页面内联展示），成功后保存运行详情并提示。
 *
 * @param {{ query: string, marketplace?: string, language?: string, forceRefresh?: boolean }} payload 已校验请求载荷。
 * @returns {Promise<void>} 无返回值
 */
async function executeRun(payload) {
  submitting.value = true
  submitError.value = ''
  try {
    const data = await createResearchRun(payload, { silent: true })
    runResult.value = data
    ElMessage.success(
      data?.cached ? '命中运行级缓存，已返回结果' : '调研完成，已生成结果'
    )
  } catch (err) {
    runResult.value = null
    submitError.value = err?.message || '请稍后重试'
  } finally {
    submitting.value = false
  }
}

/**
 * 按最近一次校验通过的载荷重试调研。
 *
 * @returns {Promise<void>} 无返回值
 */
async function handleRetry() {
  if (submitting.value || !lastPayload) return
  await executeRun(lastPayload)
}

/**
 * 清空表单、校验错误、提交错误与上次结果。
 *
 * @returns {void}
 */
function handleReset() {
  if (submitting.value) return
  form.query = ''
  form.marketplace = ''
  form.language = ''
  form.forceRefresh = false
  form.dataSource = 'auto'
  form.steps = RESEARCH_STEP_OPTIONS.map((option) => option.value)
  form.overseasSources = []
  errors.value = {}
  submitError.value = ''
  lastPayload = null
  runResult.value = null
}
</script>

<style scoped>
.research-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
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
.form-card {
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
.readonly-alert {
  margin-bottom: 14px;
}
.research-form {
  max-width: 880px;
}
.form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.full-width {
  width: 100%;
}
.form-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.action-hint {
  flex: 1;
  min-width: 240px;
  color: #697483;
  font-size: 12px;
  line-height: 1.6;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 14px;
  padding: 12px 16px;
  border: 1px solid #fbc4c4;
  border-radius: 10px;
  background: #fef0f0;
  color: #c45656;
  font-size: 13px;
}
.lookup-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.lookup-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.lookup-input {
  max-width: 420px;
  flex: 1;
  min-width: 220px;
}
.lookup-error {
  margin: 8px 0 0;
  color: #c45656;
  font-size: 12px;
  line-height: 1.6;
}
.running-placeholder {
  min-height: 200px;
  border: 1px solid #e6e8eb;
  border-radius: 12px;
  background: #ffffff;
}
.result-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: #1f2d3d;
  font-size: 15px;
}
.detail-link {
  color: #2f6feb;
  font-size: 13px;
  text-decoration: none;
}
.detail-link:hover {
  text-decoration: underline;
}
@media (max-width: 760px) {
  .form-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .card-header {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
