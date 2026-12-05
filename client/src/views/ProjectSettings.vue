<template>
  <MainLayout>
    <div class="project-settings-layout">
      <ProjectSidebar active-module="settings" :project-id="projectId" :project-name="projectName" />
      <aside class="settings-navigation" aria-label="项目设置导航">
        <div class="navigation-heading"><el-icon><Setting /></el-icon><h1>项目设置</h1></div>
        <p class="navigation-caption">管理项目，让协作更有序</p>
        <div v-for="group in navigation" :key="group.title" class="navigation-group">
          <span class="group-label">{{ group.title }}</span>
          <button v-for="item in group.items" :key="item.key" :class="['navigation-item', { active: activePanel === item.key }]"
            :aria-current="activePanel === item.key ? 'page' : undefined" @click="selectPanel(item.key)">
            <el-icon><component :is="item.icon" /></el-icon><span>{{ item.label }}</span>
            <span v-if="dirty && ['basic', 'execution'].includes(item.key)" class="draft-dot" aria-label="有未保存的设置" />
          </button>
        </div>
        <div class="navigation-note"><el-icon><Lock /></el-icon><span>配置仅对当前项目生效</span></div>
      </aside>

      <main class="settings-main" v-loading="loading" aria-label="项目设置内容">
        <div v-if="loadError" class="settings-load-error" role="alert">
          <el-icon><Warning /></el-icon><h2>暂时无法加载项目设置</h2><p>{{ loadError }}</p>
          <el-button type="primary" @click="loadSettings">重新加载</el-button>
        </div>
        <template v-else-if="snapshot">
          <header class="page-heading">
            <div><div class="page-eyebrow">项目设置 <span>/</span> {{ panelMeta.label }}</div><h2>{{ panelMeta.label }}</h2><p>{{ panelMeta.description }}</p></div>
            <span class="permission-label"><el-icon><Lock /></el-icon> 项目负责人</span>
          </header>
          <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" show-icon class="save-error">
            <template v-if="conflict" #default><el-button link type="primary" @click="reloadSettings">重新加载最新设置</el-button></template>
          </el-alert>

          <template v-if="activePanel === 'basic'">
            <section class="project-overview">
              <span class="project-avatar" :style="{ backgroundColor: draft.color }"><el-icon><component :is="iconMap[draft.icon] || FolderOpened" /></el-icon></span>
              <div class="project-overview-copy"><h3>{{ snapshot.project.name }}</h3><p>项目 ID · {{ snapshot.project.id }} <span class="overview-divider">/</span> 创建于 {{ dateOnly(snapshot.project.created_at) }}</p></div>
              <el-tag :type="snapshot.project.status === 1 ? 'success' : 'warning'" effect="light">{{ snapshot.project.status === 1 ? '执行已启用' : 'API 执行已暂停' }}</el-tag>
            </section>
            <div class="resource-stats" aria-label="项目资源统计">
              <button v-for="resource in resources" :key="resource.key" @click="openModule(resource.route)"><span class="resource-label"><el-icon><component :is="resource.icon" /></el-icon>{{ resource.label }}</span><strong>{{ snapshot.stats[resource.key] ?? 0 }}</strong><el-icon class="resource-arrow"><ArrowRight /></el-icon></button>
            </div>
            <section class="settings-card">
              <div class="card-heading"><h3>基本信息</h3><p>清晰的名称与简介，帮助成员快速了解这个项目。</p></div>
              <div class="settings-row"><div class="row-label"><label for="project-settings-name">项目名称 <span class="required">*</span></label><p>在项目列表和项目切换器中显示</p></div><div class="row-control"><el-input id="project-settings-name" v-model="draft.name" :disabled="!canManage || busy" maxlength="100" show-word-limit placeholder="为项目取一个易于识别的名称" /><p v-if="validationError" class="field-error" role="alert">{{ validationError }}</p></div></div>
              <div class="settings-row align-start"><div class="row-label"><label for="project-settings-description">项目简介</label><p>记录项目目标、范围或协作约定</p></div><div class="row-control"><el-input id="project-settings-description" v-model="draft.description" :disabled="!canManage || busy" type="textarea" :rows="4" maxlength="2000" show-word-limit placeholder="例如：维护核心业务接口，沉淀回归用例，跟进需求与缺陷。" /></div></div>
              <div class="settings-row align-start"><div class="row-label"><span>项目标识</span><p>选择图标与颜色，快速识别项目</p></div><div class="row-control identity-control"><div class="icon-options"><button v-for="option in iconOptions" :key="option.value" :class="{ selected: draft.icon === option.value }" :aria-label="option.label" :aria-pressed="draft.icon === option.value" :disabled="!canManage || busy" @click="draft.icon = option.value"><el-icon><component :is="option.icon" /></el-icon></button></div><div class="color-options"><button v-for="color in colors" :key="color.value" :style="{ backgroundColor: color.value }" :class="{ selected: draft.color.toLowerCase() === color.value }" :aria-label="color.label" :aria-pressed="draft.color.toLowerCase() === color.value" :disabled="!canManage || busy" @click="draft.color = color.value"><el-icon v-if="draft.color.toLowerCase() === color.value"><Check /></el-icon></button></div></div></div>
              <div class="settings-row"><div class="row-label"><span>项目 ID</span><p>项目的唯一标识，不可修改</p></div><div class="row-control readonly-value"><code>{{ snapshot.project.id }}</code><el-button text size="small" :icon="CopyDocument" @click="copyProjectId">复制</el-button></div></div>
            </section>
          </template>

          <ProjectMembersPanel v-else-if="activePanel === 'members'" :key="projectId" :project-id="projectId" :can-manage="canManage" @changed="refreshResources" />

          <template v-else-if="activePanel === 'environments'">
            <section class="settings-card">
              <div class="card-heading heading-with-action"><div><h3>项目环境 <span class="count-badge">{{ snapshot.environments.length }}</span></h3><p>统一维护各环境的前置 URL 和变量，在调试时按需切换。</p></div><el-button v-if="canManage" type="primary" :icon="Operation" @click="environmentVisible = true">管理环境与变量</el-button></div>
              <div v-if="snapshot.environments.length" class="environment-grid"><article v-for="environment in snapshot.environments" :key="environment.id" class="environment-card"><span class="environment-icon"><el-icon><Monitor /></el-icon></span><div><h4>{{ environment.name }}</h4><span>环境 ID · {{ environment.id }}</span></div><el-tag v-if="Number(environment.id) === Number(snapshot.settings.default_environment_id)" size="small" effect="plain">默认</el-tag></article></div>
              <el-empty v-else description="还没有环境，添加一个开发或测试环境开始吧" :image-size="90" />
              <div class="card-footnote"><el-icon><InfoFilled /></el-icon> 默认环境在「接口执行」中设置，单次调试可以选择其他环境。</div>
            </section>
            <div class="capability-grid"><section class="settings-card capability-card"><el-icon><Collection /></el-icon><h3>全局变量</h3><p>在项目内复用公共变量，减少重复维护；环境变量可以覆盖同名值。</p></section><section class="settings-card capability-card"><el-icon><Operation /></el-icon><h3>全局请求头</h3><p>统一维护公共 Header，接口自身的同名请求头优先。</p></section></div>
          </template>

          <template v-else-if="activePanel === 'execution'">
            <div class="context-notice"><el-icon><InfoFilled /></el-icon><span>为接口调试设置统一的默认值；请求中显式指定的配置优先。</span></div>
            <section class="settings-card">
              <div class="card-heading"><h3>接口执行默认值</h3><p>减少每次调试的重复配置，让项目使用一致的请求策略。</p></div>
              <div class="settings-row"><div class="row-label"><label for="project-default-environment">默认环境</label><p>进入接口管理时自动选择</p></div><div class="row-control"><el-select id="project-default-environment" v-model="draft.default_environment_id" :disabled="!canManage || busy" placeholder="不使用环境" class="full-width"><el-option :value="0" label="不使用环境" /><el-option v-for="environment in snapshot.environments" :key="environment.id" :value="Number(environment.id)" :label="environment.name" /></el-select></div></div>
              <div class="settings-row"><div class="row-label"><label for="project-request-timeout">请求超时</label><p>单次 HTTP 请求的最长等待时间</p></div><div class="row-control"><div class="inline-control"><el-input-number id="project-request-timeout" v-model="draft.request_timeout" :disabled="!canManage || busy" :min="1" :max="300" :precision="0" controls-position="right" /><span>秒</span></div><p class="control-hint">可设置 1–300 秒，默认 30 秒。</p></div></div>
              <div class="settings-row"><div class="row-label"><span id="redirect-label">跟随重定向</span><p>允许请求自动跳转至响应中的 Location</p></div><div class="row-control switch-control"><el-switch v-model="draft.follow_redirects" :disabled="!canManage || busy" aria-labelledby="redirect-label" /><span>{{ draft.follow_redirects ? '已开启' : '已关闭' }}</span></div></div>
            </section>
            <section class="settings-card execution-note"><el-icon><Lock /></el-icon><div><h3>保留单次请求的控制权</h3><p>可在接口调试中切换环境。已有用例或请求中明确设置的超时与跳转策略会继续生效。</p></div></section>
          </template>

          <template v-else-if="activePanel === 'data'">
            <section class="settings-card"><div class="card-heading"><h3>配置与项目资源</h3><p>导出当前已保存的项目配置，或前往文件中心管理测试附件。</p></div><div class="settings-row"><div class="row-label wide-label"><span>导出项目配置</span><p>JSON 格式，包含基本信息和接口执行默认值。<br />不包含用例、成员资料、变量值或密钥。</p></div><el-button :icon="Download" @click="exportConfiguration">导出配置</el-button></div><div class="settings-row"><div class="row-label wide-label"><span>项目文件</span><p>统一管理需求附件、测试资料和其他项目文件。</p></div><el-button :icon="FolderOpened" @click="openFiles">打开文件中心</el-button></div></section>
            <section class="settings-card"><div class="card-heading"><h3>执行状态</h3><p>控制 API 执行入口，历史记录与项目资料仍可查看和编辑。</p></div><div class="settings-row"><div class="row-label wide-label"><span>{{ snapshot.project.status === 1 ? '暂停 API 执行' : '恢复 API 执行' }}</span><p>{{ snapshot.project.status === 1 ? '暂停后，项目 API 执行入口会拒绝新请求；已运行的任务不受影响。' : '恢复后，项目 API 执行入口可继续接收请求。' }}</p></div><el-button :disabled="!canManage || busy || dirty" :loading="statusSaving" :type="snapshot.project.status === 1 ? 'warning' : 'primary'" plain @click="changeStatus">{{ snapshot.project.status === 1 ? '暂停执行' : '恢复执行' }}</el-button></div></section>
            <section class="settings-card danger-card"><div class="card-heading"><h3>危险区域</h3><p>删除操作无法撤销，请谨慎操作。</p></div><div class="settings-row"><div class="row-label wide-label"><span>删除项目</span><p>删除项目及其关联数据。存在受保护的关联资源时，需要先完成清理。</p></div><el-button type="danger" plain :disabled="!snapshot.permissions.delete || busy || dirty" @click="openDeleteDialog">删除项目</el-button></div></section>
            <p v-if="dirty" class="control-hint">你有未保存的设置，请先保存或放弃修改，再变更执行状态或删除项目。</p>
          </template>

          <footer v-if="canManage && (dirty || ['basic', 'execution'].includes(activePanel))" class="settings-savebar">
            <span :class="{ 'has-changes': dirty }"><i v-if="dirty" />{{ dirty ? '有未保存的修改' : '所有设置已保存' }}</span><div><el-button :disabled="!dirty || busy" @click="resetDraft">放弃修改</el-button><el-button type="primary" :disabled="!dirty || busy" :loading="saving" @click="saveSettings">保存设置</el-button></div>
          </footer>
          <p class="updated-time">最近更新 {{ snapshot.project.updated_at || '—' }}</p>
        </template>
      </main>
    </div>
    <EnvironmentManager v-if="snapshot && canManage" ref="environmentManager" :key="projectId" v-model:visible="environmentVisible" :project-id="projectId" :current-env-id="snapshot.settings.default_environment_id" @env-changed="refreshResources" />
    <el-dialog v-model="deleteVisible" title="删除项目" width="460px" :close-on-click-modal="false" :close-on-press-escape="!deleting" :show-close="!deleting">
      <p class="delete-description">此操作无法撤销。输入项目名称 <strong>{{ projectName }}</strong> 确认删除。</p>
      <el-input v-model="deleteName" aria-label="输入项目名称确认删除" :disabled="deleting" placeholder="请输入完整项目名称" @keyup.enter="confirmDelete" />
      <template #footer><el-button :disabled="deleting" @click="deleteVisible = false">取消</el-button><el-button type="danger" :disabled="deleteName !== projectName" :loading="deleting" @click="confirmDelete">永久删除</el-button></template>
    </el-dialog>
  </MainLayout>
