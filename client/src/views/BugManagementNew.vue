<template>
  <el-config-provider :locale="zhCn" :z-index="REQUIREMENT_Z_INDEX">
    <MainLayout>
      <div v-if="active" class="bug-layout">
        <ProjectSidebar active-module="bug" :project-id="projectId" :project-name="projectName" @stay="refreshAll" />
        <main class="bug-workbench">
          <header class="page-heading">
            <div><h1>Bug 管理</h1><p>统一记录问题，跟进修复与验证</p></div>
            <div class="heading-actions"><el-button v-if="permissions.create" @click="openDrafts">草稿箱</el-button><el-button v-if="permissions.create" type="primary" :icon="Plus" @click="openCreate">新建缺陷</el-button></div>
          </header>
          <el-alert v-if="invalidLinkFields.length" :title="invalidLinkMessage" type="warning" :closable="false" show-icon role="alert"><el-button link type="primary" @click="clearInvalidLinkParameters">清除无效参数</el-button></el-alert>
          <section class="overview" aria-label="缺陷概览">
            <div class="section-caption"><span>缺陷概览</span><span>当前筛选范围</span></div>
            <div class="overview-cards"><div v-for="card in overviewCards" :key="card.key" class="overview-card"><span><i :class="card.key" />{{ card.label }}</span><strong>{{ loading || listError || invalidViewLink ? '—' : stats[card.key] ?? 0 }}</strong></div></div>
          </section>
          <section class="list-panel" aria-label="缺陷列表">
            <BugViews :key="contextKey" :project-id="projectId" :user-id="userId" :selected-id="activeViewId" :config="currentViewConfig" :can-share="!!permissions.manage_views" :available="!metadataError && !state.filter_error && !invalidViewLink" @apply="applySavedView" @clear="clearView" />
            <el-alert v-if="viewError" :title="viewError" type="error" :closable="false" show-icon><el-button link @click="retryView">重试视图</el-button><el-button link @click="clearView">返回默认视图</el-button></el-alert>
            <nav class="scope-tabs" aria-label="缺陷范围"><button v-for="scope in BUG_SCOPES" :key="scope.value" :class="{ active: state.scope === scope.value }" :aria-current="state.scope === scope.value ? 'page' : undefined" @click="changeScope(scope.value)">{{ scope.label }}</button></nav>
            <div v-if="state.requirement_id" class="relation-notice"><span>仅显示关联需求 #{{ state.requirement_id }} 的缺陷</span><el-button link type="primary" @click="returnToRequirement">返回需求</el-button><el-button link @click="removeCondition('requirement_id')">清除关联筛选</el-button></div>
            <div class="view-toolbar"><el-radio-group :model-value="state.layout" aria-label="缺陷展示方式" @change="layout => changeQuery({ layout })"><el-radio-button v-for="layout in BUG_LAYOUTS" :key="layout.value" :value="layout.value">{{ layout.label }}</el-radio-button></el-radio-group><BugAdvancedFilter :model-value="state.advanced_filter" :metadata="metadata" @update:model-value="advanced_filter => changeQuery({ advanced_filter, page: 1 })" /><span class="toolbar-spacer" /><el-button link @click="resetQuery">重置</el-button></div>
            <div class="query-toolbar">
              <el-input v-model="keywordInput" class="search-input" :prefix-icon="Search" placeholder="搜索名称、编号或描述" clearable aria-label="搜索缺陷" @input="scheduleSearch" @clear="applySearch" @keyup.enter="applySearch" />
              <el-popover v-model:visible="filtersVisible" trigger="click" :width="350" @before-enter="beginFilters"><template #reference><el-button :icon="Filter" :type="conditionChips.length ? 'primary' : 'default'" :plain="!!conditionChips.length">筛选<span v-if="conditionChips.length"> · {{ conditionChips.length }}</span></el-button></template>
                <div class="filter-editor" @keydown.esc.stop="filtersVisible = false"><strong>筛选缺陷</strong><p>各字段条件同时满足</p><label>状态</label><el-select v-model="filterDraft.status" clearable aria-label="筛选状态" placeholder="全部状态"><el-option v-for="item in metadata.statuses" :key="item.value" :label="item.label" :value="item.value" /></el-select><label>优先级</label><el-select v-model="filterDraft.priority" clearable aria-label="筛选优先级" placeholder="全部优先级"><el-option v-for="item in metadata.priorities" :key="item.value" :label="item.label" :value="item.value" /></el-select><label>经办人</label><el-select v-model="filterDraft.assignee_id" clearable filterable aria-label="筛选经办人" placeholder="全部经办人"><el-option v-for="person in metadata.members" :key="person.id" :label="person.username" :value="person.id" /></el-select><label>业务分类</label><el-input v-model="filterDraft.category" clearable aria-label="筛选业务分类" placeholder="输入业务分类" /><label>发生环境</label><el-input v-model="filterDraft.environment" clearable aria-label="筛选发生环境" placeholder="输入发生环境" /><el-checkbox v-model="filterDraft.include_terminated">显示已终止数据</el-checkbox><div class="popover-footer"><el-button @click="filtersVisible = false">取消</el-button><el-button type="primary" @click="applyFilters">应用</el-button></div></div>
              </el-popover>
              <el-select v-if="state.scope !== 'recent'" :model-value="`${state.sort_by}:${state.sort_order}`" class="sort-select" aria-label="缺陷排序" @change="changeSort"><el-option v-for="option in sortOptions" :key="option.value" :label="option.label" :value="option.value" /></el-select>
              <span v-else class="recent-order">最近访问优先</span>
              <el-select :model-value="state.group_by" class="group-select" placeholder="不分组" aria-label="缺陷分组" @change="group_by => changeQuery({ group_by, group_key: '', page: 1 })"><el-option label="不分组" value="" /><el-option v-for="option in groupOptions" :key="option.value" :label="`按${option.label}分组`" :value="option.value" /></el-select>
              <span class="toolbar-spacer" />
              <el-popover trigger="click" :width="285"><template #reference><el-button :icon="Setting">显示</el-button></template><div class="display-editor"><strong>表格显示列</strong><el-checkbox v-for="column in BUG_COLUMNS" :key="column.value" :model-value="state.columns.includes(column.value)" @change="enabled => toggleColumn(column.value, enabled)">{{ column.label }}</el-checkbox><label>行高</label><el-radio-group :model-value="state.density" size="small" @change="density => changeQuery({ density })"><el-radio-button value="compact">紧凑</el-radio-button><el-radio-button value="standard">标准</el-radio-button><el-radio-button value="comfortable">宽松</el-radio-button></el-radio-group></div></el-popover>
              <el-button :icon="Refresh" aria-label="刷新缺陷列表" :loading="loading" @click="refreshAll" />
            </div>
            <div v-if="conditionChips.length" class="condition-chips"><el-tag v-for="chip in conditionChips" :key="chip.field" closable type="info" effect="plain" @close="removeCondition(chip.field)">{{ chip.label }}</el-tag><el-button link type="primary" @click="clearFilters">清空筛选</el-button></div>
            <div v-if="state.group_by" class="group-navigation" aria-label="缺陷分组导航"><button :class="{ active: !state.group_key }" @click="changeQuery({ group_key: '', page: 1 })">全部分组</button><button v-for="group in stats.groups || []" :key="group.key" :class="{ active: state.group_key === String(group.key) }" @click="changeQuery({ group_key: String(group.key), page: 1 })">{{ group.label }} <b>{{ group.count }}</b></button></div>
            <div v-if="notice" class="list-notice" role="status"><span>{{ notice.text }}</span><el-button v-if="notice.id" link type="primary" @click="openDetail(notice.id)">查看缺陷</el-button><el-button text :icon="Close" aria-label="关闭提示" @click="notice = null" /></div>
            <div v-if="selectedRows.length" class="selection-bar"><span>已选择本页 {{ selectedRows.length }} 条</span><el-button link type="primary" @click="copySelectedLinks">复制链接</el-button><el-button link @click="clearSelection">取消选择</el-button></div>
            <div class="table-area" ref="listArea" tabindex="-1">
              <div v-if="invalidViewLink || listError || metadataError || state.filter_error" class="error-state" role="alert"><el-icon><Warning /></el-icon><h3>缺陷暂时无法加载</h3><p>{{ invalidViewLink ? '请清除无效的视图参数，或选择一个可访问的视图。' : state.filter_error || listError || metadataError }}</p><el-button v-if="invalidViewLink" @click="clearInvalidLinkParameters">清除无效参数</el-button><el-button v-else-if="state.filter_error" @click="clearFilters">清空无效筛选</el-button><el-button v-else @click="refreshAll">重新加载</el-button></div>
              <el-skeleton v-else-if="loading && !rows.length" :rows="8" animated class="list-skeleton" />
              <BugAlternateViews v-else-if="state.layout !== 'table'" v-loading="loading" :mode="state.layout" :rows="rows" :stats="stats" :metadata="metadata" :total="total" @open="openDetail" />
              <el-table v-else ref="tableRef" v-loading="loading" :data="rows" row-key="id" height="100%" :class="['bug-table', state.density]" :row-class-name="({ row }) => row.id === detailId ? 'selected-bug' : ''" @selection-change="selectedRows = $event">
                <el-table-column type="selection" width="44" fixed="left" />
                <el-table-column label="编号与名称" fixed="left" min-width="310"><template #default="{ row }"><button class="bug-name" :data-bug-id="row.id" @click="openDetail(row.id, $event)"><span class="bug-icon"><Warning /></span><span><strong>{{ row.title }}</strong><small>{{ row.bug_number }}</small></span></button></template></el-table-column>
                <el-table-column v-for="column in visibleColumns" :key="column.value" :label="column.label" :min-width="column.width" show-overflow-tooltip><template #default="{ row }"><el-tag v-if="column.value === 'status'" :type="bugStatusType(row.status)" effect="light">{{ label('statuses', row.status) }}</el-tag><span v-else-if="column.value === 'priority'" :class="['priority', row.priority]">{{ label('priorities', row.priority) }}</span><span v-else>{{ fieldLabel(column.value, row[column.value]) }}</span></template></el-table-column>
                <el-table-column label="" width="52" fixed="right"><template #default="{ row }"><el-button text :icon="ArrowRight" :aria-label="`打开 ${row.title}`" @click="openDetail(row.id, $event)" /></template></el-table-column>
                <template #empty><el-empty description="当前范围暂无缺陷" :image-size="76"><el-button v-if="conditionChips.length" @click="clearFilters">清空筛选</el-button><el-button v-else-if="permissions.create" type="primary" @click="openCreate">新建缺陷</el-button></el-empty></template>
              </el-table>
            </div>
            <footer class="list-footer"><span>共 {{ total }} 条匹配缺陷</span><el-pagination v-if="state.layout !== 'metrics'" background layout="sizes, prev, pager, next" :page-sizes="[20, 50, 100]" :total="total" :current-page="state.page" :page-size="state.per_page" @update:current-page="page => changeQuery({ page })" @update:page-size="per_page => changeQuery({ per_page, page: 1 })" /></footer>
          </section>
          <div v-if="detailId" class="detail-backdrop" aria-hidden="true" @click="closeDetail" />
          <aside v-if="detailId" :class="['detail-panel', { fullscreen: detailFullscreen }]" role="dialog" aria-modal="true" aria-label="缺陷详情" @keydown.esc="handleDetailEscape">
            <header class="detail-header"><div class="detail-title"><small>{{ selectedDetail?.bug_number || '缺陷详情' }}</small><h2>{{ selectedDetail?.title || '正在打开缺陷' }}</h2><span v-if="selectedDetail">{{ label('statuses', selectedDetail.status) }} · {{ label('priorities', selectedDetail.priority) }}</span></div><div class="detail-navigation"><span class="neighbor-caption">当前页</span><el-button :icon="ArrowLeft" :disabled="!previousId" aria-label="上一条缺陷" @click="openDetail(previousId)" /><el-button :icon="ArrowRight" :disabled="!nextId" aria-label="下一条缺陷" @click="openDetail(nextId)" /><el-button :icon="FullScreen" :aria-label="detailFullscreen ? '退出全屏' : '全屏查看'" @click="detailFullscreen = !detailFullscreen" /><el-button :icon="Link" :loading="copyingLink" aria-label="复制缺陷链接" @click="copyDetailLink" /><el-button :icon="Close" aria-label="关闭缺陷详情" @click="closeDetail" /></div></header>
            <p v-if="detailOutsidePage" class="detail-hint">该缺陷不在当前页，仍可独立查看；关闭后返回原列表。</p>
            <BugDetailContent :key="`${contextKey}:${detailId}`" ref="detailRef" :project-id="projectId" :bug-id="detailId" :metadata="metadata" @loaded="onDetailLoaded" @saved="onDetailSaved" @deleted="onDetailDeleted" />
          </aside>
        </main>
        <el-dialog :model-value="createVisible" title="新建缺陷" width="800px" class="create-bug-dialog" destroy-on-close :close-on-click-modal="false" :before-close="closeCreate">
          <BugForm :key="formKey" ref="createFormRef" v-model="createForm" :project-id="projectId" :metadata="metadata" :creating="true" :disabled="creating" @description-ready="normalizeCreateBaseline" />
          <el-alert v-if="createError" :title="createError" type="error" :closable="false" show-icon />
          <template #footer><div class="create-footer"><el-checkbox v-model="continuousCreate" :disabled="creating">创建后继续新建</el-checkbox><span /><el-button :disabled="creating" @click="saveDraft">保存本地草稿</el-button><el-button :disabled="creating" @click="closeCreate">取消</el-button><el-button type="primary" :loading="creating" @click="submitCreate">确认创建</el-button></div></template>
        </el-dialog>
        <el-dialog v-model="draftsVisible" title="本地草稿箱" width="600px" destroy-on-close><p class="draft-caption">草稿仅保存在当前浏览器，按账号和项目分别保存。</p><el-alert v-if="draftError" :title="draftError" type="error" :closable="false" /><el-empty v-else-if="!drafts.length" description="暂无草稿" :image-size="70" /><div v-for="draft in drafts" :key="draft.id" class="draft-row"><div><strong>{{ draft.form.title || '未命名缺陷' }}</strong><small>{{ formatDraftTime(draft.updated_at) }}</small></div><el-button link type="primary" @click="restoreDraft(draft)">继续编辑</el-button><el-button link type="danger" @click="removeDraft(draft)">删除</el-button></div></el-dialog>
      </div>
      <el-empty v-else description="请从项目入口打开缺陷管理" />
    </MainLayout>
  </el-config-provider>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { ArrowLeft, ArrowRight, Close, Filter, FullScreen, Link, Plus, Refresh, Search, Setting, Warning } from '@element-plus/icons-vue'
