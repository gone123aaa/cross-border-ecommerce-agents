<template>
  <div class="history-list">
    <el-table v-loading="loading" :data="items" border size="small">
      <el-table-column prop="id" label="ID" min-width="120" show-overflow-tooltip />
      <el-table-column prop="analysisTypeLabel" label="类型" min-width="100">
        <template #default="{ row }">
          <el-tag :type="tagType(row.analysisType)" size="small">{{ row.analysisTypeLabel }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="caliberVersion" label="口径（规则版本）" min-width="150">
        <template #default="{ row }">
          <el-tooltip :content="`规则标识：${row.caliberVersion || '—'}`" placement="top">
            <span>{{ row.caliberLabel || row.caliberVersion || '—' }}</span>
          </el-tooltip>
        </template>
      </el-table-column>
      <el-table-column prop="businessDate" label="业务日" min-width="110" />
      <el-table-column prop="asOfDate" label="观察日" min-width="110" />
      <el-table-column prop="versionNo" label="版本" min-width="60" align="center">
        <template #default="{ row }">
          v{{ row.versionNo }}
          <el-tag v-if="row.parentId" size="small" type="warning" style="margin-left: 4px">回刷</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="createdBy" label="创建人" min-width="80" />
      <el-table-column prop="createdAt" label="创建时间" min-width="150" />
      <el-table-column label="操作" min-width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="$emit('select', row.id)">查看</el-button>
          <el-button
            v-if="canDelete"
            link
            type="danger"
            size="small"
            @click="$emit('delete', row)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="total > pageSize" class="pagination">
      <el-pagination
        :current-page="page"
        :page-size="pageSize"
        :total="total"
        layout="prev, pager, next"
        @current-change="$emit('change-page', $event)"
      />
    </div>
    <div v-else-if="!items.length" class="empty">
      <el-empty description="暂无分析记录" />
    </div>
  </div>
</template>

<script setup>
import { ANALYSIS_KIND_TAG_TYPES } from '@/utils/profitRecon'

defineProps({
  items: { type: Array, required: true },
  total: { type: Number, default: 0 },
  page: { type: Number, default: 1 },
  pageSize: { type: Number, default: 20 },
  loading: { type: Boolean, default: false },
  canDelete: { type: Boolean, default: false }
})

defineEmits(['change-page', 'select', 'delete'])

function tagType(analysisType) {
  return ANALYSIS_KIND_TAG_TYPES[analysisType] || 'info'
}
</script>

<style scoped>
.history-list {
  margin-top: 16px;
}
.pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
.empty {
  padding: 40px 0;
}
</style>