</template>

<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Setting, FolderOpened, Connection, Box, Flag, Lightning, User, Monitor, Operation, Download, Lock, Warning, Check, CopyDocument, ArrowRight, Tickets, Document, InfoFilled, Collection } from '@element-plus/icons-vue'
import MainLayout from '../components/MainLayout.vue'
import ProjectSidebar from '../components/ProjectSidebar.vue'
import EnvironmentManager from '../components/EnvironmentManager.vue'
import ProjectMembersPanel from '../components/project-settings/ProjectMembersPanel.vue'
import { deleteProject, getProjectSettings, updateProjectSettings } from '../api/project'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => String(route.params.projectId))
const snapshot = ref(null)
const projectName = computed(() => snapshot.value?.project.name || String(route.query.projectName || '项目详情'))
const loading = ref(false)
const loadError = ref('')
const saving = ref(false)
const statusSaving = ref(false)
const deleting = ref(false)
const busy = computed(() => saving.value || statusSaving.value || deleting.value)
const saveError = ref('')
const validationError = ref('')
const conflict = ref(false)
const environmentVisible = ref(false)
const environmentManager = ref(null)
const deleteVisible = ref(false)
const deleteName = ref('')
const canManage = computed(() => snapshot.value?.permissions.manage === true)
const draft = reactive({ name: '', description: '', icon: 'folder', color: '#6366f1', default_environment_id: 0, request_timeout: 30, follow_redirects: false })
const baseline = ref('')
const dirty = computed(() => !!snapshot.value && JSON.stringify(draft) !== baseline.value)
let loadGeneration = 0
let resourceGeneration = 0
let disposed = false

