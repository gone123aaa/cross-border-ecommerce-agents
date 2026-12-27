<template>
  <div class="orders-page">
    <!-- 页面标题与刷新操作（嵌入采购执行页签时隐藏） -->
    <section v-if="!embedded" class="page-header">
      <div>
        <h1>采购订单与审计</h1>
        <p>
          查看采购订单、ERP 阶段回执与到货跟踪；按动作类型、风险、结果、对象与日期区间过滤动作账本，
          并通过聚合看板掌握当前条件下的结果与风险分布。本页接口均为只读。
        </p>
      </div>
      <div class="header-actions">
        <el-button :loading="orderLoading" @click="refreshOrders">刷新订单</el-button>
        <el-button :loading="ledgerLoading" @click="refreshLedger">刷新账本</el-button>
      </div>
    </section>

    <!-- 采购订单区块 -->
    <section v-if="section !== 'ledger'" class="section-block">
      <h2 class="section-title">采购订单</h2>

      <!-- SKU 过滤 -->
      <el-card shadow="never" class="filter-card">
        <el-form :inline="true" class="filter-form" @submit.prevent="handleOrderSearch">
          <el-form-item label="商品 SKU">
            <el-input
              v-model="orderFilters.sku"
              placeholder="输入商品 SKU"
              clearable
              class="sku-input"
              aria-label="商品 SKU 过滤"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" native-type="submit" :loading="orderLoading">查询</el-button>
            <el-button :disabled="orderLoading" @click="handleOrderReset">重置</el-button>
            <el-button v-if="embedded" :loading="orderLoading" @click="refreshOrders">
              刷新
            </el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <!-- 采购订单列表 -->
      <el-card shadow="never" class="table-card">
        <template #header>
          <div class="card-header">
            <strong>采购订单列表</strong>
            <span class="muted">共 {{ orderTotal }} 条</span>
          </div>
        </template>
        <div v-if="orderError" class="inline-error" role="alert">
          <span>采购订单列表加载失败：{{ orderError }}</span>
          <el-button size="small" :loading="orderLoading" @click="retryOrders">重新加载</el-button>
        </div>
        <template v-else>
          <el-table
            v-if="orderRows.length"
            v-loading="orderLoading"
            :data="orderRows"
            row-key="poId"
            stripe
            class="order-table"
          >
            <el-table-column prop="poId" label="采购单 ID" min-width="180" show-overflow-tooltip />
            <el-table-column prop="sku" label="商品 SKU" min-width="110" />
            <el-table-column prop="supplierId" label="供应商" min-width="90" />
            <el-table-column prop="quantity" label="数量" min-width="80" align="right" />
            <el-table-column prop="unitCost" label="单价" min-width="100" align="right" />
            <el-table-column prop="cargoValue" label="货值" min-width="110" align="right" />
            <el-table-column label="审批路由" min-width="110">
              <template #default="{ row }">
                <StatusTag kind="approvalRoute" :value="row.approvalRoute" fallback="—" size="small" />
              </template>
            </el-table-column>
            <el-table-column label="状态" min-width="100">
              <template #default="{ row }">
                <StatusTag
                  kind="purchaseOrderStatus"
                  :value="row.status"
                  fallback="—"
                  size="small"
                />
              </template>
            </el-table-column>
            <el-table-column prop="poNo" label="ERP 单号" min-width="130" show-overflow-tooltip />
            <el-table-column label="到货状态" min-width="100">
              <template #default="{ row }">
                <StatusTag kind="arrivalStatus" :value="row.arrivalStatus" fallback="—" size="small" />
              </template>
            </el-table-column>
            <el-table-column prop="eta" label="预计到货" min-width="110" />
            <el-table-column prop="createdAt" label="创建时间" min-width="170" />
            <el-table-column label="操作" min-width="100" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openDetail(row.poId)">查看详情</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-else-if="orderLoading" class="loading-placeholder" aria-hidden="true"></div>
          <el-empty v-else description="暂无采购订单" :image-size="72" />

          <div v-if="orderTotal > 0" class="pagination-bar">
            <el-pagination
              :current-page="orderPagination.page"
              :page-size="orderPagination.pageSize"
              :page-sizes="PAGE_SIZE_OPTIONS"
              :total="orderTotal"
              background
              layout="total, sizes, prev, pager, next, jumper"
              @current-change="handleOrderPageChange"
              @size-change="handleOrderSizeChange"
            />
          </div>
        </template>
      </el-card>
    </section>

    <!-- 动作账本与审计看板区块 -->
    <section v-if="section !== 'orders'" class="section-block">
      <h2 class="section-title">动作账本与审计看板</h2>

      <!-- 账本过滤 -->
      <el-card shadow="never" class="filter-card">
        <template #header>
          <div class="card-header">
            <strong>账本过滤</strong>
            <span class="muted">日期区间为闭区间，格式 YYYY-MM-DD（北京时间）</span>
          </div>
        </template>
        <div v-if="ledgerFilterMessage" class="inline-error filter-error" role="alert">
          <span>{{ ledgerFilterMessage }}</span>
        </div>
        <el-form :inline="true" class="filter-form" @submit.prevent="handleLedgerSearch">
          <el-form-item label="动作类型">
            <el-select
              v-model="ledgerFilters.actionType"
              placeholder="全部动作"
              class="status-select"
              aria-label="动作类型过滤"
            >
              <el-option
                v-for="option in ACTION_TYPE_OPTIONS"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="风险等级">
            <el-select
              v-model="ledgerFilters.risk"
              placeholder="全部风险"
              class="status-select"
              aria-label="风险等级过滤"
            >
              <el-option
                v-for="option in RISK_LEVEL_OPTIONS"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="结果">
            <el-select
              v-model="ledgerFilters.result"
              placeholder="全部结果"
              class="status-select"
              aria-label="账本结果过滤"
            >
              <el-option
                v-for="option in LEDGER_RESULT_OPTIONS"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="对象">
            <el-input
              v-model="ledgerFilters.object"
              placeholder="对象类型或 ID"
              clearable
              class="object-input"
              aria-label="账本对象过滤"
            />
          </el-form-item>
          <el-form-item label="开始日期">
            <el-date-picker
              v-model="ledgerFilters.from"
              type="date"
              value-format="YYYY-MM-DD"
              format="YYYY-MM-DD"
              placeholder="开始日期"
              clearable
              class="date-input"
              aria-label="账本开始日期"
            />
          </el-form-item>
          <el-form-item label="结束日期">
            <el-date-picker
              v-model="ledgerFilters.to"
              type="date"
              value-format="YYYY-MM-DD"
              format="YYYY-MM-DD"
              placeholder="结束日期"
              clearable
              class="date-input"
              aria-label="账本结束日期"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" native-type="submit" :loading="ledgerLoading">查询</el-button>
            <el-button :disabled="ledgerLoading" @click="handleLedgerReset">重置</el-button>
            <el-button v-if="embedded" :loading="ledgerLoading" @click="refreshLedger">
              刷新
            </el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <!-- 聚合审计看板 -->
      <el-card v-if="ledgerData" shadow="never" class="aggregate-card">
        <template #header>
          <div class="card-header">
            <strong>审计看板（当前过滤条件）</strong>
            <span class="muted">聚合计数随过滤条件同步更新</span>
          </div>
        </template>
        <div class="aggregate-board">
          <div class="aggregate-total">
            <span class="aggregate-total-label">记录总数</span>
            <strong class="aggregate-total-value">{{ ledgerAggregate.total }}</strong>
          </div>
          <div class="aggregate-group">
            <span class="aggregate-group-label">按结果分布</span>
            <div class="aggregate-tags">
              <span v-for="item in ledgerAggregate.byResult" :key="item.key" class="aggregate-tag">
                <StatusTag
                  kind="ledgerResult"
                  :value="item.key"
                  :fallback="item.label"
                  size="small"
                />
                <strong>{{ item.value }}</strong>
              </span>
            </div>
          </div>
          <div class="aggregate-group">
            <span class="aggregate-group-label">按风险分布</span>
            <div class="aggregate-tags">
              <span v-for="item in ledgerAggregate.byRisk" :key="item.key" class="aggregate-tag">
                <StatusTag
                  kind="riskLevel"
                  :value="item.key"
                  :fallback="item.label"
                  size="small"
                />
                <strong>{{ item.value }}</strong>
              </span>
            </div>
          </div>
        </div>
      </el-card>

      <!-- 账本记录列表 -->
      <el-card shadow="never" class="table-card">
        <template #header>
          <div class="card-header">
            <strong>动作账本记录</strong>
            <span class="muted">共 {{ ledgerTotal }} 条</span>
          </div>
        </template>
        <div v-if="ledgerError" class="inline-error" role="alert">
          <span>动作账本加载失败：{{ ledgerError }}</span>
          <el-button size="small" :loading="ledgerLoading" @click="retryLedger">重新加载</el-button>
        </div>
        <template v-else>
          <el-table
            v-if="ledgerRows.length"
            v-loading="ledgerLoading"
            :data="ledgerRows"
            row-key="recordId"
            stripe
            class="ledger-table"
          >
            <el-table-column prop="recordId" label="记录 ID" min-width="180" show-overflow-tooltip />
            <el-table-column label="动作类型" min-width="120">
              <template #default="{ row }">
                <StatusTag kind="actionType" :value="row.actionType" fallback="—" size="small" />
              </template>
            </el-table-column>
            <el-table-column prop="objectType" label="对象类型" min-width="120" />
            <el-table-column prop="objectId" label="对象 ID" min-width="160" show-overflow-tooltip />
            <el-table-column label="结果" min-width="100">
              <template #default="{ row }">
                <StatusTag kind="ledgerResult" :value="row.result" fallback="—" size="small" />
              </template>
            </el-table-column>
            <el-table-column label="风险等级" min-width="90">
              <template #default="{ row }">
                <StatusTag kind="riskLevel" :value="row.riskLevel" fallback="—" size="small" />
              </template>
            </el-table-column>
            <el-table-column prop="approvalId" label="审批单 ID" min-width="160" show-overflow-tooltip />
            <el-table-column prop="policyVersion" label="策略版本" min-width="90" />
            <el-table-column prop="detail" label="详情" min-width="220" show-overflow-tooltip />
            <el-table-column prop="createdAt" label="创建时间" min-width="170" />
          </el-table>
          <div v-else-if="ledgerLoading" class="loading-placeholder" aria-hidden="true"></div>
          <el-empty v-else description="暂无动作账本记录" :image-size="72" />

          <div v-if="ledgerTotal > 0" class="pagination-bar">
            <el-pagination
              :current-page="ledgerPagination.page"
              :page-size="ledgerPagination.pageSize"
              :page-sizes="PAGE_SIZE_OPTIONS"
              :total="ledgerTotal"
              background
              layout="total, sizes, prev, pager, next, jumper"
              @current-change="handleLedgerPageChange"
              @size-change="handleLedgerSizeChange"
            />
          </div>
        </template>
      </el-card>
    </section>

    <!-- 采购订单详情抽屉：订单摘要、ERP 阶段回执与到货跟踪 -->
    <el-drawer
      v-model="drawerVisible"
      title="采购订单详情"
      size="720px"
      destroy-on-close
      @closed="handleDrawerClosed"
    >
      <div v-loading="detailLoading" class="drawer-body">
        <div v-if="detailError" class="inline-error" role="alert">
          <span>采购订单详情加载失败：{{ detailError }}</span>
          <el-button size="small" @click="reloadDetail">重新加载</el-button>
        </div>

        <template v-else-if="detail">
          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>订单信息</strong>
            </template>
            <div class="meta-grid">
              <div v-for="item in summaryItems" :key="item.key" class="meta-item">
                <span class="meta-label">{{ item.label }}</span>
                <el-tag
                  v-if="item.tagType"
                  :type="item.tagType"
                  effect="light"
                  disable-transitions
                >
                  {{ item.value }}
                </el-tag>
                <strong v-else class="meta-value">{{ item.value }}</strong>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>ERP 阶段回执</strong>
            </template>
            <el-table
              v-if="receiptRows.length"
              :data="receiptRows"
              row-key="stage"
              stripe
              size="small"
              class="receipt-table"
            >
              <el-table-column prop="stageLabel" label="阶段" min-width="110" />
              <el-table-column prop="poNo" label="ERP 采购单号" min-width="130" show-overflow-tooltip />
              <el-table-column prop="status" label="回执状态" min-width="100" show-overflow-tooltip />
              <el-table-column prop="message" label="回执信息" min-width="170" show-overflow-tooltip />
            </el-table>
            <el-empty v-else description="暂无 ERP 回执" :image-size="64" />
          </el-card>

          <el-card shadow="never" class="detail-card">
            <template #header>
              <strong>到货跟踪</strong>
            </template>
            <div class="meta-grid arrival-grid">
              <div v-for="item in arrivalItems" :key="item.key" class="meta-item">
                <span class="meta-label">{{ item.label }}</span>
                <el-tag
                  v-if="item.tagType"
                  :type="item.tagType"
                  effect="light"
                  disable-transitions
                >
                  {{ item.value }}
                </el-tag>
                <strong v-else class="meta-value">{{ item.value }}</strong>
              </div>
            </div>
          </el-card>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
