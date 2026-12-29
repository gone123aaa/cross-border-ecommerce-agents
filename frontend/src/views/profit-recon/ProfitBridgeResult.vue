<template>
  <div class="bridge-result">
    <div class="result-head">
      <h3>利润桥结果</h3>
      <el-tag :type="kindTag" size="small">{{ kindLabel }}</el-tag>
      <span v-if="record.caliberVersion" class="caliber">口径 {{ record.caliberVersion }}</span>
      <span class="dates">
        业务日 {{ record.businessDate }} / 观察日 {{ record.asOfDate }} · 版本 {{ record.versionNo }}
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

    <!-- 无订单数据提示：不输出利润数字，也不按 0 处理 -->
    <el-alert
      v-if="noOrders"
      type="info"
      :closable="false"
      show-icon
      class="no-orders-alert"
      title="所选 SKU 与日期区间没有订单数据，未生成利润数字"
      description="请调整 SKU 或日期区间后重新运行；缺失数据不会按 0 处理，本次快照仅记录空结果与问题说明。"
    />

    <!-- 指标卡 -->
    <div class="metrics">
      <div v-for="m in metrics" :key="m.key" class="metric-card" :class="'tag-' + m.tagType">
        <div class="metric-label">{{ m.label }}</div>
        <div class="metric-value">{{ m.value }}</div>
      </div>
    </div>

    <!-- 扣费范围表 -->
    <h4>扣费范围表</h4>
    <el-table :data="deductions" border size="small">
      <el-table-column prop="label" label="项目" min-width="160" />
      <el-table-column prop="amount" label="金额" min-width="120" />
      <el-table-column prop="statusLabel" label="状态" min-width="80">
        <template #default="{ row }">
          <el-tag :type="row.statusTag" size="small">{{ row.statusLabel }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="reason" label="说明" min-width="240" />
    </el-table>

    <!-- FR-046 多 SKU 明细与合计 -->
    <template v-if="skuRows.length > 1">
      <h4>多 SKU 明细与合计</h4>
      <el-table :data="skuRows" border size="small">
        <el-table-column prop="sku" label="SKU" min-width="120" />
        <el-table-column prop="orderAmount" label="订单额" min-width="100" align="right" />
        <el-table-column prop="netSales" label="净销售" min-width="100" align="right" />
        <el-table-column prop="contributionProfit" label="贡献利润" min-width="110" align="right" />
        <el-table-column prop="contributionRate" label="贡献率" min-width="100" align="right" />
        <el-table-column prop="statusLabel" label="完整性" min-width="90">
          <template #default="{ row }">
            <el-tag :type="row.statusTag" size="small">{{ row.statusLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="issueText" label="问题代码" min-width="160" show-overflow-tooltip />
      </el-table>
      <div class="total-grid">
        <div v-for="item in skuTotalItems" :key="item.key" class="total-cell">
          <div class="metric-label">{{ item.label }}</div>
          <div class="total-value">{{ item.value }}</div>
        </div>
      </div>
      <ul v-if="totalIssues.length" class="issue-list">
        <li v-for="(issue, idx) in totalIssues" :key="idx">
          <el-tag v-if="issue.code" size="small" type="warning">{{ issue.code }}</el-tag>
          {{ issue.message }}
        </li>
      </ul>
    </template>

    <!-- FR-047 报表口径穿透 -->
    <template v-if="reportBlock">
      <h4>报表口径穿透</h4>
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item
          v-for="item in reportItems"
          :key="item.key"
          :label="item.label"
          :span="item.key === 'caliberDifference' ? 2 : 1"
        >
          {{ item.value }}
        </el-descriptions-item>
      </el-descriptions>
    </template>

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


    <!-- 汇率证据 -->
    <h4 v-if="fxEvidence.length">汇率证据</h4>
    <el-table v-if="fxEvidence.length" :data="pagedFxRows" border size="small">
      <el-table-column prop="recordId" label="订单 ID" min-width="100" />
      <el-table-column prop="rate" label="汇率 (1 USD = CNY)" min-width="140" />
      <el-table-column prop="fxDate" label="汇率日期" min-width="110" />
      <el-table-column prop="source" label="来源" min-width="140" />
    </el-table>
    <div v-if="fxEvidence.length > fxPageSize" class="pagination">
      <span class="pagination-hint">共 {{ fxEvidence.length }} 条，每页 {{ fxPageSize }} 条</span>
      <el-pagination
        :current-page="fxPage"
        :page-size="fxPageSize"
        :total="fxEvidence.length"
        layout="prev, pager, next"
        @current-change="fxPage = $event"
      />
    </div>

    <!-- 第 198 轮 G9 用途 1：未来生效汇率配置（参考，不参与历史订单核算） -->
    <template v-if="fxSettingsView && fxSettingsView.available">
      <h4>未来生效汇率配置（参考）</h4>
      <el-alert :title="fxSettingsView.note" type="info" :closable="false" />
      <el-table :data="fxSettingsView.rows" border size="small" style="margin-top: 8px">
        <el-table-column prop="baseCurrency" label="基准币种" min-width="90" />
        <el-table-column prop="quoteCurrency" label="报价币种" min-width="90" />
        <el-table-column prop="rate" label="汇率" min-width="100" />
        <el-table-column prop="effectiveDate" label="生效日期" min-width="110" />
        <el-table-column prop="version" label="版本" min-width="80" />
        <el-table-column prop="reason" label="说明" min-width="180" show-overflow-tooltip />
      </el-table>
    </template>

    <!-- 问题列表 -->
    <h4 v-if="issues.length">数据问题</h4>
    <ul v-if="issues.length" class="issue-list">
      <li v-for="(issue, idx) in issues" :key="idx">
        <el-tag v-if="issue.code" size="small" type="warning">{{ issue.code }}</el-tag>
        {{ issue.message }}
        <span v-if="issue.recordId" class="record-id">（{{ issue.recordId }}）</span>
      </li>
    </ul>

    <!-- 解释 -->
    <ExplanationBlock :explanation="explanation" />
    <AssumptionsBlock :assumptions="assumptions" />
    <ModelBoundaryNotice :boundary="boundary" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import {
  ANALYSIS_KIND_LABELS,
  ANALYSIS_KIND_TAG_TYPES,
  buildBridgeMetrics,
  buildDeductionRows,
  buildInvoiceEvidenceView,
  buildFxSettingsView,
  buildReportPenetrationItems,
  buildSkuRows,
  buildSkuTotalItems
} from '@/utils/profitRecon'
import { formatDecimal } from '@/utils/format'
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

const metrics = computed(() => buildBridgeMetrics(props.record.result || {}))

const deductions = computed(() => {
  const rows = props.record.result?.deductions || []
  return buildDeductionRows(rows)
})

const skuRows = computed(() => buildSkuRows(props.record.result?.perSku || []))
const skuTotalItems = computed(() => buildSkuTotalItems(props.record.result?.total || {}))
const totalIssues = computed(() => props.record.result?.total?.issues || [])
const reportBlock = computed(() => props.record.result?.reportPenetration || null)
const reportItems = computed(() => buildReportPenetrationItems(reportBlock.value || {}))
const feeDispute = computed(() => props.record.result?.feeDisputeEvidence || null)
const refundCost = computed(() => props.record.result?.refundCostEvidence || null)

const fxEvidence = computed(() => {
  const items = props.record.result?.fxEvidence || []
  return items.map((item) => ({
    recordId: item.recordId ?? '—',
    rate: formatDecimal(item.rate),
    fxDate: item.fxDate ?? '—',
    source: item.source ?? '—'
  }))
})

const fxSettingsView = computed(() => buildFxSettingsView(props.record.result || {}))
const fxPageSize = 10
const fxPage = ref(1)
const pagedFxRows = computed(() => {
  const start = (fxPage.value - 1) * fxPageSize
  return fxEvidence.value.slice(start, start + fxPageSize)
})
watch(fxEvidence, () => {
  fxPage.value = 1
})
const invoiceEvidenceView = computed(() => buildInvoiceEvidenceView(props.record.result || {}))

const issues = computed(() => props.record.result?.issues || [])
const demoSimulation = computed(() => props.record.result?.demoSimulation === true)
const demoSimulationNote = computed(
  () => props.record.result?.demoSimulationNote || '演示模拟数据（非真实 ERP，仅用于演示）'
)
const noOrders = computed(() => issues.value.some((issue) => issue?.code === 'no_orders'))

const explanation = computed(() => props.record.result?.explanation || null)
const assumptions = computed(() => props.record.result?.assumptions || [])
const boundary = computed(() => props.record.result?.modelBoundary || null)
</script>

<style scoped>
.bridge-result {
  padding: 16px;
}
.result-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.no-orders-alert {
  margin-bottom: 16px;
}
.demo-banner {
  margin-bottom: 16px;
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
.total-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-top: 10px;
}
.total-cell {
  padding: 10px 12px;
  border-radius: 6px;
  border: 1px solid #e5e7eb;
  background: #fafbfc;
}
.total-value {
  font-size: 16px;
  font-weight: 600;
  color: #1f2430;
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
.invoice-hint { font-size: 12px; color: #8b95a8; margin: 6px 0 0; }
</style>
