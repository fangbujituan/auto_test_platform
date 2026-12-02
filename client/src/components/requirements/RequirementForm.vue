<template>
  <el-form ref="formRef" :model="modelValue" :rules="rules" label-position="top" :disabled="disabled" class="requirement-form" @submit.prevent @keydown.esc.capture="handleEditorEscape">
    <section aria-label="需求名称">
      <el-form-item label="需求名称" prop="title">
        <el-input ref="titleRef" :model-value="modelValue.title" placeholder="请输入需求名称，1–200 字" clearable @update:model-value="updateField('title', $event)" />
      </el-form-item>
    </section>
    <section :aria-labelledby="`${formId}-attributes`">
      <h3 :id="`${formId}-attributes`" class="form-heading">基本信息</h3>
      <div class="attribute-grid">
        <el-form-item label="状态" prop="status">
          <el-select :model-value="modelValue.status" placeholder="选择状态" @update:model-value="updateField('status', $event)">
            <el-option v-for="item in availableStatuses" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="优先级" prop="priority">
          <el-select :model-value="modelValue.priority" placeholder="选择优先级" @update:model-value="updateField('priority', $event)">
            <el-option v-for="item in priorities" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="关联冲刺" prop="sprint_id">
          <el-select :model-value="modelValue.sprint_id" placeholder="未关联" filterable clearable @update:model-value="updateField('sprint_id', $event || null)">
            <el-option v-for="item in sprints" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="关联人" prop="assignee_ids">
          <el-select :model-value="modelValue.assignee_ids" placeholder="未关联" multiple filterable collapse-tags collapse-tags-tooltip :max-collapse-tags="2" clearable @update:model-value="updateField('assignee_ids', $event)">
            <el-option v-for="item in members" :key="item.user_id ?? item.id" :label="item.username || item.name" :value="item.user_id ?? item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="主要负责人" prop="owner_id">
          <el-select :model-value="modelValue.owner_id" placeholder="未设置" filterable clearable @update:model-value="updateField('owner_id', $event || null)">
            <el-option v-for="item in members" :key="item.user_id ?? item.id" :label="item.username || item.name" :value="item.user_id ?? item.id" />
          </el-select>
        </el-form-item>
        <div />
        <el-form-item label="计划开始日期" prop="planned_start_date"><el-date-picker :model-value="modelValue.planned_start_date" type="date" value-format="YYYY-MM-DD" placeholder="未设置" style="width:100%" @update:model-value="updateField('planned_start_date', $event || null)" /></el-form-item>
        <el-form-item label="计划结束日期" prop="planned_end_date"><el-date-picker :model-value="modelValue.planned_end_date" type="date" value-format="YYYY-MM-DD" placeholder="未设置" style="width:100%" @update:model-value="updateField('planned_end_date', $event || null)" /></el-form-item>
        <el-form-item label="标签" prop="tag_ids" class="tags-field">
          <el-select :model-value="modelValue.tag_ids" placeholder="未设置" multiple filterable clearable @update:model-value="updateField('tag_ids', $event)">
            <el-option v-for="item in tags" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
      </div>
    </section>
    <section v-if="customFields.length" aria-label="自定义字段">
      <h3 class="form-heading">自定义字段</h3>
      <div class="attribute-grid"><el-form-item v-for="field in customFields" :key="field.key" :label="field.label" :prop="`custom_values.${field.key}`" :rules="customFieldRules(field)">
        <el-input v-if="field.type === 'text'" :model-value="customValues[field.key]" :maxlength="2000" @update:model-value="updateCustomField(field.key, $event)" />
        <el-input-number v-else-if="field.type === 'number'" :model-value="customValues[field.key]" controls-position="right" style="width:100%" @update:model-value="updateCustomField(field.key, $event)" />
        <el-date-picker v-else-if="field.type === 'date'" :model-value="customValues[field.key]" type="date" value-format="YYYY-MM-DD" style="width:100%" @update:model-value="updateCustomField(field.key, $event)" />
        <el-select v-else-if="field.type === 'select'" :model-value="customValues[field.key]" clearable @update:model-value="updateCustomField(field.key, $event)"><el-option v-for="option in field.options" :key="option" :value="option" :label="option" /></el-select>
        <el-select v-else-if="field.type === 'boolean'" :model-value="customValues[field.key]" clearable placeholder="未设置" @update:model-value="updateCustomField(field.key, $event)"><el-option label="是" :value="true" /><el-option label="否" :value="false" /></el-select>
      </el-form-item></div>
    </section>
    <section :aria-labelledby="`${formId}-description`">
      <h3 :id="`${formId}-description`" class="form-heading">描述</h3>
      <div class="description-editor" :class="{ 'is-disabled': disabled }">
        <Toolbar :editor="editorRef" :default-config="toolbarConfig" mode="simple" class="description-toolbar" />
        <Editor :model-value="editorHtml" :default-config="editorConfig" mode="simple" class="description-content" :style="{ height: '320px', overflowY: 'hidden' }" @update:model-value="updateDescription" @on-created="handleEditorCreated" @custom-paste="handlePaste" />
      </div>
    </section>
  </el-form>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useId, watch } from 'vue'
