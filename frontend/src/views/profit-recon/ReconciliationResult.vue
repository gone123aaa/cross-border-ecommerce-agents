<template>
  <div class="recon-result">
    <div class="result-head">
      <h3>结算对账结果</h3>
      <el-tag :type="kindTag" size="small">{{ kindLabel }}</el-tag>
      <span v-if="record.caliberVersion" class="caliber">口径 {{ record.caliberVersion }}</span>
      <span class="dates">
        账期 {{ period }} · 版本 {{ record.versionNo }}
      </span>
    </div>

    <!-- 汇总指标卡 -->
    <div class="metrics">
      <div v-for="m in metrics" :key="m.key" class="metric-card" :class="'tag-' + m.tagType">
        <div class="metric-label">{{ m.label }}</div>
        <div class="metric-value">{{ m.value }}</div>
      </div>
    </div>

    <!-- 对账差异表 -->
    <h4>差异与匹配明细</h4>
    <el-table :data="rows" border size="small" :default-sort="{ prop: 'difference', order: 'descending' }">
      <el-table-column prop="statusLabel" label="类型" min-width="110">
        <template #default="{ row }">
          <el-tag :type="row.statusTag" size="small">{{ row.statusLabel }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="orderSn" label="订单号" min-width="150" />
      <el-table-column prop="transactionType" label="交易类型" min-width="110" />
      <el-table-column prop="currency" label="币种" min-width="70" />
      <el-table-column prop="period" label="账期" min-width="140" />
      <el-table-column prop="expected" label="预期" min-width="100" align="right" />
      <el-table-column prop="actual" label="实际" min-width="100" align="right" />
      <el-table-column prop="difference" label="差额" min-width="100" align="right" sortable />
      <el-table-column prop="unit" label="单位" min-width="70" />
      <el-table-column prop="feeRateVersion" label="费率版本" min-width="100" />
      <el-table-column prop="hypothesis" label="待验证假设" min-width="180" show-overflow-tooltip />
      <el-table-column prop="nextEvidence" label="下一步取证" min-width="180" show-overflow-tooltip />
      <el-table-column prop="evidenceSource" label="证据来源" min-width="160" show-overflow-tooltip />
      <el-table-column prop="orderIds" label="订单记录" min-width="110" show-overflow-tooltip />
      <el-table-column prop="receivableIds" label="应收记录" min-width="110" show-overflow-tooltip />
      <el-table-column prop="resolutionDueOn" label="解决期限" min-width="110" />
    </el-table>

    <!-- 覆盖范围说明 -->
    <p v-if="record.result?.coverageNote" class="coverage-note">
      <el-icon><InfoFilled /></el-icon> {{ record.result.coverageNote }}
    </p>

    <!-- FR-051 / FR-052 证据区块 -->
    <FeeDisputeBlock :block="feeDispute" />
    <RefundCostBlock :block="refundCost" />

    <!-- 解释 -->
    <div v-if="explanation" class="explanation">
      <h4>证据化解释</h4>
      <div class="explanation-mode">
        <el-tag :type="explanation.mode === 'llm' ? 'primary' : 'info'" size="small">
          {{ explanation.mode === 'llm' ? '模型生成' : '确定性解释' }}
        </el-tag>
        <span v-if="explanation.message" class="explanation-fallback">
          {{ explanation.message }}
        </span>
        <span class="explanation-time">{{ explanation.generatedAt }}</span>
      </div>
      <div class="explanation-text">{{ explanation.text }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { InfoFilled } from '@element-plus/icons-vue'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  buildReconMetrics,
  buildReconRows
} from '@/utils/profitRecon'
import FeeDisputeBlock from './FeeDisputeBlock.vue'
import RefundCostBlock from './RefundCostBlock.vue'

const props = defineProps({
  record: { type: Object, required: true }
})

const kindLabel = computed(() => ANALYSIS_KIND_LABELS[props.record.analysisType] || props.record.analysisType)
const kindTag = computed(() => ANALYSIS_KIND_TAG_TYPES[props.record.analysisType] || 'info')

const period = computed(() => {
  const p = props.record.result?.period || {}
  return p.start && p.end ? `${p.start} ~ ${p.end}` : '—'
})

const metrics = computed(() => buildReconMetrics(props.record.result?.summary || {}))
const rows = computed(() => buildReconRows(props.record.result?.rows || []))
const feeDispute = computed(() => props.record.result?.feeDisputeEvidence || null)
const refundCost = computed(() => props.record.result?.refundCostEvidence || null)
const explanation = computed(() => props.record.result?.explanation || null)
</script>

<style scoped>
.recon-result {
  padding: 16px;
}
.result-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.result-head h3 {
  margin: 0;
  font-size: 17px;
  color: #1f2430;
}
.caliber {
  font-size: 12px;
  color: #8b95a8;
  margin-left: 8px;
}
.dates {
  font-size: 12px;
  color: #8b95a8;
  margin-left: auto;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.metric-card {
  padding: 12px;
  border-radius: 6px;
  border: 1px solid #e5e7eb;
  background: #fafbfc;
}
.metric-card.tag-success { border-color: #67c23a; background: #f0f9eb; }
.metric-card.tag-warning { border-color: #e6a23c; background: #fdf6ec; }
.metric-card.tag-danger { border-color: #f56c6c; background: #fef0f0; }
.metric-card.tag-info { border-color: #909399; background: #f4f4f5; }
.metric-label {
  font-size: 12px;
  color: #7c879b;
  margin-bottom: 4px;
}
.metric-value {
  font-size: 18px;
  font-weight: 600;
  color: #1f2430;
}
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
.coverage-note {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  background: #ecf5ff;
  border-radius: 6px;
  font-size: 12px;
  color: #409eff;
  margin: 12px 0;
}
.explanation {
  margin-top: 20px;
  padding: 14px;
  background: #f5f7fa;
  border-radius: 6px;
}
.explanation-mode {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.explanation-fallback {
  font-size: 12px;
  color: #e6a23c;
}
.explanation-time {
  font-size: 12px;
  color: #8b95a8;
  margin-left: auto;
}
.explanation-text {
  font-size: 13px;
  line-height: 1.7;
  color: #1f2430;
  white-space: pre-wrap;
}
</style>
