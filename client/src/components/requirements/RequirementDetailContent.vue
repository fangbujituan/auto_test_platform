<template>
  <div class="requirement-detail-content" :aria-busy="loading || saving">
    <div v-if="loading" class="detail-loading" role="status" aria-label="正在加载需求"><el-skeleton :rows="9" animated /></div>
    <el-result v-else-if="loadError" :icon="errorKind === 'missing' ? 'info' : 'warning'" :title="errorTitle" :sub-title="loadError">
      <template #extra><el-button v-if="errorKind === 'failed'" @click="reload">重新加载</el-button></template>
    </el-result>
    <template v-else-if="detail">
      <div class="detail-actions">
        <span class="mode-label">{{ editing ? '编辑需求' : '需求详情' }}</span>
        <div class="detail-action-buttons">
          <template v-if="editing">
            <span v-if="isDirty" class="dirty-indicator">未保存</span>
            <el-button :disabled="saving" @click="cancelEdit">取消</el-button>
            <el-button type="primary" :loading="saving" @click="save">保存</el-button>
          </template>
          <template v-else>
            <span v-if="!canEdit" class="read-only-hint" title="当前账号没有需求编辑权限">只读</span>
            <el-button v-if="canEdit" type="primary" plain :disabled="extensionsRef?.editing || extensionsRef?.saving" @click="startEdit">编辑</el-button>
            <el-dropdown v-if="canDelete" trigger="click" @command="handleCommand">
              <el-button aria-label="更多需求操作" :loading="deleting"><el-icon><MoreFilled /></el-icon></el-button>
              <template #dropdown><el-dropdown-menu><el-dropdown-item command="delete" :disabled="deleting"><span class="delete-action">删除需求</span></el-dropdown-item></el-dropdown-menu></template>
            </el-dropdown>
          </template>
        </div>
      </div>
      <div class="detail-scroll">
        <el-alert v-if="saveError" type="error" :closable="false" show-icon class="save-error">
          <template #title>{{ saveError }}</template>
          <template v-if="conflict" #default>
            <span>你的输入已保留。重新加载会放弃当前修改，请先保留需要的内容。</span>
            <el-button link type="primary" :disabled="saving" @click="reloadLatest">重新加载最新版本</el-button>
          </template>
        </el-alert>
        <RequirementForm v-if="editing" ref="formRef" v-model="form" :statuses="metadata.statuses || []" :priorities="metadata.priorities || []" :sprints="availableSprints" :tags="availableTags" :members="availableMembers" :custom-fields="metadata.custom_fields || []" :workflow-enabled="metadata.workflow_enabled" :disabled="saving" @description-ready="absorbEditorNormalization" />
        <div v-else class="detail-reading">
          <h1 class="detail-title">{{ detail.title }}</h1>
          <section class="detail-section" aria-label="基本信息">
            <h2>基本信息</h2>
            <dl class="detail-attributes">
              <div><dt>状态</dt><dd><span class="value-badge" :class="`status-${detail.status}`">{{ statusLabel }}</span></dd></div>
              <div><dt>优先级</dt><dd><span class="value-badge" :class="`priority-${detail.priority}`">{{ priorityLabel }}</span></dd></div>
              <div><dt>关联冲刺</dt><dd>{{ detail.sprint_name || availableSprints.find(item => item.id === detail.sprint_id)?.name || '未关联' }}</dd></div>
              <div><dt>关联人</dt><dd class="people-list"><span v-for="person in detailPeople" :key="person.id" class="person"><span class="person-avatar" aria-hidden="true">{{ (person.username || '?').slice(0, 1) }}</span>{{ person.username }}</span><span v-if="!detailPeople.length" class="empty-value">未关联</span></dd></div>
              <div><dt>主要负责人</dt><dd>{{ detail.owner?.username || availableMembers.find(person => (person.user_id ?? person.id) === detail.owner_id)?.username || '未设置' }}</dd></div>
              <div><dt>计划排期</dt><dd><template v-if="detail.planned_start_date || detail.planned_end_date">{{ detail.planned_start_date || '开始未定' }} — {{ detail.planned_end_date || '结束未定' }}</template><span v-else class="empty-value">未排期</span> <el-tag v-if="detail.is_overdue" type="danger" size="small">已逾期</el-tag></dd></div>
              <div class="wide-attribute"><dt>标签</dt><dd class="tag-list"><span v-for="tag in detail.tags || []" :key="tag.id" class="tag">{{ tag.name }}</span><span v-if="!detail.tags?.length" class="empty-value">未设置</span></dd></div>
              <div><dt>创建人</dt><dd>{{ detail.creator_name || '—' }}</dd></div>
              <div><dt>创建时间</dt><dd>{{ formatDate(detail.created_at) }}</dd></div>
              <div><dt>更新时间</dt><dd>{{ formatDate(detail.updated_at) }}</dd></div>
            </dl>
          </section>
          <section class="detail-section" aria-label="描述"><h2>描述</h2><RequirementDescription :content="detail.description || ''" /></section>
        </div>
        <RequirementExtensions ref="extensionsRef" :requirement-id="detail.id" :project-id="projectId" :requirement="detail" :metadata="metadata" :can-edit="canEdit && !editing" :refresh-key="detail.version" @saved="handleExtensionSaved" />
        <RequirementTracking ref="trackingRef" :requirement-id="detail.id" :project-id="projectId" :can-edit="canEdit" :refresh-key="detail.version" @changed="activityRef?.reload()" />
        <RequirementActivity ref="activityRef" :requirement-id="detail.id" :project-id="projectId" :can-comment="permissions.comment === undefined ? canEdit : permissions.comment === true" :refresh-key="detail.version" :metadata="metadata" :members="availableMembers" :tags="availableTags" />
      </div>
    </template>
    <el-dialog v-model="leaveDialogVisible" title="有未保存的修改" width="460px" :style="{ maxWidth: 'calc(100vw - 32px)' }" append-to-body :close-on-click-modal="false" :close-on-press-escape="!leavingBusy" :show-close="!leavingBusy" @close="handleLeaveDialogClose">
      <p class="leave-message">保存后继续，或放弃本次修改。</p>
      <template #footer><div class="leave-actions">
        <el-button :disabled="leavingBusy" @click="finishLeave(false)">继续编辑</el-button>
        <el-button :disabled="leavingBusy" @click="discardAndLeave">放弃修改</el-button>
        <el-button type="primary" :loading="leavingBusy" @click="saveAndLeave">保存并继续</el-button>
      </div></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { MoreFilled } from '@element-plus/icons-vue'
