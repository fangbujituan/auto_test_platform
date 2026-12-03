<template>
  <aside class="script-templates" aria-label="前置脚本常用模板">
    <div class="templates-heading"><strong>常用模板</strong><span>{{ apiScriptTemplates.length }} 个模板</span></div>
    <el-input v-if="!selectedTemplate" v-model="search" size="small" placeholder="搜索模板" aria-label="搜索脚本模板" clearable :prefix-icon="Search" />
    <div v-if="!selectedTemplate" class="template-list">
      <button v-for="item in filteredTemplates" :key="item.id" type="button" class="template-item"
        :class="{ 'is-selected': selectedId === item.id }" :aria-pressed="selectedId === item.id" @click="selectedId = item.id">
        <el-icon class="template-icon"><component :is="icons[item.icon]" /></el-icon>
        <span class="template-copy"><strong>{{ item.title }}</strong><span>{{ item.description }}</span></span>
        <el-icon class="template-arrow"><ArrowRight /></el-icon>
      </button>
      <p v-if="!filteredTemplates.length" class="template-empty">没有匹配的模板，试试其他关键词</p>
    </div>
    <div v-if="selectedTemplate" class="template-preview">
      <button type="button" class="template-back" @click="selectedId = ''"><el-icon><ArrowLeft /></el-icon>返回模板列表</button>
      <div class="preview-heading"><strong>{{ selectedTemplate.title }}</strong><span>Python</span></div>
      <p class="template-description">{{ selectedTemplate.description }}</p>
      <div v-if="selectedId === 'wait'" class="template-field">
        <label>等待时长（毫秒）</label>
        <el-input-number v-model="waitMs" :min="0" :max="300000" :step="100" :precision="0" controls-position="right" size="small" aria-label="等待时长（毫秒）" />
      </div>
      <div v-if="selectedId === 'database'" class="template-field">
        <label>数据库连接</label>
        <el-select v-model="connectionId" placeholder="选择项目数据库连接" size="small" :loading="connectionsLoading" aria-label="模板数据库连接">
          <el-option v-for="connection in availableConnections" :key="connection.id" :value="connection.id" :label="connection.name || String(connection.id)" />
        </el-select>
        <p v-if="connectionsError" class="template-error" role="alert">连接列表加载失败。<button type="button" @click="loadConnections">重试</button></p>
        <p v-else-if="!connectionsLoading && !availableConnections.length" class="template-note">暂无可用连接，请先由管理员配置项目数据库连接。</p>
      </div>
      <pre class="template-code" aria-label="模板代码预览"><code>{{ previewCode }}</code></pre>
      <p v-if="selectedTemplate.hint" class="template-note">{{ selectedTemplate.hint }}</p>
    </div>
    <div v-if="selectedTemplate" class="template-footer">
      <el-button class="template-insert" type="primary" plain size="small" :disabled="!canInsert" @click="$emit('insert', previewCode)"><el-icon><Plus /></el-icon>插入模板</el-button>
      <span class="insert-hint">追加到脚本末尾，保留已有代码</span>
    </div>
  </aside>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, Clock, Coin, Document, EditPen, Key, Lock, Plus, Refresh, Search, SetUp } from '@element-plus/icons-vue'
import { getScriptDatabaseConnections } from '../api/api'
import { apiScriptTemplates, scriptTemplateCode } from '../utils/apiScriptTemplates'

const props = defineProps({
  projectId: { type: [Number, String], default: null },
  databaseConnections: { type: Array, default: null },
})
defineEmits(['insert'])
const icons = { Clock, Coin, Document, EditPen, Key, Lock, Refresh, SetUp }
const search = ref('')
const selectedId = ref('')
const waitMs = ref(500)
const connectionId = ref('')
const fetchedConnections = ref([])
const connectionsLoading = ref(false)
const connectionsError = ref(false)
const connectionsLoaded = ref(false)
let loadVersion = 0
const filteredTemplates = computed(() => {
  const query = search.value.trim().toLowerCase()
  return apiScriptTemplates.filter(item => `${item.title} ${item.description}`.toLowerCase().includes(query))
})
const selectedTemplate = computed(() => apiScriptTemplates.find(item => item.id === selectedId.value))
const availableConnections = computed(() => (props.databaseConnections ?? fetchedConnections.value).filter(item => item.enabled !== false))
const previewCode = computed(() => selectedTemplate.value ? scriptTemplateCode(selectedTemplate.value, { waitMs: waitMs.value, connectionId: connectionId.value }) : '')
const canInsert = computed(() => selectedTemplate.value && (selectedId.value === 'database'
  ? availableConnections.value.some(item => item.id === connectionId.value) && !connectionsLoading.value && !connectionsError.value
  : selectedId.value !== 'wait' || (Number.isFinite(waitMs.value) && waitMs.value >= 0 && waitMs.value <= 300000)))

