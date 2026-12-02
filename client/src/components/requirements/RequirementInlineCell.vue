<template>
  <el-popover :visible="opened" :width="290" trigger="click" @update:visible="setOpen">
    <template #reference>
      <button class="cell-value" :disabled="!editable && !multiple" :title="editable ? '点击修改' : multiple ? '查看全部（无编辑权限）' : '无编辑权限'" @click.stop>
        <span v-if="field === 'status'" :class="['status-chip', 'status-' + row.status]">{{ label(statuses, row.status) }}</span>
        <span v-else-if="field === 'priority'" :class="['priority-chip', 'priority-' + row.priority]">{{ label(priorities, row.priority) }}</span>
        <span v-else-if="field === 'sprint'" class="truncate">{{ row.sprint_name || '未关联' }}</span>
        <span v-else-if="field === 'assignees'" class="people" :title="people.map(p => p.username).join('、')">
          <span v-for="person in people.slice(0, 2)" :key="person.id" class="person"><span class="avatar">{{ person.username?.slice(0, 1) }}</span>{{ person.username }}</span>
          <span v-if="people.length > 2" class="more-people">+{{ people.length - 2 }}</span><span v-if="!people.length" class="muted">未关联</span>
        </span>
        <span v-else class="tags"><span v-for="tag in (row.tags || []).slice(0, 2)" :key="tag.id" class="tag-pill"><i :style="{ background: tag.color || 'var(--el-color-primary)' }" />{{ tag.name }}</span><span v-if="row.tags?.length > 2">+{{ row.tags.length - 2 }}</span><span v-if="!row.tags?.length" class="muted">未设置</span></span>
      </button>
    </template>
    <div class="inline-editor" @keydown.esc.stop="setOpen(false)">
      <strong>{{ fieldTitle }}</strong>
      <div class="original">当前值：{{ originalText }}</div>
      <el-select v-if="editable" v-model="draft" :multiple="multiple" :clearable="optional" :teleported="false" filterable :disabled="saving || refreshing" :placeholder="`选择${fieldTitle}`" style="width:100%">
        <el-option v-for="option in options" :key="option.value" :value="option.value" :label="option.label" />
      </el-select>
      <p v-if="error" class="save-error" role="alert">{{ error }}</p>
      <el-button v-if="conflict" link type="primary" :loading="refreshing" @click="refreshVersion">刷新原值，保留我的选择</el-button>
      <div v-if="editable" class="inline-actions"><el-button size="small" :disabled="saving" @click="setOpen(false)">取消</el-button><el-button size="small" type="primary" :loading="saving" :disabled="conflict || refreshing" @click="save">保存</el-button></div>
      <span v-else class="muted">当前账号没有编辑权限</span>
    </div>
  </el-popover>
