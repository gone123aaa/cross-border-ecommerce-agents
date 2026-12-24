<template>
  <el-card shadow="never" class="decision-detail">
    <template #header>
      <div class="detail-header">
        <span class="detail-title">{{ title }}</span>
        <StatusTag v-if="stopReason" kind="stopReason" :value="stopReason" />
      </div>
    </template>

    <el-empty v-if="items.length === 0" description="暂无决策结果" :image-size="72" />
    <div v-else class="detail-grid">
      <div
        v-for="item in items"
        :key="item.key"
        class="detail-item"
        :class="{ highlight: item.highlight }"
      >
        <span class="detail-label">{{ item.label }}</span>
        <el-tag
          v-if="item.tagType"
          :type="item.tagType"
          effect="light"
          disable-transitions
          class="detail-tag"
        >
          {{ item.value }}
        </el-tag>
        <strong v-else class="detail-value">{{ item.value }}</strong>
      </div>
    </div>
  </el-card>
</template>

<script setup>
/**
 * 补货决策明细：以网格展示 19 项决策指标（复用 buildDecisionItems 的格式化与标签映射），
 * 可选展示停止条件标签；无决策结果时显示空态。供演示决策、运行详情、草稿详情复用。
 */
import { computed } from 'vue'
import StatusTag from '@/components/StatusTag.vue'
import { buildDecisionItems } from '@/utils/supplyChain'

const props = defineProps({
  /** 决策对象（camelCase）；停止预览或缺失时为 null */
  decision: { type: Object, default: null },
  /** 停止原因枚举值；为空表示未停止 */
  stopReason: { type: String, default: '' },
  /** 卡片标题 */
  title: { type: String, default: '补货决策明细' }
})

const items = computed(() => buildDecisionItems(props.decision))
</script>

<style scoped>
.decision-detail {
  border-radius: 12px;
  border-color: #e6e8eb;
}
.detail-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-weight: 600;
}
.detail-title {
  font-size: 14px;
}
.detail-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 12px;
}
.detail-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border: 1px solid #eceff4;
  border-radius: 10px;
  background: #fafbfc;
  min-width: 0;
}
.detail-item.highlight {
  border-color: #b8d0ff;
  background: #f0f6ff;
  box-shadow: 0 4px 14px rgb(47 111 235 / 10%);
}
.detail-label {
  color: #697483;
  font-size: 12px;
}
.detail-value {
  color: #24292f;
  font-size: 15px;
  line-height: 1.4;
  overflow-wrap: anywhere;
}
.detail-item.highlight .detail-value {
  color: #1f5bd8;
  font-size: 18px;
}
.detail-tag {
  align-self: flex-start;
  margin: 0;
}
</style>