import { deleteRequirement, getRequirement, updateRequirement } from '../../api/requirement'
import { parseRequirementId } from '../../utils/requirementWorkbench'
import RequirementForm from './RequirementForm.vue'
import RequirementDescription from './RequirementDescription.vue'
import RequirementActivity from './RequirementActivity.vue'
import RequirementTracking from './RequirementTracking.vue'
import RequirementExtensions from './RequirementExtensions.vue'
import { cleanRequirementHtml } from './requirementRichText'

const confirmRequirement = useRequirementConfirm()

const props = defineProps({
  requirementId: { type: [Number, String], required: true },
  projectId: { type: [Number, String], required: true },
  metadata: { type: Object, default: () => ({}) },
  sprints: { type: Array, default: () => [] },
  tags: { type: Array, default: () => [] },
  members: { type: Array, default: () => [] },
  beforeSave: { type: Function, default: null },
})
const emit = defineEmits(['saved', 'deleted', 'loaded', 'saving'])
const detail = ref(null)
const loading = ref(false)
const saving = ref(false)
const deleting = ref(false)
const editing = ref(false)
const loadError = ref('')
const errorKind = ref('failed')
const saveError = ref('')
const conflict = ref(false)
const formRef = ref(null)
const activityRef = ref(null)
const extensionsRef = ref(null)
const trackingRef = ref(null)
const form = ref({})
const baseline = ref({})
const leaveDialogVisible = ref(false)
let loadSequence = 0
let loadController = null
let disposed = false
let leavePromise = null
let leaveResolver = null