import MainLayout from '../components/MainLayout.vue'
import ProjectSidebar from '../components/ProjectSidebar.vue'
import BugViews from '../components/bugs/BugViews.vue'
import BugAdvancedFilter from '../components/bugs/BugAdvancedFilter.vue'
import BugAlternateViews from '../components/bugs/BugAlternateViews.vue'
import BugDetailContent from '../components/bugs/BugDetailContent.vue'
import BugForm from '../components/bugs/BugForm.vue'
import { authState } from '../stores/auth'
import { getBugWorkbench, getBugMetadata, getBugViews, createBug, updateBugPersonal } from '../api/bug'
import { REQUIREMENT_Z_INDEX, useRequirementConfirm } from '../utils/requirementConfirmation'
import { BUG_SCOPES, BUG_LAYOUTS, BUG_COLUMNS, positiveId, defaultBugQuery, parseBugQuery, toBugQuery, bugApiParams, bugViewConfig, bugStateFromView, newBugForm, newBugRequestId, getBugDrafts, saveBugDraft, deleteBugDraft, bugStatusType } from '../utils/bugWorkbench'

const route = useRoute(), router = useRouter(), confirm = useRequirementConfirm()
const routeNames = ['BugManagement', 'BugManagementNew']
const projectId = computed(() => positiveId(route.params.projectId))
const userId = computed(() => positiveId(authState.user?.id))
const active = computed(() => routeNames.includes(route.name) && !!projectId.value && !!userId.value)
const contextKey = computed(() => active.value ? `${projectId.value}:${userId.value}` : '')
const projectName = computed(() => String(route.query.projectName || '项目详情'))
const state = computed(() => parseBugQuery(route.query))
const invalidLinkFields = computed(() => ['bug_id', 'view_id'].filter(field => {
  const value = route.query[field]
  return Array.isArray(value) || (value != null && value !== '' && !positiveId(value))
}))
const invalidViewLink = computed(() => invalidLinkFields.value.includes('view_id'))
const invalidLinkMessage = computed(() => `链接中的${invalidLinkFields.value.map(field => field === 'bug_id' ? '缺陷编号' : '视图编号').join('、')}无效，请清除无效参数后重试。`)
const detailId = computed(() => Array.isArray(route.query.bug_id) ? null : positiveId(route.query.bug_id))
const activeViewId = computed(() => Array.isArray(route.query.view_id) ? null : positiveId(route.query.view_id))
const currentViewConfig = computed(() => bugViewConfig(state.value))
const emptyMetadata = () => ({ statuses: [], priorities: [], severities: [], members: [], options: {}, permissions: {} })
const metadata = ref(emptyMetadata()), metadataError = ref('')
const permissions = computed(() => metadata.value.permissions || {})
const rows = ref([]), total = ref(0), stats = ref({}), loading = ref(false), listError = ref(''), viewError = ref('')
const selectedRows = ref([]), tableRef = ref(null), listArea = ref(null), notice = ref(null)
const keywordInput = ref(state.value.keyword), filtersVisible = ref(false), filterDraft = ref(defaultBugQuery())
const detailRef = ref(null), selectedDetail = ref(null), detailFullscreen = ref(false), copyingLink = ref(false)
const visibleColumns = computed(() => state.value.columns.map(value => BUG_COLUMNS.find(column => column.value === value)).filter(Boolean))
const detailIndex = computed(() => rows.value.findIndex(row => row.id === detailId.value))
const previousId = computed(() => detailIndex.value > 0 ? rows.value[detailIndex.value - 1].id : null)
const nextId = computed(() => detailIndex.value >= 0 && detailIndex.value < rows.value.length - 1 ? rows.value[detailIndex.value + 1].id : null)
const detailOutsidePage = computed(() => selectedDetail.value && !loading.value && detailIndex.value === -1)
const overviewCards = [{ key: 'total', label: '缺陷总数' }, { key: 'completed', label: '已完成' }, { key: 'participants', label: '参与人员' }, { key: 'mine', label: '我参与的' }]
const sortOptions = [{ value: 'updated_at:desc', label: '更新时间 · 最近优先' }, { value: 'created_at:desc', label: '创建时间 · 最近优先' }, { value: 'priority:desc', label: '优先级 · 从高到低' }, { value: 'priority:asc', label: '优先级 · 从低到高' }, { value: 'planned_end_date:asc', label: '计划完成 · 最早优先' }, { value: 'title:asc', label: '名称 · 正序' }]
const groupOptions = [{ value: 'status', label: '状态' }, { value: 'priority', label: '优先级' }, { value: 'assignee_id', label: '经办人' }, { value: 'category', label: '业务分类' }, { value: 'environment', label: '发生环境' }, { value: 'module', label: '所属模块' }]
const label = (key, value) => metadata.value[key]?.find(option => option.value === value)?.label || value || '未设置'
const fieldLabel = (key, value) => metadata.value.options?.[key]?.find(option => option.value === value)?.label || value || '—'
const errorMessage = error => error.response?.data?.message || error.message || '操作失败，请重试'
let disposed = false, generation = 0, listSequence = 0, metadataSequence = 0, viewSequence = 0
let listController, metadataController, searchTimer, pendingQuery = null, navigationSequence = 0, hydratedView = ''
let triggerElement = null, deletedDetailId = null
const viewed = new Set()
const isCurrent = token => !disposed && active.value && token === generation
const currentQuery = () => ({ ...(pendingQuery || route.query) })
const queryState = () => parseBugQuery(currentQuery())
const clone = value => value === undefined ? null : JSON.parse(JSON.stringify(value))

