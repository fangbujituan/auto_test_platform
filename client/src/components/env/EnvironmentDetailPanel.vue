<template>
  <div class="env-editor env-detail-panel">
    <header class="env-editor-heading">
      <span class="env-heading-icon"><el-icon><Connection /></el-icon></span>
      <div class="env-heading-copy">
        <div class="env-detail-name-row">
          <el-input
            v-if="isEditingName"
            ref="nameInputRef"
            v-model="editingName"
            class="env-name-input"
            aria-label="环境名称"
            :disabled="editorDisabled"
            @blur="confirmRename"
            @keyup.enter="confirmRename"
            @keydown.escape.stop.prevent="cancelRename"
          />
          <template v-else>
            <h3 class="env-heading-title" :title="draftName">{{ draftName || '未命名环境' }}</h3>
            <el-tooltip content="重命名环境" placement="top">
              <el-button class="env-rename-button" text circle aria-label="重命名环境" :disabled="editorDisabled" @click="startRename">
                <el-icon><EditPen /></el-icon>
              </el-button>
            </el-tooltip>
          </template>
        </div>
      </div>
      <div class="env-heading-meta"><span>{{ prefixCount }} 个服务地址</span><span>{{ variableCount }} 个变量</span></div>
    </header>

    <section class="env-config-section" :aria-labelledby="prefixTitleId">
      <div class="env-section-toolbar">
        <div class="env-section-title">
          <el-icon><Link /></el-icon><h4 :id="prefixTitleId">前置 URL</h4>
          <EnvironmentHelpTooltip label="前置 URL 说明" content="按模块和服务配置当前环境的请求基础地址；接口单独填写的基础地址优先。" />
          <span class="env-count">{{ prefixCount }}</span>
        </div>
        <div class="env-section-actions">
          <el-input v-model="prefixSearch" class="env-section-search" placeholder="搜索模块、服务或 URL" aria-label="搜索前置 URL" :prefix-icon="Search" clearable />
        </div>
      </div>
      <div v-if="prefixLoadError" class="env-load-error" role="alert"><span>前置 URL 加载失败，请重试。</span><el-button link type="primary" @click="prefixEditor.loadRows()">重新加载</el-button></div>
      <el-table v-else :data="filteredPrefixUrls" row-key="_key" class="env-data-table" v-loading="loadingPrefix" :row-class-name="prefixRowClass" style="width: 100%">
        <el-table-column label="模块" min-width="140">
          <template #default="{ row }">
            <el-input v-model="row.module" class="env-cell-input" placeholder="默认模块" aria-label="模块" :disabled="editorDisabled || loadingPrefix || !!prefixLoadError" spellcheck="false" @input="prefixEditor.ensureTrailingEmptyRow(row)" @blur="prefixEditor.ensureTrailingEmptyRow()" />
          </template>
        </el-table-column>
        <el-table-column label="服务" min-width="150">
          <template #default="{ row }">
            <el-input v-model="row.service" class="env-cell-input" placeholder="默认服务" aria-label="服务" :disabled="editorDisabled || loadingPrefix || !!prefixLoadError" spellcheck="false" @input="prefixEditor.ensureTrailingEmptyRow(row)" @blur="prefixEditor.ensureTrailingEmptyRow()" />
          </template>
        </el-table-column>
        <el-table-column label="前置 URL" min-width="290">
          <template #default="{ row }">
            <el-input v-model="row.url" class="env-cell-input env-code-input" placeholder="添加前置 URL" aria-label="前置 URL" :disabled="editorDisabled || loadingPrefix || !!prefixLoadError" spellcheck="false" @input="prefixEditor.ensureTrailingEmptyRow(row)" @blur="prefixEditor.ensureTrailingEmptyRow()" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="64" align="center">
          <template #default="{ row }">
            <div v-if="!prefixEditor.isBlankRow(row)" class="env-row-actions">
              <EnvironmentRowDelete label="删除前置 URL" :disabled="editorDisabled" @confirm="deletePrefixRow(row)" />
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <div class="env-empty-state">
            <el-icon><Link /></el-icon>
            <strong>{{ prefixSearch ? '没有找到匹配的服务' : '添加第一个服务地址' }}</strong>
            <p>{{ prefixSearch ? '试试其他模块、服务名称或 URL' : '按模块和服务配置前置 URL，切换环境即可复用请求。' }}</p>
          </div>
        </template>
      </el-table>
    </section>

    <section class="env-config-section" :aria-labelledby="variablesTitleId">
      <div class="env-section-toolbar">
        <div class="env-section-title">
          <span class="env-variable-symbol">{ }</span><h4 :id="variablesTitleId">环境变量</h4>
          <EnvironmentHelpTooltip label="环境变量说明" content="选择此环境时生效。通过 {{变量名}} 在请求中引用；同名环境变量优先于全局变量。" />
          <span class="env-count">{{ variableCount }}</span>
        </div>
        <div class="env-section-actions">
          <el-input v-model="variableSearch" class="env-section-search" placeholder="搜索变量名" aria-label="搜索环境变量" :prefix-icon="Search" clearable />
        </div>
      </div>
      <div v-if="variableLoadError" class="env-load-error" role="alert"><span>环境变量加载失败，请重试。</span><el-button link type="primary" @click="variableEditor.loadRows()">重新加载</el-button></div>
      <el-table v-else :data="filteredEnvVariables" row-key="_key" class="env-data-table" v-loading="loadingVars" :row-class-name="variableRowClass" style="width: 100%">
        <el-table-column label="变量名" min-width="240">
          <template #default="{ row }">
            <el-input v-model="row.name" class="env-cell-input env-code-input" placeholder="添加变量" aria-label="环境变量名" :disabled="editorDisabled || loadingVars || !!variableLoadError" spellcheck="false" @input="variableEditor.ensureTrailingEmptyRow(row)" @blur="variableEditor.ensureTrailingEmptyRow()" />
          </template>
        </el-table-column>
        <el-table-column label="变量值" min-width="340">
          <template #default="{ row }">
            <el-input
              v-model="row.value"
              class="env-cell-input env-code-input"
              placeholder="输入变量值"
              aria-label="环境变量值"
              type="text"
              :disabled="editorDisabled || loadingVars || !!variableLoadError"
              autocomplete="off"
              spellcheck="false"
              @input="variableEditor.ensureTrailingEmptyRow(row)"
              @blur="variableEditor.ensureTrailingEmptyRow()"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="64" align="center">
          <template #default="{ row }">
            <div v-if="!variableEditor.isBlankRow(row)" class="env-row-actions">
              <EnvironmentRowDelete label="删除环境变量" :disabled="editorDisabled" @confirm="deleteVarRow(row)" />
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <div class="env-empty-state">
            <el-icon><SetUp /></el-icon>
            <strong>{{ variableSearch ? '没有找到匹配的变量' : '为这个环境添加变量' }}</strong>
            <p>{{ variableSearch ? '试试其他变量名称' : '把请求中重复使用的值收在这里，让环境切换更简单。' }}</p>
          </div>
        </template>
      </el-table>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Connection, EditPen, Link, Search, SetUp } from '@element-plus/icons-vue'
