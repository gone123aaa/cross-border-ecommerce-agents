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

        <div v-if="record.result?.refreshComparison" class="refresh-comparison">
          <h4>回刷对比</h4>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="原版本">v{{ record.result.refreshComparison.previousVersion }}</el-descriptions-item>
            <el-descriptions-item label="新版本">v{{ record.result.refreshComparison.version }}</el-descriptions-item>
          </el-descriptions>
          <div class="comparison-grid">
            <div v-for="(val, key) in record.result.refreshComparison.previous" :key="key" class="comparison-cell">
              <div class="comparison-label">{{ key }}</div>
              <div class="comparison-old">{{ val ?? '—' }}</div>
              <div class="comparison-new">{{ record.result.refreshComparison.current[key] ?? '—' }}</div>
            </div>
          </div>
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

  <el-dialog v-model="confirmDialog" title="财务确认" width="400px">
    <el-input v-model="confirmNote" type="textarea" :rows="3" placeholder="确认备注（可选）" />
    <template #footer>
      <el-button @click="confirmDialog = false">取消</el-button>
      <el-button type="primary" @click="submitConfirm">确认</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  canConfirmAnalysis,
  canRefreshAnalysis,
  canRunAnalysis
} from '@/utils/profitRecon'
import { useUserStore } from '@/stores/user'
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

const kindLabel = computed(() => ANALYSIS_KIND_LABELS[record.value?.analysisType] || '')
const kindTag = computed(() => ANALYSIS_KIND_TAG_TYPES[record.value?.analysisType] || 'info')
const canExplain = computed(() => canRunAnalysis(store.role))
const canConfirm = computed(() => canConfirmAnalysis(store.role))
const canRefresh = computed(() => canRefreshAnalysis(store.role))

watch(
  () => props.id,
  (id) => { if (id) loadAnalysis(id) },
  { immediate: true }
)

function loadAnalysis(id) {
  loading.value = true
  fetchAnalysis(id)
    .then((data) => { record.value = data })
    .catch((err) => { ElMessage.error(err?.message || '加载详情失败') })
    .finally(() => { loading.value = false })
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
  confirmDialog.value = true
}

function submitConfirm() {
  confirming.value = true
  apiConfirm(record.value.id, { note: confirmNote.value })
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
.refresh-comparison {
  margin-top: 16px;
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