/**
 * 采购订单与动作账本/审计看板页：上半区按 SKU 过滤分页展示采购订单，
 * 详情抽屉展示订单摘要、ERP 阶段回执与到货跟踪，并支持路由 query.poId 自动定位打开；
 * 下半区按动作类型/风险/结果/对象/日期区间过滤动作账本，展示审计聚合计数与分页记录。
 * 全部接口只读，无写操作。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  fetchLedger,
  fetchPurchaseOrderDetail,
  fetchPurchaseOrders
} from '@/api/supplyChain'
import StatusTag from '@/components/StatusTag.vue'
import {
  ACTION_TYPE_OPTIONS,
  LEDGER_RESULT_OPTIONS,
  RISK_LEVEL_OPTIONS,
  buildErpReceiptRows,
  buildLedgerAggregate,
  buildLedgerList,
  buildPurchaseOrderList,
  buildPurchaseOrderQuery,
  buildPurchaseOrderSummaryItems,
  validateLedgerFilters
} from '@/utils/orders'
import {
  DEFAULT_PAGE_SIZE,
  PAGE_SIZE_OPTIONS,
  buildLedgerQuery
} from '@/utils/supplyChain'

const route = useRoute()
const router = useRouter()

defineProps({
  /** 是否嵌入采购执行页签（隐藏页面头） */
  embedded: { type: Boolean, default: false },
  /** 显示区块：all 全部 / orders 仅订单与到货 / ledger 仅动作账本 */
  section: { type: String, default: 'all' }
})

