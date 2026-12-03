<template>
  <div class="key-value-editor" :class="{ 'key-value-editor--plain': plain }">
    <div class="editor-toolbar">
      <el-button size="small" :text="plain" @click="openBulkEdit">
        <el-icon><EditPen /></el-icon>
        批量编辑
      </el-button>
    </div>

    <el-table
      :data="rows"
      :stripe="!plain"
      :border="!plain"
      size="small"
      class="kv-table"
    >
      <el-table-column prop="key" label="参数键" width="150" align="left">
        <template #default="{ row }">
          <el-input
            v-model="row.key"
            placeholder="参数名"
            size="small"
            spellcheck="false"
            @input="onRowInput"
          />
        </template>
      </el-table-column>

      <el-table-column prop="value" label="参数值" min-width="200" align="left">
        <template #default="{ row }">
          <variable-input
            v-model="row.value"
            placeholder="参数值"
            size="small"
            spellcheck="false"
            @input="onRowInput"
          />
        </template>
      </el-table-column>

      <el-table-column prop="type" label="参数类型" :width="plain ? 120 : 100" align="center">
        <template #default="{ row }">
          <el-select
            v-model="row.type"
            placeholder="类型"
            size="small"
            @change="updateModel"
          >
            <el-option label="string" value="string" />
            <el-option label="number" value="number" />
            <el-option label="boolean" value="boolean" />
            <el-option label="array" value="array" />
            <el-option label="object" value="object" />
          </el-select>
        </template>
      </el-table-column>

      <el-table-column prop="description" label="说明" min-width="150" align="left">
        <template #default="{ row }">
          <el-input
            v-model="row.description"
            placeholder="参数说明"
            size="small"
            spellcheck="false"
            @input="onDescriptionInput"
          />
          <span v-if="row.description.trim() && !row.key.trim()" class="description-draft-hint">填写参数名后保存说明</span>
        </template>
      </el-table-column>

      <el-table-column label="操作" width="80" align="center" fixed="right">
        <template #default="{ row, $index }">
          <el-button
            v-if="row.key.trim() || row.value.trim() || row.description.trim()"
            type="danger"
            size="small"
            text
            @click="deleteRow($index)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 批量编辑对话框 -->
    <el-dialog
      v-model="bulkEditVisible"
      title="批量编辑（JSON 对象）"
      width="640px"
      :close-on-click-modal="false"
      append-to-body
    >
      <div class="bulk-edit-tips" :class="{ 'bulk-edit-tips--plain': plain }">
        粘贴或编辑 JSON 对象，键即字段名、值即字段值。<br>
        例：<code>{"Content-Type": "application/json", "Authorization": "Bearer xxx"}</code>
      </div>
      <el-input
        v-model="bulkEditText"
        type="textarea"
        :rows="14"
        spellcheck="false"
        placeholder='{"key1": "value1", "key2": 123, "key3": true}'
        class="bulk-edit-textarea"
        :class="{ 'bulk-edit-textarea--plain': plain }"
      />
      <div v-if="bulkEditError" class="bulk-edit-error">
        <el-icon><WarningFilled /></el-icon>
        {{ bulkEditError }}
      </div>
      <template #footer>
        <el-button @click="bulkEditVisible = false">取消</el-button>
        <el-button type="primary" @click="applyBulkEdit">应用</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, watch, nextTick } from 'vue'
import { EditPen, WarningFilled } from '@element-plus/icons-vue'
import { apiCaseValueEqual } from '../utils/apiCase'
import { hasVariableReference, parseVariableJson, stringifyVariableJson } from '../utils/apiVariables'
import VariableInput from './VariableInput.vue'

const props = defineProps({
  modelValue: {
    type: Object,
    default: () => ({})
  },
  descriptions: {
    type: Object,
    default: () => ({})
  },
  plain: {
    type: Boolean,
    default: false
  }
})

const emit = defineEmits(['update:modelValue', 'update:descriptions'])

const rows = ref([])

// 创建一行空数据
const makeEmptyRow = () => ({
  key: '',
  value: '',
  type: 'string',
  description: ''
})