</template>
<script setup>
import { computed, ref } from 'vue'
import { getRequirement, updateRequirement } from '../../api/requirement'
const props = defineProps({ row: { type: Object, required: true }, field: String, editable: Boolean, statuses: Array, priorities: Array, sprints: Array, tags: Array, members: Array, beforeSave: Function })
const emit = defineEmits(['saved'])
const opened = ref(false), saving = ref(false), refreshing = ref(false), draft = ref(null), original = ref(null), error = ref(''), conflict = ref(false)
let refreshSequence = 0
const fieldTitle = computed(() => ({status:'状态', priority:'优先级', sprint:'冲刺', assignees:'关联人', tags:'标签'}[props.field]))
const fieldKey = computed(() => ({sprint:'sprint_id', assignees:'assignee_ids', tags:'tag_ids'}[props.field] || props.field))
const multiple = computed(() => ['assignees','tags'].includes(props.field))
const optional = computed(() => !['status','priority'].includes(props.field))
const label = (options, value) => options?.find(o => o.value === value)?.label || value
const people = computed(() => props.row.assignees || (props.row.assignee_ids || []).map(id => ({id,username:props.members?.find(m => m.user_id === id)?.username || `成员 ${id}`})))
const options = computed(() => props.field === 'status' ? props.statuses : props.field === 'priority' ? props.priorities : props.field === 'sprint' ? props.sprints?.map(s => ({value:s.id,label:s.name})) : props.field === 'assignees' ? props.members?.map(m => ({value:m.user_id,label:m.username})) : props.tags?.map(t => ({value:t.id,label:t.name})))
const originalText = computed(() => {
  const row = original.value || props.row
  if (props.field === 'tags') return row.tags?.map(t => t.name).join('、') || '未设置'
  if (props.field === 'assignees') return row.assignees?.map(m => m.username).join('、') || '未关联'
  if (props.field === 'sprint') return row.sprint_name || '未关联'
  return label(options.value, row[props.field])
})
function setOpen(value) {
  if (saving.value || (value && !props.editable && !multiple.value)) return
  if (!value) { refreshSequence++; refreshing.value = false }
  if (value && !opened.value) {
    original.value = props.row
    draft.value = props.field === 'tags' ? (props.row.tags || []).map(t => t.id) : multiple.value ? [...(props.row.assignee_ids || [])] : props.row[fieldKey.value]
    error.value = ''; conflict.value = false
  }
  opened.value = value
}
async function refreshVersion() {
  if (refreshing.value || saving.value || !props.editable) return
  const sequence = ++refreshSequence, id = props.row.id
  refreshing.value = true
  try { const response = await getRequirement(id, {silentError:true}); if (sequence !== refreshSequence || !opened.value || props.row.id !== id) return; original.value = response.data; conflict.value = false; error.value = '已取得最新原值，请核对后再次保存。' }
  catch (e) { if (sequence === refreshSequence) error.value = e.response?.data?.message || e.message || '刷新失败，请重试' }
  finally { if (sequence === refreshSequence) refreshing.value = false }
}
async function save() {
  if (saving.value || refreshing.value || conflict.value || !props.editable || !opened.value) return
  saving.value = true; error.value = ''
  try {
    await props.beforeSave?.(props.row)
    const result = await updateRequirement(props.row.id, { [fieldKey.value]: draft.value === '' ? null : draft.value, version: original.value.version }, {silentError:true})
    opened.value = false
    emit('saved', result.data)
  } catch (e) {
    conflict.value = [409,428].includes(e.response?.status)
    error.value = conflict.value ? '其他成员已修改此需求。请刷新原值后核对并重试。' : e.response?.data?.message || e.message || '保存失败，请重试'
  } finally { saving.value = false }
}
</script>
<style scoped>
.cell-value { display:flex;align-items:center;max-width:100%;min-height:28px;border:0;padding:2px 4px;border-radius:4px;background:transparent;color:inherit;font:inherit;cursor:pointer;text-align:left;overflow:hidden; }
.cell-value:hover:not(:disabled){background:var(--el-color-primary-light-9)}.cell-value:disabled{cursor:default;opacity:1}.cell-value:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:1px}.truncate{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.status-chip,.priority-chip{padding:2px 8px;border-radius:4px;font-size:12px;white-space:nowrap;background:var(--el-fill-color);color:var(--el-text-color-regular);line-height:20px}
.status-pending,.status-approved{background:var(--el-color-warning-light-9);color:var(--el-color-warning)}.status-in_progress,.status-testing{background:color-mix(in srgb, #427cce 12%, var(--el-bg-color));color:#427cce}.status-done{background:var(--el-color-success-light-9);color:var(--el-color-success)}.status-rejected{background:var(--el-color-danger-light-9);color:var(--el-color-danger)}
.priority-critical{color:var(--el-color-danger);background:var(--el-color-danger-light-9)}.priority-high{color:var(--el-color-warning);background:var(--el-color-warning-light-9)}.priority-medium{color:#427cce;background:color-mix(in srgb, #427cce 12%, var(--el-bg-color))}
.people,.tags{display:flex;align-items:center;gap:6px;overflow:hidden;white-space:nowrap}.person{display:inline-flex;align-items:center;gap:4px;max-width:96px;overflow:hidden;text-overflow:ellipsis;font-size:12px}.avatar{display:inline-flex;align-items:center;justify-content:center;width:21px;height:21px;background:var(--el-color-primary-light-9);color:var(--app-accent-text, var(--el-color-primary));border-radius:50%;font-size:11px;flex-shrink:0}.more-people{color:var(--el-text-color-regular);font-size:12px}.muted{color:var(--el-text-color-placeholder)}.tag-pill{display:inline-flex;align-items:center;gap:4px;background:var(--el-fill-color-light);border-radius:4px;padding:0 5px;max-width:100px;overflow:hidden;text-overflow:ellipsis;font-size:12px}.tag-pill i{width:6px;height:6px;border-radius:50%;flex-shrink:0}.inline-editor{display:grid;gap:10px}.inline-editor strong{font-size:14px}.original{font-size:12px;color:var(--el-text-color-regular);overflow-wrap:anywhere}.inline-actions{display:flex;justify-content:flex-end;gap:8px}.inline-actions .el-button{margin:0}.save-error{font-size:12px;color:var(--el-color-danger);margin:0}
</style>
