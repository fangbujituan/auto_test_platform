<template>
  <el-dialog
    :model-value="visible"
    title="环境管理"
    width="var(--env-dialog-width, min(1440px, calc(100vw - 64px)))"
    top="var(--env-dialog-top, 5vh)"
    :fullscreen="fullscreen"
    :show-close="false"
    :close-on-click-modal="false"
    :close-on-press-escape="!busy"
    :before-close="requestClose"
    destroy-on-close
    class="env-manager-dialog"
  >
    <template #header>
      <div class="env-workspace-header">
        <div class="env-workspace-title">
          <span class="env-workspace-mark"><el-icon><SetUp /></el-icon></span>
          <div class="env-heading-title-row">
            <h2>环境管理</h2>
            <EnvironmentHelpTooltip label="环境管理说明" content="此处配置仅在当前项目内生效。切换面板会保留草稿，底部保存会提交所有面板的修改。" />
          </div>
        </div>
        <div class="env-workspace-controls">
          <el-button text :aria-label="fullscreen ? '退出全屏' : '全屏显示'" :title="fullscreen ? '退出全屏' : '全屏显示'" @click="fullscreen = !fullscreen">
            <el-icon><FullScreen /></el-icon>
          </el-button>
          <el-button text aria-label="关闭环境管理" title="关闭环境管理" :disabled="busy" @click="requestClose()">
            <el-icon><Close /></el-icon>
          </el-button>
        </div>
      </div>
    </template>

    <div class="env-manager-body">
      <aside class="env-nav" aria-label="环境配置导航">
        <div class="env-nav-scroll">
          <div class="env-nav-section">
            <div class="env-nav-section-title">全局配置</div>
            <button class="env-nav-item" :class="{ active: activePanel === 'globalVariables' }" :aria-current="activePanel === 'globalVariables' ? 'page' : undefined" :disabled="busy" @click="selectPanel('globalVariables')">
              <span class="env-nav-symbol"><el-icon><Collection /></el-icon></span>
              <span class="env-nav-item-copy"><strong>全局变量</strong></span>
              <span v-if="hasPending('globalVariables')" class="env-nav-draft-dot" title="有未保存的修改" aria-label="有未保存的修改" />
            </button>
            <button class="env-nav-item" :class="{ active: activePanel === 'globalParams' }" :aria-current="activePanel === 'globalParams' ? 'page' : undefined" :disabled="busy" @click="selectPanel('globalParams')">
              <span class="env-nav-symbol"><el-icon><Operation /></el-icon></span>
              <span class="env-nav-item-copy"><strong>全局参数</strong></span>
              <span v-if="hasPending('globalParams')" class="env-nav-draft-dot" title="有未保存的修改" aria-label="有未保存的修改" />
            </button>
          </div>

          <div class="env-nav-section env-nav-environments">
            <div class="env-nav-section-title">我的环境 <span class="env-nav-count">{{ environments.length }}</span></div>
            <el-input v-model="environmentSearch" class="env-nav-search" placeholder="搜索环境" aria-label="搜索环境" :prefix-icon="Search" clearable />
            <div v-if="loadingEnvironments" class="env-nav-feedback" role="status">正在加载环境…</div>
            <div v-else-if="environmentLoadError" class="env-nav-feedback" role="alert">
              环境加载失败
              <el-button link type="primary" @click="loadEnvironments">重新加载</el-button>
            </div>
            <template v-else>
              <div v-for="env in filteredEnvironments" :key="env.id" class="env-nav-environment" :class="{ active: activePanel === 'env' && sameId(selectedEnvId, env.id) }">
                <button class="env-nav-item" :aria-current="activePanel === 'env' && sameId(selectedEnvId, env.id) ? 'page' : undefined" :disabled="busy" @click="selectEnv(env)">
                  <span class="env-avatar" :style="{ '--env-color': getEnvColor(env.name) }">{{ getEnvInitial(env.name) }}</span>
                  <span class="env-nav-name" :title="env.name">{{ env.name }}</span>
                  <span v-if="hasPending(environmentKey(env.id))" class="env-nav-draft-dot" title="有未保存的修改" aria-label="有未保存的修改" />
                  <span v-if="sameId(currentEnvId, env.id)" class="env-current-dot" title="当前请求使用的环境" aria-label="当前使用" />
                </button>
                <el-button class="env-delete-button" text :disabled="busy" :aria-label="`删除环境 ${env.name}`" :title="`删除环境 ${env.name}`" @click="confirmDeleteEnv(env)"><el-icon><Delete /></el-icon></el-button>
              </div>
              <div v-if="!filteredEnvironments.length" class="env-nav-feedback">{{ environmentSearch ? '没有匹配的环境' : '还没有环境，创建一个开始吧' }}</div>
            </template>
          </div>
        </div>
        <div class="env-nav-bottom">
          <el-button class="env-create-button" :disabled="busy || loadingEnvironments" :icon="Plus" @click="handleAddEnv">新建环境</el-button>
        </div>
      </aside>

      <main class="env-content" aria-label="配置编辑区" :aria-busy="saving || Boolean(editorRef?.isLoading)">
        <el-skeleton v-if="initializing" :rows="8" animated class="env-initial-loading" />
        <template v-else>
          <div v-for="panel in visitedPanels" v-show="panel.key === activeEditorKey" :key="`${workspaceVersion}-${panel.key}`" class="env-cached-panel">
            <component
              :is="panelComponents[panel.kind]"
              :ref="editorRefFor(panel.key)"
              :project-id="projectId"
              v-bind="panel.kind === 'env' ? { envId: panel.envId, envName: environmentName(panel.envId) } : {}"
              :disabled="saving || managing"
              @env-renamed="handleEnvRenamed"
            />
          </div>
        </template>
      </main>
    </div>

    <template #footer>
      <div class="env-workspace-footer">
        <div class="env-save-status" :class="{ 'is-pending': pendingCount > 0 }" role="status" aria-live="polite">
          <span class="env-status-dot" />
          <span v-if="busy">正在处理，请稍候…</span>
          <span v-else-if="isLoading">正在读取配置…</span>
          <span v-else-if="pendingCount">{{ pendingCount }} 项修改待保存</span>
          <span v-else>暂无未保存的修改</span>
        </div>
        <div class="env-footer-actions">
          <el-button :disabled="busy || isLoading" @click="handleSave(true)">保存并关闭</el-button>
          <el-button type="primary" :aria-busy="saving" @click="handleSave(false)">保存修改</el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, shallowReactive, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Close, Search, SetUp, FullScreen, Collection, Operation, Delete } from '@element-plus/icons-vue'