import { Editor, Toolbar } from '@wangeditor/editor-for-vue'
import '@wangeditor/editor/dist/css/style.css'
import { cleanRequirementHtml } from './requirementRichText'
import { destroyRequirementEditor } from './requirementEditorLifecycle'

const props = defineProps({
  modelValue: { type: Object, required: true },
  statuses: { type: Array, default: () => [] },
  priorities: { type: Array, default: () => [] },
  sprints: { type: Array, default: () => [] },
  tags: { type: Array, default: () => [] },
  members: { type: Array, default: () => [] },
  customFields: { type: Array, default: () => [] },
  workflowEnabled: Boolean,
  creating: Boolean,
  disabled: Boolean,
})
const emit = defineEmits(['update:modelValue', 'description-ready'])
const formId = useId()
const formRef = ref(null)
const titleRef = ref(null)
const editorRef = shallowRef(null)
const editorHtml = computed(() => props.modelValue.description || '')
const customValues = computed(() => props.modelValue.custom_values || {})
const availableStatuses = computed(() => props.creating && props.workflowEnabled ? props.statuses.filter(item => item.value === 'draft') : props.statuses)
const toolbarConfig = { toolbarKeys: ['headerSelect', 'bold', 'italic', 'underline', 'through', 'color', 'bgColor', '|', 'bulletedList', 'numberedList', 'blockquote', 'justifyLeft', 'justifyCenter', 'justifyRight', '|', 'insertLink', 'insertImage', 'insertTable', 'codeBlock', 'undo', 'redo'] }
const editorConfig = { placeholder: '补充需求说明、交互规则和验收标准…', readOnly: props.disabled }
const rules = {
  title: [{
    validator: (_rule, value, callback) => {
      const title = String(value || '').trim()
      if (!title) return callback(new Error('请输入需求名称'))
      if (Array.from(title).length > 200) return callback(new Error('需求名称不能超过 200 字'))
      callback()
    },
    trigger: ['blur', 'change'],
  }],
  status: [{ required: true, message: '请选择状态', trigger: 'change' }],
  priority: [{ required: true, message: '请选择优先级', trigger: 'change' }],
  planned_end_date: [{ validator: (_rule, value, callback) => { if (value && props.modelValue.planned_start_date && value < props.modelValue.planned_start_date) callback(new Error('计划结束日期不能早于开始日期')); else callback() }, trigger: 'change' }],
}

function updateField(key, value) {
  emit('update:modelValue', { ...props.modelValue, [key]: value })
}

function updateCustomField(key, value) {
  updateField('custom_values', { ...customValues.value, [key]: value ?? null })
}

function customFieldRules(field) {
  return [{ validator: (_rule, value, callback) => {
    if (field.required && (value == null || value === '' || (typeof value === 'string' && !value.trim()))) callback(new Error(`请填写${field.label}`))
    else callback()
  }, trigger: 'change' }]
}

function updateDescription(value) {
  updateField('description', value)
}

function handleEditorCreated(editor) {
  editorRef.value = editor
  const normalized = editor.getHtml()
  updateDescription(normalized)
  emit('description-ready', normalized)
  if (props.disabled) editor.disable()
}

function handlePaste(editor, event, callback) {
  const html = event.clipboardData?.getData('text/html')
  if (!html) { callback(true); return }
  event.preventDefault()
  editor.dangerouslyInsertHtml(cleanRequirementHtml(html))
  callback(false)
}

