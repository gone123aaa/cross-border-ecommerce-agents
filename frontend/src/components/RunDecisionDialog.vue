<template>
  <el-dialog
    v-model="visible"
    title="运行补货决策"
    width="520px"
    :close-on-click-modal="!submitting"
    :close-on-press-escape="!submitting"
    :show-close="!submitting"
    destroy-on-close
  >
    <el-alert
      v-if="!allowed"
      title="当前角色无权运行补货决策"
      type="warning"
      show-icon
      :closable="false"
      class="dialog-alert"
    />

    <el-form :model="form" label-position="top" @submit.prevent="handleSubmit">
      <el-form-item label="商品 SKU" :error="errors.sku">
        <el-input v-model="form.sku" placeholder="请输入商品 SKU" clearable />
      </el-form-item>
      <el-form-item label="决策日期" :error="errors.asOf">
        <el-date-picker
          v-model="form.asOf"
          type="date"
          value-format="YYYY-MM-DD"
          format="YYYY-MM-DD"
          placeholder="选择决策日期"
          class="full-width"
        />
      </el-form-item>
      <el-form-item label="幂等键" :error="errors.idempotencyKey">
        <el-input v-model="form.idempotencyKey" placeholder="请输入幂等键" clearable />
      </el-form-item>
      <p class="form-tip">
        同一幂等键与相同参数会返回原运行结果；相同幂等键但参数不同会生成幂等冲突的停止记录。
      </p>
      <el-form-item label="自治档（可选）" :error="errors.autonomyLevel">
        <el-select
          v-model="form.autonomyLevel"
          clearable
          placeholder="不指定（按当前默认自治档）"
          class="full-width"
        >
          <el-option
            v-for="option in autonomyOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button :disabled="submitting" @click="visible = false">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="!allowed || submitting"
        @click="handleSubmit"
      >
        运行决策
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
/**
 * 运行补货决策对话框：校验表单后调用 POST /runs，成功后通过 created 事件回传运行详情。
 * 仅具备 run 权限的角色可提交；权限判定与表单校验复用纯函数，后端 403 兜底。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { createRun } from '@/api/supplyChain'
import { AUTONOMY_LEVEL_LABELS, canRunDecision, validateRunForm } from '@/utils/supplyChain'

const props = defineProps({
  /** 对话框显示状态（v-model） */
  modelValue: { type: Boolean, default: false },
  /** 当前用户角色，用于判断是否有 run 权限 */
  role: { type: String, default: '' },
  /** 打开时的默认值（如当前演示 SKU 与决策日期） */
  defaults: { type: Object, default: () => ({}) }
})

const emit = defineEmits(['update:modelValue', 'created'])

const form = reactive({
  sku: '',
  asOf: '',
  idempotencyKey: '',
  autonomyLevel: ''
})
const errors = ref({})
const submitting = ref(false)

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value)
})
const allowed = computed(() => canRunDecision(props.role))
const autonomyOptions = computed(() =>
  Object.entries(AUTONOMY_LEVEL_LABELS).map(([value, label]) => ({ value, label }))
)

/** 生成默认幂等键：时间戳 + 随机串，避免同一页面重复提交时误用同一键。 */
function createIdempotencyKey() {
  return `ui-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

// 每次打开重置表单：应用默认值并生成新的幂等键
watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    const defaults = props.defaults || {}
    form.sku = typeof defaults.sku === 'string' ? defaults.sku : ''
    form.asOf = typeof defaults.asOf === 'string' ? defaults.asOf : ''
    form.idempotencyKey = createIdempotencyKey()
    form.autonomyLevel = ''
    errors.value = {}
    submitting.value = false
  },
  { immediate: true }
)

/**
 * 校验表单并提交运行补货决策；成功后提示、回传运行详情并关闭对话框。
 * @returns {Promise<void>} 无返回值
 */
async function handleSubmit() {
  if (!allowed.value || submitting.value) return
  const result = validateRunForm(form)
  errors.value = result.errors
  if (!result.valid) return
  submitting.value = true
  try {
    const detail = await createRun(result.payload)
    ElMessage.success('补货决策运行完成')
    emit('created', detail)
    visible.value = false
  } catch (err) {
    ElMessage.error(err?.message || '运行补货决策失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.dialog-alert {
  margin-bottom: 16px;
}
.form-tip {
  margin: -6px 0 16px;
  color: #697483;
  font-size: 12px;
  line-height: 1.6;
}
.full-width {
  width: 100%;
}
</style>
