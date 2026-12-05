<template>
  <div class="env-editor global-variables-panel">
    <header class="env-editor-heading">
      <span class="env-heading-icon"><el-icon><Collection /></el-icon></span>
      <div class="env-heading-copy">
        <div class="env-heading-title-row">
          <h3 class="env-heading-title">全局变量</h3>
          <EnvironmentHelpTooltip label="全局变量说明" content="在当前项目的所有环境中使用。通过 {{变量名}} 在请求中引用；存在同名环境变量时，以环境变量为准。" />
        </div>
      </div>
    </header>

    <section class="env-config-section" aria-label="共享变量">
      <div class="env-section-toolbar">
        <div class="env-section-title">共享变量 <span class="env-count">{{ rowCount }}</span></div>
        <div class="env-section-actions">
          <el-input v-model="search" class="env-section-search" :prefix-icon="Search" placeholder="搜索变量名称" aria-label="搜索变量名称" clearable />
        </div>
      </div>

      <div v-if="loadError" class="env-load-error" role="alert">
        <span>加载失败，请重试。</span>
        <el-button text type="primary" :loading="isLoading" @click="loadRows">重新加载</el-button>
      </div>
      <el-table v-if="!loadError" :data="filteredRows" class="env-data-table" v-loading="isLoading" row-key="_key">
        <el-table-column label="变量名" min-width="200">
          <template #default="{ row }">
            <div class="env-key-cell">
              <span v-if="!isBlankRow(row)" class="env-row-status" :class="{ 'is-dirty': isRowDirty(row) }" :title="isRowDirty(row) ? '有未保存的修改' : '已保存'"></span>
              <el-input v-model="row.name" @input="ensureTrailingEmptyRow(row)" @blur="ensureTrailingEmptyRow()" class="env-cell-input env-code-input" placeholder="添加变量" aria-label="变量名" :disabled="editorDisabled || row._deleting" spellcheck="false" />
            </div>
          </template>
        </el-table-column>
        <el-table-column label="变量值" min-width="320">
          <template #default="{ row }">
            <el-input v-model="row.value" @input="ensureTrailingEmptyRow(row)" @blur="ensureTrailingEmptyRow()" class="env-cell-input env-code-input" placeholder="输入变量值" aria-label="变量值" type="text" :disabled="editorDisabled || row._deleting" autocomplete="off" spellcheck="false" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="64" align="right">
          <template #default="{ row }">
            <div v-if="!isBlankRow(row)" class="env-row-actions">
              <EnvironmentRowDelete label="删除变量" :disabled="editorDisabled" @confirm="deleteRow(row)" />
            </div>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Collection, Search } from '@element-plus/icons-vue'
import {
  getGlobalVariables,
  createGlobalVariable,
  updateGlobalVariable,
  deleteGlobalVariable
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
  rows: variables, loading: isLoading, loadError, isSaving, pendingCount, isDirty,
  loadRows, deleteRow, saveAll, validateAll: validateRows, isRowDirty, isBlankRow, rowCount, ensureTrailingEmptyRow
} = useEnvironmentRows({
  trailingBlank: true,
  load: () => getGlobalVariables(props.projectId),
  create: payload => createGlobalVariable(props.projectId, payload),
  update: (id, payload) => updateGlobalVariable(props.projectId, id, payload),
  remove: id => deleteGlobalVariable(props.projectId, id),
  fields: ['name', 'value'],
  defaults: () => ({ name: '', value: '' }),
  validate: payload => payload.name ? '' : '变量名不能为空'
})

const editorDisabled = computed(() => props.disabled || isSaving.value)

function validateAll() {
  const valid = validateRows()
  if (!valid) search.value = ''
  return valid
}

const filteredRows = computed(() => {
  const keyword = search.value.trim().toLocaleLowerCase()
  return variables.value.filter(row => isBlankRow(row) || row._isNew || String(row.name || '').toLocaleLowerCase().includes(keyword))
})

loadRows()
defineExpose({ saveAll, validateAll, isDirty, pendingCount, isSaving, isLoading })
</script>
