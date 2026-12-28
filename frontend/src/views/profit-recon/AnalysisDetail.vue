<template>
  <el-drawer v-model="visible" size="720px" title="分析快照详情" :before-close="onClose" :close-on-click-modal="false">
    <div v-loading="loading" class="detail-content">
      <template v-if="record">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="ID">{{ record.id }}</el-descriptions-item>
          <el-descriptions-item label="类型">
            <el-tag :type="kindTag" size="small">{{ kindLabel }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="口径">{{ record.caliberVersion }}</el-descriptions-item>
          <el-descriptions-item label="版本">v{{ record.versionNo }}</el-descriptions-item>
          <el-descriptions-item label="业务日">{{ record.businessDate }}</el-descriptions-item>
          <el-descriptions-item label="观察日">{{ record.asOfDate }}</el-descriptions-item>
          <el-descriptions-item label="父版本">{{ record.parentId || '—' }}</el-descriptions-item>
          <el-descriptions-item label="创建人">{{ record.createdBy }}</el-descriptions-item>
          <el-descriptions-item label="创建时间" :span="2">{{ record.createdAt }}</el-descriptions-item>
        </el-descriptions>

        <div v-if="versionRows.length > 1" class="version-chain">
          <h4>口径版本链</h4>
          <el-table :data="versionRows" border size="small" @row-click="onSelectVersion">
            <el-table-column prop="versionLabel" label="版本" width="70" />
            <el-table-column prop="id" label="快照 ID" min-width="180" show-overflow-tooltip />
            <el-table-column prop="caliberVersion" label="口径" min-width="90" />
            <el-table-column prop="businessDate" label="业务日" min-width="100" />
            <el-table-column prop="asOfDate" label="观察日" min-width="100" />
            <el-table-column prop="createdBy" label="创建人" min-width="80" />
            <el-table-column prop="createdAt" label="创建时间" min-width="150" show-overflow-tooltip />
            <el-table-column label="状态" width="80">
              <template #default="{ row }">
                <el-tag v-if="row.current" type="success" size="small">当前</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>

        <div v-if="record.result?.refreshComparison" class="refresh-comparison">
          <h4>回刷对比</h4>
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="原版本">v{{ record.result.refreshComparison.previousVersion }}</el-descriptions-item>
            <el-descriptions-item label="新版本">v{{ record.result.refreshComparison.version }}</el-descriptions-item>
            <el-descriptions-item label="口径">{{ record.result.refreshComparison.caliberVersion || record.caliberVersion }}</el-descriptions-item>
            <el-descriptions-item label="业务日">{{ record.result.refreshComparison.businessDate || '—' }}</el-descriptions-item>
            <el-descriptions-item label="观察日">{{ record.result.refreshComparison.asOfDate || '—' }}</el-descriptions-item>
          </el-descriptions>
          <div class="comparison-grid">
            <div v-for="(val, key) in record.result.refreshComparison.previous" :key="key" class="comparison-cell">
              <div class="comparison-label">{{ key }}</div>
              <div class="comparison-old">{{ formatDecimal(val) }}</div>
              <div class="comparison-new">{{ formatDecimal(record.result.refreshComparison.current[key]) }}</div>
            </div>
          </div>
          <template v-if="refreshChangeRows.length">
            <h4>结论变化</h4>
            <el-table :data="refreshChangeRows" border size="small">
              <el-table-column prop="label" label="指标" min-width="130" />
              <el-table-column prop="previous" label="原值" min-width="110" align="right" />
              <el-table-column prop="current" label="新值" min-width="110" align="right" />
              <el-table-column prop="delta" label="变化" min-width="100" align="right" />
            </el-table>
          </template>
          <template v-if="rowDiffRows.length">
            <h4>对账行变化</h4>
            <el-table :data="rowDiffRows" border size="small">
              <el-table-column prop="type" label="类型" min-width="70" />
              <el-table-column prop="orderSn" label="订单号" min-width="130" />
              <el-table-column prop="detail" label="说明" min-width="320" show-overflow-tooltip />
            </el-table>
          </template>
        </div>

        <ProfitBridgeResult v-if="record.analysisType === 'profit_bridge'" :record="record" />
        <ReconciliationResult v-else-if="record.analysisType === 'reconciliation'" :record="record" />
        <SensitivityResult v-else-if="record.analysisType === 'sensitivity'" :record="record" />

        <!-- 操作栏 -->
        <div class="action-bar">
          <el-button
            v-if="canExplain"
            :loading="explaining"
            @click="onExplain"
          >
            {{ record.result?.explanation ? '重新生成解释' : '生成解释' }}
          </el-button>
          <el-button
            v-if="canConfirm"
            @click="onConfirm"
          >
            财务确认
          </el-button>
          <el-popconfirm
            v-if="canRefresh"
            title="确认按原参数重新拉数？旧版本将保留。"
            @confirm="onRefresh"
          >
            <template #reference>
              <el-button :loading="refreshing">月末回刷</el-button>
            </template>
          </el-popconfirm>
        </div>
      </template>
      <div v-else-if="!loading" class="empty">
        <el-empty description="加载失败或记录不存在" />
      </div>
    </div>
  </el-drawer>

  <el-dialog v-model="confirmDialog" title="财务确认" width="520px">
    <div v-if="pendingAssumptions.length" class="confirm-assumptions">
      <p class="confirm-hint">勾选要确认的待验证假设（不选则仅确认快照）：</p>
      <el-checkbox-group v-model="selectedAssumptionKeys">
        <div v-for="item in pendingAssumptions" :key="item.assumptionKey" class="confirm-assumption-item">
          <el-checkbox :value="item.assumptionKey">{{ item.hypothesis }}</el-checkbox>
          <div class="confirm-assumption-meta">下一步取证：{{ item.nextEvidence }}</div>
        </div>
      </el-checkbox-group>
    </div>
    <el-input v-model="confirmNote" type="textarea" :rows="3" placeholder="确认备注（可选）" />
    <template #footer>
      <el-button @click="confirmDialog = false">取消</el-button>
      <el-button type="primary" :loading="confirming" @click="submitConfirm">确认</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  buildAssumptionRows,
  buildRefreshChangeRows,
  buildRowDiffRows,
  buildVersionChainRows,
  canConfirmAnalysis,
  canRefreshAnalysis,
  canRunAnalysis
} from '@/utils/profitRecon'
import { useUserStore } from '@/stores/user'
import { formatDecimal } from '@/utils/format'
import ProfitBridgeResult from './ProfitBridgeResult.vue'
import ReconciliationResult from './ReconciliationResult.vue'
import SensitivityResult from './SensitivityResult.vue'
import {
  confirmAnalysis as apiConfirm,
  explainAnalysis as apiExplain,
  fetchAnalysis,
  refreshAnalysis as apiRefresh
} from '@/api/profitRecon'