import {
  getPrefixUrls,
  createPrefixUrl,
  updatePrefixUrl,
  deletePrefixUrl,
  getEnvVariablesByEnv,
  createEnvVariableByEnv,
  updateEnvVariableByEnv,
  deleteEnvVariableByEnv,
  updateEnvironment
} from '../../api/envVariable'
import { useEnvironmentRows } from '../../composables/useEnvironmentRows'
import EnvironmentRowDelete from './EnvironmentRowDelete.vue'
import EnvironmentHelpTooltip from './EnvironmentHelpTooltip.vue'

const props = defineProps({
  projectId: { type: [Number, String], required: true },
  envId: { type: [Number, String], required: true },
  envName: { type: String, default: '' },
  disabled: { type: Boolean, default: false }
})
const emit = defineEmits(['env-renamed'])
// The parent mounts a fresh editor for each environment. Keep pending requests
// tied to that instance even while another environment is being opened.
const projectId = props.projectId
const envId = props.envId
const sectionId = `env-${encodeURIComponent(String(projectId))}-${encodeURIComponent(String(envId))}`
const prefixTitleId = `${sectionId}-prefix-title`
const variablesTitleId = `${sectionId}-variables-title`
const prefixSearch = ref('')
const variableSearch = ref('')

const prefixEditor = useEnvironmentRows({
  load: () => getPrefixUrls(projectId, envId),
  create: payload => createPrefixUrl(projectId, envId, payload),
  update: (id, payload) => updatePrefixUrl(projectId, envId, id, payload),
  remove: id => deletePrefixUrl(projectId, envId, id),
  fields: ['module', 'service', 'url'],
  defaults: () => ({ module: '默认模块', service: '默认服务', url: '' }),
  trailingBlank: true,
  validate: payload => payload.url ? '' : '前置 URL 不能为空'
})
const variableEditor = useEnvironmentRows({
  load: () => getEnvVariablesByEnv(projectId, envId),
  create: payload => createEnvVariableByEnv(projectId, envId, payload),
  update: (id, payload) => updateEnvVariableByEnv(projectId, envId, id, payload),
  remove: id => deleteEnvVariableByEnv(projectId, envId, id),
  fields: ['name', 'value'],
  defaults: () => ({ name: '', value: '' }),
  trailingBlank: true,
  validate: payload => payload.name ? '' : '变量名不能为空'
})
const { rows: prefixUrls, rowCount: prefixCount, loading: loadingPrefix, loadError: prefixLoadError } = prefixEditor
const { rows: envVariables, rowCount: variableCount, loading: loadingVars, loadError: variableLoadError } = variableEditor
const filteredPrefixUrls = computed(() => {
  const query = prefixSearch.value.trim().toLowerCase()
  return prefixUrls.value.filter(row => prefixEditor.isBlankRow(row) || row._isNew || !query || [row.module, row.service, row.url].some(value => String(value || '').toLowerCase().includes(query)))
})
const filteredEnvVariables = computed(() => {
  const query = variableSearch.value.trim().toLowerCase()
  return envVariables.value.filter(row => variableEditor.isBlankRow(row) || row._isNew || !query || String(row.name || '').toLowerCase().includes(query))
})
const prefixRowClass = ({ row }) => prefixEditor.isRowDirty(row) ? 'is-dirty' : ''
const variableRowClass = ({ row }) => variableEditor.isRowDirty(row) ? 'is-dirty' : ''