import { getEnvironments, createEnvironment, deleteEnvironment } from '../api/envVariable'
import GlobalVariablesPanel from './env/GlobalVariablesPanel.vue'
import GlobalParamsPanel from './env/GlobalParamsPanel.vue'
import EnvironmentDetailPanel from './env/EnvironmentDetailPanel.vue'
import EnvironmentHelpTooltip from './env/EnvironmentHelpTooltip.vue'
import './env/environment-workspace.css'

const props = defineProps({
  visible: { type: Boolean, default: false },
  projectId: { type: [Number, String], required: true },
  currentEnvId: { type: [Number, String, null], default: null }
})
const emit = defineEmits(['update:visible', 'env-changed'])
const activePanel = ref('globalVariables')
const selectedEnvId = ref(null)
const environments = ref([])
const environmentSearch = ref('')
const loadingEnvironments = ref(false)
const environmentLoadError = ref(false)
const visitedPanels = ref([])
const editorRefs = shallowReactive(new Map())
const refCallbacks = new Map()
const workspaceVersion = ref(0)
const panelComponents = { globalVariables: GlobalVariablesPanel, globalParams: GlobalParamsPanel, env: EnvironmentDetailPanel }
const environmentKey = id => `env-${id}`
const activeEditorKey = computed(() => activePanel.value === 'env' ? environmentKey(selectedEnvId.value) : activePanel.value)
const editorRef = computed(() => editorRefs.get(activeEditorKey.value))
const editorEntries = computed(() => visitedPanels.value
  .map(panel => ({ panel, editor: editorRefs.get(panel.key) }))
  .filter(entry => entry.editor))
