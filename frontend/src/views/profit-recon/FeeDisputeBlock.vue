<template>
  <div v-if="block" class="fee-dispute-block">
    <h4>
      费用争议证据
      <el-tag :type="hasItems ? 'warning' : 'info'" size="small">
        {{ hasItems ? '待核对' : '无待核对项' }}
      </el-tag>
    </h4>
    <el-alert
      v-if="block.disclaimer"
      :title="block.disclaimer"
      type="warning"
      :closable="false"
      show-icon
    />
    <el-table v-if="rows.length" :data="pagedRows" border size="small" class="p1-table">
      <el-table-column prop="transactionId" label="交易 ID" min-width="110" show-overflow-tooltip />
      <el-table-column prop="orderSn" label="订单号" min-width="130" show-overflow-tooltip />
      <el-table-column prop="feeType" label="费用类型" min-width="180" show-overflow-tooltip />
      <el-table-column prop="date" label="日期" min-width="100" />
      <el-table-column prop="amount" label="金额" min-width="90" align="right" />
      <el-table-column prop="region" label="适用地区" min-width="90" />
      <el-table-column prop="productSpec" label="商品规格" min-width="90" />
      <el-table-column prop="feeRateVersion" label="费率版本" min-width="90" />
      <el-table-column prop="calculatedDifference" label="计算差额" min-width="90" align="right" />
      <el-table-column prop="attachments" label="附件" min-width="80" />
      <el-table-column prop="owner" label="责任人" min-width="80" />
      <el-table-column prop="statusLabel" label="状态" min-width="90">
        <template #default="{ row }">
          <el-tag type="warning" size="small">{{ row.statusLabel }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="note" label="说明" min-width="200" show-overflow-tooltip />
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
    <el-empty v-if="!rows.length" description="无费用争议待核对项" :image-size="60" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { buildFeeDisputeRows } from '@/utils/profitRecon'

const props = defineProps({
  block: { type: Object, default: null }
})

const pageSize = 10
const page = ref(1)
const rows = computed(() => buildFeeDisputeRows(props.block || {}))
const hasItems = computed(() => rows.value.length > 0)
const pagedRows = computed(() => {
  const start = (page.value - 1) * pageSize
  return rows.value.slice(start, start + pageSize)
})

// 数据块变化或行数减少时回到第 1 页，避免停留在空页
watch(rows, () => {
  page.value = 1
})
</script>

<style scoped>
.fee-dispute-block {
  margin-top: 8px;
}
.p1-table {
  margin-top: 8px;
}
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
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 18px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
</style>