async function navigateQuery(query, replace = false) {
  if (!active.value || disposed) return
  const sequence = ++navigationSequence
  pendingQuery = query
  try { return await router[replace ? 'replace' : 'push']({ path: route.path, query }) }
  finally { if (sequence === navigationSequence) pendingQuery = null }
}
function queryFor(next) {
  const base = currentQuery()
  return { ...toBugQuery(next), ...(base.projectName ? { projectName: base.projectName } : {}),
    ...(base.bug_id != null && base.bug_id !== '' ? { bug_id: base.bug_id } : {}),
    ...(base.view_id != null && base.view_id !== '' ? { view_id: base.view_id, view_dirty: '1' } : {}) }
}
function clearInvalidLinkParameters() {
  const query = currentQuery()
  for (const field of invalidLinkFields.value) delete query[field]
  return navigateQuery(query, true)
}
function changeQuery(changes, replace = false) {
  clearTimeout(searchTimer)
  return navigateQuery(queryFor({ ...queryState(), ...changes }), replace)
}
function scheduleSearch() { clearTimeout(searchTimer); if (active.value) searchTimer = setTimeout(applySearch, 300) }
function applySearch() { return changeQuery({ keyword: keywordInput.value.trim(), page: 1 }) }
function changeScope(scope) { return changeQuery({ scope, page: 1, group_key: '' }) }
function changeSort(value) { const [sort_by, sort_order] = value.split(':'); return changeQuery({ sort_by, sort_order, page: 1 }) }
function beginFilters() { filterDraft.value = clone(state.value) }
function applyFilters() {
  filtersVisible.value = false
  return changeQuery({ ...Object.fromEntries(['status', 'priority', 'assignee_id', 'category', 'environment', 'include_terminated'].map(field => [field, filterDraft.value[field] ?? ''])), group_key: '', page: 1 })
}
const conditionChips = computed(() => {
  const chips = [], current = state.value
  const names = { keyword: '搜索', status: '状态', priority: '优先级', severity: '严重程度', category: '业务分类', module: '所属模块', environment: '发生环境', issue_type: '问题类型', assignee_id: '经办人', reporter_id: '报告人', verifier_id: '验证人员', requirement_id: '关联需求' }
  for (const [field, title] of Object.entries(names)) if (current[field]) {
    const value = field.endsWith('_id') && field !== 'requirement_id' ? metadata.value.members.find(person => person.id === Number(current[field]))?.username || `#${current[field]}`
      : field === 'status' ? label('statuses', current[field]) : field === 'priority' ? label('priorities', current[field]) : current[field]
    chips.push({ field, label: `${title}：${value}` })
  }
  if (current.advanced_filter) chips.push({ field: 'advanced_filter', label: '高级筛选' })
  if (current.include_terminated) chips.push({ field: 'include_terminated', label: '包含已终止' })
  return chips
})
function removeCondition(field) { return changeQuery({ [field]: field === 'advanced_filter' ? null : field === 'include_terminated' ? false : '', page: 1, group_key: '' }) }
function clearFilters() {
  const previous = queryState(), next = defaultBugQuery()
  for (const field of ['scope', 'sort_by', 'sort_order', 'layout', 'density', 'columns', 'per_page']) next[field] = previous[field]
  return navigateQuery(queryFor(next))
}
function resetQuery() { return navigateQuery(queryFor(defaultBugQuery())) }
function toggleColumn(column, enabled) { const columns = enabled ? [...state.value.columns, column] : state.value.columns.filter(value => value !== column); return changeQuery({ columns }) }
function clearSelection() { selectedRows.value = []; tableRef.value?.clearSelection?.() }

