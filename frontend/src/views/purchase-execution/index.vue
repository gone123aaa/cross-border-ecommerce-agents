<template>
  <div class="purchase-execution-page">
    <section class="page-header">
      <div>
        <h1>采购执行</h1>
        <p>
          采购执行阶段的统一入口：审批中心对待审批单通过或驳回；采购订单与到货查看 ERP 回执、预计到货与到货状态；
          动作账本与审计看板查看控制面判定与执行记录。本页接口均为只读或审批/驳回。
        </p>
      </div>
    </section>

    <el-card shadow="never" class="execution-card">
      <el-tabs v-model="activeTab" class="execution-tabs" @tab-change="handleTabChange">
        <el-tab-pane label="审批中心" name="approvals" lazy>
          <ApprovalsView embedded />
        </el-tab-pane>
        <el-tab-pane label="采购订单与到货" name="orders" lazy>
          <OrdersView embedded section="orders" />
        </el-tab-pane>
        <el-tab-pane label="动作账本" name="ledger" lazy>
          <OrdersView embedded section="ledger" />
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<script setup>
/**
 * 采购执行页：三个页签复用现有审批中心与采购订单/动作账本页面组件；
 * 支持路由 query.tab（approvals / orders / ledger）定位页签，切换时同步地址栏。
 */
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ApprovalsView from '@/views/approvals/index.vue'
import OrdersView from '@/views/orders/index.vue'

const TAB_NAMES = Object.freeze(['approvals', 'orders', 'ledger'])
const DEFAULT_TAB = 'approvals'

const route = useRoute()
const router = useRouter()

const activeTab = ref(resolveTab(route.query.tab))

/**
 * 清洗路由 query.tab：仅接受已知页签，其余回退默认审批中心。
 *
 * @param {unknown} raw 原始 query.tab。
 * @returns {string} 页签名称。
 */
function resolveTab(raw) {
  const value = Array.isArray(raw) ? raw[0] : raw
  const text = typeof value === 'string' ? value.trim() : ''
  return TAB_NAMES.includes(text) ? text : DEFAULT_TAB
}

/**
 * 切换页签后同步路由 query.tab，保留其余查询参数（如 poId）。
 *
 * @param {string} tab 新页签名称。
 * @returns {void}
 */
function handleTabChange(tab) {
  const next = resolveTab(tab)
  const query = { ...route.query, tab: next }
  router.replace({ path: '/purchase-execution', query })
}

watch(
  () => route.query.tab,
  (raw) => {
    const tab = resolveTab(raw)
    if (tab !== activeTab.value) activeTab.value = tab
  }
)
</script>

<style scoped>
.purchase-execution-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
  padding: 20px 24px;
  border-radius: 14px;
  background: linear-gradient(120deg, #0f2a5c 0%, #1f5bd8 60%, #3a8dff 100%);
  color: #ffffff;
  box-shadow: 0 10px 24px rgb(15 42 92 / 16%);
}
.page-header h1 {
  margin: 0 0 6px;
  font-size: 20px;
}
.page-header p {
  margin: 0;
  max-width: 820px;
  color: rgb(255 255 255 / 82%);
  font-size: 13px;
  line-height: 1.7;
}
.execution-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
</style>