const permissions = computed(() => ({ ...(props.metadata.permissions || {}), ...(detail.value?.permissions || {}) }))
const canEdit = computed(() => permissions.value.edit === true)
const canDelete = computed(() => permissions.value.delete === true)
const statusLabel = computed(() => props.metadata.statuses?.find(item => item.value === detail.value?.status)?.label || detail.value?.status)
const priorityLabel = computed(() => props.metadata.priorities?.find(item => item.value === detail.value?.priority)?.label || detail.value?.priority)
const errorTitle = computed(() => ({ forbidden: '没有查看权限', missing: '需求不存在', failed: '需求加载失败', invalid: '无法打开需求' }[errorKind.value]))
const formIsDirty = computed(() => editing.value && snapshot(form.value) !== snapshot(baseline.value))
const isDirty = computed(() => formIsDirty.value || activityRef.value?.isDirty === true || extensionsRef.value?.isDirty === true || trackingRef.value?.isDirty === true)
const leavingBusy = computed(() => saving.value || activityRef.value?.sending === true || extensionsRef.value?.saving === true || trackingRef.value?.saving === true)
const detailPeople = computed(() => (detail.value?.assignee_ids || []).map(id => {
  const person = detail.value?.assignees?.find(item => item.id === id || item.user_id === id) || props.members.find(item => (item.user_id ?? item.id) === id)
  return { id, username: person?.username || person?.name || `用户 ${id}` }
}))
const availableSprints = computed(() => {
  const items = [...props.sprints]
  if (detail.value?.sprint_id && !items.some(item => item.id === detail.value.sprint_id)) items.push({ id: detail.value.sprint_id, name: detail.value.sprint_name || `冲刺 ${detail.value.sprint_id}` })
  return items
})
const availableTags = computed(() => mergeOptions(props.tags, detail.value?.tags || [], item => item.id))
const availableMembers = computed(() => mergeOptions(props.members, [...detailPeople.value, ...(detail.value?.owner ? [detail.value.owner] : [])], item => item.user_id ?? item.id))

function mergeOptions(base, extra, key) {
  const entries = new Map(base.map(item => [key(item), item]))
  for (const item of extra) if (!entries.has(key(item))) entries.set(key(item), item)
  return [...entries.values()]
}

function snapshot(value) {
  return JSON.stringify({
    title: value.title || '', description: value.description || '', status: value.status, priority: value.priority,
    sprint_id: value.sprint_id || null,
    owner_id: value.owner_id || null, planned_start_date: value.planned_start_date || null, planned_end_date: value.planned_end_date || null, custom_values: { ...(value.custom_values || {}) },
    tag_ids: [...(value.tag_ids || [])].sort((a, b) => a - b),
    assignee_ids: [...(value.assignee_ids || [])].sort((a, b) => a - b),
  })
}

function toForm(value) {
  return {
    title: value.title || '', description: cleanRequirementHtml(value.description), sprint_id: value.sprint_id || null,
    status: value.status, priority: value.priority, tag_ids: (value.tags || []).map(item => item.id), assignee_ids: [...(value.assignee_ids || [])],
    owner_id: value.owner_id || null, planned_start_date: value.planned_start_date || null, planned_end_date: value.planned_end_date || null, custom_values: { ...(value.custom_values || {}) },
  }
}

function formatDate(value) { return value ? String(value).replace('T', ' ').slice(0, 16) : '—' }
function errorMessage(error, fallback) { return error.response?.data?.message || error.response?.data?.error || error.message || fallback }

async function reload() {
  if (disposed) return
  const sequence = ++loadSequence
  loadController?.abort()
  loadController = null
  const requirementId = parseRequirementId(props.requirementId)
  const projectId = parseRequirementId(props.projectId)
  detail.value = null
  editing.value = false
  loadError.value = ''
  saveError.value = ''
  conflict.value = false
  loading.value = false
  if (!requirementId || !projectId) {
    errorKind.value = 'invalid'
    loadError.value = '需求地址无效，请从需求列表重新打开'
    return
  }
  const controller = new AbortController()
  loadController = controller
  loading.value = true
  try {
    const response = await getRequirement(requirementId, { params: { project_id: projectId }, signal: controller.signal, silentError: true })
    if (sequence !== loadSequence) return
    const loaded = response.data
    if (!loaded?.id) throw new Error('没有返回有效的需求数据')
    if (String(loaded.project_id) !== String(projectId)) {
      loadError.value = '该需求不属于当前项目'
      errorKind.value = 'forbidden'
      return
    }
    detail.value = loaded
    emit('loaded', loaded)
  } catch (error) {
    if (sequence !== loadSequence) return
    const status = error.response?.status
    errorKind.value = status === 403 ? 'forbidden' : status === 404 ? 'missing' : 'failed'
    loadError.value = errorMessage(error, '请稍后重试')
  } finally {
    if (sequence === loadSequence) {
      loading.value = false
      loadController = null
    }
  }
}