// 采购订单列表过滤与分页状态
const orderFilters = reactive({ sku: '' })
const orderPagination = reactive({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
const orderData = ref(null)
const orderLoading = ref(false)
const orderError = ref('')
// 记录最近一次采购订单查询参数，供错误内联重试复用
let lastOrderQuery = buildPurchaseOrderQuery({ sku: '', page: 1, pageSize: DEFAULT_PAGE_SIZE })
// 订单列表请求序号，避免慢请求覆盖新结果
let orderSeq = 0

const orderResult = computed(() => buildPurchaseOrderList(orderData.value))
const orderRows = computed(() => orderResult.value.rows)
const orderTotal = computed(() => orderResult.value.total)

// 动作账本过滤与分页状态
const ledgerFilters = reactive({
  actionType: '',
  risk: '',
  result: '',
  object: '',
  from: '',
  to: ''
})
const ledgerPagination = reactive({ page: 1, pageSize: DEFAULT_PAGE_SIZE })
const ledgerData = ref(null)
const ledgerLoading = ref(false)
const ledgerError = ref('')
const ledgerFilterMessage = ref('')
// 记录最近一次账本查询参数，供错误内联重试复用
let lastLedgerQuery = buildLedgerQuery({
  actionType: '',
  risk: '',
  result: '',
  object: '',
  from: '',
  to: '',
  page: 1,
  pageSize: DEFAULT_PAGE_SIZE
})
// 账本请求序号，避免慢请求覆盖新结果
let ledgerSeq = 0

const ledgerResult = computed(() => buildLedgerList(ledgerData.value))
const ledgerRows = computed(() => ledgerResult.value.rows)
const ledgerTotal = computed(() => ledgerResult.value.total)
const ledgerAggregate = computed(() => buildLedgerAggregate(ledgerData.value?.aggregate))

// 采购订单详情抽屉状态
const drawerVisible = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
// 当前打开的采购订单 ID，用于重试与丢弃过期响应
let activePoId = ''

const summaryItems = computed(() => buildPurchaseOrderSummaryItems(detail.value))
// 到货跟踪卡片复用订单摘要中的 ERP 单号、预计到货日期与到货状态
const ARRIVAL_TRACKING_KEYS = ['poNo', 'eta', 'arrivalStatus']
const arrivalItems = computed(() =>
  summaryItems.value.filter((item) => ARRIVAL_TRACKING_KEYS.includes(item.key))
)
const receiptRows = computed(() => buildErpReceiptRows(detail.value?.erpReceipts))

/**
 * 加载采购订单列表；失败时清空旧列表并记录错误，由页内内联错误区展示与重试。
 *
 * @param {{ sku?: string, page?: number, pageSize?: number }} [rawQuery] 过滤与分页条件。
 * @returns {Promise<void>}
 */
async function loadOrderList(rawQuery) {
  const query =
    rawQuery || {
      sku: orderFilters.sku,
      page: orderPagination.page,
      pageSize: orderPagination.pageSize
    }
  const built = buildPurchaseOrderQuery(query)
  lastOrderQuery = built
  const seq = ++orderSeq
  orderLoading.value = true
  orderError.value = ''
  try {
    const data = await fetchPurchaseOrders(built, { silent: true })
    if (seq !== orderSeq) return
    orderData.value = data
  } catch (err) {
    if (seq !== orderSeq) return
    orderData.value = null
    orderError.value = err?.message || '加载采购订单列表失败'
  } finally {
    if (seq === orderSeq) orderLoading.value = false
  }
}

/**
 * 按当前 SKU 过滤条件回到第 1 页查询采购订单。
 *
 * @returns {Promise<void>}
 */
function handleOrderSearch() {
  orderPagination.page = 1
  return loadOrderList({
    sku: orderFilters.sku,
    page: 1,
    pageSize: orderPagination.pageSize
  })
}

/**
 * 重置采购订单过滤条件并回到第 1 页。
 *
 * @returns {Promise<void>}
 */
function handleOrderReset() {
  orderFilters.sku = ''
  orderPagination.page = 1
  return loadOrderList({ sku: '', page: 1, pageSize: orderPagination.pageSize })
}

/**
 * 刷新当前页采购订单列表（保留过滤与分页）。
 *
 * @returns {Promise<void>}
 */
function refreshOrders() {
  return loadOrderList()
}

/**
 * 按最近一次查询条件重试加载采购订单列表。
 *
 * @returns {Promise<void>}
 */
function retryOrders() {
  return loadOrderList(lastOrderQuery)
}

/**
 * 采购订单页码变化后加载对应页。
 *
 * @param {number} page 新页码。
 * @returns {Promise<void>}
 */
function handleOrderPageChange(page) {
  orderPagination.page = page
  return loadOrderList({
    sku: orderFilters.sku,
    page,
    pageSize: orderPagination.pageSize
  })
}

/**
 * 采购订单每页条数变化后回到第 1 页加载。
 *
 * @param {number} size 新每页条数。
 * @returns {Promise<void>}
 */
function handleOrderSizeChange(size) {
  orderPagination.pageSize = size
  orderPagination.page = 1
  return loadOrderList({ sku: orderFilters.sku, page: 1, pageSize: size })
}

/**
 * 加载动作账本；先校验日期过滤区间，失败时清空旧账本并记录错误，
 * 由页内内联错误区展示与重试。
 *
 * @param {Record<string, unknown>} [rawQuery] 过滤与分页条件。
 * @returns {Promise<void>}
 */
async function loadLedgerList(rawQuery) {
  const query = rawQuery || { ...ledgerFilters, page: ledgerPagination.page, pageSize: ledgerPagination.pageSize }
  const check = validateLedgerFilters(query)
  if (!check.valid) {
    ledgerFilterMessage.value =
      check.errors.range || check.errors.from || check.errors.to || '账本过滤条件不合法'
    return
  }
  ledgerFilterMessage.value = ''
  const built = buildLedgerQuery(query)
  lastLedgerQuery = built
  const seq = ++ledgerSeq
  ledgerLoading.value = true
  ledgerError.value = ''
  try {
    const data = await fetchLedger(built, { silent: true })
    if (seq !== ledgerSeq) return
    ledgerData.value = data
  } catch (err) {
    if (seq !== ledgerSeq) return
    ledgerData.value = null
    ledgerError.value = err?.message || '加载动作账本失败'
  } finally {
    if (seq === ledgerSeq) ledgerLoading.value = false
  }
}

/**
 * 按当前过滤条件回到第 1 页查询动作账本。
 *
 * @returns {Promise<void>}
 */
function handleLedgerSearch() {
  ledgerPagination.page = 1
  return loadLedgerList({
    ...ledgerFilters,
    page: 1,
    pageSize: ledgerPagination.pageSize
  })
}

/**
 * 重置动作账本过滤条件并回到第 1 页。
 *
 * @returns {Promise<void>}
 */
function handleLedgerReset() {
  ledgerFilters.actionType = ''
  ledgerFilters.risk = ''
  ledgerFilters.result = ''
  ledgerFilters.object = ''
  ledgerFilters.from = ''
  ledgerFilters.to = ''
  ledgerFilterMessage.value = ''
  ledgerPagination.page = 1
  return loadLedgerList({
    actionType: '',
    risk: '',
    result: '',
    object: '',
    from: '',
    to: '',
    page: 1,
    pageSize: ledgerPagination.pageSize
  })
}

/**
 * 刷新当前页动作账本（保留过滤与分页）。
 *
 * @returns {Promise<void>}
 */
function refreshLedger() {
  return loadLedgerList()
}

/**
 * 按最近一次查询条件重试加载动作账本。
 *
 * @returns {Promise<void>}
 */
function retryLedger() {
  return loadLedgerList(lastLedgerQuery)
}

/**
 * 动作账本页码变化后加载对应页。
 *
 * @param {number} page 新页码。
 * @returns {Promise<void>}
 */
function handleLedgerPageChange(page) {
  ledgerPagination.page = page
  return loadLedgerList({
    ...ledgerFilters,
    page,
    pageSize: ledgerPagination.pageSize
  })
}

/**
 * 动作账本每页条数变化后回到第 1 页加载。
 *
 * @param {number} size 新每页条数。
 * @returns {Promise<void>}
 */
function handleLedgerSizeChange(size) {
  ledgerPagination.pageSize = size
  ledgerPagination.page = 1
  return loadLedgerList({
    ...ledgerFilters,
    page: 1,
    pageSize: size
  })
}

/**
 * 加载指定采购订单详情；失败时清空详情并记录错误，由抽屉内联错误区展示与重试。
 *
 * @param {string} poId 采购订单 ID。
 * @returns {Promise<void>}
 */
async function loadDetail(poId) {
  activePoId = poId
  detailLoading.value = true
  detailError.value = ''
  try {
    const data = await fetchPurchaseOrderDetail(poId, { silent: true })
    if (activePoId !== poId) return
    detail.value = data
  } catch (err) {
    if (activePoId !== poId) return
    detail.value = null
    detailError.value = err?.message || '加载采购订单详情失败'
  } finally {
    if (activePoId === poId) detailLoading.value = false
  }
}

/**
 * 打开详情抽屉并加载采购订单详情。
 *
 * @param {unknown} rawPoId 采购订单 ID。
 */
function openDetail(rawPoId) {
  const poId = typeof rawPoId === 'string' ? rawPoId.trim() : ''
  if (!poId || poId === '—') return
  detail.value = null
  detailError.value = ''
  drawerVisible.value = true
  loadDetail(poId)
}

/**
 * 重试加载当前抽屉对应的采购订单详情。
 */
function reloadDetail() {
  if (activePoId) loadDetail(activePoId)
}

/**
 * 抽屉关闭动画结束后清理详情状态；若地址栏仍带 poId 查询参数则移除，
 * 避免关闭后刷新或切换时反复自动打开。
 */
function handleDrawerClosed() {
  activePoId = ''
  detail.value = null
  detailError.value = ''
  detailLoading.value = false
  if (route.query.poId !== undefined) {
    const nextQuery = { ...route.query }
    delete nextQuery.poId
    router.replace({ path: route.path, query: nextQuery })
  }
}

/**
 * 提取路由 query.poId 的字符串值（数组取首项），空值返回空字符串。
 *
 * @param {unknown} raw query.poId 原始值。
 * @returns {string} 采购订单 ID 或空字符串。
 */
function resolveQueryPoId(raw) {
  const value = Array.isArray(raw) ? raw[0] : raw
  return typeof value === 'string' ? value.trim() : ''
}

// 支持由草稿页生成采购单后跳转 /orders?poId=xxx 自动定位并打开详情
watch(
  () => route.query.poId,
  (raw) => {
    const poId = resolveQueryPoId(raw)
    if (poId) openDetail(poId)
  },
  { immediate: true }
)

onMounted(() => {
  loadOrderList()
  loadLedgerList()
})
</script>

<style scoped>
.orders-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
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
  max-width: 760px;
  color: rgb(255 255 255 / 82%);
  font-size: 13px;
  line-height: 1.7;
}
.header-actions {
  display: flex;
  flex-shrink: 0;
  gap: 8px;
}
.header-actions .el-button {
  color: #1f5bd8;
  margin-left: 0;
}
.section-block {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.section-title {
  margin: 0;
  color: #1f2d3d;
  font-size: 16px;
}
.filter-card,
.table-card,
.aggregate-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.filter-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 0;
}
.filter-form :deep(.el-form-item) {
  margin-bottom: 0;
  margin-right: 16px;
}
.status-select {
  width: 180px;
}
.sku-input {
  width: 200px;
}
.object-input {
  width: 240px;
}
.date-input {
  width: 160px;
}
.filter-error {
  margin-bottom: 12px;
}
.aggregate-board {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 16px 28px;
}
.aggregate-total {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 120px;
  padding: 12px 16px;
  border: 1px solid #dbe7ff;
  border-radius: 10px;
  background: #f4f8ff;
}
.aggregate-total-label {
  color: #697483;
  font-size: 12px;
}
.aggregate-total-value {
  color: #1f5bd8;
  font-size: 26px;
  line-height: 1.2;
}
.aggregate-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.aggregate-group-label {
  color: #697483;
  font-size: 12px;
}
.aggregate-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
}
.aggregate-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border: 1px solid #fbc4c4;
  border-radius: 10px;
  background: #fef0f0;
  color: #c45656;
  font-size: 13px;
}
.muted {
  color: #97a1af;
  font-size: 12px;
}
.loading-placeholder {
  min-height: 180px;
}
.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 160px;
}
.detail-card {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 14px 20px;
}
.meta-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.meta-item .el-tag {
  align-self: flex-start;
}
.meta-label {
  color: #697483;
  font-size: 12px;
}
.meta-value {
  color: #1f2d3d;
  font-size: 13px;
  font-weight: 600;
  word-break: break-all;
}
@media (max-width: 760px) {
  .page-header {
    flex-direction: column;
  }
  .header-actions {
    flex-wrap: wrap;
  }
  .status-select,
  .sku-input,
  .object-input,
  .date-input {
    width: 100%;
  }
}
</style>
