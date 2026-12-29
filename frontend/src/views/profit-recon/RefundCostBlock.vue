<template>
  <div v-if="block" class="refund-cost-block">
    <h4>
      退款成本回转证据
      <el-tag :type="statusTag" size="small">{{ statusLabel }}</el-tag>
    </h4>
    <el-alert
      v-if="block.message"
      :title="block.message"
      type="info"
      :closable="false"
      show-icon
    />
    <p v-if="block.autoReversedCost === false" class="hint">
      未自动冲回已核定净成本；需凭检验记录与库存处置记录确认。
    </p>
    <el-table v-if="rows.length" :data="rows" border size="small" class="p1-table">
      <el-table-column prop="returnNo" label="退货单号" min-width="110" show-overflow-tooltip />
      <el-table-column prop="orderRef" label="关联订单" min-width="120" show-overflow-tooltip />
      <el-table-column prop="currency" label="币种" min-width="70" />
      <el-table-column prop="reason" label="原因" min-width="110" show-overflow-tooltip />
      <el-table-column prop="state" label="状态" min-width="90" />
      <el-table-column prop="refundAmount" label="退款金额" min-width="90" align="right" />
      <el-table-column prop="requested" label="申请" min-width="80" align="right" />
      <el-table-column prop="authorized" label="批准" min-width="80" align="right" />
      <el-table-column prop="actual" label="实际" min-width="80" align="right" />
      <el-table-column prop="evidenceStatus" label="证据状态" min-width="90" />
      <el-table-column prop="inspectionRecord" label="检验记录" min-width="90" />
      <el-table-column prop="inventoryDisposal" label="库存处置" min-width="90" />
      <el-table-column prop="costReversal" label="成本回转" min-width="100">
        <template #default="{ row }">
          <el-tag :type="tagTypeOfCostReversal(row.costReversal)" size="small">
            {{ row.costReversal }}
          </el-tag>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-else description="暂无退款成本证据" :image-size="60" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { buildRefundCostRows } from '@/utils/profitRecon'

const props = defineProps({
  block: { type: Object, default: null }
})

const rows = computed(() => buildRefundCostRows(props.block || {}))

const statusLabel = computed(() => {
  const status = props.block?.status
  if (status === 'needs_evidence') return '待补证据'
  if (status === 'evidence_complete') return '证据齐全'
  if (status === 'no_returns') return '无退款单'
  if (status === 'unavailable') return '不可用'
  return status || '—'
})

const statusTag = computed(() => {
  const status = props.block?.status
  if (status === 'needs_evidence') return 'warning'
  if (status === 'evidence_complete') return 'success'
  if (status === 'unavailable') return 'danger'
  return 'info'
})

/**
 * 成本回转证据标签色：待补为 warning，其余为 success。
 *
 * @param {unknown} value 成本回转文本。
 * @returns {'warning'|'success'} 标签色类型。
 */
function tagTypeOfCostReversal(value) {
  return String(value ?? '').includes('待补') ? 'warning' : 'success'
}
</script>

<style scoped>
.refund-cost-block {
  margin-top: 8px;
}
.p1-table {
  margin-top: 8px;
}
.hint {
  font-size: 12px;
  color: #e6a23c;
  margin: 8px 0 0;
}
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
</style>