// 判断一行是否为"空"（空行不会被提交给后台）
const isBlankRow = (row) =>
  !row.key.trim() &&
  !row.value.trim() &&
  !row.description.trim()

// 确保末尾始终保留一行空行（让用户随时可以继续输入）
const ensureTrailingEmptyRow = () => {
  const last = rows.value[rows.value.length - 1]
  if (!last || !isBlankRow(last)) {
    rows.value.push(makeEmptyRow())
  }
}

const descriptionMap = () => {
  // Like the HTTP object, the last row wins when names are duplicated.
  const descriptions = Object.fromEntries(rows.value.filter(row => row.key.trim()).map(row => [row.key, row.description]))
  return Object.fromEntries(Object.entries(descriptions).filter(([, text]) => text !== ''))
}

// Serialize values independently: documentation must never become HTTP data.
const rowValues = () => Object.fromEntries(rows.value.filter(row => row.key.trim()).map(row => {
    try {
      let value = row.value
      if (['number', 'boolean'].includes(row.type) && hasVariableReference(value)) return [row.key, value]
      if (row.type === 'number') {
        value = parseFloat(row.value)
      } else if (row.type === 'boolean') {
        value = row.value === 'true' || row.value === '1'
      } else if (row.type === 'array' || row.type === 'object') {
        value = parseVariableJson(row.value)
      }
      return [row.key, value]
    } catch (e) {
      return [row.key, row.value]
    }
}))

const makeRow = (key, value, descriptions) => ({
  key,
  value: typeof value === 'string' ? value : stringifyVariableJson(value, 0) ?? '',
  type: Array.isArray(value) ? 'array' : typeof value,
  description: typeof descriptions[key] === 'string' ? descriptions[key] : '',
})

const syncModel = newVal => {
  const value = newVal && typeof newVal === 'object' ? newVal : {}
  // Own model echoes and save responses with identical values must preserve
  // in-progress type/text edits and descriptions on a row without a name yet.
  if (apiCaseValueEqual(rowValues(), value)) {
    ensureTrailingEmptyRow()
    return
  }
  const descriptions = { ...descriptionMap(), ...props.descriptions }
  rows.value = Object.entries(value).map(([key, item]) => makeRow(key, item, descriptions))
  ensureTrailingEmptyRow()
}
watch(() => props.modelValue, syncModel, { immediate: true, deep: true })
watch(() => props.descriptions, descriptions => {
  rows.value.forEach(row => {
    if (row.key.trim()) row.description = typeof descriptions?.[row.key] === 'string' ? descriptions[row.key] : ''
  })
}, { deep: true })

// Compatibility hook for save callers. Props are watched continuously now;
// forcing a rebuild could read an older prop while a new input is propagating.
const resetInitialization = () => ensureTrailingEmptyRow()
defineExpose({ resetInitialization })

const updateModel = () => emit('update:modelValue', rowValues())
const updateDescriptions = () => emit('update:descriptions', descriptionMap())

const onRowInput = () => {
  ensureTrailingEmptyRow()
  updateModel()
  updateDescriptions()
}
const onDescriptionInput = () => {
  ensureTrailingEmptyRow()
  updateDescriptions()
}

// 删除行（删完末尾空行不见了再补回来）
const deleteRow = (index) => {
  rows.value.splice(index, 1)
  ensureTrailingEmptyRow()
  updateModel()
  updateDescriptions()
}

// ── 批量编辑 ──
const bulkEditVisible = ref(false)
const bulkEditText = ref('')
const bulkEditError = ref('')

const openBulkEdit = () => {
  // 把当前已填的字段序列化成 JSON 给用户编辑
  const obj = rowValues()
  bulkEditText.value = Object.keys(obj).length > 0
    ? stringifyVariableJson(obj, 2)
    : '{\n  \n}'
  bulkEditError.value = ''
  bulkEditVisible.value = true
}