async function loadMetadata() {
  if (!active.value || disposed) return
  const token = generation, sequence = ++metadataSequence, project = projectId.value
  metadataController?.abort(); metadataController = new AbortController(); metadataError.value = ''
  try {
    const response = await getBugMetadata(project, { signal: metadataController.signal, silentError: true })
    if (isCurrent(token) && sequence === metadataSequence) metadata.value = { ...emptyMetadata(), ...response.data }
  } catch (error) {
    if (isCurrent(token) && sequence === metadataSequence) { metadata.value = emptyMetadata(); metadataError.value = errorMessage(error) }
  }
}
async function loadList() {
  if (!active.value || disposed || state.value.filter_error || invalidViewLink.value) return
  const token = generation, sequence = ++listSequence, project = projectId.value, params = bugApiParams(state.value)
  listController?.abort(); listController = new AbortController(); loading.value = true; listError.value = ''; clearSelection()
  try {
    const response = await getBugWorkbench(project, params, { signal: listController.signal, silentError: true })
    if (!isCurrent(token) || sequence !== listSequence) return
    if (!Array.isArray(response.data?.items)) throw new Error('缺陷列表响应无效')
    rows.value = response.data.items; total.value = response.data.total; stats.value = response.data.stats || {}
    if (state.value.page > Math.max(1, Math.ceil(total.value / state.value.per_page))) await changeQuery({ page: Math.max(1, Math.ceil(total.value / state.value.per_page)) }, true)
  } catch (error) {
    if (isCurrent(token) && sequence === listSequence) { listError.value = errorMessage(error); rows.value = []; total.value = 0; stats.value = {} }
  } finally { if (isCurrent(token) && sequence === listSequence) loading.value = false }
}
async function refreshAll() { if (!active.value) return; await Promise.allSettled([loadMetadata(), loadList()]) }
async function applySavedView(view, replace = false) {
  if (!active.value || !positiveId(view?.id)) return
  hydratedView = `${contextKey.value}:${view.id}`
  viewError.value = ''
  const base = currentQuery()
  await navigateQuery({ ...toBugQuery(bugStateFromView(view.config || {})), view_id: String(view.id),
    ...(base.projectName ? { projectName: base.projectName } : {}), ...(base.bug_id != null && base.bug_id !== '' ? { bug_id: base.bug_id } : {}) }, replace)
}
function clearView() {
  viewError.value = ''; hydratedView = ''; ++viewSequence
  const query = { ...toBugQuery(defaultBugQuery()), ...(route.query.projectName ? { projectName: route.query.projectName } : {}), ...(detailId.value ? { bug_id: String(detailId.value) } : {}) }
  return navigateQuery(query)
}
async function hydrateSavedView() {
  const id = activeViewId.value, key = `${contextKey.value}:${id}`
  if (!id || route.query.view_dirty === '1' || hydratedView === key) return false
  const token = generation, sequence = ++viewSequence
  viewError.value = ''; loading.value = true
  try {
    const response = await getBugViews(projectId.value, {}, { silentError: true })
    if (!isCurrent(token) || sequence !== viewSequence || activeViewId.value !== id || route.query.view_dirty === '1') return true
    const views = Array.isArray(response.data) ? response.data : response.data.items || []
    const view = views.find(item => item.id === id)
    if (!view) throw new Error('视图不存在或你没有访问权限，请选择其他视图。')
    hydratedView = key
    const beforeList = listSequence
    await applySavedView(view, true)
    await nextTick()
    if (isCurrent(token) && listSequence === beforeList) await loadList()
  } catch (error) {
    if (isCurrent(token) && sequence === viewSequence) { viewError.value = errorMessage(error); rows.value = []; total.value = 0; stats.value = {} }
  } finally { if (isCurrent(token) && sequence === viewSequence) loading.value = false }
  return true
}
async function retryView() { hydratedView = ''; if (!await hydrateSavedView()) await loadList() }

