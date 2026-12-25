<template>
  <div v-if="boundary" class="model-boundary">
    <el-alert type="info" :closable="false" show-icon :title="statement" />
    <div class="boundary-tags">
      <el-tag v-for="item in flags" :key="item.key" type="info" size="small">
        {{ item.label }}：{{ item.value }}
      </el-tag>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { buildModelBoundaryItems } from '@/utils/profitRecon'

const props = defineProps({
  boundary: { type: Object, default: null }
})

const items = computed(() => buildModelBoundaryItems(props.boundary || {}))
const flags = computed(() => items.value.filter((item) => item.key !== 'statement'))
const statement = computed(
  () => items.value.find((item) => item.key === 'statement')?.value || ''
)
</script>

<style scoped>
.model-boundary {
  margin-top: 18px;
}
.boundary-tags {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 8px;
}
</style>