const props = defineProps({
  id: { type: String, required: true }
})

const emit = defineEmits(['close', 'updated'])

const store = useUserStore()
const visible = ref(true)
const loading = ref(false)
const record = ref(null)
const confirming = ref(false)
const refreshing = ref(false)
const explaining = ref(false)
const confirmDialog = ref(false)
const confirmNote = ref('')
const selectedAssumptionKeys = ref([])
const versionRecords = ref([])
let loadSeq = 0

const kindLabel = computed(() => ANALYSIS_KIND_LABELS[record.value?.analysisType] || '')
const kindTag = computed(() => ANALYSIS_KIND_TAG_TYPES[record.value?.analysisType] || 'info')
const canExplain = computed(() => canRunAnalysis(store.role))
const canConfirm = computed(() => canConfirmAnalysis(store.role))
const canRefresh = computed(() => canRefreshAnalysis(store.role))
const versionRows = computed(
  () => buildVersionChainRows(versionRecords.value, record.value?.id || '')
)
const refreshChangeRows = computed(() =>
  buildRefreshChangeRows(record.value?.result?.refreshComparison || {})
)
const rowDiffRows = computed(() =>
  buildRowDiffRows(record.value?.result?.refreshComparison || {})
)
const pendingAssumptions = computed(() =>
  buildAssumptionRows(record.value?.result?.assumptions || []).filter((item) => item.confirmable)
)