function openDetail(id, event) {
  if (!positiveId(id) || !active.value) return
  if (!detailId.value) triggerElement = event?.currentTarget || null
  return navigateQuery({ ...currentQuery(), bug_id: String(id) })
}
async function closeDetail() {
  const query = currentQuery(); delete query.bug_id
  await navigateQuery(query)
  if (!detailId.value) { detailFullscreen.value = false; await nextTick(); if (triggerElement?.isConnected) triggerElement.focus(); else listArea.value?.focus() }
}
function handleDetailEscape(event) { if (event.defaultPrevented) return; event.preventDefault(); event.stopPropagation(); closeDetail() }
function onDetailLoaded(bug) {
  if (!active.value || bug.id !== detailId.value || Number(bug.project_id) !== projectId.value) return
  selectedDetail.value = bug
  const key = `${contextKey.value}:${bug.id}`
  if (viewed.has(key)) return
  viewed.add(key)
  const token = generation
  updateBugPersonal(projectId.value, bug.id, { viewed: true }, { silentError: true }).catch(() => {
    if (isCurrent(token) && detailId.value === bug.id) notice.value = { text: '详情已打开，但最近浏览记录未更新。' }
  })
}
function onDetailSaved(bug) {
  if (!active.value || Number(bug.project_id) !== projectId.value) return
  if (detailId.value === bug.id) selectedDetail.value = bug
  loadList()
}
async function onDetailDeleted(id) {
  if (detailId.value === id) {
    deletedDetailId = id
    try { await closeDetail() } finally { deletedDetailId = null }
  }
  notice.value = { text: '缺陷已删除。' }; await loadList()
}
const detailLink = id => new URL(router.resolve({ path: route.path, query: { ...currentQuery(), bug_id: String(id) } }).href, window.location.origin).href
async function copyDetailLink() {
  if (!detailId.value || copyingLink.value) return
  const token = generation, id = detailId.value; copyingLink.value = true
  try { await navigator.clipboard.writeText(detailLink(id)); if (isCurrent(token) && detailId.value === id) ElMessage.success('缺陷链接已复制') }
  catch { if (isCurrent(token) && detailId.value === id) ElMessage.warning('复制失败，请复制浏览器地址栏中的链接。') }
  finally { if (isCurrent(token)) copyingLink.value = false }
}
async function copySelectedLinks() {
  const token = generation
  try { await navigator.clipboard.writeText(selectedRows.value.map(row => detailLink(row.id)).join('\n')); if (isCurrent(token)) ElMessage.success('所选缺陷链接已复制') }
  catch { if (isCurrent(token)) ElMessage.warning('复制失败，请打开详情后从地址栏复制链接。') }
}
function returnToRequirement() { if (state.value.requirement_id) router.push({ name: 'RequirementDetail', params: { projectId: projectId.value, reqId: state.value.requirement_id }, query: { projectName: route.query.projectName } }) }