const saving = ref(false)
const managing = ref(false)
const navigating = ref(false)
const fullscreen = ref(false)
const initializing = ref(false)
const busy = computed(() => initializing.value || saving.value || managing.value || navigating.value || editorEntries.value.some(({ editor }) => editor.isSaving))
const isLoading = computed(() => loadingEnvironments.value || editorEntries.value.some(({ editor }) => editor.isLoading))
const pendingCount = computed(() => editorEntries.value.reduce((count, { editor }) => count + (editor.pendingCount || 0), 0))
const filteredEnvironments = computed(() => {
  const query = environmentSearch.value.trim().toLowerCase()
  return environments.value.filter(env => env.name.toLowerCase().includes(query))
})
const sameId = (a, b) => a != null && b != null && String(a) === String(b)
const environmentName = id => environments.value.find(env => sameId(env.id, id))?.name || ''
const hasPending = key => Boolean(editorRefs.get(key)?.isDirty)
const getEnvInitial = name => (/^[a-z]/i.test(name) ? name.slice(0, 2) : name.slice(0, 1)).toUpperCase()
const getEnvColor = name => {
  const colors = ['var(--app-accent-text, var(--el-color-primary))', '#8b67bd', '#32978b', '#b9823b']
  return colors[Array.from(name).reduce((sum, char) => sum + char.charCodeAt(0), 0) % colors.length]
}
let loadSequence = 0

function editorRefFor(key) {
  if (!refCallbacks.has(key)) {
    const version = workspaceVersion.value
    refCallbacks.set(key, instance => {
      if (version !== workspaceVersion.value) return
      if (instance) editorRefs.set(key, instance)
      else editorRefs.delete(key)
    })
  }
  return refCallbacks.get(key)
}

function resetEditors() {
  workspaceVersion.value += 1
  visitedPanels.value = []
  editorRefs.clear()
  refCallbacks.clear()
}

function activatePanel(kind, envId = null) {
  const key = kind === 'env' ? environmentKey(envId) : kind
  if (!visitedPanels.value.some(panel => panel.key === key)) visitedPanels.value.push({ key, kind, envId })
  activePanel.value = kind
  if (kind === 'env') selectedEnvId.value = envId
}

async function loadEnvironments() {
  const sequence = ++loadSequence
  loadingEnvironments.value = true
  environmentLoadError.value = false
  try {
    const res = await getEnvironments(props.projectId)
    if (sequence !== loadSequence) return false
    environments.value = res.data || []
    return true
  } catch {
    if (sequence === loadSequence) environmentLoadError.value = true
    return false
  } finally {
    if (sequence === loadSequence) loadingEnvironments.value = false
  }
}

async function saveWorkspace() {
  const version = workspaceVersion.value
  if (isLoading.value) return false
  const pending = editorEntries.value.filter(({ editor }) => editor.isDirty)
  if (!pending.length) return true
  saving.value = true
  let changed = false
  try {
    // Check every draft before the first write, including panels out of view.
    for (const { panel, editor } of pending) {
      if (!editor.validateAll()) {
        activatePanel(panel.kind, panel.envId)
        return false
      }
    }
    for (const { panel, editor } of pending) {
      let saved = false
      try {
        saved = await editor.saveAll()
      } catch {
        // API errors are reported by the shared request interceptor.
      }
      if (version !== workspaceVersion.value) return false
      changed ||= Boolean(saved)
      if (!saved || editor.isDirty) {
        activatePanel(panel.kind, panel.envId)
        return false
      }
    }
    return pendingCount.value === 0
  } finally {
    if (changed && version === workspaceVersion.value) emit('env-changed')
    saving.value = false
  }
}

async function mayClose() {
  if (busy.value || navigating.value) return false
  if (!pendingCount.value) return true
  const version = workspaceVersion.value
  navigating.value = true
  try {
    await ElMessageBox.confirm('有未保存的修改，是否保存所有面板的修改后关闭？', '保存所有修改', {
      confirmButtonText: '保存并关闭', cancelButtonText: '放弃修改',
      distinguishCancelAndClose: true, closeOnClickModal: false, type: 'warning',
      customClass: 'env-manager-confirm'
    })
    return version === workspaceVersion.value && await saveWorkspace()
  } catch (action) {
    return action === 'cancel' && version === workspaceVersion.value
  } finally {
    navigating.value = false
  }
}

