<template>
  <el-tag :type="tag.tagType" :size="size" effect="light" disable-transitions>
    {{ tag.label }}
  </el-tag>
</template>

<script setup>
/**
 * 枚举状态标签：根据标签组与枚举值统一渲染中文名和 Element Plus 标签色。
 * 中文名与标签色集中在 utils/supplyChain.js 的 STATUS_TAG_REGISTRY 中维护。
 */
import { computed } from 'vue'
import { resolveStatusTag } from '@/utils/supplyChain'

const props = defineProps({
  /** 标签组键：stopReason / approvalRoute / riskLevel / draftStatus / approvalStatus 等 */
  kind: { type: String, required: true },
  /** 后端返回的枚举值 */
  value: { type: [String, Number], default: '' },
  /** 未知或空值时的兜底文案 */
  fallback: { type: String, default: '未知' },
  /** 标签尺寸 */
  size: { type: String, default: 'default' }
})

const tag = computed(() => resolveStatusTag(props.kind, props.value, props.fallback))
</script>