const createVisible = ref(false), createForm = ref(newBugForm()), createFormRef = ref(null), formKey = ref(0)
const creating = ref(false), createError = ref(''), continuousCreate = ref(false), createBaseline = ref('')
const draftsVisible = ref(false), drafts = ref([]), draftError = ref('')
let activeDraftId = null, createRequestId = newBugRequestId(), submittedFingerprint = '', createLeavePromise = null
const createDirty = computed(() => createVisible.value && JSON.stringify(createForm.value) !== createBaseline.value)
function resetCreateForm() {
  createForm.value = newBugForm()
  if (state.value.requirement_id) createForm.value.related_requirement_ids = [state.value.requirement_id]
  createBaseline.value = JSON.stringify(createForm.value); createRequestId = newBugRequestId(); submittedFingerprint = ''; activeDraftId = null
  createError.value = ''; formKey.value++
}
function openCreate() { if (!active.value || !permissions.value.create) return; continuousCreate.value = false; resetCreateForm(); createVisible.value = true }
function normalizeCreateBaseline(html) { if (createBaseline.value) { const baseline = JSON.parse(createBaseline.value); baseline.description = html; createBaseline.value = JSON.stringify(baseline) } }
function openDrafts() {
  if (!active.value || !permissions.value.create) return
  drafts.value = []; draftError.value = ''; draftsVisible.value = true
  try { drafts.value = getBugDrafts(userId.value, projectId.value) } catch { draftError.value = '本地草稿读取失败，请检查浏览器存储后重试。' }
}
function saveDraft() {
  if (!active.value || !createVisible.value || creating.value) return false
  try {
    const form = { ...createForm.value, description: createFormRef.value?.getCleanDescription?.() ?? createForm.value.description }
    const saved = saveBugDraft(userId.value, projectId.value, { id: activeDraftId, request_id: createRequestId, request_fingerprint: submittedFingerprint, form })
    activeDraftId = saved.id; createBaseline.value = JSON.stringify(createForm.value); createError.value = ''; ElMessage.success('已保存到本地草稿箱'); return true
  } catch (error) { createError.value = errorMessage(error); return false }
}
function restoreDraft(draft) {
  if (!active.value || !permissions.value.create) return
  createForm.value = { ...newBugForm(), ...clone(draft.form) }; activeDraftId = draft.id; createRequestId = draft.request_id || newBugRequestId()
  submittedFingerprint = draft.request_fingerprint || ''; createBaseline.value = JSON.stringify(createForm.value); createError.value = ''; continuousCreate.value = false
  formKey.value++; draftsVisible.value = false; createVisible.value = true
}
async function removeDraft(draft) {
  const token = generation
  try {
    await confirm(`删除本地草稿「${draft.form.title || '未命名缺陷'}」？`, '删除草稿', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
    if (!isCurrent(token)) return
    deleteBugDraft(userId.value, projectId.value, draft.id); drafts.value = getBugDrafts(userId.value, projectId.value)
  } catch (error) { if (error instanceof Error && isCurrent(token)) draftError.value = errorMessage(error) }
}
const formatDraftTime = value => value ? new Date(value).toLocaleString() : ''
async function confirmCreateLeave() {
  if (creating.value) return false
  if (!createDirty.value) return true
  if (createLeavePromise) return createLeavePromise
  createLeavePromise = (async () => { try { await confirm('尚未创建的内容将丢失，确定放弃吗？', '放弃新建缺陷', { type: 'warning', confirmButtonText: '放弃', cancelButtonText: '继续编辑' }); return true } catch { return false } finally { createLeavePromise = null } })()
  return createLeavePromise
}
async function closeCreate(done) { if (await confirmCreateLeave()) { createVisible.value = false; if (typeof done === 'function') done() } }
async function submitCreate() {
  if (!active.value || creating.value || !createVisible.value || !permissions.value.create) return false
  const token = generation, project = projectId.value, user = userId.value
  creating.value = true; createError.value = ''
  try {
    if (!await createFormRef.value?.validate() || !isCurrent(token)) return false
    const payload = { ...Object.fromEntries(Object.keys(newBugForm()).map(field => [field, clone(createForm.value[field])])), title: createForm.value.title.trim(), description: createFormRef.value?.getCleanDescription?.() ?? createForm.value.description }
    const fingerprint = JSON.stringify(payload)
    if (submittedFingerprint && submittedFingerprint !== fingerprint) createRequestId = newBugRequestId()
    submittedFingerprint = fingerprint
    const response = await createBug(project, { ...payload, client_request_id: createRequestId }, { silentError: true })
    if (!isCurrent(token)) return true
    if (activeDraftId) { try { deleteBugDraft(user, project, activeDraftId) } catch { ElMessage.warning('缺陷已创建，但本地草稿清理失败，请勿重复提交。') } }
    if (continuousCreate.value) resetCreateForm(); else createVisible.value = false
    notice.value = { text: '缺陷创建成功；列表继续保留当前筛选条件。', id: response.data.id }
    await loadList(); return true
  } catch (error) { if (isCurrent(token)) createError.value = errorMessage(error); return false }
  finally { if (isCurrent(token)) creating.value = false }
}
async function guardLeave(to) {
  if (!active.value) return true
  const token = generation
  if (createVisible.value && !await confirmCreateLeave()) return false
  const detailChanges = to.path !== route.path || String(to.query.bug_id || '') !== String(route.query.bug_id || '')
  if (detailChanges && detailRef.value && detailId.value !== deletedDetailId && !await detailRef.value.beforeClose()) return false
  if (!isCurrent(token)) return false
  if (createVisible.value) createVisible.value = false
  return true
}
onBeforeRouteLeave(guardLeave)
onBeforeRouteUpdate(guardLeave)
function beforeUnload(event) {
  if (createDirty.value || creating.value || detailRef.value?.isDirty || detailRef.value?.saving) { event.preventDefault(); event.returnValue = '' }
}
watch(() => [contextKey.value, JSON.stringify(state.value), activeViewId.value, route.query.view_dirty, JSON.stringify(invalidLinkFields.value)], async (current, previous) => {
  const contextChanged = !previous || current[0] !== previous[0]
  if (contextChanged) {
    generation++; listSequence++; metadataSequence++; viewSequence++; navigationSequence++; pendingQuery = null
    listController?.abort(); metadataController?.abort(); clearTimeout(searchTimer); hydratedView = ''; viewed.clear()
    rows.value = []; total.value = 0; stats.value = {}; selectedDetail.value = null; metadata.value = emptyMetadata(); metadataError.value = ''; listError.value = ''; viewError.value = ''
    createVisible.value = false; draftsVisible.value = false; creating.value = false; copyingLink.value = false; detailFullscreen.value = false; notice.value = null; clearSelection()
    if (active.value) loadMetadata()
  }
  keywordInput.value = state.value.keyword
  if (!active.value) return
  if (state.value.filter_error || invalidViewLink.value) {
    listSequence++; listController?.abort(); loading.value = false; rows.value = []; total.value = 0; stats.value = {}
    return
  }
  if (current[3] === '1' && previous?.[3] !== '1') { viewSequence++; viewError.value = '' }
  const token = generation
  if (await hydrateSavedView()) return
  if (!isCurrent(token)) return
  const previousState = previous ? JSON.parse(previous[1]) : null
  if (contextChanged || !previousState || previousState.filter_error || current[2] !== previous[2] || current[3] !== previous[3] || current[4] !== previous[4] || JSON.stringify(bugApiParams(previousState)) !== JSON.stringify(bugApiParams(state.value))) await loadList()
}, { immediate: true, flush: 'sync' })
watch(detailId, () => { selectedDetail.value = null; copyingLink.value = false; viewed.clear(); if (!detailId.value) detailFullscreen.value = false })
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => { disposed = true; generation++; listSequence++; metadataSequence++; viewSequence++; listController?.abort(); metadataController?.abort(); clearTimeout(searchTimer); window.removeEventListener('beforeunload', beforeUnload) })
</script>