const navigation = [
  { title: '通用设置', items: [
    { key: 'basic', label: '基本设置', icon: Setting, description: '维护项目基本信息，为团队建立清晰的项目身份。' },
    { key: 'members', label: '成员与权限', icon: User, description: '管理项目成员与协作角色，让每个人拥有合适的权限。' },
  ] },
  { title: '测试配置', items: [
    { key: 'environments', label: '环境与变量', icon: Monitor, description: '集中管理测试环境、公共变量和请求参数。' },
    { key: 'execution', label: '接口执行', icon: Connection, description: '配置项目默认的请求行为，让调试更高效。' },
  ] },
  { title: '项目管理', items: [
    { key: 'data', label: '数据与操作', icon: Box, description: '导出项目配置、管理资源与项目执行状态。' },
  ] },
]
const panels = navigation.flatMap(group => group.items)
const activePanel = computed(() => panels.some(panel => panel.key === route.query.tab) ? route.query.tab : 'basic')
const panelMeta = computed(() => panels.find(panel => panel.key === activePanel.value))
const iconOptions = [
  { value: 'folder', label: '文件夹图标', icon: FolderOpened }, { value: 'connection', label: '接口图标', icon: Connection },
  { value: 'box', label: '资源图标', icon: Box }, { value: 'flag', label: '旗帜图标', icon: Flag }, { value: 'lightning', label: '闪电图标', icon: Lightning },
]
const iconMap = Object.fromEntries(iconOptions.map(option => [option.value, option.icon]))
const colors = [{ value: '#6366f1', label: '鸢尾紫' }, { value: '#3563e9', label: '经典蓝' }, { value: '#0d9488', label: '松石青' }, { value: '#d97706', label: '琥珀橙' }, { value: '#db2777', label: '玫瑰红' }, { value: '#64748b', label: '岩石灰' }]
const resources = [
  { key: 'apis', label: '接口', icon: Connection, route: 'ProjectDetail' },
  { key: 'requirements', label: '需求', icon: Tickets, route: 'RequirementManagement' },
  { key: 'test_cases', label: '用例', icon: Document, route: 'TestCaseManagement' },
  { key: 'bugs', label: '缺陷', icon: Warning, route: 'BugManagementNew' },
]
const errorMessage = error => error.response?.data?.message || error.response?.data?.error || error.message || '请求失败，请重试'
const dateOnly = value => value ? value.slice(0, 10) : '—'

