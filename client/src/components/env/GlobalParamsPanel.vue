<template>
  <div class="env-editor global-params-panel">
    <header class="env-editor-heading">
      <span class="env-heading-icon"><el-icon><SetUp /></el-icon></span>
      <div class="env-heading-copy">
        <div class="env-heading-title-row">
          <h3 class="env-heading-title">全局参数</h3>
          <EnvironmentHelpTooltip label="全局参数说明" content="为当前项目配置公共 Header，所有环境可用；请求中已有的同名 Header 优先。参数值支持变量引用，例如 Bearer {{token}}。" />
        </div>
      </div>
    </header>

    <section class="env-config-section" aria-label="公共请求头">
      <div class="env-section-toolbar">
        <div class="env-section-title">公共请求头 <span class="env-count">{{ rowCount }}</span></div>
        <div class="env-section-actions">
          <el-input v-model="search" class="env-section-search" :prefix-icon="Search" placeholder="搜索参数名称或说明" aria-label="搜索参数名称或说明" clearable />
        </div>
      </div>

      <div v-if="loadError" class="env-load-error" role="alert">
        <span>加载失败，请重试。</span>
        <el-button text type="primary" :loading="isLoading" @click="loadRows">重新加载</el-button>
      </div>
      <el-table v-if="!loadError" :data="filteredRows" class="env-data-table" v-loading="isLoading" row-key="_key">
        <el-table-column label="参数名" min-width="200">
          <template #default="{ row }">
            <div class="env-key-cell">
              <span v-if="!isBlankRow(row)" class="env-row-status" :class="{ 'is-dirty': isRowDirty(row) }" :title="isRowDirty(row) ? '有未保存的修改' : '已保存'"></span>
              <el-input v-model="row.name" @input="ensureTrailingEmptyRow(row)" @blur="ensureTrailingEmptyRow()" class="env-cell-input env-code-input" placeholder="添加参数" aria-label="参数名" :disabled="editorDisabled || row._deleting" spellcheck="false" />
            </div>
          </template>
        </el-table-column>
        <el-table-column label="参数值" min-width="220">
          <template #default="{ row }">
            <el-input v-model="row.value" @input="ensureTrailingEmptyRow(row)" @blur="ensureTrailingEmptyRow()" class="env-cell-input env-code-input" placeholder="输入参数值" aria-label="参数值" type="text" :disabled="editorDisabled || row._deleting" autocomplete="off" spellcheck="false" />
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="170">
          <template #default="{ row }">
            <el-input v-model="row.description" @input="ensureTrailingEmptyRow(row)" @blur="ensureTrailingEmptyRow()" class="env-cell-input" placeholder="添加说明（可选）" aria-label="参数说明" :disabled="editorDisabled || row._deleting" spellcheck="false" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="64" align="right">
          <template #default="{ row }">
            <div v-if="!isBlankRow(row)" class="env-row-actions">
              <EnvironmentRowDelete label="删除参数" :disabled="editorDisabled" @confirm="deleteRow(row)" />
            </div>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { SetUp, Search } from '@element-plus/icons-vue'
import {
  getGlobalParams,
  createGlobalParam,
  updateGlobalParam,
  deleteGlobalParam
} from '../../api/envVariable'
import EnvironmentRowDelete from './EnvironmentRowDelete.vue'
import EnvironmentHelpTooltip from './EnvironmentHelpTooltip.vue'
import { useEnvironmentRows } from '../../composables/useEnvironmentRows'

const props = defineProps({
  projectId: { type: [Number, String], required: true },
  disabled: { type: Boolean, default: false }
})

const search = ref('')
const {
  rows: params, loading: isLoading, loadError, isSaving, pendingCount, isDirty,
  loadRows, deleteRow, saveAll, validateAll: validateRows, isRowDirty, isBlankRow, rowCount, ensureTrailingEmptyRow
} = useEnvironmentRows({
  trailingBlank: true,
  load: () => getGlobalParams(props.projectId),
  create: payload => createGlobalParam(props.projectId, payload),
  update: (id, payload) => updateGlobalParam(props.projectId, id, payload),
  remove: id => deleteGlobalParam(props.projectId, id),
  fields: ['name', 'value', 'description'],
  defaults: () => ({ name: '', value: '', description: '' }),
  validate: payload => payload.name ? '' : '参数名不能为空'
})

const editorDisabled = computed(() => props.disabled || isSaving.value)

function validateAll() {
  const valid = validateRows()
  if (!valid) search.value = ''
  return valid
}

const filteredRows = computed(() => {
  const keyword = search.value.trim().toLocaleLowerCase()
  return params.value.filter(row => isBlankRow(row) || row._isNew || `${row.name} ${row.description || ''}`.toLocaleLowerCase().includes(keyword))
})

loadRows()
defineExpose({ saveAll, validateAll, isDirty, pendingCount, isSaving, isLoading })
</script>
