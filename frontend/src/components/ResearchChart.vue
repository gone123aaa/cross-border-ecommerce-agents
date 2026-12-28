<template>
  <div
    ref="chartEl"
    class="research-chart"
    :style="{ height }"
    role="img"
    :aria-label="label"
  ></div>
</template>

<script setup>
/**
 * 选品调研图表容器：接收纯函数生成的 ECharts option，
 * 负责实例初始化、option 更新、窗口尺寸变化重绘与卸载销毁。
 * 只注册折线/条形/饼图/雷达图与所需组件，避免打包整包 ECharts。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart, RadarChart } from 'echarts/charts'
import {
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  RadarComponent,
  TooltipComponent
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  LineChart,
  BarChart,
  PieChart,
  RadarChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  RadarComponent,
  MarkLineComponent,
  CanvasRenderer
])

const props = defineProps({
  /** ECharts option 对象（由 utils/productResearch.js 的纯函数生成）。 */
  option: {
    type: Object,
    required: true
  },
  /** 容器高度，如 '300px'。 */
  height: {
    type: String,
    default: '280px'
  },
  /** 图表无障碍描述。 */
  label: {
    type: String,
    default: '图表'
  }
})

const chartEl = ref(null)
let chartInstance = null

/**
 * 按当前 option 初始化或更新 ECharts 实例。
 *
 * @returns {void}
 */
function renderChart() {
  if (!chartEl.value) return
  if (!chartInstance) {
    chartInstance = echarts.init(chartEl.value)
  }
  chartInstance.setOption(props.option, true)
  chartInstance.resize()
}

/**
 * 执行图表重绘。
 *
 * @returns {void}
 */
function handleResize() {
  if (chartInstance) chartInstance.resize()
}

watch(
  () => props.option,
  async () => {
    await nextTick()
    renderChart()
  },
  { deep: true }
)

onMounted(async () => {
  window.addEventListener('resize', handleResize)
  await nextTick()
  renderChart()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
})
</script>

<style scoped>
.research-chart {
  width: 100%;
  min-height: 180px;
}
</style>