function applySnapshot(data) {
  snapshot.value = data
  resetDraft()
}
function resetDraft() {
  if (!snapshot.value) return
  const { project, settings } = snapshot.value
  Object.assign(draft, { name: project.name, description: project.description || '', icon: settings.icon, color: settings.color,
    default_environment_id: settings.default_environment_id || 0, request_timeout: settings.request_timeout, follow_redirects: settings.follow_redirects })
  baseline.value = JSON.stringify(draft)
  saveError.value = ''; validationError.value = ''; conflict.value = false
}
async function loadSettings() {
  const generation = ++loadGeneration
  const id = projectId.value
  loading.value = true; loadError.value = ''; snapshot.value = null
  environmentVisible.value = false; deleteVisible.value = false
  try {
    const response = await getProjectSettings(id)
    if (disposed || generation !== loadGeneration || id !== projectId.value) return
    applySnapshot(response.data)
  } catch (error) {
    if (!disposed && generation === loadGeneration) {
      if (error.response?.status === 403) {
        await router.replace({ name: 'ProjectDetail', params: { projectId: id }, query: { projectName: projectName.value } })
      } else loadError.value = errorMessage(error)
    }
  } finally {
    if (!disposed && generation === loadGeneration) loading.value = false
  }
}
async function refreshResources() {
  const id = projectId.value
  const generation = ++resourceGeneration
  try {
    const { data } = await getProjectSettings(id)
    if (disposed || id !== projectId.value || generation !== resourceGeneration || !snapshot.value) return
    snapshot.value.stats = data.stats
    snapshot.value.environments = data.environments
    const exists = environmentId => data.environments.some(item => Number(item.id) === Number(environmentId))
    if (snapshot.value.settings.default_environment_id && !exists(snapshot.value.settings.default_environment_id)) {
      snapshot.value.settings.default_environment_id = null
      baseline.value = JSON.stringify({ ...JSON.parse(baseline.value), default_environment_id: 0 })
    }
    if (draft.default_environment_id && !exists(draft.default_environment_id)) {
      draft.default_environment_id = 0
      ElMessage.info('默认环境已被删除，已切换为不使用环境')
    }
    // Keep the draft and its revision intact: a concurrent settings edit must conflict on save.
  } catch (error) {
    if (!disposed && id === projectId.value) ElMessage.error(`资源信息刷新失败：${errorMessage(error)}`)
  }
}
function selectPanel(tab) { router.replace({ query: { ...route.query, tab } }) }
function openModule(name) { router.push({ name, params: { projectId: projectId.value }, query: { projectName: projectName.value } }) }
function openFiles() { router.push({ name: 'Files', query: { project_id: projectId.value } }) }
async function saveSettings() {
  if (!canManage.value || busy.value || !dirty.value) return
  const name = draft.name.trim()
  if (name.length < 2 || name.length > 100) {
    validationError.value = '项目名称应为 2–100 个字符'; selectPanel('basic'); return
  }
  if (!Number.isInteger(draft.request_timeout) || draft.request_timeout < 1 || draft.request_timeout > 300) {
    saveError.value = '请求超时应为 1–300 之间的整数'; selectPanel('execution'); return
  }
  const id = projectId.value
  saving.value = true; saveError.value = ''; validationError.value = ''; conflict.value = false
  try {
    const response = await updateProjectSettings(id, { revision: snapshot.value.settings.revision, name, description: draft.description,
      settings: { icon: draft.icon, color: draft.color, default_environment_id: Number(draft.default_environment_id) || null,
        request_timeout: draft.request_timeout, follow_redirects: draft.follow_redirects } })
    if (disposed || id !== projectId.value) return
    applySnapshot(response.data)
    await router.replace({ query: { ...route.query, projectName: response.data.project.name } })
    ElMessage.success('项目设置已保存')
  } catch (error) {
    if (!disposed && id === projectId.value) {
      conflict.value = error.response?.status === 409 && error.response?.data?.field !== 'name'
      saveError.value = conflict.value ? '设置已被其他成员更新。你的修改已保留，请重新加载最新设置后再编辑。' : errorMessage(error)
    }
  } finally { saving.value = false }
}
async function allowLeave() {
  if (busy.value) { ElMessage.info('正在保存，请稍候'); return false }
  if (dirty.value) {
    try { await ElMessageBox.confirm('当前修改尚未保存，离开后将丢失这些修改。', '离开项目设置？', { confirmButtonText: '放弃并离开', cancelButtonText: '继续编辑', type: 'warning' }) } catch { return false }
  }
  if (environmentVisible.value && environmentManager.value) return environmentManager.value.mayClose()
  return true
}
async function reloadSettings() { if (await allowLeave()) await loadSettings() }
onBeforeRouteLeave(allowLeave)
onBeforeRouteUpdate((to, from) => to.params.projectId !== from.params.projectId ? allowLeave() : true)
function beforeUnload(event) { if (dirty.value || busy.value || (environmentVisible.value && environmentManager.value?.hasUnsavedChanges)) { event.preventDefault(); event.returnValue = '' } }
window.addEventListener('beforeunload', beforeUnload)
watch(projectId, loadSettings, { immediate: true })
onBeforeUnmount(() => { disposed = true; loadGeneration++; resourceGeneration++; window.removeEventListener('beforeunload', beforeUnload) })

