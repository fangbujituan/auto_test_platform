<template>
  <el-config-provider :locale="zhCn" :z-index="10000">
  <main-layout>
    <div v-if="routeContext" class="requirement-layout">
      <project-sidebar active-module="requirement" :project-id="projectId" :project-name="projectName" />
      <main class="standalone-detail">
        <header class="standalone-header">
          <el-button link @click="goBack"><el-icon><ArrowLeft /></el-icon>返回需求列表</el-button>
          <span v-if="currentDetail" class="requirement-number">{{ currentDetail.req_number }}</span>
          <h1 v-if="currentDetail">{{ currentDetail.title }}</h1>
          <div v-if="currentDetail" class="header-badges">
            <el-tag effect="light">{{ metadata.statuses?.find(item => item.value === currentDetail.status)?.label || currentDetail.status }}</el-tag>
            <el-tag effect="plain" type="info">{{ metadata.priorities?.find(item => item.value === currentDetail.priority)?.label || currentDetail.priority }}</el-tag>
          </div>
        </header>
        <div v-if="optionsLoading" class="standalone-loading"><el-skeleton :rows="8" animated /></div>
        <el-result v-else-if="metadataError" icon="warning" :title="metadataError.status === 403 ? '没有查看权限' : '需求加载失败'" :sub-title="metadataError.message">
          <template #extra><el-button v-if="metadataError.status !== 403" @click="loadOptions">重新加载</el-button></template>
        </el-result>
        <template v-else>
          <el-alert v-if="optionsError" type="warning" :closable="false" show-icon class="options-error">
            <template #title>部分字段选项加载失败，已有关联信息仍然保留</template>
            <template #default><el-button link type="primary" @click="retryOptions">重试加载选项</el-button></template>
          </el-alert>
          <RequirementDetailContent :key="`${projectId}:${userId}:${requirementId}`" ref="detailRef" :requirement-id="requirementId" :project-id="projectId" :metadata="metadata" :sprints="sprints" :tags="tags" :members="members" @loaded="handleLoaded" @deleted="handleDeleted" />
        </template>
      </main>
    </div>
    <el-result v-else icon="warning" title="无法打开需求页面" sub-title="请从项目入口重新打开，或登录后重试。" />
  </main-layout>
  </el-config-provider>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ArrowLeft } from '@element-plus/icons-vue'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import MainLayout from '../components/MainLayout.vue'
import ProjectSidebar from '../components/ProjectSidebar.vue'
import RequirementDetailContent from '../components/requirements/RequirementDetailContent.vue'
import { getRequirementMetadata, getSprints, getTags } from '../api/requirement'
import { getProjectMembers } from '../api/member'
import { authState } from '../stores/auth'
import { recordRecentRequirement, removeRecentRequirement, getRequirementRouteContext, safeRequirementListReturn } from '../utils/requirementWorkbench'

const route = useRoute()
const router = useRouter()
const userId = computed(() => authState.user?.id)
const routeContext = computed(() => getRequirementRouteContext(route, 'RequirementDetail', userId.value))
const projectId = computed(() => routeContext.value?.projectId ?? null)
const requirementId = computed(() => routeContext.value?.requirementId ?? null)
let disposed = false
const isActive = () => !disposed && routeContext.value !== null
const projectName = computed(() => String(route.query.projectName || '项目详情'))
const detailRef = ref(null)
const currentDetail = ref(null)
const metadata = ref({})
const sprints = ref([])
const tags = ref([])
const members = ref([])
const optionsLoading = ref(false)
const metadataError = ref(null)
const optionsError = ref(false)
let optionsSequence = 0

