<template>
  <div v-if="explanation" class="explanation">
    <h4>证据化解释</h4>
    <div class="explanation-mode">
      <el-tag :type="explanation.mode === 'llm' ? 'primary' : 'info'" size="small">
        {{ explanation.mode === 'llm' ? '模型生成' : '确定性解释' }}
      </el-tag>
      <el-tag v-if="explanation.guarded" type="warning" size="small">已拦截无证据表述</el-tag>
      <span v-if="explanation.message" class="explanation-fallback">
        {{ explanation.message }}
      </span>
      <span class="explanation-time">{{ explanation.generatedAt }}</span>
    </div>
    <el-alert
      v-if="explanation.guarded"
      type="warning"
      :closable="false"
      show-icon
      class="guard-alert"
      :title="`已替换 ${replacedClaims.length} 处缺少证据的因果/结论性表述`"
    >
      <div v-if="replacedClaims.length">命中表述：{{ replacedClaims.join('、') }}</div>
      <div v-if="evidenceRefs.length">证据定位：{{ evidenceRefs.join('、') }}</div>
    </el-alert>
    <p v-else-if="evidenceRefs.length" class="refs">证据定位：{{ evidenceRefs.join('、') }}</p>
    <p v-if="assumptionKeys.length" class="refs">
      关联待确认假设 {{ assumptionKeys.length }} 条（见下方假设清单）
    </p>
    <div class="explanation-text">{{ explanation.text }}</div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  explanation: { type: Object, default: null }
})

const replacedClaims = computed(() =>
  Array.isArray(props.explanation?.replacedClaims) ? props.explanation.replacedClaims : []
)
const evidenceRefs = computed(() =>
  Array.isArray(props.explanation?.evidenceRefs) ? props.explanation.evidenceRefs : []
)
const assumptionKeys = computed(() =>
  Array.isArray(props.explanation?.assumptionKeys) ? props.explanation.assumptionKeys : []
)
</script>

<style scoped>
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
.guard-alert {
  margin-bottom: 8px;
}
.refs {
  font-size: 12px;
  color: #7c879b;
  margin: 4px 0;
  word-break: break-all;
}
.explanation-text {
  font-size: 13px;
  line-height: 1.7;
  color: #1f2430;
  white-space: pre-wrap;
}
h4 {
  font-size: 14px;
  color: #1f2430;
  margin: 0 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px solid #ebeef5;
}
</style>
