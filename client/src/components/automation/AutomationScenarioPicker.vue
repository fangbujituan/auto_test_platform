<template>
  <el-dialog :model-value="visible" :title="mode === 'import' ? '导入场景步骤' : '引用场景'" width="min(720px, calc(100vw - 32px))" append-to-body destroy-on-close :close-on-click-modal="!submitting" :close-on-press-escape="!submitting" :show-close="!submitting" @update:model-value="close">
    <div class="scenario-picker">
      <p class="picker-description">{{ mode === 'import' ? '复制所选场景的步骤到当前场景，导入后可独立编辑。' : '将所选场景作为一个引用步骤，运行时执行该场景已保存的配置。' }}</p>
      <el-input v-model="keyword" placeholder="搜索场景名称" aria-label="搜索场景名称" clearable :disabled="submitting" @input="search"><template #prefix><el-icon><Search /></el-icon></template></el-input>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><template #default><el-button link type="primary" :disabled="loading || submitting" @click="loadScenarios">重试</el-button></template></el-alert>
      <el-table v-loading="loading" :data="scenarios" :max-height="360" row-key="id" highlight-current-row :current-row-key="selected?.id" :row-class-name="rowClass" :empty-text="error ? '加载失败，请重试' : keyword ? '没有匹配的场景' : '暂无可引用的场景'" @row-click="selectRow">
        <el-table-column width="46"><template #default="{ row }"><el-radio :model-value="selected?.id" :value="row.id" :disabled="submitting || loading || excluded(row)" :aria-label="`选择场景 ${row.name}`" @change="selectRow(row)"><span class="sr-only">{{ row.name }}</span></el-radio></template></el-table-column>
        <el-table-column label="场景名称" min-width="190"><template #default="{ row }"><div class="scenario-name"><span>{{ row.name }}</span><el-tag v-if="excluded(row)" size="small" type="info">当前场景</el-tag><el-tag v-else-if="row.status === 0" size="small" type="info">已禁用</el-tag></div><p v-if="row.description" class="scenario-description">{{ row.description }}</p></template></el-table-column>
        <el-table-column label="编号" width="115"><template #default="{ row }"><span class="scenario-number">{{ row.task_no || `#${row.id}` }}</span></template></el-table-column>
        <el-table-column v-if="scenarios.some(row => row.step_count != null || row.case_count != null)" label="步骤数" width="80"><template #default="{ row }">{{ row.step_count ?? row.case_count ?? '—' }}</template></el-table-column>
      </el-table>
      <div class="picker-footer"><span>{{ selected ? `已选择：${selected.name}` : '请选择一个场景' }}</span><el-pagination v-model:current-page="page" :disabled="submitting || loading" :page-size="20" :total="total" layout="prev, pager, next" @current-change="loadScenarios" /></div>
    </div>
    <template #footer><el-button :disabled="submitting" @click="close(false)">取消</el-button><el-button type="primary" :disabled="!selected || loading || !!error || submitting" :loading="submitting" @click="confirm">{{ mode === 'import' ? '导入步骤' : '添加引用' }}</el-button></template>
  </el-dialog>
</template>
<script setup>
import { onUnmounted, ref, watch } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { getAutomationSources } from '../../api/automation'
const props = defineProps({ visible: Boolean, projectId: { type: [Number, String], required: true }, mode: { type: String, default: 'reference' }, excludeTaskId: { type: [Number, String], default: null }, submitting: Boolean })
const emit = defineEmits(['update:visible', 'confirm'])
const keyword = ref(''), page = ref(1), total = ref(0), scenarios = ref([]), selected = ref(null), loading = ref(false), error = ref('')
let generation = 0, timer
const excluded = row => props.excludeTaskId != null && String(row.id) === String(props.excludeTaskId)
const rowClass = ({ row }) => excluded(row) ? 'scenario-row-disabled' : 'scenario-row-selectable'
function selectRow(row) { if (!props.submitting && !loading.value && !excluded(row)) selected.value = row }
function close(value) { if (!props.submitting) emit('update:visible', value) }
async function loadScenarios() {
  if (!props.visible) return
  const version = ++generation; loading.value = true; error.value = ''; scenarios.value = []; selected.value = null
  try {
    const response = await getAutomationSources(props.projectId, { kind: 'scenario', keyword: keyword.value.trim(), page: page.value, per_page: 20 })
    if (version !== generation || !props.visible) return
    scenarios.value = Array.isArray(response.data) ? response.data : []
    total.value = Number(response.total) || scenarios.value.length
  } catch (e) {
    if (version !== generation || !props.visible) return
    error.value = e?.response?.data?.message || e?.message || '加载场景失败，请重试'; total.value = 0
  } finally { if (version === generation) loading.value = false }
}
function search() {
  clearTimeout(timer); generation += 1; selected.value = null; loading.value = true
  timer = setTimeout(() => { page.value = 1; loadScenarios() }, 250)
}
watch([() => props.visible, () => props.projectId, () => props.mode, () => props.excludeTaskId], () => {
  clearTimeout(timer); generation += 1; selected.value = null
  if (props.visible) { keyword.value = ''; page.value = 1; loadScenarios() }
  else loading.value = false
}, { immediate: true })
function confirm() { if (selected.value && !excluded(selected.value) && !props.submitting && !loading.value && !error.value) emit('confirm', selected.value.id) }
onUnmounted(() => { clearTimeout(timer); generation += 1 })
</script>
<style scoped>
.scenario-picker { display: flex; flex-direction: column; gap: 14px; --el-color-primary: #8b6cef; --el-color-primary-light-9: color-mix(in srgb, #8b6cef 9%, var(--el-bg-color)); }
.picker-description { margin: 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }
.scenario-name { display: flex; align-items: center; gap: 8px; }
.scenario-description { color: var(--el-text-color-secondary); margin: 4px 0 0; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.scenario-number { color: var(--el-text-color-secondary); font-size: 12px; }
.picker-footer { display: flex; gap: 12px; align-items: center; justify-content: space-between; font-size: 12px; color: var(--el-text-color-secondary); }
.picker-footer > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
:deep(.scenario-row-disabled) { color: var(--el-text-color-disabled); cursor: not-allowed; }
:deep(.scenario-row-selectable) { cursor: pointer; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
@media (max-width: 540px) { .picker-footer { align-items: flex-start; flex-direction: column; } }
</style>
