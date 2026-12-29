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

    <el-alert
      v-if="demoSimulation"
      type="warning"
      :closable="false"
      show-icon
      class="demo-banner"
      :title="demoSimulationNote"
    />

    <!-- 汇总指标卡 -->
    <div class="metrics">
      <div v-for="m in metrics" :key="m.key" class="metric-card" :class="'tag-' + m.tagType">
        <div class="metric-label">{{ m.label }}</div>
        <div class="metric-value">{{ m.value }}</div>
      </div>
    </div>

    <!-- 对账差异表 -->
    <h4>差异与匹配明细</h4>
    <!-- 不设默认排序：渲染顺序必须等于服务端 FR-050 多键排序结果（差额列保留手动 sortable） -->
    <el-table :data="pagedRows" border size="small" @sort-change="onSortChange">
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
      <el-table-column prop="difference" label="差额" min-width="100" align="right" sortable="custom" />
      <el-table-column prop="unit" label="单位" min-width="70" />
      <el-table-column prop="feeRateVersion" label="费率版本" min-width="100" />
      <el-table-column prop="evidenceStatus" label="证据状态" min-width="100" />
      <el-table-column prop="hypothesis" label="待验证假设" min-width="180" show-overflow-tooltip />
      <el-table-column prop="nextEvidence" label="下一步取证" min-width="180" show-overflow-tooltip />
      <el-table-column prop="evidenceSource" label="证据来源" min-width="160" show-overflow-tooltip />
      <el-table-column prop="orderIds" label="订单记录" min-width="110" show-overflow-tooltip />
      <el-table-column prop="receivableIds" label="应收记录" min-width="110" show-overflow-tooltip />
      <el-table-column prop="resolutionDueOn" label="解决期限" min-width="110" />
    </el-table>
    <div v-if="rows.length > pageSize" class="pagination">
      <span class="pagination-hint">共 {{ rows.length }} 条，每页 {{ pageSize }} 条</span>
      <el-pagination
        :current-page="page"
        :page-size="pageSize"
        :total="rows.length"
        layout="prev, pager, next"
        @current-change="page = $event"
      />
    </div>

    <!-- 覆盖范围说明 -->
    <p v-if="record.result?.coverageNote" class="coverage-note">
      <el-icon><InfoFilled /></el-icon> {{ record.result.coverageNote }}
    </p>

    <!-- FR-051 / FR-052 证据区块 -->
    <FeeDisputeBlock :block="feeDispute" />
    <RefundCostBlock :block="refundCost" />

    <!-- 第 199 轮 G9 用途 2：采购发票佐证（只读对照，不认定差异原因；旧快照无键不渲染） -->
    <template v-if="invoiceEvidenceView">
      <h4>采购发票佐证</h4>
      <el-alert v-if="invoiceEvidenceView.note" :title="invoiceEvidenceView.note" type="info" :closable="false" />
      <el-table :data="invoiceEvidenceView.rows" border size="small" style="margin-top: 8px">
        <el-table-column prop="sku" label="SKU" min-width="120" />
        <el-table-column prop="invoiceAmounts" label="发票金额合计（分币种）" min-width="200" />
        <el-table-column prop="orderCost" label="订单成本合计" min-width="140" />
        <el-table-column prop="statusLabel" label="状态" min-width="90">
          <template #default="{ row }">
            <el-tag :type="row.statusTagType" size="small">{{ row.statusLabel }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
      <p v-if="invoiceEvidenceView.droppedInvoiceCount" class="invoice-hint">
        本地过滤丢弃 {{ invoiceEvidenceView.droppedInvoiceCount }} 张无法归属到当前 SKU 的发票（含非采购/作废/期间外等）
      </p>
    </template>


    <!-- 解释 -->
    <ExplanationBlock :explanation="explanation" />
    <AssumptionsBlock :assumptions="assumptions" />
    <ModelBoundaryNotice :boundary="boundary" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { InfoFilled } from '@element-plus/icons-vue'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  buildInvoiceEvidenceView,
  buildReconMetrics,
  buildReconRows
} from '@/utils/profitRecon'
import FeeDisputeBlock from './FeeDisputeBlock.vue'
import RefundCostBlock from './RefundCostBlock.vue'
import ExplanationBlock from './ExplanationBlock.vue'
import AssumptionsBlock from './AssumptionsBlock.vue'
import ModelBoundaryNotice from './ModelBoundaryNotice.vue'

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
const pageSize = 10
const page = ref(1)
const sortProp = ref('')
const sortOrder = ref('')

/**
 * 解析差额用于排序；非数值（—）返回 null 并排在末尾。
 *
 * @param {unknown} value 差额展示值。
 * @returns {number|null} 数值或 null。
 */
function parseDifference(value) {
  const num = Number(String(value ?? '').replace(/,/g, ''))
  return Number.isFinite(num) ? num : null
}

// 差额排序作用于完整结果集，再按页切片（避免只排当前页）
const sortedRows = computed(() => {
  if (!sortProp.value || !sortOrder.value) return rows.value
  const direction = sortOrder.value === 'ascending' ? 1 : -1
  return rows.value
    .map((row, index) => ({ row, index }))
    .sort((a, b) => {
      const av = parseDifference(a.row[sortProp.value])
      const bv = parseDifference(b.row[sortProp.value])
      if (av === null && bv === null) return a.index - b.index
      if (av === null) return 1
      if (bv === null) return -1
      return av === bv ? a.index - b.index : (av - bv) * direction
    })
    .map((item) => item.row)
})
const pagedRows = computed(() => {
  const start = (page.value - 1) * pageSize
  return sortedRows.value.slice(start, start + pageSize)
})

/**
 * 处理差额列排序变化；回到第 1 页。
 *
 * @param {{ prop?: string, order?: string|null }} payload 排序事件载荷。
 * @returns {void}
 */
function onSortChange(payload) {
  sortProp.value = payload?.prop || ''
  sortOrder.value = payload?.order || ''
  page.value = 1
}

watch(rows, () => {
  page.value = 1
})

const feeDispute = computed(() => props.record.result?.feeDisputeEvidence || null)
const invoiceEvidenceView = computed(() => buildInvoiceEvidenceView(props.record.result || {}))
const refundCost = computed(() => props.record.result?.refundCostEvidence || null)
const explanation = computed(() => props.record.result?.explanation || null)
const assumptions = computed(() => props.record.result?.assumptions || [])
const boundary = computed(() => props.record.result?.modelBoundary || null)
const demoSimulation = computed(() => props.record.result?.demoSimulation === true)
const demoSimulationNote = computed(
  () => props.record.result?.demoSimulationNote || '演示模拟数据（非真实 ERP，仅用于演示）'
)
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
.invoice-hint { font-size: 12px; color: #8b95a8; margin: 6px 0 0; }
.pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 10px;
}
.pagination-hint {
  color: #7c879b;
  font-size: 12px;
}
.demo-banner {
  margin-bottom: 16px;
}
</style>