function startEdit() {
  if (!canEdit.value || !detail.value) return
  form.value = toForm(detail.value)
  baseline.value = JSON.parse(JSON.stringify(form.value))
  saveError.value = ''
  conflict.value = false
  editing.value = true
}

function absorbEditorNormalization(description) { baseline.value = { ...baseline.value, description } }
function discard() {
  editing.value = false
  form.value = {}
  baseline.value = {}
  saveError.value = ''
  conflict.value = false
}

async function cancelEdit() {
  if (saving.value) return
  if (formIsDirty.value) {
    try {
      await confirmRequirement('本次修改尚未保存，确定放弃？', '放弃修改', { type: 'warning', confirmButtonText: '放弃修改', cancelButtonText: '继续编辑', closeOnClickModal: false })
    } catch { return }
  }
  discard()
}

async function save() {
  if (saving.value || !canEdit.value || !editing.value || !detail.value) return false
  if (!await formRef.value?.validate()) return false
  if (saving.value) return false
  if (!formIsDirty.value) { discard(); return true }
  saving.value = true
  saveError.value = ''
  conflict.value = false
  const current = detail.value
  const payload = { ...form.value, title: form.value.title.trim(), description: cleanRequirementHtml(form.value.description), project_id: props.projectId, version: current.version }
  try {
    emit('saving', current)
    if (props.beforeSave) await props.beforeSave(current)
    const response = await updateRequirement(current.id, payload, { silentError: true })
    detail.value = response.data
    discard()
    emit('loaded', detail.value)
    emit('saved', detail.value)
    ElMessage.success('需求已保存')
    return true
  } catch (error) {
    conflict.value = [409, 428].includes(error.response?.status)
    saveError.value = conflict.value ? '需求已发生变化，请确认最新版本后再保存' : errorMessage(error, '保存失败，输入已保留，请重试')
    return false
  } finally { saving.value = false }
}

async function handleExtensionSaved(updated) {
  if (!detail.value) return
  const id = detail.value.id, projectId = props.projectId, sequence = loadSequence
  if (updated?.version) detail.value = { ...detail.value, version: updated.version }
  try {
    const loaded = updated?.id && updated?.project_id ? updated : (await getRequirement(id, { params: { project_id: projectId }, silentError: true })).data
    if (disposed || sequence !== loadSequence || detail.value?.id !== id) return
    detail.value = loaded
    emit('loaded', loaded)
    emit('saved', loaded)
  } catch (error) { if (!disposed && sequence === loadSequence) saveError.value = errorMessage(error, '信息已保存，详情刷新失败，请稍后重试') }
}

async function reloadLatest() {
  try {
    await confirmRequirement('重新加载会放弃当前未保存的修改，确定加载最新版本？', '重新加载', { type: 'warning', confirmButtonText: '放弃修改并加载', cancelButtonText: '继续编辑', closeOnClickModal: false })
    await reload()
  } catch { /* Keep the draft when the user cancels. */ }
}

async function confirmLeave() {
  if (saving.value || deleting.value || activityRef.value?.sending || extensionsRef.value?.saving) return Promise.resolve(false)
  if (await trackingRef.value?.confirmLeave?.() === false) return false
  if (!isDirty.value) return Promise.resolve(true)
  if (leavePromise) return leavePromise
  leavePromise = new Promise(resolve => { leaveResolver = resolve })
  leaveDialogVisible.value = true
  return leavePromise
}
function finishLeave(allowed) {
  const resolve = leaveResolver
  leaveResolver = null
  leavePromise = null
  leaveDialogVisible.value = false
  resolve?.(allowed)
}
function handleLeaveDialogClose() { if (leaveResolver) finishLeave(false) }
function discardAndLeave() { discard(); activityRef.value?.discardDraft(); extensionsRef.value?.discard(); finishLeave(true) }
async function saveAndLeave() {
  if (leavingBusy.value) return
  if (formIsDirty.value && !await save()) { finishLeave(false); return }
  if (extensionsRef.value?.isDirty && !await extensionsRef.value.submit()) { finishLeave(false); return }
  if (activityRef.value?.isDirty && !await activityRef.value.submit()) { finishLeave(false); return }
  finishLeave(true)
}