<style scoped>
.bug-layout{display:flex;flex:1;min-height:0;overflow:hidden;color:var(--el-text-color-primary);--el-border-radius-base:6px}.bug-workbench{position:relative;min-width:0;flex:1;padding:20px 24px 16px;background:var(--el-bg-color-page);display:flex;flex-direction:column;gap:16px;overflow:hidden}.page-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-shrink:0}.page-heading h1{margin:0;font-size:21px;font-weight:600;line-height:28px}.page-heading p{margin:5px 0 0;color:var(--el-text-color-regular);font-size:12px}.heading-actions{display:flex;gap:10px}.heading-actions .el-button{margin:0}.section-caption{display:flex;justify-content:space-between;color:var(--el-text-color-regular);font-size:12px;margin-bottom:8px}.section-caption span+span{color:var(--el-text-color-placeholder)}.overview-cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.overview-card{background:var(--el-bg-color);border:1px solid var(--el-border-color-light);border-radius:8px;padding:13px 16px;display:flex;align-items:center;justify-content:space-between}.overview-card>span{font-size:13px;display:flex;align-items:center;gap:8px}.overview-card i{width:7px;height:7px;border-radius:50%;background:var(--el-color-info)}.overview-card i.completed{background:var(--el-color-success)}.overview-card i.participants{background:var(--el-color-primary)}.overview-card i.mine{background:var(--el-color-primary-light-3)}.overview-card strong{font-size:24px;font-weight:600}.list-panel{display:flex;flex-direction:column;min-height:0;flex:1;border:1px solid var(--el-border-color-light);border-radius:10px;background:var(--el-bg-color);overflow:hidden}.scope-tabs{display:flex;align-items:center;padding:0 22px;gap:25px;border-bottom:1px solid var(--el-border-color-light);overflow-x:auto;flex-shrink:0}.scope-tabs button{font:inherit;font-size:13px;line-height:47px;background:none;border:0;border-bottom:2px solid transparent;white-space:nowrap;color:var(--el-text-color-regular);cursor:pointer;padding:0 1px}.scope-tabs button.active{color:var(--app-accent-text, var(--el-color-primary));border-color:var(--el-color-primary);font-weight:600}.scope-tabs button:focus-visible,.bug-name:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:-2px}.view-toolbar,.query-toolbar{display:flex;align-items:center;gap:10px;padding:13px 22px 0;flex-wrap:wrap;flex-shrink:0}.query-toolbar{padding-bottom:13px}.search-input{width:260px}.sort-select{width:195px}.group-select{width:150px}.toolbar-spacer{flex:1}.query-toolbar>.el-button,.view-toolbar>.el-button{margin:0}.filter-editor{display:flex;flex-direction:column;gap:9px}.filter-editor p{margin:0;color:var(--el-text-color-placeholder);font-size:12px}.filter-editor label,.display-editor label{font-size:12px;color:var(--el-text-color-regular);margin-top:3px}.filter-editor>.el-select{width:100%}.popover-footer{display:flex;justify-content:flex-end;margin-top:6px;border-top:1px solid var(--el-border-color-lighter);padding-top:12px}.display-editor{display:flex;flex-direction:column;gap:6px}.display-editor>strong{margin-bottom:6px}.display-editor>.el-checkbox{margin-right:0;height:27px}.condition-chips{display:flex;flex-wrap:wrap;align-items:center;gap:7px;padding:0 22px 12px}.group-navigation{display:flex;gap:8px;padding:0 22px 12px;overflow-x:auto;flex-shrink:0}.group-navigation button{white-space:nowrap;border:1px solid var(--el-border-color-light);border-radius:5px;background:var(--el-bg-color);font-size:12px;padding:6px 10px;color:var(--el-text-color-regular);cursor:pointer}.group-navigation button.active{background:var(--el-color-primary-light-9);color:var(--app-accent-text, var(--el-color-primary));border-color:var(--el-color-primary-light-7)}.group-navigation b{font-weight:500;margin-left:5px}.relation-notice,.list-notice,.selection-bar{display:flex;align-items:center;gap:10px;background:var(--el-color-primary-light-9);color:var(--app-accent-text, var(--el-color-primary));padding:8px 22px;font-size:12px;flex-shrink:0}.selection-bar{background:var(--el-color-primary-light-9);border-top:1px solid var(--el-border-color-lighter)}.list-notice>.el-button:last-child{margin-left:auto}.table-area{flex:1;min-height:180px;overflow:auto;outline:none}.list-skeleton{padding:24px}.bug-table{--el-table-header-bg-color:var(--el-fill-color-light);--el-table-header-text-color:var(--el-text-color-regular);--el-table-border-color:var(--el-border-color-lighter);font-size:13px}.bug-table :deep(.el-table__cell){padding:10px 0}.bug-table.compact :deep(.el-table__cell){padding:5px 0}.bug-table.comfortable :deep(.el-table__cell){padding:17px 0}.bug-table :deep(.selected-bug){--el-table-tr-bg-color:var(--el-color-primary-light-9)}.bug-name{display:flex;gap:10px;align-items:flex-start;padding:4px 0;border:0;background:none;text-align:left;color:var(--el-text-color-primary);cursor:pointer;max-width:100%;font:inherit}.bug-icon{display:flex;width:23px;height:23px;align-items:center;justify-content:center;color:var(--el-color-danger);background:var(--el-color-danger-light-9);border-radius:5px;margin-top:2px;flex-shrink:0}.bug-icon svg{width:15px;height:15px}.bug-name>span+span{min-width:0}.bug-name strong{display:block;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bug-name:hover strong{color:var(--app-accent-text, var(--el-color-primary))}.bug-name small{display:block;color:var(--el-text-color-placeholder);font-size:11px;line-height:18px;margin-top:3px}.priority{font-size:12px;font-weight:600;padding:4px 7px;background:var(--el-fill-color-light);color:var(--el-text-color-secondary);border-radius:4px}.priority.critical{background:var(--el-color-danger-light-9);color:var(--el-color-danger)}.priority.high{background:var(--el-color-warning-light-9);color:var(--el-color-warning)}.priority.medium{background:color-mix(in srgb, #427cce 12%, var(--el-bg-color));color:#427cce}.list-footer{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:13px 22px;border-top:1px solid var(--el-border-color-light);font-size:12px;color:var(--el-text-color-regular);flex-shrink:0}.error-state{display:flex;align-items:center;flex-direction:column;justify-content:center;min-height:240px;text-align:center;padding:24px;color:var(--el-text-color-regular)}.error-state>.el-icon{font-size:28px;color:var(--el-color-warning)}.error-state h3{font-size:15px;margin:12px 0 6px}.error-state p{font-size:13px;margin:0 0 14px}.detail-backdrop{position:absolute;inset:0;background:rgba(31,35,41,.12);z-index:20}.detail-panel{position:absolute;right:0;top:0;bottom:0;width:min(860px,calc(100% - 36px));background:var(--el-bg-color);box-shadow:-8px 0 30px rgba(31,35,41,.13);z-index:21;display:flex;flex-direction:column;min-height:0}.detail-panel.fullscreen{width:100%;left:0}.detail-header{display:flex;justify-content:space-between;align-items:flex-start;gap:18px;border-bottom:1px solid var(--el-border-color-light);padding:19px 24px;flex-shrink:0}.detail-title{min-width:0}.detail-title small{font-size:12px;color:var(--el-text-color-placeholder)}.detail-title h2{font-size:17px;line-height:1.5;margin:5px 0 4px;word-break:break-word}.detail-title>span{font-size:12px;color:var(--el-text-color-regular)}.detail-navigation{display:flex;gap:5px;align-items:center;flex-shrink:0}.detail-navigation .el-button{margin:0;padding:7px;min-height:28px}.neighbor-caption{font-size:11px;color:var(--el-text-color-placeholder);margin-right:3px}.detail-hint{font-size:12px;color:var(--el-text-color-secondary);background:var(--el-fill-color-light);margin:0;padding:8px 24px}.detail-panel :deep(.bug-detail-content){flex:1;min-height:0;overflow-y:auto;padding:20px 24px}.create-footer{display:flex;gap:10px;align-items:center}.create-footer>span{flex:1}.create-footer .el-button{margin:0}.draft-caption{font-size:12px;color:var(--el-text-color-placeholder)}.draft-row{display:flex;align-items:center;gap:12px;border-bottom:1px solid var(--el-border-color-lighter);padding:14px 0}.draft-row>div{flex:1;min-width:0}.draft-row strong{font-size:14px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:500}.draft-row small{display:block;font-size:12px;color:var(--el-text-color-placeholder);margin-top:4px}@media(max-width:1000px){.bug-workbench{padding:16px}.scope-tabs{gap:17px}.detail-header{flex-direction:column}.detail-navigation{align-self:flex-end}.query-toolbar,.view-toolbar{padding-left:16px;padding-right:16px}.overview-card{padding:12px}.overview-card strong{font-size:21px}}@media(max-width:650px){.overview-cards{grid-template-columns:repeat(2,minmax(0,1fr))}.heading-actions{gap:4px}.page-heading p{display:none}.detail-panel{width:100%}.list-footer{flex-wrap:wrap}.create-footer{flex-wrap:wrap}.search-input{width:100%}.scope-tabs{padding:0 16px}.sort-select{width:175px}}
</style>
