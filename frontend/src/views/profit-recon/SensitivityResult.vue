<template>
  <div class="sensitivity-result">
    <div class="result-head">
      <h3>敏感性分析结果</h3>
      <el-tag :type="kindTag" size="small">{{ kindLabel }}</el-tag>
      <span v-if="record.caliberVersion" class="caliber">口径 {{ record.caliberVersion }}</span>
      <span class="dates">
        业务日 {{ record.businessDate }} / 观察日 {{ record.asOfDate }} · 版本 {{ record.versionNo }}
      </span>
    </div>

    <div class="metrics">
      <div v-for="item in baselineMetrics" :key="item.key" class="metric-card">
        <div class="metric-label">{{ item.label }}</div>
        <div class="metric-value">{{ item.value }}</div>
      </div>
    </div>

    <p v-if="result.disclaimer" class="disclaimer">{{ result.disclaimer }}</p>

    <h4>单因素敏感性对比</h4>
    <el-table :data="rows" border size="small">
      <el-table-column prop="factorLabel" label="因素" min-width="100" />
      <el-table-column prop="delta" label="变动量" min-width="90" align="right" />
      <el-table-column prop="directionLabel" label="方向" min-width="70" />
      <el-table-column prop="adjustedProfit" label="调整后利润" min-width="120" align="right" />
      <el-table-column prop="profitChange" label="利润变动" min-width="100" align="right" />
      <el-table-column prop="adjustedRate" label="调整后贡献率" min-width="120" align="right" />
      <el-table-column prop="responsibleAction" label="责任动作" min-width="220" show-overflow-tooltip />
      <el-table-column prop="note" label="说明" min-width="180" show-overflow-tooltip />
    </el-table>

    <h4 v-if="issues.length">数据问题</h4>
    <ul v-if="issues.length" class="issue-list">
      <li v-for="(issue, idx) in issues" :key="idx">
        <el-tag v-if="issue.code" size="small" type="warning">{{ issue.code }}</el-tag>
        {{ issue.message }}
        <span v-if="issue.recordId" class="record-id">（{{ issue.recordId }}）</span>
      </li>
    </ul>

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
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  buildSensitivityRows
} from '@/utils/profitRecon'
import { EMPTY_TEXT } from '@/utils/format'

const props = defineProps({
  record: { type: Object, required: true }
})

const result = computed(() => props.record.result || {})
const kindLabel = computed(
  () => ANALYSIS_KIND_LABELS[props.record.analysisType] || props.record.analysisType
)
const kindTag = computed(() => ANALYSIS_KIND_TAG_TYPES[props.record.analysisType] || 'info')
const baselineMetrics = computed(() => {
  const baseline = result.value.baseline || {}
  return [
    { key: 'orderAmount', label: '基准订单额', value: baseline.orderAmount ?? EMPTY_TEXT },
    { key: 'netSales', label: '基准净销售', value: baseline.netSales ?? EMPTY_TEXT },
    {
      key: 'contributionProfit',
      label: '基准贡献利润',
      value: baseline.contributionProfit ?? EMPTY_TEXT
    },
    { key: 'contributionRate', label: '基准贡献率', value: baseline.contributionRate ?? EMPTY_TEXT }
  ]
})
const rows = computed(() => buildSensitivityRows(result.value.rows || []))
const issues = computed(() => result.value.issues || [])
const explanation = computed(() => result.value.explanation || null)
</script>

<style scoped>
.sensitivity-result {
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
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.metric-card {
  padding: 12px;
  border-radius: 6px;
  border: 1px solid #e5e7eb;
  background: #fafbfc;
}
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
.disclaimer {
  font-size: 12px;
  color: #8b95a8;
  margin: 0 0 8px;
}
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
.issue-list {
  padding-left: 20px;
  color: #f56c6c;
  font-size: 13px;
  line-height: 1.8;
}
.record-id {
  color: #7c879b;
  font-size: 12px;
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