watch(availableConnections, items => {
  if (!items.some(item => item.id === connectionId.value)) connectionId.value = items[0]?.id ?? ''
}, { immediate: true })

async function loadConnections() {
  const version = ++loadVersion
  if (props.databaseConnections !== null || !props.projectId) return
  connectionsLoading.value = true
  connectionsError.value = false
  try {
    const response = await getScriptDatabaseConnections(props.projectId)
    if (version !== loadVersion) return
    fetchedConnections.value = response.data || []
    connectionsLoaded.value = true
  } catch {
    if (version === loadVersion) connectionsError.value = true
  } finally {
    if (version === loadVersion) connectionsLoading.value = false
  }
}
watch(() => [props.projectId, props.databaseConnections], () => {
  loadVersion += 1
  fetchedConnections.value = []
  connectionsLoaded.value = false
  connectionsLoading.value = false
  connectionsError.value = false
  if (selectedId.value === 'database') loadConnections()
})
watch(selectedId, id => {
  if (id === 'database' && !connectionsLoaded.value && !connectionsLoading.value) loadConnections()
})
</script>

<style scoped>
.script-templates { display: flex; flex-direction: column; min-width: 0; max-height: 420px; box-sizing: border-box; padding: 14px; background: var(--el-fill-color-lighter); border: 1px solid var(--el-border-color-light); border-radius: 8px; }
.templates-heading, .preview-heading { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; font-size: 13px; color: var(--el-text-color-primary); }
.templates-heading > span, .preview-heading > span { color: var(--el-text-color-secondary); font-size: 11px; font-weight: 400; }
.template-list { display: flex; flex-direction: column; gap: 4px; min-height: 0; max-height: 330px; overflow: auto; margin: 10px -4px 0; padding: 0 4px; }
.template-item { flex-shrink: 0; }
.template-item { display: flex; align-items: center; gap: 10px; width: 100%; padding: 9px 8px; border: 1px solid transparent; border-radius: 6px; text-align: left; cursor: pointer; background: transparent; color: var(--el-text-color-regular); font: inherit; }
.template-item:hover { background: var(--el-fill-color); }
.template-item.is-selected { border-color: var(--el-color-primary-light-7); background: var(--el-color-primary-light-9); }
.template-item:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: -2px; }
.template-icon { font-size: 17px; color: var(--app-accent-text, var(--el-color-primary)); flex: 0 0 auto; }
.template-copy { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.template-copy strong { font-size: 12px; font-weight: 500; }
.template-copy > span { font-size: 11px; color: var(--el-text-color-secondary); line-height: 1.4; }
.template-arrow { margin-left: auto; font-size: 11px; color: var(--el-text-color-secondary); }
.template-preview { min-height: 0; overflow-y: auto; padding-top: 10px; border-top: 1px solid var(--el-border-color-light); }
.template-footer { flex-shrink: 0; padding-top: 10px; }
.template-back { display: flex; gap: 4px; align-items: center; padding: 0; margin: 0 0 18px; border: 0; background: none; cursor: pointer; color: var(--el-text-color-secondary); font: inherit; font-size: 12px; }
.template-back:hover { color: var(--el-color-primary); }
.template-description { margin: 0 0 12px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.preview-heading { margin-bottom: 10px; }
.template-field { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }
.template-field label { color: var(--el-text-color-regular); font-size: 12px; }
.template-field :deep(.el-input-number) { width: 100%; }
.template-code { padding: 10px; margin: 0 0 10px; max-height: 130px; overflow: auto; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 5px; color: var(--el-text-color-regular); font: 11px/1.7 'SFMono-Regular', Menlo, Consolas, monospace; tab-size: 4; }
.template-note, .template-empty, .template-error { margin: 6px 0 10px; font-size: 11px; color: var(--el-text-color-secondary); line-height: 1.6; }
.template-error { color: var(--el-color-danger); }
.template-error button { background: none; border: 0; color: var(--el-color-primary); font: inherit; cursor: pointer; }
.template-insert { width: 100%; }
.template-insert .el-icon { margin-right: 5px; }
.insert-hint { display: block; margin-top: 7px; text-align: center; font-size: 11px; color: var(--el-text-color-secondary); }
</style>