async function loadOptions() {
  const sequence = ++optionsSequence
  optionsLoading.value = isActive()
  metadataError.value = null
  optionsError.value = false
  currentDetail.value = null
  metadata.value = {}
  sprints.value = []
  tags.value = []
  members.value = []
  if (!isActive()) return
  const results = await Promise.allSettled([
    getRequirementMetadata({ project_id: projectId.value }, { silentError: true }),
    getSprints({ project_id: projectId.value }),
    getTags(),
    getProjectMembers(projectId.value),
  ])
  if (!isActive() || sequence !== optionsSequence) return
  const [metaResult, sprintResult, tagResult, memberResult] = results
  if (metaResult.status === 'rejected') {
    const error = metaResult.reason
    metadataError.value = { status: error.response?.status, message: error.response?.data?.message || error.message || '请稍后重试' }
  } else {
    metadata.value = metaResult.value.data || {}
  }
  for (const [result, target] of [[sprintResult, sprints], [tagResult, tags], [memberResult, members]]) {
    if (result.status === 'fulfilled') target.value = result.value.data || []
    else optionsError.value = true
  }
  optionsLoading.value = false
}

async function retryOptions() {
  // A failed option request must not unmount an editor with unsaved input.
  if (!isActive()) return
  const sequence = ++optionsSequence
  const results = await Promise.allSettled([getSprints({ project_id: projectId.value }), getTags(), getProjectMembers(projectId.value)])
  if (!isActive() || sequence !== optionsSequence) return
  optionsError.value = false
  for (const [result, target] of [[results[0], sprints], [results[1], tags], [results[2], members]]) {
    if (result.status === 'fulfilled') target.value = result.value.data || []
    else optionsError.value = true
  }
}

function goBack() {
  if (!isActive()) return
  const returnTo = safeRequirementListReturn(route.query.returnTo, projectId.value)
  if (returnTo) return router.push(returnTo)
  return router.push({ name: 'RequirementManagement', params: { projectId: projectId.value }, query: { projectName: projectName.value } })
}
function handleLoaded(detail) {
  if (!isActive() || Number(detail.project_id) !== projectId.value || Number(detail.id) !== requirementId.value) return
  currentDetail.value = detail
  recordRecentRequirement(authState.user?.id, projectId.value, detail.id)
}
function handleDeleted(id) {
  if (!isActive()) return
  removeRecentRequirement(authState.user?.id, projectId.value, id)
  currentDetail.value = null
  goBack()
}
onBeforeRouteLeave(() => isActive() ? detailRef.value?.confirmLeave() ?? true : true)
onBeforeRouteUpdate((to, from) => {
  if (!isActive()) return true
  if (to.params.projectId !== from.params.projectId || to.params.reqId !== from.params.reqId) return detailRef.value?.confirmLeave() ?? true
  return true
})
watch([projectId, userId], loadOptions, { immediate: true, flush: 'sync' })
watch(requirementId, () => { currentDetail.value = null }, { flush: 'sync' })
onBeforeUnmount(() => { disposed = true; optionsSequence += 1 })
</script>

<style scoped>
.requirement-layout { display: flex; height: 100%; overflow: hidden; }
.standalone-detail { flex: 1; display: flex; flex-direction: column; min-width: 0; overflow: hidden; background: var(--el-bg-color); }
.standalone-header { display: flex; align-items: center; gap: 16px; min-height: 64px; padding: 12px 24px; border-bottom: 1px solid var(--el-border-color-light); box-sizing: border-box; }
.standalone-header .el-button { flex-shrink: 0; color: var(--el-text-color-regular); }
.standalone-header h1 { margin: 0; color: var(--el-text-color-primary); font-size: 16px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.requirement-number { color: var(--el-text-color-secondary); font-size: 13px; white-space: nowrap; }
.header-badges { display: flex; flex-shrink: 0; gap: 8px; margin-left: auto; }
.standalone-loading { padding: 32px; }
.standalone-detail > :deep(.requirement-detail-content) { flex: 1; height: auto; }
.options-error { flex-shrink: 0; }
@media (max-width: 640px) {
  .standalone-header { padding: 12px 16px; gap: 12px; flex-wrap: wrap; }
  .standalone-header h1 { display: none; }
  .header-badges { gap: 4px; margin-left: 0; }
}
</style>
