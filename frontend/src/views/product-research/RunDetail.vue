<template>
  <div class="research-detail-page">
    <!-- 页面标题与操作 -->
    <section class="page-header">
      <div>
        <h1>选品调研结果</h1>
        <p>
          按运行 ID 查看单次调研的意图识别、步骤进度、来源与置信度标识、关键图表与调研报告；
          历史记录列表可在历史记录页查看，强制刷新在调研发起页由计划员使用。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="loading" :disabled="!currentRunId" @click="handleRefresh">
          刷新结果
        </el-button>
        <router-link to="/product-research" class="back-link">返回调研发起</router-link>
        <router-link to="/product-research/history" class="back-link">历史记录</router-link>
      </div>
    </section>

    <!-- 加载失败内联错误与重试 -->
    <div v-if="errorMessage" class="inline-error" role="alert">
      <span>调研结果加载失败：{{ errorMessage }}</span>
      <el-button size="small" :loading="loading" @click="handleRefresh">重新加载</el-button>
    </div>

    <!-- 首次加载占位 -->
    <div
      v-if="loading && !run"
      v-loading="true"
      element-loading-text="正在加载调研结果..."
      class="loading-placeholder"
    ></div>

    <el-empty
      v-else-if="!run && !errorMessage && !loading"
      description="缺少有效的运行 ID，请从调研发起页或结果跳转进入"
      :image-size="72"
    />

    <el-alert
      v-if="run && !isRunTerminal"
      :title="pollHint"
      type="info"
      show-icon
      :closable="false"
      class="poll-alert"
    />

    <div v-if="run && pollError" class="inline-error" role="alert">
      <span>{{ pollError }}</span>
      <el-button size="small" @click="resumePolling">继续获取进度</el-button>
    </div>

    <ResearchRunResult v-if="run" :run="run" />
  </div>
</template>

<script setup>
/**
 * 选品调研结果详情页：读取路由参数 runId，调用 GET /product-research/runs/{runId}
 * 加载完整运行详情并复用 ResearchRunResult 展示；运行中按约 1.5s 轮询至终态，
 * 支持运行 ID 变化自动重载、失败内联错误与重试、刷新与返回发起页；不展示伪造的实时进度。
 */
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { fetchResearchRunDetail } from '@/api/productResearch'
import ResearchRunResult from '@/components/ResearchRunResult.vue'
import {
  RESEARCH_POLL_INTERVAL_MS,
  buildResearchPollHint,
  evaluateResearchPollTimeout,
  isResearchRunTerminal
} from '@/utils/productResearch'

const route = useRoute()

const run = ref(null)
const loading = ref(false)
const errorMessage = ref('')
const pollError = ref('')
// 当前运行 ID 与请求序号：序号用于丢弃过期响应，避免快速切换时旧结果覆盖新结果
const currentRunId = ref('')
let loadSeq = 0
// 轮询状态：定时器可清理、序号丢弃过期响应、unmounted 阻止卸载后继续轮询
let pollTimer = null
let pollResolver = null
let unmounted = false

const isRunTerminal = computed(() => isResearchRunTerminal(run.value?.status))
const pollHint = computed(() => buildResearchPollHint(run.value))

/**
 * 停止轮询并清理定时器；递增请求序号让在途详情响应失效。
 *
 * @returns {void}
 */
function stopPolling() {
  loadSeq += 1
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
 * 轮询运行详情直到终态、请求失败或超过 10 分钟上限；超时写入 pollError 并停止。
 *
 * @param {string} runId 运行 ID。
 * @param {number} seq 请求序号。
 * @returns {Promise<void>} 无返回值
 */
async function pollDetail(runId, seq) {
  const startedAt = Date.now()
  while (!unmounted && seq === loadSeq) {
    const beforeWait = evaluateResearchPollTimeout(Date.now() - startedAt)
    if (beforeWait.timedOut) {
      pollError.value = beforeWait.message
      return
    }
    const shouldContinue = await waitInterval(RESEARCH_POLL_INTERVAL_MS)
    if (!shouldContinue || unmounted || seq !== loadSeq) return
    const afterWait = evaluateResearchPollTimeout(Date.now() - startedAt)
    if (afterWait.timedOut) {
      pollError.value = afterWait.message
      return
    }
    try {
      const data = await fetchResearchRunDetail(runId, { silent: true })
      if (seq !== loadSeq || unmounted) return
      run.value = data
      if (isResearchRunTerminal(data?.status)) return
    } catch (err) {
      if (seq !== loadSeq || unmounted) return
      errorMessage.value = err?.message || '请稍后重试'
      return
    }
  }
}

/**
 * 加载指定运行 ID 的调研结果；运行中自动开始轮询，失败时记录错误供内联展示与重试。
 *
 * @param {string} runId 运行 ID。
 * @returns {Promise<void>} 无返回值
 */
async function loadDetail(runId) {
  stopPolling()
  const seq = loadSeq
  if (!runId) {
    run.value = null
    loading.value = false
    errorMessage.value = ''
    pollError.value = ''
    return
  }
  loading.value = true
  errorMessage.value = ''
  pollError.value = ''
  run.value = null
  try {
    const data = await fetchResearchRunDetail(runId, { silent: true })
    if (seq !== loadSeq || unmounted) return
    run.value = data
    if (!isResearchRunTerminal(data?.status)) {
      pollDetail(runId, seq)
    }
  } catch (err) {
    if (seq !== loadSeq || unmounted) return
    run.value = null
    errorMessage.value = err?.message || '请稍后重试'
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

/**
 * 按当前路由参数重新加载结果。
 *
 * @returns {Promise<void>} 无返回值
 */
function handleRefresh() {
  return loadDetail(currentRunId.value)
}

/**
 * 轮询超时后继续获取当前运行进度；重新调用 pollDetail 会从 0 重新计时。
 *
 * @returns {void}
 */
function resumePolling() {
  const runId = currentRunId.value
  if (!runId) return
  stopPolling()
  const seq = loadSeq
  pollError.value = ''
  pollDetail(runId, seq)
}

// 路由参数 runId 变化（含首次进入）时加载对应运行详情
watch(
  () => route.params.runId,
  (raw) => {
    const runId = typeof raw === 'string' ? raw : ''
    currentRunId.value = runId
    loadDetail(runId)
  },
  { immediate: true }
)

onUnmounted(() => {
  unmounted = true
  stopPolling()
})
</script>

<style scoped>
.research-detail-page {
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
.poll-alert {
  border-radius: 10px;
}
.loading-placeholder {
  min-height: 220px;
  border: 1px solid #e6e8eb;
  border-radius: 12px;
  background: #ffffff;
}
@media (max-width: 760px) {
  .page-header {
    flex-direction: column;
  }
}
</style>