async function handleCommand(command) {
  if (command !== 'delete' || !canDelete.value || deleting.value) return
  try {
    await confirmRequirement(`确定删除需求「${detail.value.title}」？删除后无法恢复。`, '删除需求', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch { return }
  deleting.value = true
  saveError.value = ''
  try {
    const id = detail.value.id
    await deleteRequirement(id, { silentError: true })
    discard()
    detail.value = null
    deleting.value = false
    emit('deleted', id)
    ElMessage.success('需求已删除')
  } catch (error) { saveError.value = errorMessage(error, '删除失败，请重试') }
  finally { deleting.value = false }
}

function beforeUnload(event) {
  if (!isDirty.value && !saving.value) return
  event.preventDefault()
  event.returnValue = ''
}
watch(() => [props.requirementId, props.projectId], reload, { immediate: true })
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  disposed = true
  loadSequence += 1
  loadController?.abort()
  loadController = null
  window.removeEventListener('beforeunload', beforeUnload)
  finishLeave(false)
})
defineExpose({ confirmLeave, reload, isDirty })
</script>

<style scoped>
.requirement-detail-content {  display: flex; flex-direction: column; height: 100%; min-height: 0; color: var(--el-text-color-primary); background: var(--el-bg-color); }
.detail-loading { padding: 32px 24px; }
.detail-actions { display: flex; align-items: center; justify-content: space-between; min-height: 64px; gap: 12px; padding: 12px 24px; border-bottom: 1px solid var(--el-border-color-light); box-sizing: border-box; }
.mode-label { color: var(--el-text-color-regular); font-size: 13px; }
.detail-action-buttons { display: flex; align-items: center; gap: 8px; }
.detail-action-buttons :deep(.el-button + .el-button) { margin-left: 0; }
.dirty-indicator { color: var(--el-color-warning); font-size: 12px; }
.read-only-hint { color: var(--el-text-color-secondary); font-size: 12px; }
.delete-action { color: var(--el-color-danger); }
.detail-scroll { flex: 1; min-height: 0; overflow: auto; padding: 24px; }
.detail-title { font-size: 22px; font-weight: 600; line-height: 1.5; margin: 0 0 28px; overflow-wrap: anywhere; }
.detail-section + .detail-section { margin-top: 32px; padding-top: 24px; border-top: 1px solid var(--el-border-color-light); }
.detail-section h2 { font-size: 15px; font-weight: 600; margin: 0 0 20px; }
.detail-attributes { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 22px 28px; margin: 0; }
.detail-attributes > div { min-width: 0; }
.detail-attributes dt { color: var(--el-text-color-regular); font-size: 12px; margin-bottom: 8px; }
.detail-attributes dd { margin: 0; font-size: 14px; min-height: 24px; line-height: 24px; overflow-wrap: anywhere; }
.wide-attribute { grid-column: 1 / -1; }
.value-badge, .tag { display: inline-flex; align-items: center; padding: 0 8px; border-radius: 4px; font-size: 12px; line-height: 24px; background: var(--el-fill-color); color: var(--el-text-color-regular); }
.status-pending, .priority-high { background: var(--el-color-warning-light-9); color: var(--el-color-warning); }
.status-approved, .status-in_progress, .priority-medium { background: color-mix(in srgb, #427cce 12%, var(--el-bg-color)); color: #427cce; }
.status-testing { background: color-mix(in srgb, #a078e8 12%, var(--el-bg-color)); color: #a078e8; }
.status-done { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.status-rejected, .priority-critical { background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.people-list, .tag-list { display: flex; flex-wrap: wrap; gap: 8px; }
.person { display: inline-flex; align-items: center; gap: 6px; }
.person-avatar { display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 50%; background: var(--el-color-primary-light-9); color: var(--app-accent-text, var(--el-color-primary)); font-size: 12px; }
.empty-value { color: var(--el-text-color-secondary); }
.save-error { margin-bottom: 20px; }
.save-error :deep(.el-alert__content) { min-width: 0; }
.leave-message { margin: 0; line-height: 1.6; }
.leave-actions { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.leave-actions :deep(.el-button + .el-button) { margin-left: 0; }
@media (max-width: 640px) {
  .detail-scroll { padding: 20px 16px; }
  .detail-actions { padding: 12px 16px; }
  .detail-title { font-size: 20px; }
  .detail-attributes { grid-template-columns: minmax(0, 1fr); gap: 18px; }
}
</style>