watch(
  () => props.id,
  (id) => { if (id) loadAnalysis(id) },
  { immediate: true }
)

function loadAnalysis(id) {
  const seq = ++loadSeq
  loading.value = true
  fetchAnalysis(id)
    .then((data) => {
      if (seq !== loadSeq) return
      record.value = data
      loadVersionChain(data, seq)
    })
    .catch((err) => { ElMessage.error(err?.message || '加载详情失败') })
    .finally(() => { if (seq === loadSeq) loading.value = false })
}

async function loadVersionChain(current, seq) {
  const chain = [current]
  const seen = new Set([current?.id])
  let cursor = current
  for (let depth = 0; depth < 20 && cursor?.parentId && !seen.has(cursor.parentId); depth += 1) {
    try {
      const parent = await fetchAnalysis(cursor.parentId)
      if (!parent || seq !== loadSeq) break
      chain.push(parent)
      seen.add(parent.id)
      cursor = parent
    } catch {
      break
    }
  }
  if (seq === loadSeq) versionRecords.value = chain
}

function onSelectVersion(row) {
  if (!row?.id || row.id === record.value?.id) return
  loadAnalysis(row.id)
}

function onClose() {
  visible.value = false
  emit('close')
}

function onExplain() {
  explaining.value = true
  apiExplain(record.value.id)
    .then((data) => {
      record.value = data
      emit('updated', data)
      ElMessage.success('解释已保存')
    })
    .catch((err) => { ElMessage.error(err?.message || '解释生成失败') })
    .finally(() => { explaining.value = false })
}

function onConfirm() {
  confirmNote.value = ''
  selectedAssumptionKeys.value = []
  confirmDialog.value = true
}

function submitConfirm() {
  confirming.value = true
  const payload = { note: confirmNote.value }
  if (selectedAssumptionKeys.value.length) {
    payload.confirmedHypothesisKeys = [...selectedAssumptionKeys.value]
  }
  apiConfirm(record.value.id, payload)
    .then((data) => {
      record.value = data
      emit('updated', data)
      confirmDialog.value = false
      ElMessage.success('财务确认已保存')
    })
    .catch((err) => { ElMessage.error(err?.message || '确认失败') })
    .finally(() => { confirming.value = false })
}

function onRefresh() {
  refreshing.value = true
  apiRefresh(record.value.id)
    .then((data) => {
      record.value = data
      emit('updated', data)
      ElMessage.success('已生成新版本快照')
    })
    .catch((err) => { ElMessage.error(err?.message || '回刷失败') })
    .finally(() => { refreshing.value = false })
}
</script>

<style scoped>
.detail-content {
  padding: 0 4px;
}
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
.version-chain {
  margin-top: 8px;
}
.refresh-comparison {
  margin-top: 16px;
}
.confirm-assumptions {
  margin-bottom: 12px;
}
.confirm-hint {
  font-size: 13px;
  color: #606266;
  margin: 0 0 8px;
}
.confirm-assumption-item {
  margin-bottom: 8px;
}
.confirm-assumption-meta {
  font-size: 12px;
  color: #8b95a8;
  padding-left: 24px;
}
.comparison-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.comparison-cell {
  padding: 10px;
  border-radius: 6px;
  background: #f5f7fa;
  border: 1px solid #e5e7eb;
}
.comparison-label {
  font-size: 12px;
  color: #7c879b;
  margin-bottom: 4px;
}
.comparison-old {
  font-size: 14px;
  color: #7c879b;
  text-decoration: line-through;
}
.comparison-new {
  font-size: 14px;
  color: #1f2430;
  font-weight: 600;
}
.action-bar {
  display: flex;
  gap: 10px;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid #ebeef5;
  justify-content: flex-end;
  flex-wrap: wrap;
}
.empty {
  padding: 40px 0;
}
</style>