async function copyProjectId() {
  try { await navigator.clipboard.writeText(projectId.value); ElMessage.success('项目 ID 已复制') } catch { ElMessage.error('无法访问剪贴板，请手动复制项目 ID') }
}
function exportConfiguration() {
  const { project, settings } = snapshot.value
  const payload = { format: 'atp-project-settings', version: 1, exported_at: new Date().toISOString(),
    project: { id: project.id, name: project.name, description: project.description, status: project.status },
    settings: { icon: settings.icon, color: settings.color, default_environment_id: settings.default_environment_id, request_timeout: settings.request_timeout, follow_redirects: settings.follow_redirects } }
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8' }))
  const link = document.createElement('a'); link.href = url; link.download = `project-${projectId.value}-settings.json`; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  ElMessage.success('已导出当前保存的项目配置')
}
async function changeStatus() {
  if (!canManage.value || busy.value || dirty.value) return
  const id = projectId.value
  const status = snapshot.value.project.status === 1 ? 0 : 1
  try { await ElMessageBox.confirm(status === 0 ? '暂停后，该项目 API 执行入口将拒绝新请求。已运行的任务不受影响，项目资料仍可编辑。' : '恢复后，该项目可以继续执行 API 请求。', status === 0 ? '暂停 API 执行？' : '恢复 API 执行？', { type: 'warning', confirmButtonText: status === 0 ? '暂停执行' : '恢复执行', cancelButtonText: '取消' }) } catch { return }
  if (id !== projectId.value || disposed) return
  statusSaving.value = true
  try {
    const { data } = await updateProjectSettings(id, { revision: snapshot.value.settings.revision, status })
    if (disposed || id !== projectId.value) return
    applySnapshot(data); ElMessage.success(status === 1 ? 'API 执行已恢复' : 'API 执行已暂停')
  } catch (error) { if (!disposed && id === projectId.value) { saveError.value = errorMessage(error); conflict.value = error.response?.status === 409 } }
  finally { statusSaving.value = false }
}
function openDeleteDialog() { deleteName.value = ''; deleteVisible.value = true }
async function confirmDelete() {
  if (!snapshot.value?.permissions.delete || deleteName.value !== projectName.value || busy.value || dirty.value) return
  deleting.value = true
  try {
    await deleteProject(projectId.value)
    deleteVisible.value = false; deleting.value = false
    ElMessage.success('项目已删除'); await router.push({ name: 'ProjectList' })
  } catch { /* Shared request client displays the server's actionable error. */ }
  finally { deleting.value = false }
}
</script>

