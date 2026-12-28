<template>
  <div class="research-page">
    <!-- 页面标题 -->
    <section class="page-header">
      <div>
        <h1>选品调研发起</h1>
        <p>
          输入选品问题或关键词，系统识别意图后在后台执行九步 Pipeline、单工具分析或通用问答；
          相同参数在 6 小时缓存有效期内复用结果（命中时新建历史记录并标记缓存命中）。
          执行中实时轮询展示步骤进度，完成后展示来源与置信度标识、关键图表与调研报告；不展示伪造的实时进度。
        </p>
      </div>
    </section>

    <!-- 调研表单 -->
    <el-card shadow="never" class="form-card">
      <template #header>
        <div class="card-header">
          <strong>调研输入</strong>
          <span class="muted">亚马逊站点可选，留空由后端按问题推断；输出语言默认中文</span>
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
            placeholder="例如：评估亚马逊美国站无线充电器市场是否值得进入，关注趋势、竞品和利润"
          />
        </el-form-item>

        <div class="form-row">
          <el-form-item label="目标站点（亚马逊）" :error="errors.marketplace" class="form-col">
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

        <el-collapse v-model="advancedOpen" class="advanced-collapse">
          <el-collapse-item name="advanced">
            <template #title>
              <span class="advanced-title">高级参数（可选，覆盖自动识别）</span>
            </template>
            <p class="advanced-hint">
              留空表示由意图识别自动推断；填写的参数会覆盖自动识别结果，并计入缓存键。
            </p>
            <div class="param-group">
              <h4>利润参数</h4>
              <div class="param-grid">
                <el-form-item label="售价（美元）" :error="errors.additionalParams?.selling_price">
                  <el-input
                    v-model="form.additionalParams.selling_price"
                    type="number"
                    min="0"
                    step="0.01"
                    clearable
                    placeholder="如 29.99"
                  />
                </el-form-item>
                <el-form-item label="成本价" :error="errors.additionalParams?.cost_price">
                  <el-input
                    v-model="form.additionalParams.cost_price"
                    type="number"
                    min="0"
                    step="0.01"
                    clearable
                    placeholder="如 8.5"
                  />
                </el-form-item>
                <el-form-item label="重量（lb）" :error="errors.additionalParams?.weight_lb">
                  <el-input
                    v-model="form.additionalParams.weight_lb"
                    type="number"
                    min="0"
                    step="0.1"
                    clearable
                    placeholder="如 1.0"
                  />
                </el-form-item>
                <el-form-item label="尺寸档位" :error="errors.additionalParams?.size_tier">
                  <el-select
                    v-model="form.additionalParams.size_tier"
                    clearable
                    placeholder="默认 small_standard"
                    class="full-width"
                  >
                    <el-option
                      v-for="option in SIZE_TIER_OPTIONS"
                      :key="option.value"
                      :label="option.label"
                      :value="option.value"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="目标利润率" :error="errors.additionalParams?.target_margin">
                  <el-input
                    v-model="form.additionalParams.target_margin"
                    type="number"
                    min="0"
                    max="1"
                    step="0.01"
                    clearable
                    placeholder="0~1，默认 0.25"
                  />
                </el-form-item>
              </div>
            </div>
            <div class="param-group">
              <h4>供应商参数</h4>
              <div class="param-grid">
                <el-form-item label="供应商平台" :error="errors.additionalParams?.platform">
                  <el-select
                    v-model="form.additionalParams.platform"
                    clearable
                    placeholder="默认 1688"
                    class="full-width"
                  >
                    <el-option
                      v-for="option in SUPPLIER_PLATFORM_OPTIONS"
                      :key="option.value"
                      :label="option.label"
                      :value="option.value"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="价格上限" :error="errors.additionalParams?.max_price">
                  <el-input
                    v-model="form.additionalParams.max_price"
                    type="number"
                    min="0"
                    step="0.01"
                    clearable
                    placeholder="可选"
                  />
                </el-form-item>
                <el-form-item
                  label="起订量上限"
                  :error="errors.additionalParams?.min_order_quantity"
                >
                  <el-input
                    v-model="form.additionalParams.min_order_quantity"
                    type="number"
                    min="1"
                    step="1"
                    clearable
                    placeholder="可选"
                  />
                </el-form-item>
              </div>
            </div>
            <div class="param-group">
              <h4>评论 / 关键词 / 样本 / 类目 / 趋势</h4>
              <div class="param-grid">
                <el-form-item label="最大评论数" :error="errors.additionalParams?.max_reviews">
                  <el-input
                    v-model="form.additionalParams.max_reviews"
                    type="number"
                    min="1"
                    step="1"
                    clearable
                    placeholder="如 20"
                  />
                </el-form-item>
                <el-form-item label="关键词数量" :error="errors.additionalParams?.keyword_count">
                  <el-input
                    v-model="form.additionalParams.keyword_count"
                    type="number"
                    min="1"
                    step="1"
                    clearable
                    placeholder="如 10"
                  />
                </el-form-item>
                <el-form-item label="样本数量" :error="errors.additionalParams?.product_count">
                  <el-input
                    v-model="form.additionalParams.product_count"
                    type="number"
                    min="1"
                    step="1"
                    clearable
                    placeholder="如 10"
                  />
                </el-form-item>
                <el-form-item label="类目名称" :error="errors.additionalParams?.category_name">
                  <el-input
                    v-model="form.additionalParams.category_name"
                    maxlength="100"
                    clearable
                    placeholder="如 Home & Kitchen"
                  />
                </el-form-item>
                <el-form-item label="类目深度" :error="errors.additionalParams?.depth">
                  <el-input
                    v-model="form.additionalParams.depth"
                    type="number"
                    min="1"
                    step="1"
                    clearable
                    placeholder="默认 2"
                  />
                </el-form-item>
                <el-form-item label="趋势时间范围" :error="errors.additionalParams?.timeframe">
                  <el-input
                    v-model="form.additionalParams.timeframe"
                    maxlength="16"
                    clearable
                    placeholder="如 12m / 3m / 30d"
                  />
                </el-form-item>
              </div>
            </div>
            <el-alert
              v-if="errors.additionalParams?._form"
              :title="errors.additionalParams._form"
              type="error"
              :closable="false"
              show-icon
            />
          </el-collapse-item>
        </el-collapse>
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
          调研在后台执行，页面约每 1.5 秒刷新步骤进度；期间请勿重复提交，完成后自动展示完整结果。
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

    <!-- 首次提交占位（尚未拿到运行记录或结果时） -->
    <div
      v-if="submitting && !runResult"
      v-loading="true"
      element-loading-text="正在创建选品调研运行，随后将实时展示步骤进度..."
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
      <el-alert
        v-if="!isRunTerminal"
        :title="pollHint"
        type="info"
        show-icon
        :closable="false"
        class="poll-alert"
      />
      <div v-if="pollError" class="inline-error" role="alert">
        <span>实时进度刷新失败：{{ pollError }}</span>
        <el-button size="small" :loading="submitting" @click="resumePolling">
          继续获取进度
        </el-button>
      </div>
      <ResearchRunResult :run="runResult" />
    </template>
  </div>