function handleEditorEscape(event) {
  const root = formRef.value?.$el
  const popup = [...(root?.querySelectorAll('.w-e-drop-panel, .w-e-select-list, .w-e-modal') || [])].find(element => {
    const style = window.getComputedStyle(element)
    return style.display !== 'none' && style.visibility !== 'hidden' && element.getClientRects().length > 0
  })
  if (!popup) return
  event.preventDefault()
  event.stopPropagation()
  editorRef.value?.hidePanelOrModal()
  editorRef.value?.focus()
}

watch(() => props.disabled, disabled => {
  if (!editorRef.value) return
  if (disabled) editorRef.value.disable()
  else editorRef.value.enable()
})

async function validate() {
  updateField('title', String(props.modelValue.title || '').trim())
  await nextTick()
  try {
    await formRef.value.validate()
    return true
  } catch (fields) {
    const firstField = Object.keys(fields || {})[0]
    if (firstField) formRef.value.scrollToField(firstField)
    if (firstField === 'title') titleRef.value?.focus()
    return false
  }
}

function getCleanDescription() {
  return cleanRequirementHtml(props.modelValue.description)
}

async function resetEditorState() {
  await nextTick()
  const editor = editorRef.value
  if (!editor || editor.isDestroyed) return
  if (editor.getHtml() !== editorHtml.value) editor.setHtml(editorHtml.value)
  editor.hidePanelOrModal()
  editor.deselect()
  await nextTick()
  if (editorRef.value !== editor || editor.isDestroyed) return
  // A new requirement must not inherit Undo history from the submitted one.
  if (editor.history) {
    editor.history.undos = []
    editor.history.redos = []
  }
  formRef.value?.clearValidate()
  const normalized = editor.getHtml()
  updateDescription(normalized)
  emit('description-ready', normalized)
}

onBeforeUnmount(() => {
  const editor = editorRef.value
  editorRef.value = null
  destroyRequirementEditor(editor)
})

defineExpose({ validate, getCleanDescription, resetEditorState })
</script>

<style scoped>
.requirement-form section + section { margin-top: 24px; }
.form-heading { color: var(--el-text-color-primary); font-size: 15px; font-weight: 600; margin: 0 0 16px; }
.attribute-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 0 20px; }
.tags-field { grid-column: 1 / -1; }
.requirement-form :deep(.el-form-item__label) { color: var(--el-text-color-regular); font-size: 13px; margin-bottom: 8px; }
.requirement-form :deep(.el-select) { width: 100%; }
.description-editor {
  --w-e-textarea-bg-color: var(--el-bg-color);
  --w-e-textarea-color: var(--el-text-color-primary);
  --w-e-textarea-border-color: var(--el-border-color);
  --w-e-textarea-slight-border-color: var(--el-border-color-light);
  --w-e-textarea-slight-color: var(--el-text-color-placeholder);
  --w-e-textarea-slight-bg-color: var(--el-fill-color-light);
  --w-e-textarea-selected-border-color: var(--el-color-primary);
  --w-e-textarea-handler-bg-color: var(--el-color-primary);
  --w-e-toolbar-color: var(--el-text-color-regular);
  --w-e-toolbar-bg-color: var(--el-bg-color);
  --w-e-toolbar-active-color: var(--app-accent-text, var(--el-color-primary));
  --w-e-toolbar-active-bg-color: var(--el-fill-color);
  --w-e-toolbar-disabled-color: var(--el-text-color-placeholder);
  --w-e-toolbar-border-color: var(--el-border-color);
  --w-e-modal-button-bg-color: var(--el-fill-color-light);
  --w-e-modal-button-border-color: var(--el-border-color);
 border: 1px solid var(--el-border-color); border-radius: 8px; overflow: hidden; }
.description-editor:focus-within { border-color: var(--el-color-primary); }
.description-toolbar { border-bottom: 1px solid var(--el-border-color-light); }
.description-content { height: 320px; overflow-y: hidden; font-size: 14px; }
.is-disabled { opacity: .7; }
.is-disabled .description-toolbar { pointer-events: none; }
@media (max-width: 640px) { .attribute-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