<style scoped>
.project-settings-layout { display: flex; flex: 1; min-height: 0; }
.settings-navigation { width: 210px; flex-shrink: 0; padding: 28px 14px 20px; border-right: 1px solid var(--el-border-color-light); background: var(--el-bg-color); display: flex; flex-direction: column; overflow-y: auto; }
.navigation-heading { display: flex; align-items: center; gap: 9px; padding: 0 12px; color: var(--el-text-color-primary); }
.navigation-heading .el-icon { font-size: 21px; }
.navigation-heading h1 { font-size: 18px; font-weight: 650; margin: 0; }
.navigation-caption { margin: 10px 12px 26px; color: var(--el-text-color-secondary); font-size: 11px; }
.navigation-group { margin-bottom: 22px; }
.group-label { display: block; padding: 0 12px; margin-bottom: 9px; font-size: 11px; color: var(--el-text-color-secondary); }
.navigation-item { display: flex; align-items: center; gap: 10px; width: 100%; border: 0; background: none; color: var(--el-text-color-regular); padding: 12px; border-radius: 7px; font-size: 13px; text-align: left; cursor: pointer; margin-bottom: 4px; }
.navigation-item .el-icon { font-size: 17px; }
.navigation-item:hover { background: var(--el-fill-color-light); }
.navigation-item.active { background: var(--el-color-primary-light-9); color: var(--app-accent-text, var(--el-color-primary)); font-weight: 600; }
.navigation-note { display: flex; gap: 7px; margin-top: auto; padding: 20px 10px 0; border-top: 1px solid var(--el-border-color-lighter); font-size: 11px; color: var(--el-text-color-secondary); }
.draft-dot, .has-changes i { width: 6px; height: 6px; border-radius: 50%; background: var(--el-color-warning); display: inline-block; flex-shrink: 0; }
.draft-dot { margin-left: auto; }
.settings-main { flex: 1; min-width: 0; overflow-y: auto; padding: 34px clamp(24px, 3.2vw, 60px) 20px; background: var(--el-bg-color-page); }
.settings-main > * { max-width: 1100px; margin-left: auto; margin-right: auto; }
.page-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 28px; }
.page-eyebrow { color: var(--el-text-color-secondary); font-size: 11px; margin-bottom: 13px; }
.page-eyebrow span { margin: 0 8px; color: var(--el-text-color-placeholder); }
.page-heading h2 { font-size: 25px; font-weight: 650; letter-spacing: -.5px; color: var(--el-text-color-primary); margin: 0 0 9px; }
.page-heading p { color: var(--el-text-color-secondary); font-size: 13px; margin: 0; line-height: 1.6; }
.permission-label { display: flex; align-items: center; gap: 5px; color: var(--el-text-color-secondary); font-size: 11px; white-space: nowrap; }
.project-overview { display: flex; align-items: center; gap: 17px; padding: 23px 26px; border: 1px solid var(--el-border-color-light); border-radius: 10px; background: var(--el-bg-color); }
.project-avatar { width: 55px; height: 55px; border-radius: 13px; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 29px; flex-shrink: 0; box-shadow: 0 4px 10px #0000000c; }
.project-overview-copy { min-width: 0; flex: 1; }
.project-overview h3 { font-size: 17px; font-weight: 600; color: var(--el-text-color-primary); margin: 0 0 8px; overflow-wrap: anywhere; }
.project-overview p { color: var(--el-text-color-secondary); font-size: 11px; margin: 0; }
.overview-divider { margin: 0 9px; color: var(--el-border-color); }
.resource-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); margin-top: 14px; margin-bottom: 25px; gap: 12px; }
.resource-stats button { position: relative; padding: 17px 20px; border: 1px solid var(--el-border-color-light); border-radius: 8px; background: var(--el-bg-color); text-align: left; cursor: pointer; }
.resource-stats button:hover { border-color: var(--el-color-primary-light-5); }
.resource-label { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--el-text-color-secondary); }
.resource-stats strong { display: block; margin-top: 8px; color: var(--el-text-color-primary); font-size: 23px; font-weight: 600; }
.resource-arrow { position: absolute; right: 14px; bottom: 20px; color: var(--el-text-color-placeholder); font-size: 12px; }
.settings-card { border: 1px solid var(--el-border-color-light); border-radius: 10px; background: var(--el-bg-color); margin-bottom: 22px; overflow: hidden; }
.card-heading { padding: 22px 26px 19px; border-bottom: 1px solid var(--el-border-color-lighter); }
.card-heading h3 { font-size: 15px; color: var(--el-text-color-primary); font-weight: 600; margin: 0 0 7px; }
.card-heading p { color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; margin: 0; }
.settings-row { display: flex; align-items: center; gap: 24px; margin: 0 26px; padding: 24px 0; border-bottom: 1px solid var(--el-border-color-lighter); }
.settings-row:last-child { border-bottom: 0; }
.align-start { align-items: flex-start; }
.row-label { flex: 0 0 32%; min-width: 0; }
.row-label > span, .row-label > label { display: block; font-size: 13px; font-weight: 500; color: var(--el-text-color-primary); margin-bottom: 7px; }
.row-label p, .control-hint { font-size: 11px; color: var(--el-text-color-secondary); line-height: 1.7; margin: 0; }
.row-control { flex: 1; min-width: 0; max-width: 540px; }
.row-control :deep(.el-input__wrapper), .row-control :deep(.el-textarea__inner) { border-radius: 6px; }
.required { color: var(--el-color-danger); }
.field-error { color: var(--el-color-danger); font-size: 12px; margin-top: 8px; }
.icon-options, .color-options { display: flex; align-items: center; gap: 10px; }
.icon-options { margin-bottom: 15px; }
.icon-options button { width: 36px; height: 36px; border: 1px solid var(--el-border-color); border-radius: 7px; background: var(--el-bg-color); color: var(--el-text-color-regular); display: grid; place-items: center; font-size: 20px; cursor: pointer; }
.icon-options button.selected { border-color: var(--el-color-primary); background: var(--el-color-primary-light-9); color: var(--app-accent-text); }
.color-options button { width: 22px; height: 22px; padding: 0; border: 2px solid transparent; border-radius: 50%; color: white; display: grid; place-items: center; cursor: pointer; }
.color-options button.selected { box-shadow: 0 0 0 2px var(--el-bg-color), 0 0 0 3px var(--el-border-color-dark); }
button:disabled { cursor: not-allowed; opacity: .55; }
button:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 3px; }
.readonly-value { display: flex; align-items: center; gap: 16px; color: var(--el-text-color-regular); }
.readonly-value code { border-radius: 5px; background: var(--el-fill-color-light); padding: 6px 11px; font-size: 12px; }
.settings-savebar { display: flex; justify-content: space-between; align-items: center; gap: 15px; position: sticky; bottom: -20px; background: var(--el-bg-color); padding: 16px 24px; border: 1px solid var(--el-border-color-light); border-radius: 9px; z-index: 2; box-shadow: 0 -4px 12px #00000003; }
.settings-savebar > span { display: flex; align-items: center; gap: 8px; color: var(--el-text-color-secondary); font-size: 12px; }
.settings-savebar .has-changes { color: var(--el-text-color-regular); }
.updated-time { color: var(--el-text-color-placeholder); text-align: right; font-size: 11px; margin-top: 16px; margin-bottom: 4px; }
.heading-with-action { display: flex; align-items: center; justify-content: space-between; gap: 15px; }
.count-badge { font-size: 11px; font-weight: 400; background: var(--el-fill-color); color: var(--el-text-color-secondary); padding: 1px 7px; border-radius: 4px; margin-left: 5px; }
.environment-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; padding: 24px 26px; }
.environment-card { display: flex; align-items: center; gap: 12px; border: 1px solid var(--el-border-color-light); border-radius: 8px; padding: 16px; }
.environment-card > div { flex: 1; min-width: 0; }
.environment-icon { display: grid; place-items: center; width: 35px; height: 35px; border-radius: 8px; color: var(--app-accent-text); background: var(--el-color-primary-light-9); flex-shrink: 0; }
.environment-card h4 { font-size: 13px; font-weight: 500; color: var(--el-text-color-primary); overflow-wrap: anywhere; margin: 0 0 6px; }
.environment-card div > span { font-size: 11px; color: var(--el-text-color-secondary); }
.card-footnote { display: flex; align-items: center; gap: 7px; padding: 15px 26px; background: var(--el-fill-color-lighter); color: var(--el-text-color-secondary); font-size: 11px; line-height: 1.6; }
.capability-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; }
.capability-card { padding: 24px 26px; }
.capability-card > .el-icon { font-size: 22px; color: var(--app-accent-text); margin-bottom: 16px; }
.capability-card h3, .execution-note h3 { font-size: 13px; color: var(--el-text-color-primary); font-weight: 500; margin: 0 0 9px; }
.capability-card p, .execution-note p { font-size: 12px; line-height: 1.8; color: var(--el-text-color-secondary); margin: 0; }
.context-notice, .readonly-notice { display: flex; align-items: center; gap: 8px; color: var(--app-accent-text); background: var(--el-color-primary-light-9); border: 1px solid var(--el-color-primary-light-8); border-radius: 7px; padding: 14px 18px; font-size: 12px; line-height: 1.7; margin-bottom: 22px; }
.full-width { width: 100%; }
.inline-control, .switch-control { display: flex; align-items: center; gap: 12px; font-size: 12px; color: var(--el-text-color-regular); }
.inline-control { margin-bottom: 7px; }
.execution-note { display: flex; gap: 13px; padding: 22px 26px; }
.execution-note > .el-icon { color: var(--el-color-success); font-size: 19px; }
.wide-label { flex: 1; }
.danger-card { border-color: var(--el-color-danger-light-7); }
.danger-card .card-heading { background: var(--el-color-danger-light-9); border-bottom-color: var(--el-color-danger-light-8); }
.danger-card .card-heading h3 { color: var(--el-color-danger); }
.save-error { margin-bottom: 20px; }
.settings-load-error { padding: 100px 20px; text-align: center; color: var(--el-text-color-secondary); }
.settings-load-error > .el-icon { color: var(--el-color-warning); font-size: 36px; }
.settings-load-error h2 { font-size: 18px; color: var(--el-text-color-primary); margin: 18px 0 10px; }
.settings-load-error p { font-size: 13px; margin-bottom: 24px; }
.delete-description { line-height: 1.8; margin-bottom: 20px; overflow-wrap: anywhere; }
@media (max-width: 1200px) { .settings-navigation { width: 182px; padding-left: 9px; padding-right: 9px; } .settings-main { padding: 26px 22px 20px; } .row-label { flex-basis: 35%; } .permission-label { display: none; } }
@media (max-width: 760px) { .project-settings-layout { flex-wrap: wrap; } .project-settings-layout > :deep(.left-sidebar) { display: none; } .settings-navigation { width: 100%; padding: 12px 14px; flex-direction: row; flex-wrap: wrap; gap: 6px; border-bottom: 1px solid var(--el-border-color-light); border-right: 0; overflow: visible; } .navigation-heading { width: 100%; padding: 0 4px; margin-bottom: 6px; } .navigation-heading h1 { font-size: 16px; } .navigation-caption, .group-label, .navigation-note { display: none; } .navigation-group { display: contents; } .navigation-item { width: auto; gap: 5px; padding: 8px; font-size: 12px; margin: 0; } .navigation-item .el-icon { font-size: 14px; } .settings-main { flex-basis: 100%; height: 0; min-height: 0; align-self: stretch; flex-grow: 1; padding: 22px 16px 20px; } .project-settings-layout { flex-direction: column; } .settings-main { flex-basis: 0; width: 100%; } .page-heading { margin-bottom: 20px; } .page-heading h2 { font-size: 22px; } .page-heading > .el-tag { display: none; } .resource-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); } .project-overview { padding: 18px; flex-wrap: wrap; } .project-overview > .el-tag { margin-left: 72px; } .settings-row { margin: 0 18px; gap: 14px; flex-wrap: wrap; padding: 20px 0; } .row-label { flex-basis: 100%; } .row-control { flex-basis: 100%; max-width: none; } .card-heading { padding: 20px 18px; } .heading-with-action { align-items: flex-start; flex-direction: column; } .environment-grid, .capability-grid { grid-template-columns: 1fr; } .settings-savebar { padding: 12px; } .settings-savebar .el-button { padding-left: 12px; padding-right: 12px; } .settings-savebar > span { font-size: 11px; } .wide-label { flex-basis: 100%; } }
</style>