function selectPanel(panel) {
  if (busy.value || activePanel.value === panel) return
  activatePanel(panel)
}

function setSelectedEnv(env) {
  activatePanel('env', env.id)
}

function selectEnv(env) {
  if (busy.value || (activePanel.value === 'env' && sameId(selectedEnvId.value, env.id))) return
  setSelectedEnv(env)
}

async function handleAddEnv() {
  if (busy.value) return
  try {
    const { value } = await ElMessageBox.prompt('为新环境起一个容易识别的名字', '新建环境', {
      confirmButtonText: '创建环境', cancelButtonText: '取消', inputPlaceholder: '例如：开发环境、预发布环境',
      inputPattern: /\S+/, inputErrorMessage: '环境名称不能为空',
      customClass: 'env-manager-confirm'
    })
    managing.value = true
    const res = await createEnvironment(props.projectId, { name: value.trim() })
    await loadEnvironments()
    environmentSearch.value = ''
    if (res.data) setSelectedEnv(res.data)
    ElMessage.success('环境已创建')
    emit('env-changed')
  } catch {
    // Cancellation is expected; request errors are displayed by the API interceptor.
  } finally {
    managing.value = false
  }
}

function handleEnvRenamed(envId, newName) {
  const env = environments.value.find(item => sameId(item.id, envId))
  if (env) env.name = newName
}

async function confirmDeleteEnv(env) {
  if (busy.value) return
  try {
    await ElMessageBox.confirm(`删除「${env.name}」后，其中的前置 URL 和环境变量也会被删除。`, '删除环境', {
      confirmButtonText: '删除环境', cancelButtonText: '取消', type: 'warning',
      customClass: 'env-manager-confirm'
    })
    managing.value = true
    await deleteEnvironment(props.projectId, env.id)
    environments.value = environments.value.filter(item => !sameId(item.id, env.id))
    const key = environmentKey(env.id)
    visitedPanels.value = visitedPanels.value.filter(panel => panel.key !== key)
    editorRefs.delete(key)
    refCallbacks.delete(key)
    if (sameId(selectedEnvId.value, env.id)) {
      selectedEnvId.value = null
      if (activePanel.value === 'env') activatePanel('globalVariables')
    }
    ElMessage.success('环境已删除')
    emit('env-changed')
  } catch {
    // Cancellation is expected; request errors are displayed by the API interceptor.
  } finally {
    managing.value = false
  }
}

async function requestClose(done) {
  const version = workspaceVersion.value
  if (!await mayClose() || version !== workspaceVersion.value) return
  if (typeof done === 'function') done()
  emit('update:visible', false)
}

async function handleSave(closeAfterSave) {
  if (saving.value) {
    ElMessage.info('正在保存，请稍候')
    return
  }
  if (initializing.value || isLoading.value) {
    ElMessage.info('配置加载中，请稍后保存')
    return
  }
  if (busy.value) {
    ElMessage.info('正在处理，请稍后保存')
    return
  }
  const version = workspaceVersion.value
  const hadChanges = Boolean(pendingCount.value)
  if (!await saveWorkspace() || version !== workspaceVersion.value) return
  if (hadChanges) ElMessage.success('修改已保存')
  else if (!closeAfterSave) ElMessage.info('暂无需要保存的修改')
  if (closeAfterSave) emit('update:visible', false)
}

let initializationSequence = 0
// Containers can protect route changes and reloads without reaching into editor state.
defineExpose({ mayClose, hasUnsavedChanges: computed(() => busy.value || pendingCount.value > 0) })
watch(() => [props.visible, props.projectId], async ([visible]) => {
  const sequence = ++initializationSequence
  resetEditors()
  if (!visible) { loadSequence += 1; initializing.value = false; return }
  initializing.value = true
  environmentSearch.value = ''
  selectedEnvId.value = null
  activePanel.value = 'globalVariables'
  environments.value = []
  const loaded = await loadEnvironments()
  if (sequence !== initializationSequence || !props.visible) return
  if (loaded) {
    const target = environments.value.find(env => sameId(env.id, props.currentEnvId)) || environments.value[0]
    if (target) setSelectedEnv(target)
  }
  if (!visitedPanels.value.length) activatePanel('globalVariables')
  initializing.value = false
}, { immediate: true })
</script>