const applyBulkEdit = () => {
  const text = bulkEditText.value.trim()
  let parsed
  try {
    parsed = text ? parseVariableJson(text) : {}
  } catch (e) {
    bulkEditError.value = `JSON 解析失败: ${e.message}`
    return
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    bulkEditError.value = '请提供 JSON 对象（键值对），不接受数组或基本类型'
    return
  }

  // Bulk JSON describes only values. Retain documentation for unchanged names;
  // removed names disappear, and new names start without documentation.
  const descriptions = descriptionMap()
  rows.value = Object.entries(parsed).map(([key, value]) => makeRow(key, value, descriptions))

  ensureTrailingEmptyRow()
  bulkEditVisible.value = false
  bulkEditError.value = ''
  // 等下一帧 emit，避免输入框焦点状态干扰
  nextTick(() => { updateModel(); updateDescriptions() })
}
</script>

<style scoped>
.key-value-editor {
  width: 100%;
}

.editor-toolbar {
  margin-bottom: 12px;
  display: flex;
  gap: 8px;
}

.kv-table {
  width: 100%;
}

.description-draft-hint {
  display: block;
  color: var(--el-text-color-secondary);
  font-size: 11px;
  line-height: 1.5;
}

:deep(.el-input__inner),
:deep(.el-textarea__inner) {
  font-family: 'Courier New', monospace;
  font-size: 12px;
}

/* 批量编辑对话框 */
.bulk-edit-tips {
  font-size: 12px;
  color: #909399;
  margin-bottom: 8px;
  line-height: 1.6;
}

.bulk-edit-tips code {
  background: #f5f7fa;
  padding: 1px 6px;
  border-radius: 3px;
  font-family: 'SFMono-Regular', Consolas, monospace;
  font-size: 12px;
  color: #606266;
}

.bulk-edit-textarea :deep(.el-textarea__inner) {
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 13px;
  line-height: 1.6;
}

.bulk-edit-error {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #f56c6c;
}

/* Opt-in styling for the compact API request panel. */
.key-value-editor--plain .editor-toolbar {
  margin-bottom: 4px;
}

.key-value-editor--plain .editor-toolbar :deep(.el-button) {
  height: 28px;
  padding: 0 8px;
  font-size: 14px;
  font-weight: 400;
}

.key-value-editor--plain .editor-toolbar :deep(.el-icon) {
  margin-right: 4px;
}

.key-value-editor--plain .kv-table {
  --el-table-header-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-row-hover-bg-color: transparent;
  font-size: 14px;
  font-weight: 400;
}

.key-value-editor--plain :deep(.el-table__cell) {
  height: 36px;
  padding: 4px 0;
  border-right: 0;
}

.key-value-editor--plain :deep(th.el-table__cell) {
  font-weight: 500;
}

.key-value-editor--plain :deep(.cell) {
  padding: 0 8px;
  line-height: 20px;
}

.key-value-editor--plain :deep(.el-input__wrapper),
.key-value-editor--plain :deep(.el-select__wrapper) {
  min-height: 28px;
  padding: 0 8px;
  background: transparent;
  box-shadow: 0 0 0 1px transparent inset;
  font-size: 14px;
  font-weight: 400;
}

.key-value-editor--plain :deep(.el-input__inner) {
  height: 28px;
  font-family: inherit;
  font-size: 14px;
  font-weight: 400;
  line-height: 20px;
}

.key-value-editor--plain :deep(.el-input__wrapper:hover),
.key-value-editor--plain :deep(.el-select__wrapper:hover) {
  box-shadow: 0 0 0 1px var(--el-border-color) inset;
}

.key-value-editor--plain :deep(.el-input__wrapper.is-focus),
.key-value-editor--plain :deep(.el-select__wrapper.is-focused) {
  box-shadow: 0 0 0 1px var(--el-color-primary) inset;
}

.key-value-editor--plain .kv-table :deep(.el-button) {
  font-size: 14px;
  font-weight: 400;
}

.bulk-edit-tips--plain {
  font-size: 13px;
  line-height: 20px;
}

.bulk-edit-tips--plain code {
  padding: 0;
  background: transparent;
  font-family: 'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace;
}

.bulk-edit-textarea--plain :deep(.el-textarea__inner) {
  background: transparent;
  font-family: 'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 13px;
  font-weight: 400;
  line-height: 20px;
}
</style>
