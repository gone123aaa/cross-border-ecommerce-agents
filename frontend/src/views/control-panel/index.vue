<template>
  <div class="control-panel-page">
    <!-- 页面标题与刷新操作 -->
    <section class="page-header">
      <div>
        <h1>控制面板</h1>
        <p>
          控制面（ControlPlane）路由判定演示：输入动作类型、金额与 Agent，按当前生效策略与自治档计算风险等级与策略判定，
          并写入动作账本；同时查看风险阈值、三级自治矩阵与最近路由记录。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="policiesLoading || recordsLoading" @click="refreshAll">刷新数据</el-button>
      </div>
    </section>

    <el-alert
      v-if="!canRoute"
      type="info"
      :closable="false"
      show-icon
      title="当前角色只有查看权限：可查看策略与路由记录，路由判定仅计划员/采购员可执行。"
      class="readonly-tip"
    />

    <!-- 路由判定表单与结果 -->
    <section class="panel-grid">
      <el-card shadow="never" class="panel-card">
        <template #header>
          <div class="card-header">
            <strong>路由判定</strong>
            <span class="muted">ActionIntent → ControlPlane.route</span>
          </div>
        </template>

        <el-form label-position="top" :model="form" class="route-form" @submit.prevent="handleRoute">
          <el-form-item label="动作类型" :error="errors.action">
            <el-select
              v-model="form.action"
              :disabled="!canRoute"
              aria-label="动作类型"
              style="width: 100%"
            >
              <el-option
                v-for="item in actionOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="金额（CNY）" :error="errors.amount">
            <el-input
              v-model="form.amount"
              :disabled="!canRoute"
              placeholder="例如 4800"
              aria-label="金额"
            />
          </el-form-item>
          <div class="form-row">
            <el-form-item label="Agent" :error="errors.agent">
              <el-input
                v-model="form.agent"
                :disabled="!canRoute"
                placeholder="procurement_agent"
                aria-label="Agent"
              />
            </el-form-item>
            <el-form-item label="动作对象（可选）" :error="errors.target">
              <el-input
                v-model="form.target"
                :disabled="!canRoute"
                placeholder="例如 白T恤"
                aria-label="动作对象"
              />
            </el-form-item>
          </div>
          <el-form-item
            label="模拟自治档（仅本次判定，不修改全局策略）"
            :error="errors.autonomyLevel"
          >
            <el-select
              v-model="form.autonomyLevel"
              :disabled="!canRoute"
              aria-label="模拟自治档"
              style="width: 100%"
            >
              <el-option label="使用当前生效策略" value="" />
              <el-option
                v-for="option in autonomyOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <div class="form-actions">
            <el-button
              type="primary"
              native-type="submit"
              :loading="routing"
              :disabled="!canRoute"
            >
              路由判定
            </el-button>
            <el-button :disabled="routing" @click="handleReset">重置</el-button>
          </div>
        </el-form>

        <el-alert
          v-if="routeError"
          type="error"
          :closable="false"
          show-icon
          :title="`路由判定失败：${routeError}`"
          class="inline-alert"
        />
      </el-card>

      <el-card shadow="never" class="panel-card">
        <template #header>
          <div class="card-header">
            <strong>判定结果</strong>
            <span class="muted">{{ result ? `策略版本 ${result.policyVersion}` : '等待判定' }}</span>
          </div>
        </template>

        <template v-if="result">
          <div class="result-grid">
            <div v-for="item in resultItems" :key="item.key" class="result-item">
              <span class="result-label">{{ item.label }}</span>
              <el-tag
                v-if="item.tagType"
                :type="item.tagType"
                effect="light"
                size="small"
                disable-transitions
              >
                {{ item.value }}
              </el-tag>
              <strong v-else class="result-value">{{ item.value }}</strong>
            </div>
          </div>
          <p v-if="result.explanation" class="explanation">{{ result.explanation }}</p>
          <p v-if="result.ledgerObjectId" class="muted ledger-note">
            已写入动作账本：{{ result.ledgerObjectId }}（记录 ID {{ result.ledgerRecordId }}）
          </p>
        </template>
        <el-empty
          v-else
          description="输入动作与金额后点击「路由判定」查看风险与策略结果"
          :image-size="72"
        />
      </el-card>
    </section>

    <!-- 策略阈值与自治矩阵 -->
    <section class="panel-grid">
      <el-card shadow="never" class="panel-card">
        <template #header>
          <div class="card-header">
            <strong>风险分级阈值</strong>
            <span class="muted">
              当前策略 {{ activePolicy.version }} · 自治档 {{ activePolicy.autonomyLevelLabel }}
            </span>
          </div>
        </template>
        <div v-if="policiesError" class="inline-error" role="alert">
          <span>策略信息加载失败：{{ policiesError }}</span>
          <el-button size="small" @click="loadPolicies">重新加载</el-button>
        </div>
        <el-table v-else v-loading="policiesLoading" :data="thresholdRows" size="small" stripe>
          <el-table-column label="风险等级" min-width="100">
            <template #default="{ row }">
              <el-tag
                :type="row.tagType"
                effect="light"
                size="small"
                disable-transitions
              >
                {{ row.label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="range" label="金额区间" min-width="220" />
        </el-table>
      </el-card>

      <el-card shadow="never" class="panel-card">
        <template #header>
          <div class="card-header">
            <strong>三级自治 × 风险矩阵</strong>
            <span class="muted">只读动作始终自动通过；付款动作始终拒绝</span>
          </div>
        </template>
        <el-table :data="matrixRows" size="small" stripe>
          <el-table-column prop="label" label="自治档" min-width="100" />
          <el-table-column
            v-for="risk in matrixRisks"
            :key="risk.key"
            :label="risk.label"
            min-width="120"
          >
            <template #default="{ row }">
              <el-tag
                :type="row.cells[risk.index].tagType"
                effect="light"
                size="small"
                disable-transitions
              >
                {{ row.cells[risk.index].label }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </section>

    <!-- 最近路由记录 -->
    <section class="records-section">
      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <strong>最近路由记录</strong>
            <span class="muted">来自动作账本（objectType=control_plane）最近 10 条</span>
          </div>
        </template>
        <div v-if="recordsError" class="inline-error" role="alert">
          <span>路由记录加载失败：{{ recordsError }}</span>
          <el-button size="small" @click="loadRecords">重新加载</el-button>
        </div>
        <template v-else>
          <el-table
            v-if="recordRows.length"
            v-loading="recordsLoading"
            :data="recordRows"
            row-key="recordId"
            size="small"
            stripe
          >
            <el-table-column prop="recordId" label="记录 ID" min-width="80" align="right" />
            <el-table-column prop="createdAt" label="时间" min-width="160" />
            <el-table-column prop="actionLabel" label="动作" min-width="110" />
            <el-table-column label="策略判定" min-width="110">
              <template #default="{ row }">
                <el-tag
                  :type="row.decisionTagType"
                  effect="light"
                  size="small"
                  disable-transitions
                >
                  {{ row.decisionLabel }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="风险" min-width="90">
              <template #default="{ row }">
                <el-tag
                  :type="row.riskTagType"
                  effect="light"
                  size="small"
                  disable-transitions
                >
                  {{ row.riskLabel }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="amount" label="金额" min-width="100" align="right" />
            <el-table-column prop="agent" label="Agent" min-width="130" show-overflow-tooltip />
            <el-table-column prop="target" label="动作对象" min-width="110" show-overflow-tooltip />
            <el-table-column prop="autonomyLabel" label="自治档" min-width="90" />
            <el-table-column prop="policyVersion" label="策略版本" min-width="90" />
          </el-table>
          <el-empty
            v-else
            description="暂无路由记录，执行一次路由判定后将在此显示"
            :image-size="64"
          />
        </template>
      </el-card>
    </section>
  </div>
</template>

<script setup>
/**
 * 供应链控制面板：控制面路由判定演示（Tab0）与策略/阈值/账本展示。
 * 仅调用后端控制面接口与现有策略/账本只读接口，不修改全局策略与业务状态。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { fetchLedger, fetchPolicyVersions, routeControlPlane } from '@/api/supplyChain'
import { useUserStore } from '@/stores/user'
import { buildPolicyVersionRows } from '@/utils/dashboard'
import {
  CONTROL_PANEL_ACTION_OPTIONS,
  buildAutonomyMatrixRows,
  buildControlPanelRecordRows,
  buildControlPanelResultItems,
  buildRiskThresholdRows,
  canRouteControlPlane,
  validateControlPanelForm
} from '@/utils/controlPanel'
import { AUTONOMY_LEVEL_LABELS, labelOf } from '@/utils/supplyChain'

const store = useUserStore()

const actionOptions = CONTROL_PANEL_ACTION_OPTIONS
const autonomyOptions = Object.entries(AUTONOMY_LEVEL_LABELS).map(([value, label]) => ({
  value,
  label
}))
const matrixRisks = [
  { key: 'low', index: 0, label: '低风险' },
  { key: 'medium', index: 1, label: '中风险' },
  { key: 'high', index: 2, label: '高风险' }
]
const matrixRows = buildAutonomyMatrixRows()

const canRoute = computed(() => canRouteControlPlane(store.role))

const form = reactive({
  action: 'create_purchase_order',
  amount: '4800',
  agent: 'procurement_agent',
  target: '',
  autonomyLevel: ''
})
const errors = reactive({})

const routing = ref(false)
const routeError = ref('')
const result = ref(null)
const resultItems = computed(() => buildControlPanelResultItems(result.value))

const policies = ref(null)
const policiesLoading = ref(false)
const policiesError = ref('')

const records = ref([])
const recordsLoading = ref(false)
const recordsError = ref('')
const recordRows = computed(() => buildControlPanelRecordRows(records.value))

const policyView = computed(() => buildPolicyVersionRows(policies.value))
const activePolicyRaw = computed(() => {
  const items = Array.isArray(policies.value?.items) ? policies.value.items : []
  return items.find((item) => item && item.active === true) || items[0] || {}
})
const activePolicy = computed(() => {
  const rows = policyView.value.rows
  return (
    rows.find((row) => row.active) ||
    rows[0] || { version: '—', autonomyLevelLabel: labelOf(AUTONOMY_LEVEL_LABELS, '', '—') }
  )
})
const thresholdRows = computed(() => buildRiskThresholdRows(activePolicyRaw.value.thresholds))

/**
 * 加载当前策略版本与阈值信息。
 * @returns {Promise<void>}
 */
async function loadPolicies() {
  policiesLoading.value = true
  policiesError.value = ''
  try {
    policies.value = await fetchPolicyVersions({}, { silent: true })
  } catch (error) {
    policiesError.value = error?.message || '加载失败'
  } finally {
    policiesLoading.value = false
  }
}

/**
 * 加载最近控制面路由账本记录。
 * @returns {Promise<void>}
 */
async function loadRecords() {
  recordsLoading.value = true
  recordsError.value = ''
  try {
    const data = await fetchLedger(
      { object: 'control_plane:', page: 1, pageSize: 10 },
      { silent: true }
    )
    records.value = Array.isArray(data?.items) ? data.items : []
  } catch (error) {
    recordsError.value = error?.message || '加载失败'
  } finally {
    recordsLoading.value = false
  }
}

/**
 * 并行刷新策略与路由记录。
 * @returns {Promise<void>}
 */
async function refreshAll() {
  await Promise.all([loadPolicies(), loadRecords()])
}

/** 清空表单校验错误。 */
function clearErrors() {
  for (const key of Object.keys(errors)) delete errors[key]
}

/** 重置表单与判定结果。 */
function handleReset() {
  form.action = 'create_purchase_order'
  form.amount = '4800'
  form.agent = 'procurement_agent'
  form.target = ''
  form.autonomyLevel = ''
  clearErrors()
  routeError.value = ''
  result.value = null
}

/**
 * 提交路由判定并刷新最近路由记录。
 * @returns {Promise<void>}
 */
async function handleRoute() {
  clearErrors()
  routeError.value = ''
  const checked = validateControlPanelForm(form)
  if (!checked.valid) {
    Object.assign(errors, checked.errors)
    return
  }
  routing.value = true
  try {
    result.value = await routeControlPlane(checked.payload, { silent: true })
    await loadRecords()
  } catch (error) {
    routeError.value = error?.message || '请求失败'
  } finally {
    routing.value = false
  }
}

onMounted(refreshAll)
</script>

<style scoped lang="scss">
.control-panel-page {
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
  border-radius: 12px;
  background: linear-gradient(135deg, #0f2a5f 0%, #1f5bd8 100%);
  color: #fff;

  h1 {
    margin: 0 0 6px;
    font-size: 22px;
  }

  p {
    margin: 0;
    font-size: 13px;
    line-height: 1.7;
    color: rgba(255, 255, 255, 0.86);
  }
}
.header-actions {
  flex-shrink: 0;
}
.readonly-tip {
  border-radius: 8px;
}
.panel-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: 16px;
}
.panel-card {
  border-radius: 10px;
}
.card-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.muted {
  color: #8a94a6;
  font-size: 12px;
}
.form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.form-actions {
  display: flex;
  gap: 8px;
}
.inline-alert {
  margin-top: 12px;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  margin-bottom: 12px;
  border: 1px solid #f5c2c7;
  border-radius: 8px;
  background: #fff5f5;
  color: #b42318;
  font-size: 13px;
}
.result-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 10px;
}
.result-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid #eceff4;
  border-radius: 8px;
  background: #fafbfc;
}
.result-label {
  color: #697483;
  font-size: 12px;
}
.result-value {
  color: #1f2d3d;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.explanation {
  margin: 12px 0 0;
  color: #4b5563;
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.ledger-note {
  margin: 8px 0 0;
}
.records-section {
  width: 100%;
}
@media (max-width: 760px) {
  .form-row {
    grid-template-columns: 1fr;
  }
}
</style>
