<template>
  <div class="console-page">
    <section class="page-header">
      <div>
        <h1>平台控制台</h1>
        <p>
          平台级全局控制：查看系统状态与生效策略，对已注册模块执行路由判定并写入平台动作账本，
          仅平台管理员（planner）可访问。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="loading" @click="refreshCurrent">刷新数据</el-button>
      </div>
    </section>

    <el-tabs v-model="activeTab" class="console-tabs" @tab-change="handleTabChange">
      <el-tab-pane label="总览" name="overview">
        <div v-if="overviewError" class="inline-error" role="alert">
          <span>总览加载失败：{{ overviewError }}</span>
          <el-button size="small" @click="loadOverview">重新加载</el-button>
        </div>
        <template v-else>
          <section class="stat-grid">
            <el-card v-for="item in overviewSummary.stats" :key="item.key" shadow="never">
              <span class="stat-label">{{ item.label }}</span>
              <strong class="stat-value">{{ item.value }}</strong>
            </el-card>
          </section>

          <section class="panel-grid">
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>系统只读状态</strong>
                  <span class="muted">仅显示开关与配置是否就绪，不展示任何密钥</span>
                </div>
              </template>
              <div class="flag-list">
                <div v-for="flag in overviewSummary.flags" :key="flag.key" class="flag-item">
                  <span>{{ flag.label }}</span>
                  <el-tag :type="flag.tagType" effect="light" size="small" disable-transitions>
                    {{ flag.valueLabel }}
                  </el-tag>
                </div>
              </div>
            </el-card>
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <strong>最近动作</strong>
                  <span class="muted">平台账本与供应链历史合计最近 5 条</span>
                </div>
              </template>
              <el-table
                v-if="recentRows.length"
                :data="recentRows"
                size="small"
                stripe
                row-key="objectId"
              >
                <el-table-column prop="createdAt" label="时间" min-width="150" />
                <el-table-column prop="moduleLabel" label="模块" min-width="100" />
                <el-table-column prop="actionLabel" label="动作" min-width="100" />
                <el-table-column label="判定" min-width="100">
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
              </el-table>
              <el-empty v-else description="暂无动作记录" :image-size="60" />
            </el-card>
          </section>
        </template>
      </el-tab-pane>

      <el-tab-pane label="策略与路由" name="route">
        <section class="panel-grid">
          <el-card shadow="never" class="panel-card">
            <template #header>
              <div class="card-header">
                <strong>路由判定</strong>
                <span class="muted">已注册模块动作 → PlatformControl.route</span>
              </div>
            </template>
            <el-form
              label-position="top"
              :model="form"
              class="route-form"
              @submit.prevent="handleRoute"
            >
              <div class="form-row">
                <el-form-item label="模块" :error="errors.module">
                  <el-select
                    v-model="form.module"
                    aria-label="模块"
                    style="width: 100%"
                    @change="handleModuleChange"
                  >
                    <el-option
                      v-for="item in moduleOptions"
                      :key="item.value"
                      :label="item.label"
                      :value="item.value"
                      :disabled="item.disabled"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="动作类型" :error="errors.action">
                  <el-select
                    v-model="form.action"
                    aria-label="动作类型"
                    style="width: 100%"
                    :placeholder="actionOptions.length ? '请选择动作' : '暂无受控写操作'"
                    :disabled="!actionOptions.length"
                  >
                    <el-option
                      v-for="item in actionOptions"
                      :key="item.value"
                      :label="item.label"
                      :value="item.value"
                    />
                  </el-select>
                </el-form-item>
              </div>
              <el-form-item label="金额（CNY）" :error="errors.amount">
                <el-input v-model="form.amount" placeholder="例如 4800" aria-label="金额" />
              </el-form-item>
              <div class="form-row">
                <el-form-item label="Agent" :error="errors.agent">
                  <el-input
                    v-model="form.agent"
                    placeholder="platform_console"
                    aria-label="Agent"
                  />
                </el-form-item>
                <el-form-item label="动作对象（可选）" :error="errors.target">
                  <el-input
                    v-model="form.target"
                    placeholder="例如 账期 2026-01"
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
              <el-alert
                v-if="!actionOptions.length"
                type="info"
                :closable="false"
                show-icon
                title="该模块暂无受控写操作：控制面仅对资金/外部写操作开放"
                class="inline-alert"
              />
              <div class="form-actions">
                <el-button
                  type="primary"
                  native-type="submit"
                  :loading="routing"
                  :disabled="!actionOptions.length"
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
                已写入平台动作账本：{{ result.ledgerObjectId }}（记录 ID
                {{ result.ledgerRecordId }}）
              </p>
            </template>
            <el-empty
              v-else
              description="选择模块与动作、输入金额后点击「路由判定」查看风险与策略结果"
              :image-size="72"
            />
          </el-card>
        </section>

        <el-card shadow="never" class="policy-card">
          <template #header>
            <div class="card-header">
              <strong>策略与风险数值</strong>
              <span class="muted">保存策略生成新版本并立即生效；历史版本保留在下方版本记录中</span>
            </div>
          </template>
          <el-form
            label-position="top"
            :model="policyForm"
            class="policy-form"
            @submit.prevent="handleSavePolicy"
          >
            <div class="policy-grid">
              <el-form-item label="自动执行上限（CNY）" :error="policyErrors.autoLimit">
                <el-input
                  v-model="policyForm.autoLimit"
                  aria-label="自动执行上限"
                  placeholder="例如 10000"
                />
                <p class="field-hint">金额低于此值为低风险</p>
              </el-form-item>
              <el-form-item label="多级审批上限（CNY）" :error="policyErrors.approvalLimit">
                <el-input
                  v-model="policyForm.approvalLimit"
                  aria-label="多级审批上限"
                  placeholder="例如 500000"
                />
                <p class="field-hint">超过此值为高风险</p>
              </el-form-item>
              <el-form-item label="默认自治档" :error="policyErrors.autonomyLevel">
                <el-select
                  v-model="policyForm.autonomyLevel"
                  aria-label="默认自治档"
                  style="width: 100%"
                >
                  <el-option
                    v-for="option in autonomyOptions"
                    :key="option.value"
                    :label="option.label"
                    :value="option.value"
                  />
                </el-select>
              </el-form-item>
            </div>
            <el-alert
              v-if="policyError"
              type="error"
              :closable="false"
              show-icon
              :title="`策略保存失败：${policyError}`"
              class="inline-alert"
            />
            <div class="form-actions">
              <el-button type="primary" native-type="submit" :loading="policySaving">
                保存策略
              </el-button>
              <el-button :disabled="policySaving" @click="resetPolicyForm">还原</el-button>
            </div>
          </el-form>
        </el-card>

        <el-card shadow="never" class="policy-card policy-versions-card">
          <template #header>
            <div class="card-header">
              <strong>策略版本记录</strong>
              <span class="muted">
                新版本在前；仅可删除未生效且未被运行/审批/采购单/账本引用的历史版本
              </span>
            </div>
          </template>
          <div v-if="policyVersionsError" class="inline-error" role="alert">
            <span>策略版本记录加载失败：{{ policyVersionsError }}</span>
            <el-button size="small" @click="loadPolicyVersions">重新加载</el-button>
          </div>
          <el-table
            v-else
            v-loading="policyVersionsLoading"
            :data="policyVersionRows"
            size="small"
            stripe
            row-key="version"
            empty-text="暂无策略版本记录"
          >
            <el-table-column prop="version" label="版本号" min-width="80" />
            <el-table-column prop="autoLimit" label="自动执行上限（CNY）" min-width="150" align="right" />
            <el-table-column prop="approvalLimit" label="多级审批上限（CNY）" min-width="160" align="right" />
            <el-table-column prop="autonomyLabel" label="默认自治档" min-width="100" />
            <el-table-column prop="createdAt" label="创建时间" min-width="160" />
            <el-table-column prop="createdBy" label="操作人" min-width="90" />
            <el-table-column label="状态" min-width="100">
              <template #default="{ row }">
                <el-tag :type="row.statusTagType" effect="light" size="small" disable-transitions>
                  {{ row.statusLabel }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" min-width="150" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.canActivate"
                  link
                  type="primary"
                  :loading="policyActingVersion === row.version && policyAction === 'activate'"
                  :disabled="Boolean(policyActingVersion)"
                  @click="handleActivatePolicyVersion(row)"
                >
                  设为生效
                </el-button>
                <el-button
                  v-if="row.canDelete"
                  link
                  type="danger"
                  :loading="policyActingVersion === row.version && policyAction === 'delete'"
                  :disabled="Boolean(policyActingVersion)"
                  @click="handleDeletePolicyVersion(row)"
                >
                  删除
                </el-button>
                <span v-if="!row.canActivate && !row.canDelete" class="muted">—</span>
              </template>
            </el-table-column>
          </el-table>
        </el-card>

        <section class="panel-grid">
          <el-card shadow="never" class="panel-card">
            <template #header>
              <div class="card-header">
                <strong>风险分级阈值</strong>
                <span class="muted">{{ selectedPolicySummary }}</span>
              </div>
            </template>
            <el-table v-if="selectedModulePolicy" :data="thresholdRows" size="small" stripe>
              <el-table-column label="风险等级" min-width="100">
                <template #default="{ row }">
                  <el-tag :type="row.tagType" effect="light" size="small" disable-transitions>
                    {{ row.label }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="range" label="金额区间" min-width="220" />
            </el-table>
            <el-empty v-else description="该模块暂无生效策略" :image-size="60" />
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
      </el-tab-pane>

      <el-tab-pane label="动作账本" name="ledger">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <strong>全局动作账本</strong>
              <span class="muted">
                平台账本 + 供应链历史控制面记录（只读合并），共 {{ ledgerTotal }} 条
              </span>
            </div>
          </template>
          <el-form :inline="true" class="filter-form" @submit.prevent="handleLedgerSearch">
            <el-form-item label="模块">
              <el-select
                v-model="ledgerFilters.module"
                clearable
                placeholder="全部模块"
                aria-label="筛选模块"
                style="width: 160px"
                @change="handleLedgerModuleChange"
              >
                <el-option
                  v-for="item in moduleOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="动作">
              <el-select
                v-model="ledgerFilters.action"
                clearable
                placeholder="全部动作"
                aria-label="筛选动作"
                style="width: 170px"
              >
                <el-option
                  v-for="item in ledgerActionOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="开始日期">
              <el-date-picker
                v-model="ledgerFilters.start"
                type="date"
                value-format="YYYY-MM-DD"
                placeholder="开始日期"
                aria-label="开始日期"
                style="width: 150px"
              />
            </el-form-item>
            <el-form-item label="结束日期">
              <el-date-picker
                v-model="ledgerFilters.end"
                type="date"
                value-format="YYYY-MM-DD"
                placeholder="结束日期"
                aria-label="结束日期"
                style="width: 150px"
              />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" native-type="submit" :loading="ledgerLoading">
                查询
              </el-button>
            </el-form-item>
          </el-form>

          <div v-if="ledgerError" class="inline-error" role="alert">
            <span>账本加载失败：{{ ledgerError }}</span>
            <el-button size="small" @click="loadLedger">重新加载</el-button>
          </div>
          <template v-else>
            <el-table
              v-if="ledgerRows.length"
              v-loading="ledgerLoading"
              :data="ledgerRows"
              row-key="objectId"
              size="small"
              stripe
            >
              <el-table-column prop="recordId" label="记录 ID" min-width="80" align="right" />
              <el-table-column prop="createdAt" label="时间" min-width="150" />
              <el-table-column prop="sourceLabel" label="来源" min-width="100" />
              <el-table-column prop="moduleLabel" label="模块" min-width="100" />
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
              <el-table-column prop="amount" label="金额" min-width="110" align="right" />
              <el-table-column prop="agent" label="Agent" min-width="130" show-overflow-tooltip />
              <el-table-column prop="target" label="动作对象" min-width="110" show-overflow-tooltip />
              <el-table-column prop="autonomyLabel" label="自治档" min-width="90" />
              <el-table-column prop="policyVersion" label="策略版本" min-width="90" />
            </el-table>
            <el-empty v-else description="暂无符合条件的动作记录" :image-size="64" />
          </template>
          <el-pagination
            v-if="ledgerTotal > 0"
            class="pagination"
            background
            layout="prev, pager, next, total"
            :total="ledgerTotal"
            :page-size="ledgerPageSize"
            :current-page="ledgerPage"
            @current-change="handleLedgerPageChange"
          />
        </el-card>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
/**
 * 平台控制台：平台级全局控制页面（仅 planner 可进入）。
 * 三个页签：总览 / 策略与路由 / 动作账本。
 * 仅调用平台控制台接口，不修改策略与业务状态，不调用真实 ERP/LLM。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  deletePlatformPolicyVersion,
  fetchConsoleOverview,
  fetchPlatformLedger,
  fetchPlatformPolicyVersions,
  routePlatformControlPlane,
  updatePlatformPolicy
} from '@/api/platformConsole'
import { rollbackPolicyVersion } from '@/api/supplyChain'
import {
  actionOptionsFor,
  buildAutonomyMatrixRows,
  buildLedgerQuery,
  buildLedgerRows,
  buildModuleOptions,
  buildOverviewSummary,
  buildPolicyForm,
  buildPolicyVersionRows,
  buildRiskThresholdRows,
  buildRouteResultItems,
  validatePlatformRouteForm,
  validatePolicyForm
} from '@/utils/platformConsole'
import { AUTONOMY_LEVEL_LABELS, labelOf } from '@/utils/supplyChain'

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

const activeTab = ref('overview')
const loading = ref(false)
const overview = ref(null)
const overviewError = ref('')
const overviewSummary = computed(() => buildOverviewSummary(overview.value))
const modules = computed(() => (Array.isArray(overview.value?.modules) ? overview.value.modules : []))
const moduleOptions = computed(() => buildModuleOptions(modules.value))
const recentRows = computed(() => buildLedgerRows(overview.value?.recentLedger, modules.value))

const form = reactive({
  module: 'supply_chain',
  action: '',
  amount: '4800',
  agent: 'platform_console',
  target: '',
  autonomyLevel: ''
})
const errors = reactive({})

const routing = ref(false)
const routeError = ref('')
const result = ref(null)
const resultItems = computed(() => buildRouteResultItems(result.value))
const actionOptions = computed(() => actionOptionsFor(modules.value, form.module))
const selectedModule = computed(() => modules.value.find((item) => item.key === form.module))
const selectedModulePolicy = computed(() => selectedModule.value?.policy || null)
const selectedPolicySummary = computed(() => {
  const policy = selectedModulePolicy.value
  if (!policy) return '暂无生效策略'
  const autonomyLabel = labelOf(AUTONOMY_LEVEL_LABELS, policy.autonomyLevel, '—')
  return `当前策略 ${policy.version} · 自治档 ${autonomyLabel}`
})
const thresholdRows = computed(() => buildRiskThresholdRows(selectedModulePolicy.value))

const policyForm = reactive(buildPolicyForm(null))
const policyErrors = reactive({})
const policySaving = ref(false)
const policyError = ref('')
// 策略版本记录（新版本在前）
const policyVersions = ref(null)
const policyVersionsLoading = ref(false)
const policyVersionsError = ref('')
const policyVersionRows = computed(() => buildPolicyVersionRows(policyVersions.value))
const policyActingVersion = ref('')
const policyAction = ref('')

const ledgerFilters = reactive({ module: '', action: '', start: '', end: '' })
const ledgerItems = ref([])
const ledgerTotal = ref(0)
const ledgerPage = ref(1)
const ledgerPageSize = 10
const ledgerLoading = ref(false)
const ledgerError = ref('')
const ledgerRows = computed(() => buildLedgerRows(ledgerItems.value, modules.value))
const ledgerActionOptions = computed(() => {
  const sourceModules = ledgerFilters.module
    ? modules.value.filter((item) => item.key === ledgerFilters.module)
    : modules.value
  return sourceModules.flatMap((item) => actionOptionsFor([item], item.key))
})

/** 默认动作：按当前模块动作目录取第一个动作。 */
function syncDefaultAction() {
  const options = actionOptionsFor(modules.value, form.module)
  if (!options.some((item) => item.value === form.action)) {
    form.action = options[0]?.value || ''
  }
}

/**
 * 加载平台总览；首次加载后按默认模块补齐动作。
 * @returns {Promise<void>}
 */
async function loadOverview() {
  loading.value = true
  overviewError.value = ''
  try {
    overview.value = await fetchConsoleOverview({ silent: true })
    if (!modules.value.some((item) => item.key === form.module && item.status === 'online')) {
      const firstOnline = modules.value.find((item) => item.status === 'online')
      if (firstOnline) form.module = firstOnline.key
    }
    syncDefaultAction()
    syncPolicyForm()
  } catch (error) {
    overviewError.value = error?.message || '加载失败'
  } finally {
    loading.value = false
  }
}

/**
 * 加载全局动作账本（按筛选条件与分页）。
 * @returns {Promise<void>}
 */
async function loadLedger() {
  ledgerLoading.value = true
  ledgerError.value = ''
  try {
    const params = buildLedgerQuery({
      module: ledgerFilters.module,
      action: ledgerFilters.action,
      start: ledgerFilters.start,
      end: ledgerFilters.end,
      page: ledgerPage.value,
      pageSize: ledgerPageSize
    })
    const data = await fetchPlatformLedger(params, { silent: true })
    ledgerItems.value = Array.isArray(data?.items) ? data.items : []
    ledgerTotal.value = Number(data?.total) || 0
  } catch (error) {
    ledgerError.value = error?.message || '加载失败'
  } finally {
    ledgerLoading.value = false
  }
}


/**
 * 刷新当前页签与总览数据。
 * @returns {Promise<void>}
 */
async function refreshCurrent() {
  await Promise.all([loadOverview(), loadPolicyVersions()])
  if (activeTab.value === 'ledger') await loadLedger()
}

/**
 * 加载策略版本记录列表（静默请求，错误由版本卡片内联展示）。
 * @returns {Promise<void>}
 */
async function loadPolicyVersions() {
  if (policyVersionsLoading.value) return
  policyVersionsLoading.value = true
  policyVersionsError.value = ''
  try {
    policyVersions.value = await fetchPlatformPolicyVersions({ silent: true })
  } catch (error) {
    policyVersionsError.value = error?.message || '加载失败'
  } finally {
    policyVersionsLoading.value = false
  }
}

/**
 * 切换页签时按需加载数据。
 * @param {string} tab 页签名称。
 * @returns {Promise<void>}
 */
async function handleTabChange(tab) {
  if (tab === 'ledger') await loadLedger()
}

/** 清空表单校验错误。 */
function clearErrors() {
  for (const key of Object.keys(errors)) delete errors[key]
}

/** 切换模块时同步默认动作。 */
function handleModuleChange() {
  form.action = ''
  syncDefaultAction()
  clearErrors()
  resetPolicyForm()
}

/** 重置路由表单与判定结果。 */
function handleReset() {
  form.module = 'supply_chain'
  form.action = ''
  form.amount = '4800'
  form.agent = 'platform_console'
  form.target = ''
  form.autonomyLevel = ''
  clearErrors()
  routeError.value = ''
  result.value = null
  syncDefaultAction()
}

/**
 * 用当前生效策略回填策略编辑表单。
 * @returns {void}
 */
function syncPolicyForm() {
  Object.assign(policyForm, buildPolicyForm(selectedModulePolicy.value))
}

/** 清空策略表单错误。 */
function clearPolicyErrors() {
  for (const key of Object.keys(policyErrors)) delete policyErrors[key]
}

/**
 * 还原策略表单为当前生效策略并清空错误。
 * @returns {void}
 */
function resetPolicyForm() {
  clearPolicyErrors()
  policyError.value = ''
  syncPolicyForm()
}

/**
 * 保存策略（参数变化时生成新版本并立即生效），成功后刷新总览与版本记录。
 * @returns {Promise<void>}
 */
async function handleSavePolicy() {
  clearPolicyErrors()
  policyError.value = ''
  const checked = validatePolicyForm(policyForm)
  if (!checked.valid) {
    Object.assign(policyErrors, checked.errors)
    return
  }
  policySaving.value = true
  try {
    const saved = await updatePlatformPolicy(checked.payload, { silent: true })
    ElMessage.success(
      saved?.version
        ? `策略已保存，当前生效版本 ${saved.version}`
        : '策略已保存并立即生效'
    )
    await Promise.all([loadOverview(), loadPolicyVersions()])
  } catch (error) {
    policyError.value = error?.message || '保存失败'
  } finally {
    policySaving.value = false
  }
}

/**
 * 将非生效历史策略版本设为生效（二次确认，同步供应链与平台表）。
 * @param {{ version?: string }} row 策略版本行。
 * @returns {Promise<void>}
 */
async function handleActivatePolicyVersion(row) {
  const version = row?.version
  if (!version || !row.canActivate || policyActingVersion.value) return
  try {
    await ElMessageBox.confirm(
      `确认将策略版本 ${version} 设为生效？切换后新的补货决策与平台路由判定将按该版本阈值与自治档计算。`,
      '设为生效',
      { type: 'warning', confirmButtonText: '确认切换', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  policyActingVersion.value = version
  policyAction.value = 'activate'
  try {
    await rollbackPolicyVersion(version)
    ElMessage.success(`已切换到策略版本 ${version}`)
    await Promise.all([loadOverview(), loadPolicyVersions()])
  } catch (error) {
    ElMessage.error(error?.message || '切换策略版本失败')
  } finally {
    policyActingVersion.value = ''
    policyAction.value = ''
  }
}

/**
 * 删除未生效且未被历史记录引用的策略版本（二次确认）。
 * @param {{ version?: string }} row 策略版本行。
 * @returns {Promise<void>}
 */
async function handleDeletePolicyVersion(row) {
  const version = row?.version
  if (!version || !row.canDelete || policyActingVersion.value) return
  try {
    await ElMessageBox.confirm(
      `确认删除策略版本 ${version}？仅未生效且未被运行/扫描/审批/采购单/账本引用的版本可删除，删除后不可恢复。`,
      '删除策略版本',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  policyActingVersion.value = version
  policyAction.value = 'delete'
  try {
    await deletePlatformPolicyVersion(version, { silent: true })
    ElMessage.success(`策略版本 ${version} 已删除`)
    await loadPolicyVersions()
  } catch (error) {
    ElMessage.error(error?.message || '删除策略版本失败')
  } finally {
    policyActingVersion.value = ''
    policyAction.value = ''
  }
}

/**
 * 提交路由判定；成功后刷新总览与账本。
 * @returns {Promise<void>}
 */
async function handleRoute() {
  clearErrors()
  routeError.value = ''
  const checked = validatePlatformRouteForm(form, modules.value)
  if (!checked.valid) {
    Object.assign(errors, checked.errors)
    return
  }
  routing.value = true
  try {
    result.value = await routePlatformControlPlane(checked.payload, { silent: true })
    await loadOverview()
    if (activeTab.value === 'ledger') await loadLedger()
  } catch (error) {
    routeError.value = error?.message || '请求失败'
  } finally {
    routing.value = false
  }
}

/** 账本筛选模块变化时清理不匹配的动作筛选。 */
function handleLedgerModuleChange() {
  const options = actionOptionsFor(modules.value, ledgerFilters.module)
  if (ledgerFilters.action && !options.some((item) => item.value === ledgerFilters.action)) {
    ledgerFilters.action = ''
  }
}

/**
 * 提交账本筛选（回到第 1 页）。
 * @returns {Promise<void>}
 */
async function handleLedgerSearch() {
  ledgerPage.value = 1
  await loadLedger()
}

/**
 * 账本翻页。
 * @param {number} page 目标页。
 * @returns {Promise<void>}
 */
async function handleLedgerPageChange(page) {
  ledgerPage.value = page
  await loadLedger()
}

onMounted(async () => {
  await Promise.all([loadOverview(), loadPolicyVersions()])
  if (activeTab.value === 'ledger') await loadLedger()
})
</script>

<style scoped lang="scss">
.console-page {
  padding: 24px;
  background: #f5f7fb;
  min-height: 100%;
}
.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 16px;
}
.page-header h1 {
  margin: 0 0 8px;
  font-size: 22px;
}
.page-header p {
  margin: 0;
  max-width: 820px;
  color: #6b7280;
  font-size: 13px;
  line-height: 1.7;
}
.header-actions {
  flex: none;
}
.console-tabs :deep(.el-tabs__content) {
  overflow: visible;
}
.console-tabs :deep(.el-tab-pane) {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
.stat-label {
  display: block;
  color: #6b7280;
  font-size: 12px;
}
.stat-value {
  display: block;
  margin-top: 6px;
  font-size: 24px;
  color: #111827;
}
.panel-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.panel-card {
  min-width: 0;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.muted {
  color: #6b7280;
  font-size: 12px;
}
.flag-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.flag-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
}
.form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.policy-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.field-hint {
  margin: 6px 0 0;
  color: #8a94a3;
  font-size: 12px;
  line-height: 1.5;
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
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid #fecaca;
  border-radius: 8px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 13px;
}
.result-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}
.result-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}
.result-label {
  color: #6b7280;
  font-size: 12px;
}
.result-value {
  color: #111827;
  font-weight: 600;
}
.explanation {
  margin: 14px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f8fafc;
  color: #374151;
  font-size: 13px;
  line-height: 1.7;
}
.ledger-note {
  margin: 8px 0 0;
}
.filter-form {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-bottom: 4px;
}
.pagination {
  margin-top: 14px;
  justify-content: flex-end;
}
@media (max-width: 1100px) {
  .panel-grid,
  .stat-grid,
  .policy-grid,
  .form-row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
