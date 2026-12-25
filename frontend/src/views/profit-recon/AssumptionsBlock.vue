<template>
  <div v-if="rows.length" class="assumptions-block">
    <h4>待验证假设与补证据清单</h4>
    <el-table :data="rows" border size="small">
      <el-table-column prop="statusLabel" label="状态" min-width="100">
        <template #default="{ row }">
          <el-tag :type="row.statusTag" size="small">{{ row.statusLabel }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="sourceLabel" label="来源" min-width="100" />
      <el-table-column prop="orderSn" label="订单号" min-width="120" show-overflow-tooltip />
      <el-table-column prop="hypothesis" label="待验证假设" min-width="200" show-overflow-tooltip />
      <el-table-column prop="nextEvidence" label="下一步取证" min-width="200" show-overflow-tooltip />
      <el-table-column prop="evidenceCompleteLabel" label="证据齐全" min-width="90" />
      <el-table-column prop="expected" label="预期" min-width="90" align="right" />
      <el-table-column prop="actual" label="实际" min-width="90" align="right" />
      <el-table-column prop="difference" label="差额" min-width="90" align="right" />
      <el-table-column prop="confirmedCause" label="已证实原因" min-width="150" show-overflow-tooltip />
      <el-table-column prop="assumptionKey" label="假设键" min-width="200" show-overflow-tooltip />
    </el-table>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { buildAssumptionRows } from '@/utils/profitRecon'

const props = defineProps({
  assumptions: { type: Array, default: () => [] }
})

const rows = computed(() => buildAssumptionRows(props.assumptions))
</script>

<style scoped>
.assumptions-block {
  margin-top: 8px;
}
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
</style>