const deletePrefixRow = row => prefixEditor.deleteRow(row)
const deleteVarRow = row => variableEditor.deleteRow(row)

const isEditingName = ref(false)
const editingName = ref('')
const draftName = ref(props.envName)
const savedName = ref(props.envName)
const nameInputRef = ref(null)
const savingAll = ref(false)
const currentName = computed(() => (isEditingName.value ? editingName.value : draftName.value).trim())
const nameDirty = computed(() => currentName.value !== savedName.value)
const pendingCount = computed(() => prefixEditor.pendingCount.value + variableEditor.pendingCount.value + Number(nameDirty.value))
const isDirty = computed(() => pendingCount.value > 0)
const isSaving = computed(() => savingAll.value || prefixEditor.isSaving.value || variableEditor.isSaving.value)
const editorDisabled = computed(() => props.disabled || isSaving.value)
const isLoading = computed(() => loadingPrefix.value || loadingVars.value)

async function startRename() {
  if (editorDisabled.value) return
  editingName.value = draftName.value
  isEditingName.value = true
  await nextTick()
  nameInputRef.value?.focus()
  nameInputRef.value?.select()
}
function confirmRename() {
  if (!isEditingName.value) return
  draftName.value = editingName.value.trim()
  isEditingName.value = false
}
function cancelRename() {
  if (editorDisabled.value) return
  isEditingName.value = false
  editingName.value = draftName.value
}

function validateAll() {
  if (isSaving.value || isLoading.value) return false
  if (!currentName.value) {
    ElMessage.warning('环境名称不能为空')
    return false
  }
  if (!prefixEditor.validateAll()) {
    prefixSearch.value = ''
    return false
  }
  if (!variableEditor.validateAll()) {
    variableSearch.value = ''
    return false
  }
  return true
}

async function saveAll() {
  // The parent's disabled prop locks editing during a multi-panel save without
  // blocking its programmatic save calls into each cached editor.
  if (!validateAll()) return false
  const nextName = currentName.value
  confirmRename()
  savingAll.value = true
  try {
    if (!(await prefixEditor.saveAll())) return false
    if (!(await variableEditor.saveAll())) return false
    if (nextName !== savedName.value) {
      await updateEnvironment(projectId, envId, { name: nextName })
      savedName.value = nextName
      draftName.value = nextName
      emit('env-renamed', envId, nextName)
    }
    return true
  } catch {
    // The request interceptor reports the error; preserve the local name draft.
    return false
  } finally {
    savingAll.value = false
  }
}

onMounted(() => {
  prefixEditor.loadRows()
  variableEditor.loadRows()
})
defineExpose({ validateAll, saveAll, isDirty, pendingCount, isSaving, isLoading })
</script>

<style scoped>
.env-detail-name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  min-width: 0;
}
.env-detail-name-row .env-heading-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.env-name-input { width: min(320px, 100%); }
.env-rename-button { color: var(--el-text-color-secondary); flex-shrink: 0; }
.env-heading-meta { display: flex; gap: 14px; flex-wrap: wrap; }
.env-variable-symbol { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 16px; font-weight: 600; }
.env-load-error { padding: 24px; display: flex; gap: 12px; align-items: center; justify-content: center; color: var(--el-text-color-secondary); font-size: 13px; }
@media (max-width: 960px) {
  .env-heading-meta { display: none; }
}
</style>