</template>

<script setup>
/**
 * 选品调研发起页：填写问题与站点并调用 POST /product-research/runs 创建调研；
 * 缓存命中直接展示 completed 结果，未命中时轮询 GET 详情（约 1.5s）实时展示步骤进度，
 * 到达终态后展示完整结果；轮询期间禁用重复提交，卸载时清理定时器。
 * 只读角色禁用提交并由后端 403 兜底。
 */
import { computed, nextTick, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { createResearchRun, fetchResearchRunDetail } from '@/api/productResearch'
import ResearchRunResult from '@/components/ResearchRunResult.vue'
import { useUserStore } from '@/stores/user'
import {
  MARKETPLACE_OPTIONS,
  OVERSEAS_SOURCE_OPTIONS,
  RESEARCH_DATA_SOURCE_OPTIONS,
  RESEARCH_POLL_INTERVAL_MS,
  RESEARCH_QUERY_MAX_LENGTH,
  RESEARCH_STEP_OPTIONS,
  buildResearchPollHint,
  buildRunDetailPath,
  evaluateResearchPollTimeout,
  canManageCache,
  canRunResearch,
  isResearchRunTerminal,
  validateResearchForm
} from '@/utils/productResearch'

const SIZE_TIER_OPTIONS = Object.freeze([
  { value: 'small_standard', label: '小号标准件（small_standard）' },
  { value: 'large_standard', label: '大号标准件（large_standard）' },
  { value: 'oversize', label: '大件（oversize）' }
])
const SUPPLIER_PLATFORM_OPTIONS = Object.freeze([
  { value: '1688', label: '1688' },
  { value: 'alibaba', label: 'Alibaba' }
])

/**
 * 构造高级参数表单默认值（全部留空表示由意图识别自动推断）。
 *
 * @returns {Record<string, string>} 高级参数表单对象。
 */
function createAdditionalParams() {
  return {
    timeframe: '',
    selling_price: '',
    cost_price: '',
    weight_lb: '',
    size_tier: '',
    target_margin: '',
    platform: '',
    max_price: '',
    min_order_quantity: '',
    max_reviews: '',
    keyword_count: '',
    product_count: '',
    category_name: '',
    depth: ''
  }
}

const route = useRoute()
const router = useRouter()
const store = useUserStore()

// 表单状态：marketplace 留空表示不传，由后端默认处理；forceRefresh 仅计划员可选
const form = reactive({
  query: '',
  marketplace: '',
  forceRefresh: false,
  dataSource: 'auto',
  steps: RESEARCH_STEP_OPTIONS.map((option) => option.value),
  overseasSources: [],
  additionalParams: createAdditionalParams()
})
const advancedOpen = ref([])
const errors = ref({})
const submitting = ref(false)
const submitError = ref('')
const pollError = ref('')
const runResult = ref(null)
// 最近一次校验通过的载荷，供失败重试复用
let lastPayload = null
// 轮询状态：timer 可清理、seq 丢弃过期响应、unmounted 阻止卸载后继续轮询
let pollTimer = null
let pollResolver = null
let pollSeq = 0
let unmounted = false

// 按运行 ID 查询结果的状态：跳转到独立结果详情页
const lookupRunId = ref('')
const lookupError = ref('')
const lookupInputRef = ref(null)
const lookupCardRef = ref(null)

const canRun = computed(() => canRunResearch(store.role))
const canManageCacheFlag = computed(() => canManageCache(store.role))
const detailPath = computed(() => buildRunDetailPath(runResult.value?.runId))
const isRunTerminal = computed(() => isResearchRunTerminal(runResult.value?.status))
const pollHint = computed(() => buildResearchPollHint(runResult.value))

// 通过 ?lookup=1 进入（如首页「选品调研结果」快捷入口）时聚焦运行 ID 输入框并滚动到查询卡片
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
 * 停止轮询并清理定时器；递增序号让在途响应失效。
 *
 * @returns {void}
 */
function stopPolling() {
  pollSeq += 1
  if (pollTimer !== null) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
  if (pollResolver) {
    const resolve = pollResolver
    pollResolver = null
    resolve(false)
  }
}

/**
 * 可取消的轮询等待：定时器清理时 resolve(false)。
 *
 * @param {number} ms 等待毫秒数。
 * @returns {Promise<boolean>} true 继续轮询；false 已取消。
 */
function waitInterval(ms) {
  return new Promise((resolve) => {
    pollResolver = resolve
    pollTimer = setTimeout(() => {
      pollTimer = null
      pollResolver = null
      resolve(true)
    }, ms)
  })
}

/**
 * 轮询运行详情直到终态、请求失败或超过 10 分钟上限；超时/失败记录 pollError 并停止。
 *
 * @param {string} runId 运行 ID。
 * @param {number} seq 轮询序号。
 * @returns {Promise<Record<string, unknown>|null>} 终态详情或 null。
 */
async function waitForRun(runId, seq) {
  const startedAt = Date.now()
  while (!unmounted && seq === pollSeq) {
    const beforeWait = evaluateResearchPollTimeout(Date.now() - startedAt)
    if (beforeWait.timedOut) {
      pollError.value = beforeWait.message
      return null
    }
    const shouldContinue = await waitInterval(RESEARCH_POLL_INTERVAL_MS)
    if (!shouldContinue || unmounted || seq !== pollSeq) return null
    const afterWait = evaluateResearchPollTimeout(Date.now() - startedAt)
    if (afterWait.timedOut) {
      pollError.value = afterWait.message
      return null
    }
    try {
      const detail = await fetchResearchRunDetail(runId, { silent: true })
      if (seq !== pollSeq || unmounted) return null
      runResult.value = detail
      if (isResearchRunTerminal(detail?.status)) return detail
    } catch (err) {
      if (seq !== pollSeq || unmounted) return null
      pollError.value = err?.message || '请稍后重试'
      return null
    }
  }
  return null
}

/**
 * 通知终态提示。
 *
 * @param {Record<string, unknown>|null|undefined} final 终态运行详情。
 * @returns {void}
 */
function notifyRunFinished(final) {
  if (final?.status === 'failed') {
    ElMessage.error('调研执行失败，请查看步骤说明')
    return
  }
  if (final?.cached) {
    ElMessage.success('命中运行级缓存，已返回结果')
    return
  }
  ElMessage.success('调研完成，已生成结果')
}

/**
 * 创建调研并在需要时轮询至终态：缓存命中直接展示，轮询期间保持提交禁用。
 *
 * @param {{ query: string, marketplace?: string, forceRefresh?: boolean, additionalParams?: Record<string, unknown> }} payload 已校验请求载荷。
 * @returns {Promise<void>} 无返回值
 */
async function executeRun(payload) {
  stopPolling()
  const seq = pollSeq
  submitting.value = true
  submitError.value = ''
  pollError.value = ''
  runResult.value = null
  try {
    const created = await createResearchRun(payload, { silent: true })
    if (seq !== pollSeq || unmounted) return
    runResult.value = created
    let final = created
    if (!isResearchRunTerminal(created?.status)) {
      final = await waitForRun(created?.runId, seq)
      if (seq !== pollSeq || unmounted) return
      if (!final) {
        submitting.value = false
        return
      }
    }
    submitting.value = false
    notifyRunFinished(final)
  } catch (err) {
    if (seq !== pollSeq || unmounted) return
    runResult.value = null
    submitError.value = err?.message || '请稍后重试'
    submitting.value = false
  }
}

/**
 * 轮询出错或超时后继续获取当前 running 运行的进度；重新调用 waitForRun 会从 0 重新计时。
 *
 * @returns {Promise<void>} 无返回值
 */
async function resumePolling() {
  const runId = runResult.value?.runId
  if (!runId || submitting.value) return
  stopPolling()
  const seq = pollSeq
  submitting.value = true
  pollError.value = ''
  const final = await waitForRun(runId, seq)
  if (seq !== pollSeq || unmounted) return
  submitting.value = false
  if (final) notifyRunFinished(final)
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
  stopPolling()
  form.query = ''
  form.marketplace = ''
  form.forceRefresh = false
  form.dataSource = 'auto'
  form.steps = RESEARCH_STEP_OPTIONS.map((option) => option.value)
  form.overseasSources = []
  form.additionalParams = createAdditionalParams()
  advancedOpen.value = []
  errors.value = {}
  submitError.value = ''
  pollError.value = ''
  lastPayload = null
  runResult.value = null
}

onUnmounted(() => {
  unmounted = true
  stopPolling()
})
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
.advanced-collapse {
  margin-top: 4px;
  border-radius: 10px;
  border-color: #e6e8eb;
}
.advanced-title {
  font-weight: 600;
  color: #1f2d3d;
}
.advanced-hint {
  margin: 0 0 12px;
  color: #697483;
  font-size: 12px;
  line-height: 1.6;
}
.param-group + .param-group {
  margin-top: 14px;
}
.param-group h4 {
  margin: 0 0 10px;
  color: #1f2d3d;
  font-size: 13px;
}
.param-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px 16px;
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
.poll-alert {
  border-radius: 10px;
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
@media (max-width: 960px) {
  .param-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .form-row,
  .param-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .card-header {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
