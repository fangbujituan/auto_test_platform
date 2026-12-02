<template>
  <el-config-provider :locale="zhCn" :z-index="REQUIREMENT_Z_INDEX">
  <MainLayout>
    <div v-if="routeContext" class="requirement-layout">
      <ProjectSidebar active-module="requirement" :project-id="projectId" :project-name="projectName" @stay="refreshAll" />
      <main class="workbench">
        <header class="page-heading">
          <div><h1>需求管理</h1><span class="page-caption">聚焦需求进展，让协作有序推进</span></div>
          <div class="heading-actions">
            <el-dropdown @command="handleManage"><el-button>管理<el-icon class="icon-right"><ArrowDown /></el-icon></el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="sprint">冲刺管理</el-dropdown-item><el-dropdown-item v-if="canManageTags" command="tags">标签管理</el-dropdown-item><el-dropdown-item v-if="permissions.manage" command="configuration">字段与流程</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
            <el-button v-if="permissions.create" @click="openDrafts">草稿箱</el-button>
            <el-button v-if="permissions.create" type="primary" :icon="Plus" @click="openCreate">新建需求</el-button>
          </div>
        </header>
        <section class="overview" aria-label="项目概览">
          <span class="section-label">项目概览</span>
          <div v-if="overviewError" class="overview-error" role="alert">项目概览暂不可用 <el-button link type="primary" @click="loadOverview">重试</el-button></div>
          <div v-else class="overview-cards">
            <button v-for="card in overviewCards" :key="card.key" class="overview-card" :disabled="overviewLoading" @click="applyOverview(card.key)">
              <span class="card-label"><i :class="card.key" />{{ card.label }}</span><strong>{{ overviewLoading ? '—' : overview[card.key] }}</strong>
            </button>
          </div>
        </section>
        <section class="list-panel" aria-label="需求列表">
          <RequirementViews :project-id="projectId" :user-id="userId" :selected-id="activeViewId" :current-config="currentViewConfig" :can-share="permissions.manage" @apply="applySavedView" />
          <nav class="scope-tabs" aria-label="需求范围"><button v-for="tab in scopes" :key="tab.value" :class="{active: state.scope === tab.value}" :aria-current="state.scope === tab.value ? 'page' : undefined" @click="changeScope(tab.value)">{{ tab.label }}</button><span v-if="state.scope === 'recent'" class="local-hint">本设备最近 50 条</span></nav>
          <div class="view-switches"><el-radio-group :model-value="state.layout" aria-label="需求展示方式" @change="layout => setQuery({...queryState(),layout})"><el-radio-button value="table">表格</el-radio-button><el-radio-button value="board">看板</el-radio-button><el-radio-button value="gantt">甘特图</el-radio-button><el-radio-button value="tree">层级</el-radio-button></el-radio-group><el-select :model-value="state.personal" clearable placeholder="全部个人标记" aria-label="个人标记筛选" @change="personal => setQuery({...queryState(),personal,page:1})"><el-option value="followed" label="我关注的" /><el-option value="favorited" label="我收藏的" /></el-select><RequirementAdvancedFilter :model-value="state.advanced_filter" :statuses="metadata.statuses" :priorities="metadata.priorities" :sprints="sprints" :members="members" :tags="allTags" @update:model-value="advanced_filter => setQuery({...queryState(),advanced_filter,page:1})" /></div>
          <div class="query-toolbar">
            <el-input v-model="keywordInput" class="search-input" :prefix-icon="Search" placeholder="搜索标题、编号或描述" clearable aria-label="搜索需求" @input="scheduleSearch" @clear="applySearch" @keyup.enter="applySearch" />
            <el-popover v-model:visible="filterVisible" trigger="click" :width="360" @before-enter="beginFilters">
              <template #reference><el-button ref="filterTriggerRef" :type="filterCount ? 'primary' : 'default'" :plain="!!filterCount" :icon="Filter">筛选<span v-if="filterCount"> · {{ filterCount }}</span></el-button></template>
              <div class="filter-editor" @keydown.esc="closeFilterWithEscape"><strong>筛选需求</strong><p>同一字段满足任一值，不同字段同时满足</p>
                <label>状态</label><el-select v-model="filterDraft.statuses" multiple clearable placeholder="不限状态" aria-label="筛选状态"><el-option v-for="o in metadata.statuses" :key="o.value" :label="o.label" :value="o.value" /></el-select>
                <label>优先级</label><el-select v-model="filterDraft.priorities" multiple clearable placeholder="不限优先级" aria-label="筛选优先级"><el-option v-for="o in metadata.priorities" :key="o.value" :label="o.label" :value="o.value" /></el-select>
                <label>冲刺 <el-checkbox v-model="filterDraft.sprint_empty" @change="value => value && (filterDraft.sprint_ids = [])">未关联</el-checkbox></label><el-select v-model="filterDraft.sprint_ids" :disabled="filterDraft.sprint_empty" multiple clearable filterable placeholder="不限冲刺" aria-label="筛选冲刺"><el-option v-for="o in sprints" :key="o.id" :label="o.name" :value="o.id" /></el-select>
                <label>关联人 <el-checkbox v-model="filterDraft.assignee_empty" @change="value => value && (filterDraft.assignee_ids = [])">未关联</el-checkbox></label><el-select v-model="filterDraft.assignee_ids" :disabled="filterDraft.assignee_empty" multiple clearable filterable placeholder="不限关联人" aria-label="筛选关联人"><el-option v-for="o in members" :key="o.user_id" :label="o.username" :value="o.user_id" /></el-select>
                <label>主要负责人 <el-checkbox v-model="filterDraft.owner_empty" @change="value => value && (filterDraft.owner_ids = [])">未设置</el-checkbox></label><el-select v-model="filterDraft.owner_ids" :disabled="filterDraft.owner_empty" multiple clearable filterable placeholder="不限负责人" aria-label="筛选主要负责人"><el-option v-for="o in members" :key="o.user_id" :label="o.username" :value="o.user_id" /></el-select>
                <el-checkbox v-model="filterDraft.overdue">仅看已逾期需求</el-checkbox>
                <label>标签</label><el-select v-model="filterDraft.tag_ids" multiple clearable filterable placeholder="不限标签" aria-label="筛选标签"><el-option v-for="o in allTags" :key="o.id" :label="o.name" :value="o.id" /></el-select>
                <div class="popover-footer"><el-button @click="filterVisible = false">取消</el-button><el-button type="primary" @click="applyFilters">应用</el-button></div>
              </div>
            </el-popover>
            <el-select v-if="state.scope !== 'recent'" :model-value="`${state.sort_by}:${state.sort_order}`" class="sort-select" aria-label="排序" @change="changeSort"><el-option v-for="sort in sortOptions" :key="sort.value" :value="sort.value" :label="sort.label" /></el-select>
            <el-select :model-value="state.group_by" class="group-select" aria-label="需求分组" @change="group_by => setQuery({...queryState(),group_by,group_key:'',page:1})"><el-option label="不分组" value="none" /><el-option label="按状态分组" value="status" /><el-option label="按冲刺分组" value="sprint" /></el-select>
            <span class="toolbar-spacer" />
            <el-popover v-model:visible="displayVisible" trigger="click" :width="270"><template #reference><el-button ref="displayTriggerRef" :icon="Setting">显示设置</el-button></template>
              <div class="display-settings" @keydown.esc.stop.prevent="closeDisplaySettings"><strong>表格显示</strong><p>编号与名称始终显示</p><div v-for="(column, index) in orderedColumnOptions" :key="column.id" class="column-option"><el-checkbox :model-value="preferences.columns.includes(column.id)" @change="value => toggleColumn(column.id, value)">{{ column.label }}</el-checkbox><span v-if="preferences.columns.includes(column.id)"><el-button text size="small" :icon="ArrowUp" :disabled="index === 0" :aria-label="`上移${column.label}`" @click="moveColumn(column.id, -1)" /><el-button text size="small" :icon="ArrowDown" :disabled="index >= preferences.columns.length - 1" :aria-label="`下移${column.label}`" @click="moveColumn(column.id, 1)" /></span></div><label class="density-label">行高</label><el-radio-group v-model="preferences.density" size="small" @change="persistPreferences"><el-radio-button value="standard">标准</el-radio-button><el-radio-button value="compact">紧凑</el-radio-button></el-radio-group><el-button link type="primary" @click="resetPreferences">恢复默认</el-button></div>
            </el-popover>
            <el-button :icon="Refresh" aria-label="刷新列表" title="刷新列表" @click="refreshAll" />
          </div>
          <div v-if="state.group_by !== 'none'" class="group-navigation" aria-label="需求分组导航">
            <span>{{ state.group_by === 'status' ? '状态分组' : '冲刺分组' }}</span>
            <span v-if="groupsError" class="group-error">分组统计暂不可用 <el-button link @click="loadGroups">重试</el-button></span>
            <template v-else><button :class="{active:!state.group_key}" :disabled="groupsLoading" @click="setQuery({...queryState(),group_key:'',page:1})">全部分组 <b>{{ groupsLoading ? '…' : groupsTotal }}</b></button><button v-for="group in groups" :key="String(group.key)" :class="{active:state.group_key === String(group.key)}" :disabled="groupsLoading" @click="setQuery({...queryState(),group_key:String(group.key),page:1})">{{ group.label || '未设置' }} <b>{{ group.count }}</b></button></template>
          </div>
          <div v-if="conditionChips.length" class="condition-chips"><el-tag v-for="chip in conditionChips" :key="chip.key" closable type="info" effect="plain" @close="removeCondition(chip)">{{ chip.label }}</el-tag><el-button link type="primary" @click="clearFilters">清空</el-button></div>
          <div v-if="notice" class="query-notice" role="status"><span>{{ notice.text }}</span><el-button v-if="notice.id" link type="primary" @click="openDetail(notice.id)">查看需求</el-button><el-button text :icon="Close" aria-label="关闭提示" @click="notice = null" /></div>
          <el-alert v-if="optionsError" class="options-error" :title="optionsError" type="warning" :closable="false" show-icon><el-button link type="primary" @click="loadOptions">重试</el-button></el-alert>
          <RequirementBatchActions v-if="permissions.edit && state.layout === 'table'" :project-id="projectId" :user-id="userId" :context-key="batchContextKey" :rows="selectedRows" :priorities="metadata.priorities" :sprints="sprints" :tags="allTags" :members="members" @clear="clearSelection" @completed="onBatchCompleted" />
          <div class="table-area" tabindex="-1" ref="tableArea">
            <div v-if="(state.layout === 'table' && listError) || metadataError" class="error-state" role="alert"><el-icon><Warning /></el-icon><h3>{{ errorStatus === 403 ? '暂无访问权限' : '需求暂时无法加载' }}</h3><p>{{ listError || metadataError }}</p><el-button :loading="loading" @click="refreshAll">重新加载</el-button></div>
            <el-skeleton v-else-if="state.layout === 'table' && loading && !requirements.length" :rows="8" animated class="list-skeleton" />
            <RequirementAlternateViews v-else-if="state.layout !== 'table'" :key="`${projectId}:${userId}`" :mode="state.layout" :rows="projection.rows.value" :summary="projection.summary.value" :loading="projection.loading.value" :complete="projection.complete.value" :stale="projection.stale.value" :load-error="projection.error.value" @load-more="loadProjectionMore()" @load-all="loadProjectionMore(true)" @cancel-load="projection.cancel()" @refresh="loadRequirements(true)" @reveal-parent="id => loadProjectionMore(false,id)" :statuses="metadata.statuses" :priorities="metadata.priorities" :editable="permissions.edit" :context-key="JSON.stringify(state)" :project-id="projectId" :user-id="Number(userId)" :params="apiParams() || {}" :before-save="captureBeforeSave" @open="openDetail" @saved="row => onSaved(row,true)" />
            <el-table v-else ref="tableRef" v-loading="loading" :data="requirements" row-key="id" height="100%" :class="['requirement-table', preferences.density]" :row-class-name="({row}) => row.id === detailId ? 'selected-requirement' : ''" @selection-change="onSelectionChange">
              <el-table-column v-if="permissions.edit" type="selection" width="44" fixed="left" :selectable="row => row.permissions?.edit !== false" />
              <el-table-column label="编号与名称" fixed="left" min-width="300"><template #default="{row}"><button class="requirement-name" :data-requirement-id="row.id" @click="openDetail(row.id, $event)"><span class="req-icon"><Tickets /></span><span class="name-copy"><span class="req-title">{{ row.title }}</span><span class="req-number">{{ row.req_number }}</span></span></button></template></el-table-column>
              <el-table-column v-for="column in visibleColumns" :key="column.id" :label="column.label" :min-width="column.width" :show-overflow-tooltip="!inlineFields.includes(column.id)"><template #default="{row}"><RequirementInlineCell v-if="inlineFields.includes(column.id)" :row="row" :field="column.id" :editable="permissions.edit" :statuses="metadata.statuses" :priorities="metadata.priorities" :sprints="sprints" :tags="allTags" :members="members" :before-save="captureBeforeSave" @saved="row => onSaved(row, true)" /><span v-else-if="column.id === 'description'" class="muted">{{ plainDescription(row) || '暂无描述' }}</span><span v-else-if="['created_at','updated_at'].includes(column.id)">{{ formatDate(row[column.id]) }}</span><span v-else>{{ row[column.id] || '—' }}</span></template></el-table-column>
              <el-table-column label="" width="52" fixed="right"><template #default="{row}"><el-dropdown trigger="click" @command="command => rowCommand(command, row)"><el-button text :icon="MoreFilled" :aria-label="`${row.title}的更多操作`" /><template #dropdown><el-dropdown-menu><el-dropdown-item command="open">查看详情</el-dropdown-item><el-dropdown-item command="independent">在独立页打开</el-dropdown-item><el-dropdown-item command="followed" :disabled="personalSaving.includes(row.id)">{{ row.followed ? '取消关注' : '关注需求' }}</el-dropdown-item><el-dropdown-item command="favorited" :disabled="personalSaving.includes(row.id)">{{ row.favorited ? '取消收藏' : '收藏需求' }}</el-dropdown-item><el-dropdown-item v-if="permissions.delete" command="delete" divided class="danger-option">删除需求</el-dropdown-item></el-dropdown-menu></template></el-dropdown></template></el-table-column>
              <template #empty><el-empty :description="emptyDescription" :image-size="80"><el-button v-if="conditionChips.length" @click="clearFilters">清空筛选</el-button><el-button v-else-if="permissions.create && state.scope === 'all'" type="primary" @click="openCreate">新建需求</el-button></el-empty></template>
            </el-table>
          </div>
          <footer class="list-footer"><span>共 {{ state.layout === 'table' ? total : projection.loading.value && !projection.rows.value.length ? '—' : projection.summary.value.total }} 条{{ conditionChips.length || state.scope !== 'all' ? '匹配需求' : '需求' }}</span><el-pagination v-if="state.layout === 'table'" background layout="sizes, prev, pager, next" :page-sizes="[20, 50, 100]" :total="total" :current-page="state.page" :page-size="state.per_page" @update:current-page="page => setQuery({...queryState(), page})" @update:page-size="per_page => setQuery({...queryState(), per_page, page:1})" /></footer>
        </section>
        <div v-if="detailId" class="detail-backdrop" aria-hidden="true" @click.self="closeDetail" />
        <aside v-if="detailId" class="detail-panel" role="dialog" aria-label="需求详情" @keydown.esc="handleDetailEscape">
          <header class="detail-header"><div class="detail-title"><span class="req-number">{{ selectedDetail?.req_number || '需求详情' }}</span><h2>{{ selectedDetail?.title || '查看需求' }}</h2><span v-if="selectedDetail" class="detail-summary">{{ statusLabel(selectedDetail.status) }} · {{ priorityLabel(selectedDetail.priority) }}</span></div><div class="detail-navigation"><el-button :icon="ArrowLeft" :disabled="neighborsLoading || !neighbors.previous_id" :loading="neighborDirection === 'previous_id'" aria-label="上一条需求" title="上一条需求" @click="navigateNeighbor('previous_id')" /><el-button :icon="ArrowRight" :disabled="neighborsLoading || !neighbors.next_id" :loading="neighborDirection === 'next_id'" aria-label="下一条需求" title="下一条需求" @click="navigateNeighbor('next_id')" /><el-button :icon="FullScreen" aria-label="在独立页打开" title="在独立页打开" @click="openIndependent(detailId)" /><el-button :icon="Link" :loading="copyingDetailLink" aria-label="复制需求链接" title="复制需求链接" @click="copyDetailLink" /><el-button ref="detailCloseRef" :icon="Close" aria-label="关闭详情" title="关闭详情（Esc）" @click="closeDetail" /></div></header>
          <p v-if="neighborMessage" class="neighbor-message" role="status">{{ neighborMessage }}</p>
          <RequirementDetailContent :key="`${projectId}:${userId}:${detailId}`" ref="detailRef" :requirement-id="detailId" :project-id="projectId" :metadata="metadata" :sprints="sprints" :tags="allTags" :members="members" :before-save="captureBeforeSave" @loaded="onDetailLoaded" @saved="onSaved" @deleted="onDeleted" />
        </aside>
      </main>
      <RequirementConfiguration v-if="permissions.manage" v-model="configurationVisible" :project-id="projectId" @saved="onConfigurationSaved" />
      <el-dialog :model-value="createVisible" title="新建需求" width="760px" class="create-requirement-dialog" destroy-on-close :close-on-click-modal="false" :before-close="closeCreate">
        <RequirementForm :key="createFormKey" ref="createFormRef" v-model="createForm" :statuses="metadata.statuses" :priorities="metadata.priorities" :sprints="sprints" :tags="allTags" :members="members" :custom-fields="metadata.custom_fields || []" :workflow-enabled="metadata.workflow_enabled" :creating="true" :disabled="creating" @description-ready="normalizeCreateBaseline" />
        <el-alert v-if="createError" :title="createError" type="error" :closable="false" show-icon />
        <template #footer><div class="create-footer"><el-checkbox v-model="continuousCreate" :disabled="creating">创建后继续新建</el-checkbox><el-button :disabled="creating" @click="saveDraft">保存本地草稿</el-button><el-button :disabled="creating" @click="closeCreate()">取消</el-button><el-button type="primary" :loading="creating" @click="submitCreate">{{ continuousCreate ? '创建并继续' : '创建' }}</el-button></div></template>
      </el-dialog>
      <el-dialog v-model="draftsVisible" title="本地草稿箱" width="640px" destroy-on-close>
        <p class="local-drafts-note">草稿仅保存在当前浏览器，按账号和项目隔离；最近 20 条保留 30 天，不会同步到其他设备。清理浏览器数据会删除本地草稿。</p>
        <div v-for="draft in drafts" :key="draft.id" class="draft-row"><div><strong>{{ draft.form.title || '未命名需求' }}</strong><span>{{ new Date(draft.updated_at).toLocaleString('zh-CN') }}</span></div><el-button @click="restoreDraft(draft)">恢复</el-button><el-button type="danger" text @click="removeDraft(draft)">删除</el-button></div>
        <el-empty v-if="!drafts.length" description="暂无本地草稿" :image-size="60" />
        <p v-if="draftError" class="draft-error" role="alert">{{ draftError }}</p>
      </el-dialog>
      <!-- 冲刺管理对话框 -->
      <el-dialog v-model="sprintDialogVisible" title="冲刺管理" width="750px" destroy-on-close>
        <div style="margin-bottom:12px;display:flex;justify-content:flex-end">
          <el-button type="primary" size="small" v-if="permissions.create" @click="openCreateSprint"><el-icon><Plus /></el-icon> 新建冲刺</el-button>
        </div>
        <el-table :data="sprints" stripe size="small">
          <el-table-column prop="name" label="冲刺名称" min-width="140" />
          <el-table-column prop="status" label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="sprintStatusType(row.status)" size="small">{{ sprintStatusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="开始时间" width="160">
            <template #default="{ row }">{{ row.start_date?.slice(0, 10) }}</template>
          </el-table-column>
          <el-table-column label="结束时间" width="160">
            <template #default="{ row }">{{ row.end_date?.slice(0, 10) }}</template>
          </el-table-column>
          <el-table-column prop="creator_name" label="创建人" width="90" />
          <el-table-column label="操作" width="120">
            <template #default="{ row }">
              <el-button link type="primary" size="small" v-if="permissions.edit" @click="openEditSprint(row)">编辑</el-button>
              <el-button link type="danger" size="small" v-if="permissions.delete" @click="deleteSprintConfirm(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <!-- 内嵌冲刺表单 -->
        <el-dialog v-model="sprintFormVisible" :title="sprintForm.id ? '编辑冲刺' : '新建冲刺'" width="500px" append-to-body>
          <el-form ref="sprintFormRef" :model="sprintForm" :rules="sprintRules" label-width="80px">
            <el-form-item label="冲刺名称" prop="name">
              <el-input v-model="sprintForm.name" placeholder="如：Sprint 1" />
            </el-form-item>
            <el-form-item label="时间范围" prop="dateRange">
              <el-date-picker v-model="sprintForm.dateRange" type="daterange" range-separator="至" start-placeholder="开始日期" end-placeholder="结束日期" style="width:100%" value-format="YYYY-MM-DD" />
            </el-form-item>
            <el-form-item label="状态">
              <el-select v-model="sprintForm.status" style="width:100%">
                <el-option label="规划中" value="planning" /><el-option label="进行中" value="active" />
                <el-option label="已完成" value="completed" /><el-option label="已取消" value="cancelled" />
              </el-select>
            </el-form-item>
            <el-form-item label="冲刺目标">
              <el-input v-model="sprintForm.goal" type="textarea" :rows="3" placeholder="本次冲刺目标" />
            </el-form-item>
          </el-form>
          <template #footer>
            <el-button @click="sprintFormVisible = false">取消</el-button>
            <el-button type="primary" :loading="sprintSubmitting" @click="submitSprint">确定</el-button>
          </template>
        </el-dialog>
      </el-dialog>

      <!-- 标签管理对话框 -->
      <el-dialog v-if="canManageTags" v-model="tagDialogVisible" title="标签管理" width="450px" destroy-on-close>
        <div style="display:flex;gap:8px;margin-bottom:12px">
          <el-input v-model="newTagName" placeholder="标签名称" size="small" style="flex:1" />
          <el-color-picker v-model="newTagColor" size="small" />
          <el-button type="primary" size="small" @click="addTag">添加</el-button>
        </div>
        <div class="tag-list">
          <div v-for="t in allTags" :key="t.id" class="tag-management-row"><template v-if="editingTag?.id === t.id"><el-input v-model="editingTag.name" size="small" :disabled="tagSaving" aria-label="标签名称" /><el-color-picker v-model="editingTag.color" size="small" :disabled="tagSaving" /><el-button size="small" :loading="tagSaving" @click="saveTag">保存</el-button><el-button size="small" :disabled="tagSaving" @click="editingTag=null">取消</el-button></template><template v-else><el-tag effect="plain" class="tag-preview"><i :style="{background:t.color}" />{{ t.name }}</el-tag><span class="toolbar-spacer" /><el-button size="small" text :disabled="tagSaving" @click="editingTag={...t}">编辑</el-button><el-button size="small" text type="danger" :disabled="tagSaving" @click="removeTag(t)">删除</el-button></template></div><p v-if="tagError" class="draft-error" role="alert">{{ tagError }}</p>
        </div>
        <el-empty v-if="allTags.length === 0" description="暂无标签" :image-size="60" />
      </el-dialog>
    </div>
    <el-result v-else icon="warning" title="无法打开需求页面" sub-title="请从项目入口重新打开，或登录后重试。" />
  </MainLayout>
  </el-config-provider>
</template>
<script setup>
import { REQUIREMENT_Z_INDEX, useRequirementConfirm } from '../utils/requirementConfirmation'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { ArrowDown, ArrowUp, ArrowLeft, ArrowRight, Close, Filter, FullScreen, Link, MoreFilled, Plus, Refresh, Search, Setting, Tickets, Warning } from '@element-plus/icons-vue'
import DOMPurify from 'dompurify'
import MainLayout from '../components/MainLayout.vue'
import ProjectSidebar from '../components/ProjectSidebar.vue'
import RequirementInlineCell from '../components/requirements/RequirementInlineCell.vue'
import RequirementForm from '../components/requirements/RequirementForm.vue'
import RequirementDetailContent from '../components/requirements/RequirementDetailContent.vue'
import RequirementViews from '../components/requirements/RequirementViews.vue'
import RequirementBatchActions from '../components/requirements/RequirementBatchActions.vue'
import RequirementConfiguration from '../components/requirements/RequirementConfiguration.vue'
import RequirementAdvancedFilter from '../components/requirements/RequirementAdvancedFilter.vue'
import RequirementAlternateViews from '../components/requirements/RequirementAlternateViews.vue'
import { createRequirementProjectionLoader } from '../utils/requirementProjection'
import { getRequirementProjection } from '../api/requirementProjection'
import { getRequirements, getRequirement, getRequirementMetadata, getRequirementOverview, getRequirementNeighbors, getRequirementGroups, createRequirement, deleteRequirement, getSprints, createSprint, updateSprint, deleteSprint, getTags, createTag, updateTag, deleteTag, updateRequirementPersonal } from '../api/requirement'
import { getProjectMembers } from '../api/member'
import { authState } from '../stores/auth'
import { defaultRequirementState, parseRequirementQuery, toRequirementQuery, toRequirementParams, recordRecentRequirement, getRecentRequirements, removeRecentRequirement, getRequirementPreferences, saveRequirementPreferences, defaultRequirementPreferences, getRequirementRouteContext, safeRequirementListReturn, saveRequirementListSession, getRequirementListSession, parseRequirementId, requirementViewConfig, getRequirementDrafts, saveRequirementDraft, deleteRequirementDraft } from '../utils/requirementWorkbench'

defineOptions({
  beforeRouteEnter(to, from) {
    // Session storage restores position across reloads; focus belongs to this navigation.
    to.meta.restoreRequirementListFocus = from.name === 'RequirementDetail'
      && String(from.params.projectId) === String(to.params.projectId)
      && safeRequirementListReturn(from.query.returnTo, to.params.projectId) === safeRequirementListReturn(to.fullPath, to.params.projectId)
  },
})

const confirmRequirement = useRequirementConfirm()

const route = useRoute(), router = useRouter()
const routeContext = computed(() => getRequirementRouteContext(route, 'RequirementManagement', authState.user?.id))
const projectId = computed(() => routeContext.value?.projectId ?? null)
let disposed = false
const isActive = () => !disposed && routeContext.value !== null
const projectName = computed(() => String(route.query.projectName || '项目详情'))
const userId = computed(() => authState.user?.id)
const state = computed(() => parseRequirementQuery(route.query))
const detailId = computed(() => { const id = Number(route.query.detail); return /^\d+$/.test(String(route.query.detail || '')) && Number.isSafeInteger(id) && id > 0 ? id : null })
const metadata = ref({statuses:[],priorities:[],permissions:{}}), metadataError = ref(''), optionsError = ref('')
const permissions = computed(() => metadata.value.permissions || {})
const canManageTags = computed(() => authState.user?.is_platform_admin === true)
const sprints = ref([]), allTags = ref([]), members = ref([])
const scopes = [{value:'all',label:'全部'}, {value:'participating',label:'我参与的'}, {value:'created',label:'我创建的'}, {value:'recent',label:'最近浏览'}]
const sortOptions = [{value:'updated_at:desc',label:'更新时间 · 最近优先'},{value:'updated_at:asc',label:'更新时间 · 最早优先'},{value:'created_at:desc',label:'创建时间 · 最近优先'},{value:'created_at:asc',label:'创建时间 · 最早优先'},{value:'priority:desc',label:'优先级 · 从高到低'},{value:'priority:asc',label:'优先级 · 从低到高'}]
const statusLabel = value => metadata.value.statuses.find(s => s.value === value)?.label || value
const priorityLabel = value => metadata.value.priorities.find(s => s.value === value)?.label || value
const errorMessage = (error, fallback) => error.response?.data?.message || error.message || fallback
const recentQueryIds = ref(getRecentRequirements(userId.value, projectId.value))
const apiParams = () => isActive() ? toRequirementParams(state.value, projectId.value, recentQueryIds.value) : null
let contextSequence = 0, optionsSequence = 0
const overview = ref({}), overviewLoading = ref(true), overviewError = ref(false)
const overviewCards = [{key:'total',label:'总需求'},{key:'unfinished',label:'未完成'},{key:'testing',label:'测试中'},{key:'participating',label:'我参与的'}]
let overviewSequence = 0
async function loadOverview() {
  if (!isActive()) return
  const sequence = ++overviewSequence; overviewLoading.value = true; overviewError.value = false
  try { const response = await getRequirementOverview({project_id:projectId.value}, {silentError:true}); if (sequence === overviewSequence) overview.value = response.data }
  catch { if (sequence === overviewSequence) overviewError.value = true }
  finally { if (sequence === overviewSequence) overviewLoading.value = false }
}
function applyOverview(key) {
  const next = {...defaultRequirementState(), per_page:state.value.per_page}
  if (key === 'unfinished') next.statuses = ['draft','pending','approved','in_progress','testing']
  if (key === 'testing') next.statuses = ['testing']
  if (key === 'participating' && userId.value) next.assignee_ids = [Number(userId.value)]
  setQuery(next)
}
async function loadOptions() {
  if (!isActive()) return
  const sequence = ++optionsSequence, requestedProject = projectId.value
  const results = await Promise.allSettled([getRequirementMetadata({project_id:requestedProject},{silentError:true}), getSprints({project_id:requestedProject}), getTags(), getProjectMembers(requestedProject)])
  if (sequence !== optionsSequence || requestedProject !== projectId.value) return
  const [meta, sprint, tags, people] = results
  metadataError.value = ''; optionsError.value = ''
  if (meta.status === 'fulfilled') metadata.value = meta.value.data
  else { metadata.value = {...metadata.value, permissions:{}}; metadataError.value = errorMessage(meta.reason, '权限及字段信息加载失败'); errorStatus.value = meta.reason.response?.status }
  if (sprint.status === 'fulfilled') sprints.value = sprint.value.data || []
  if (tags.status === 'fulfilled') allTags.value = tags.value.data || []
  if (people.status === 'fulfilled') members.value = people.value.data || []
  if ([sprint,tags,people].some(result => result.status === 'rejected')) optionsError.value = '部分冲刺、人员或标签选项加载失败，请重试。'
}
function refreshAll() { if (!isActive()) return; recentQueryIds.value = getRecentRequirements(userId.value, projectId.value); loadRequirements(true); loadOverview(); loadOptions(); loadGroups() }
const keywordInput = ref(state.value.keyword), filterVisible = ref(false), filterDraft = ref(defaultRequirementState())
const filterTriggerRef = ref(null), displayTriggerRef = ref(null), displayVisible = ref(false)
let searchTimer, pendingNavigationQuery = null, queryNavigationSequence = 0
function currentQuery() { return {...(pendingNavigationQuery || route.query)} }
function queryState() { return parseRequirementQuery(currentQuery()) }
function navigateQuery(query, replace = false) {
  if (!isActive()) return Promise.resolve()
  const sequence = ++queryNavigationSequence
  pendingNavigationQuery = query
  return router[replace ? 'replace' : 'push']({query}).finally(() => { if (sequence === queryNavigationSequence) pendingNavigationQuery = null })
}
function closeFilterWithEscape(event) { if (event.defaultPrevented) return; event.preventDefault(); event.stopPropagation(); filterVisible.value = false; nextTick(() => filterTriggerRef.value?.$el?.focus()) }
function closeDisplaySettings() { displayVisible.value = false; nextTick(() => displayTriggerRef.value?.$el?.focus()) }
function setQuery(next, replace = false) { clearTimeout(searchTimer); if (!isActive()) return; const base = currentQuery(), query = toRequirementQuery(next,base); if (parseRequirementId(base.view) && JSON.stringify(parseRequirementQuery(next)) !== JSON.stringify(parseRequirementQuery(base))) query.view_dirty = '1'; return navigateQuery(query,replace) }
function scheduleSearch() { clearTimeout(searchTimer); if (isActive()) searchTimer = setTimeout(applySearch, 300) }
function applySearch() { clearTimeout(searchTimer); return setQuery({...parseRequirementQuery(currentQuery()),keyword:keywordInput.value.trim(),page:1}) }
function changeScope(scope) { setQuery({...defaultRequirementState(),scope,per_page:state.value.per_page,layout:queryState().layout}) }
function beginFilters() { filterDraft.value = JSON.parse(JSON.stringify(state.value)) }
function applyFilters() { filterVisible.value = false; setQuery({...queryState(),...Object.fromEntries(['statuses','priorities','sprint_ids','assignee_ids','tag_ids','sprint_empty','assignee_empty','owner_ids','owner_empty','overdue'].map(key => [key,filterDraft.value[key]])),page:1}) }
function clearFilters() { setQuery({...defaultRequirementState(),scope:state.value.scope,sort_by:state.value.sort_by,sort_order:state.value.sort_order,per_page:state.value.per_page,group_by:state.value.group_by,layout:state.value.layout}) }
function changeSort(value) { const [sort_by,sort_order] = value.split(':'); setQuery({...queryState(),sort_by,sort_order,page:1}) }
const conditionChips = computed(() => {
  const s = state.value, chips = []
  const add = (field, values, prefix, label) => values.forEach(value => chips.push({key:`${field}:${value}`,field,value,label:`${prefix}：${label(value)}`}))
  add('statuses',s.statuses,'状态',statusLabel); add('priorities',s.priorities,'优先级',priorityLabel)
  add('sprint_ids',s.sprint_ids,'冲刺',id => sprints.value.find(v => v.id === id)?.name || `#${id}`)
  add('assignee_ids',s.assignee_ids,'关联人',id => members.value.find(v => v.user_id === id)?.username || (id === Number(userId.value) ? '我' : `#${id}`))
  add('tag_ids',s.tag_ids,'标签',id => allTags.value.find(v => v.id === id)?.name || `#${id}`)
  add('owner_ids',s.owner_ids,'主要负责人',id => members.value.find(v => v.user_id === id)?.username || `#${id}`)
  if (s.sprint_empty) chips.push({key:'sprint_empty',field:'sprint_empty',label:'冲刺：未关联'})
  if (s.assignee_empty) chips.push({key:'assignee_empty',field:'assignee_empty',label:'关联人：未关联'})
  if (s.owner_empty) chips.push({key:'owner_empty',field:'owner_empty',label:'主要负责人：未设置'})
  if (s.overdue) chips.push({key:'overdue',field:'overdue',label:'已逾期'})
  if (s.personal) chips.push({key:'personal',field:'personal',label:s.personal === 'followed' ? '我关注的' : '我收藏的'})
  if (s.advanced_filter) chips.push({key:'advanced_filter',field:'advanced_filter',label:'高级筛选已生效'})
  if (s.keyword) chips.push({key:'keyword',field:'keyword',label:`搜索：${s.keyword}`})
  return chips
})
const filterCount = computed(() => conditionChips.value.filter(c => c.field !== 'keyword').length)
function removeCondition(chip) { const next = {...queryState(),page:1}; next[chip.field] = Array.isArray(next[chip.field]) ? next[chip.field].filter(value => value !== chip.value) : ['keyword','personal','advanced_filter'].includes(chip.field) ? '' : false; setQuery(next) }
const columnOptions = [{id:'status',label:'状态',width:112},{id:'priority',label:'优先级',width:96},{id:'assignees',label:'关联人',width:185},{id:'sprint',label:'冲刺',width:145},{id:'tags',label:'标签',width:160},{id:'updated_at',label:'更新时间',width:170},{id:'owner_name',label:'主要负责人',width:120},{id:'planned_start_date',label:'计划开始日期',width:140},{id:'planned_end_date',label:'计划结束日期',width:140},{id:'parent_title',label:'父需求',width:180},{id:'creator_name',label:'创建人',width:110},{id:'created_at',label:'创建时间',width:170},{id:'description',label:'描述摘要',width:220}]
const inlineFields = ['status','priority','assignees','sprint','tags']
const preferences = ref(getRequirementPreferences(userId.value,projectId.value))
const activeViewId = computed(() => parseRequirementId(route.query.view))
const currentViewConfig = computed(() => requirementViewConfig(state.value, preferences.value))
async function applySavedView(view, options = {}) {
  if (!isActive() || (options.initial && route.query.view_dirty === '1')) return
  const query = currentQuery(); delete query.view; delete query.view_dirty
  if (!view) { await navigateQuery(query); return }
  preferences.value = saveRequirementPreferences(userId.value,projectId.value,view.config)
  const next = {...parseRequirementQuery(view.config),per_page:state.value.per_page,page:1}
  await navigateQuery({...toRequirementQuery(next,query),view:String(view.id)},!!options.initial)
}
const visibleColumns = computed(() => preferences.value.columns.map(id => columnOptions.find(o => o.id === id)).filter(Boolean))
const orderedColumnOptions = computed(() => [...visibleColumns.value,...columnOptions.filter(o => !preferences.value.columns.includes(o.id))])
function persistPreferences() { preferences.value = saveRequirementPreferences(userId.value,projectId.value,preferences.value); if (activeViewId.value && isActive()) navigateQuery({...currentQuery(),view_dirty:'1'},true) }
function toggleColumn(id, shown) { preferences.value.columns = shown ? [...preferences.value.columns,id] : preferences.value.columns.filter(c => c !== id); persistPreferences() }
function moveColumn(id, delta) { const columns = [...preferences.value.columns], index = columns.indexOf(id); if (index + delta < 0 || index + delta >= columns.length) return; [columns[index],columns[index+delta]] = [columns[index+delta],columns[index]]; preferences.value.columns = columns; persistPreferences() }
function resetPreferences() { preferences.value = defaultRequirementPreferences(); persistPreferences() }
function plainDescription(row) { return row.description_text ?? DOMPurify.sanitize(row.description || '',{RETURN_DOM_FRAGMENT:true}).textContent }
function formatDate(value) { return value ? String(value).replace('T',' ').slice(0,16) : '—' }
const requirements = ref([]), total = ref(0), loading = ref(false), listError = ref(''), errorStatus = ref(null), notice = ref(null)
watch(notice, (value, _previous, onCleanup) => {
  if (!value?.duration) return
  const timer = setTimeout(() => { notice.value = null }, value.duration)
  onCleanup(() => clearTimeout(timer))
}, {flush:'sync'})
const tableRef = ref(null), tableArea = ref(null)
const selectedRows = ref([])
const projection = createRequirementProjectionLoader(getRequirementProjection)
const visibleRequirements = computed(() => state.value.layout === 'table' ? requirements.value : projection.rows.value)
const batchContextKey = computed(() => `${projectId.value}:${userId.value}:${JSON.stringify({...state.value,page:1,per_page:20})}`)
function clearSelection() { selectedRows.value = []; tableRef.value?.clearSelection?.() }
function onSelectionChange(rows) { selectedRows.value = rows.filter(row => requirements.value.some(item => item.id === row.id)) }
async function onBatchCompleted(result) {
  if (!isActive() || result.projectId !== projectId.value || result.contextKey !== batchContextKey.value) return
  hasListMutation = true; await loadRequirements(true); loadOverview(); loadGroups()
  if (detailId.value && !detailRef.value?.isDirty) detailRef.value?.reload()
}
const groups = ref([]), groupsTotal = ref(0), groupsLoading = ref(false), groupsError = ref(false)
let groupSequence = 0
async function loadGroups() {
  const sequence = ++groupSequence
  if (!isActive() || state.value.group_by === 'none') { groups.value = []; groupsTotal.value = 0; groupsError.value = false; groupsLoading.value = false; return }
  const params = {...apiParams()}; delete params.group_key; delete params.page; delete params.per_page
  groupsLoading.value = true; groupsError.value = false
  try { const response = await getRequirementGroups(params,{silentError:true}); if (sequence === groupSequence && isActive()) { groups.value = response.data.groups || []; groupsTotal.value = response.data.total } }
  catch { if (sequence === groupSequence) groupsError.value = true }
  finally { if (sequence === groupSequence) groupsLoading.value = false }
}
let listSequence = 0, sessionAnchor = null, triggerElement = null, requestedListQuery = ''
const rowSaveContexts = new Map()
let pendingRowFocus = null, independentFocusId = null
let returnAnchor = getRequirementListSession(userId.value, projectId.value, route.fullPath)
let restoreReturnFocus = route.meta?.restoreRequirementListFocus === true
const listQueryKey = () => `${contextSequence}:${JSON.stringify(state.value)}`
const emptyDescription = computed(() => conditionChips.value.length ? '没有符合当前条件的需求' : state.value.scope === 'recent' ? '还没有浏览记录，打开需求后会显示在这里' : state.value.scope === 'participating' ? '暂无你参与的需求' : state.value.scope === 'created' ? '你还没有创建需求' : '项目中还没有需求')
function captureAnchor() {
  const wrap = tableArea.value?.querySelector('.el-scrollbar__wrap'); if (!wrap) return null
  const top = wrap.getBoundingClientRect().top
  const button = [...wrap.querySelectorAll('[data-requirement-id]')].find(el => el.getBoundingClientRect().bottom > top)
  return {top:wrap.scrollTop,left:wrap.scrollLeft,id:button?.dataset.requirementId,offset:button ? button.getBoundingClientRect().top - top : 0}
}
async function restoreAnchor(anchor, restoreFocus = false) {
  const context = contextSequence
  await nextTick()
  // Element Plus populates its table body after the parent render.
  if (restoreFocus && typeof globalThis.requestAnimationFrame === 'function') await new Promise(resolve => globalThis.requestAnimationFrame(() => globalThis.requestAnimationFrame(resolve)))
  await nextTick()
  if (!isActive() || context !== contextSequence) return
  const wrap = tableArea.value?.querySelector('.el-scrollbar__wrap')
  const button = anchor?.id ? tableArea.value?.querySelector(`[data-requirement-id="${anchor.id}"]`) : null
  if (wrap && anchor) { wrap.scrollLeft = anchor.left; if (button) wrap.scrollTop += button.getBoundingClientRect().top - wrap.getBoundingClientRect().top - anchor.offset; else wrap.scrollTop = anchor.top }
  if (restoreFocus) { const savedFocus = anchor?.focusId ? tableArea.value?.querySelector(`[data-requirement-id="${anchor.focusId}"]`) : null; const trigger = triggerElement?.isConnected ? triggerElement : savedFocus || button || tableArea.value?.querySelector('[data-requirement-id]') || tableArea.value; trigger?.focus({preventScroll:true}) }
}
async function restoreRemovedRowFocus() {
  const pending = pendingRowFocus
  if (!pending || !isActive()) return
  pendingRowFocus = null
  const active = globalThis.document?.activeElement
  if (visibleRequirements.value.some(item => item.id === pending.id)) {
    if (!active || active === globalThis.document?.body || !active.isConnected) { await nextTick(); tableArea.value?.querySelector(`[data-requirement-id="${pending.id}"]`)?.focus({preventScroll:true}) }
    return
  }
  if (active && active !== globalThis.document?.body && active !== pending.saved?.focus && active.isConnected) return
  const adjacentId = pending.saved?.adjacent.find(id => visibleRequirements.value.some(item => item.id === id)) || visibleRequirements.value[0]?.id
  await nextTick(); (adjacentId ? tableArea.value?.querySelector(`[data-requirement-id="${adjacentId}"]`) : tableArea.value)?.focus({preventScroll:true})
}
async function loadRequirements(preserve = false) {
  if (!isActive()) return
  requestedListQuery = listQueryKey()
  if (state.value.layout !== 'table') {
    const sequence=++listSequence, context=contextSequence, anchor=preserve?captureAnchor():null
    loading.value=false; listError.value=''
    await projection.reload(apiParams(),{retain:preserve})
    if (!isActive() || context!==contextSequence || sequence!==listSequence) return
    if (returnAnchor) { const saved=returnAnchor, restoreFocus=restoreReturnFocus&&!detailId.value;returnAnchor=null;restoreReturnFocus=false;const target=restoreFocus?saved.focusId||saved.id:saved.id;if(target&&!projection.stale.value&&!projection.error.value)await projection.until(target);if(context!==contextSequence||sequence!==listSequence)return;await restoreAnchor(saved,restoreFocus) }
    else if (preserve) await restoreAnchor(anchor)
    await restoreRemovedRowFocus()
    return
  }
  projection.reset()
  const sequence = ++listSequence, anchor = preserve ? captureAnchor() : null
  loading.value = true; listError.value = ''; errorStatus.value = null
  try {
    const response = await getRequirements(apiParams(),{silentError:true}); if (sequence !== listSequence || JSON.stringify(queryState()) !== JSON.stringify(state.value)) return
    const data = response.data; total.value = data.total
    const lastPage = Math.max(1,Math.ceil(data.total / state.value.per_page))
    if (state.value.page > lastPage) { await setQuery({...state.value,page:lastPage},true); return }
    requirements.value = data.items
    if (returnAnchor) { const saved = returnAnchor, restoreFocus = restoreReturnFocus && !detailId.value; returnAnchor = null; restoreReturnFocus = false; await restoreAnchor(saved, restoreFocus) }
    else if (preserve) await restoreAnchor(anchor)
    else { await nextTick(); const wrap = tableArea.value?.querySelector('.el-scrollbar__wrap'); if (wrap) wrap.scrollTop = 0 }
    await restoreRemovedRowFocus()
  } catch (e) { if (sequence === listSequence) { listError.value = errorMessage(e,'加载失败，请重试'); errorStatus.value = e.response?.status; requirements.value = [] } }
  finally { if (sequence === listSequence) loading.value = false }
}
async function loadProjectionMore(all=false, parentId=null) {
  if (!isActive() || state.value.layout === 'table' || projection.loading.value) return
  const context=contextSequence, query=JSON.stringify(state.value), anchor=captureAnchor(), focused=parentId || globalThis.document?.activeElement?.closest?.('[data-requirement-id]')?.dataset.requirementId
  if (parentId) await projection.until(parentId)
  else if (all) await projection.all()
  else await projection.more()
  if (!isActive() || context!==contextSequence || query!==JSON.stringify(state.value)) return
  const wrap=tableArea.value?.querySelector('.el-scrollbar__wrap')
  if (!anchor || !wrap || Math.abs(wrap.scrollTop-anchor.top)<1) await restoreAnchor(anchor)
  if(focused && globalThis.document?.activeElement===globalThis.document.body)tableArea.value?.querySelector(`[data-requirement-id="${focused}"]`)?.focus({preventScroll:true})
}
const detailRef = ref(null), detailCloseRef = ref(null), selectedDetail = ref(null), neighbors = ref({previous_id:null,next_id:null}), neighborsLoading = ref(false), neighborDirection = ref(''), neighborMessage = ref('')
const copyingDetailLink = ref(false)
let neighborSequence = 0, savedNeighbors = {}, hasListMutation = false
async function refreshNeighbors(id = detailId.value) {
  if (!isActive() || !id) return null
  const sequence = ++neighborSequence; neighborsLoading.value = true
  try {
    const data = (await getRequirementNeighbors(id,apiParams(),{silentError:true})).data
    if (sequence === neighborSequence && id === detailId.value) { neighbors.value = data.matches ? data : savedNeighbors[id] || {previous_id:null,next_id:null}; neighborMessage.value = data.matches ? '' : '此需求已不在当前查询中，可继续查看相邻需求或返回列表。' }
    return data
  } catch { if (sequence === neighborSequence) { neighbors.value = {previous_id:null,next_id:null}; neighborMessage.value = '相邻需求暂不可用，请稍后重试。' }; return null }
  finally { if (sequence === neighborSequence) neighborsLoading.value = false }
}
function openDetail(id, event) { if (!isActive()) return; if (!detailId.value) { sessionAnchor = captureAnchor(); triggerElement = event?.currentTarget || null; hasListMutation = false }; return navigateQuery({...currentQuery(),detail:String(id)}) }
function closeDetail() { if (!isActive()) return; const query = currentQuery(); delete query.detail; return navigateQuery(query) }
async function copyDetailLink() {
  if (!isActive() || !detailId.value || copyingDetailLink.value) return
  const sourcePath = route.fullPath
  const link = new URL(router.resolve({path:route.path,query:route.query}).href, window.location.href).href
  copyingDetailLink.value = true
  try {
    await navigator.clipboard.writeText(link)
    if (isActive() && route.fullPath === sourcePath) ElMessage.success('需求链接已复制')
  } catch {
    if (isActive() && route.fullPath === sourcePath) ElMessage.warning('复制失败，请复制浏览器地址栏中的链接分享需求。')
  } finally {
    copyingDetailLink.value = false
  }
}
function handleDetailEscape(event) { if (event.defaultPrevented) return; event.preventDefault(); event.stopPropagation(); closeDetail() }
function listReturnPath() { return safeRequirementListReturn(router.resolve?.({path:route.path,query:currentQuery()})?.fullPath || route.fullPath, projectId.value) }
function rememberListPosition(focusId = detailId.value) { if (!isActive()) return; const anchor = captureAnchor(); if (anchor) saveRequirementListSession(userId.value, projectId.value, listReturnPath(), {...anchor, focusId:focusId || independentFocusId || triggerElement?.dataset?.requirementId}) }
function openIndependent(id) { if (!isActive()) return; clearTimeout(searchTimer); independentFocusId = id; rememberListPosition(id); const returnTo=listReturnPath(); queryNavigationSequence++;pendingNavigationQuery=null; return router.push({name:'RequirementDetail',params:{projectId:projectId.value,reqId:id},query:{projectName:projectName.value,returnTo}}) }
function onDetailLoaded(detail) { if (!isActive() || Number(detail.project_id) !== projectId.value) return; selectedDetail.value = detail; recordRecentRequirement(userId.value,projectId.value,detail.id); refreshNeighbors(detail.id) }
async function captureBeforeSave(row) {
  const index = visibleRequirements.value.findIndex(item => item.id === row.id)
  rowSaveContexts.set(row.id, {focus:globalThis.document?.activeElement, adjacent:[...visibleRequirements.value.slice(index + 1), ...visibleRequirements.value.slice(0,index).reverse()].map(item => item.id)})
  if (row.id !== detailId.value) return
  const context = contextSequence, query = JSON.stringify(state.value); const data = await refreshNeighbors(row.id)
  if (context === contextSequence && query === JSON.stringify(state.value) && data?.matches) savedNeighbors[row.id] = {previous_id:data.previous_id,next_id:data.next_id}
}
async function navigateNeighbor(direction) {
  if (!isActive() || neighborDirection.value) return
  neighborDirection.value = direction
  const context = contextSequence, sourceId = detailId.value, query = JSON.stringify(state.value)
  const isCurrent = () => isActive() && context === contextSequence && sourceId === detailId.value && query === JSON.stringify(state.value)
  const visited = new Set()
  let skipped = false
  try {
    if (detailRef.value && !(await detailRef.value.confirmLeave())) return
    for (let attempt = 0; attempt < 3; attempt++) {
      const latest = await refreshNeighbors()
      if (!isCurrent() || !latest) return
      const candidate = latest.matches ? latest[direction] : savedNeighbors[sourceId]?.[direction]
      if (!candidate || visited.has(candidate)) { neighborMessage.value = skipped ? '相邻需求已变化，请返回列表继续查看。' : '已到当前结果边界，请返回列表继续查看。'; neighbors.value = {...neighbors.value,[direction]:null}; return }
      visited.add(candidate)
      try {
        const checked = (await getRequirementNeighbors(candidate,apiParams(),{silentError:true})).data
        if (!isCurrent()) return
        if (checked.matches) {
          await getRequirement(candidate,{silentError:true})
          if (!isCurrent()) return
          await openDetail(candidate)
          if (skipped) ElMessage.info('已跳过已删除、无权限或不符合筛选的需求。')
          return
        }
      } catch (error) { if (![403,404].includes(error.response?.status)) throw error }
      if (!isCurrent()) return
      skipped = true
      if (!latest.matches) break
    }
    neighborMessage.value = '相邻需求已删除、无权限或不符合条件，请返回列表继续查看。'
    neighbors.value = {...neighbors.value,[direction]:null}
  } catch (e) { if (isCurrent()) { neighborMessage.value = [403,404].includes(e.response?.status) ? '相邻需求已删除或无访问权限，请返回列表继续查看。' : '切换失败，请重试。'; neighbors.value = {...neighbors.value,[direction]:null} } }
  finally { if (context === contextSequence) neighborDirection.value = '' }
}
async function onSaved(row, inline = false) {
  if (!isActive() || !row?.id || Number(row.project_id) !== projectId.value) return
  const context = contextSequence, query = JSON.stringify({...state.value,page:1,per_page:20})
  if (inline) pendingRowFocus = {id:row.id,saved:rowSaveContexts.get(row.id)}
  hasListMutation = true; if (detailId.value === row.id) selectedDetail.value = row
  if (inline && detailId.value === row.id && !detailRef.value?.isDirty) detailRef.value?.reload()
  const [matched] = await Promise.allSettled([getRequirementNeighbors(row.id,apiParams(),{silentError:true}),loadRequirements(true),loadOverview(),loadGroups()])
  if (context !== contextSequence || query !== JSON.stringify({...state.value,page:1,per_page:20})) return
  notice.value = {text:matched.status === 'fulfilled' && !matched.value.data.matches ? '已更新，该需求不再符合当前筛选。' : '需求已更新，排序位置已更新。',id:row.id,duration:3000}
  rowSaveContexts.delete(row.id)
  if (detailId.value) await refreshNeighbors(); sessionAnchor = captureAnchor()
}
async function onDeleted(id) { if (!isActive()) return; const context = contextSequence; removeRecentRequirement(userId.value,projectId.value,id); recentQueryIds.value = recentQueryIds.value.filter(value => value !== id); if (detailId.value === id) await closeDetail(); if (context !== contextSequence) return; hasListMutation = true; await loadRequirements(true); if (context !== contextSequence) return; loadOverview(); loadGroups(); notice.value = {text:'需求已删除。',duration:3000} }
const personalSaving = ref([])
async function rowCommand(command,row) {
  if (!isActive()) return
  if (command === 'open') return openDetail(row.id)
  if (command === 'independent') return openIndependent(row.id)
  if (['followed','favorited'].includes(command)) return togglePersonal(row,command)
  if (command !== 'delete') return
  const context = contextSequence
  try { await confirmRequirement(`确定删除需求「${row.title}」？删除后无法恢复。`,'删除需求',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'}); if (!isActive() || context !== contextSequence) return; await deleteRequirement(row.id); if (context === contextSequence) onDeleted(row.id) } catch { /* cancellation and API errors have their own feedback */ }
}
async function togglePersonal(row,field) {
  if (!isActive() || personalSaving.value.includes(row.id)) return
  const context = contextSequence
  personalSaving.value.push(row.id)
  try { const response = await updateRequirementPersonal(row.id,{[field]:!row[field]},{silentError:true}); if (!isActive() || context !== contextSequence) return; const current = requirements.value.find(item=>item.id===row.id); if (current) Object.assign(current,response.data); await loadRequirements(true); if (!isActive() || context !== contextSequence) return; loadGroups(); if (detailId.value === row.id && !detailRef.value?.isDirty) detailRef.value?.reload() }
  catch (e) { if (context === contextSequence) notice.value={text:errorMessage(e,'个人标记保存失败，请重试')} }
  finally { if (context === contextSequence) personalSaving.value=personalSaving.value.filter(id=>id!==row.id) }
}
const createVisible = ref(false), creating = ref(false), createError = ref(''), createFormRef = ref(null), createForm = ref({}), continuousCreate = ref(false)
const draftsVisible = ref(false), drafts = ref([]), draftError = ref(''), createFormKey = ref(0)
let createBaseline = '', createRequestId = '', activeDraftId = null, createSprintPreset = null
const createDirty = computed(() => createVisible.value && JSON.stringify(createForm.value) !== createBaseline)
const newRequestId = () => globalThis.crypto?.randomUUID?.() || `req-${Date.now()}-${Math.random().toString(36).slice(2)}`
function resetCreateForm(remount = true) {
  if (remount) createFormKey.value++
  createForm.value = {title:'',description:'',status:'draft',priority:'medium',sprint_id:createSprintPreset,assignee_ids:[],tag_ids:[],custom_values:{}}
  createBaseline = JSON.stringify(createForm.value); createRequestId = newRequestId(); activeDraftId = null; createError.value = ''
}
function openCreate() {
  if (!isActive()) return
  createSprintPreset = state.value.sprint_ids.length === 1 && !state.value.sprint_empty ? state.value.sprint_ids[0] : null
  continuousCreate.value = false; resetCreateForm(); createVisible.value = true
}
function normalizeCreateBaseline(html) { if (!createBaseline) return; const baseline = JSON.parse(createBaseline); baseline.description = html; createBaseline = JSON.stringify(baseline) }
function openDrafts() { if (!isActive()) return; drafts.value=[]; draftError.value=''; draftsVisible.value=true; try { drafts.value=getRequirementDrafts(userId.value,projectId.value) } catch { draftError.value='本地草稿读取失败，请检查浏览器存储后重试。' } }
function saveDraft() {
  if (!isActive() || creating.value || !createVisible.value) return false
  try { const form={...createForm.value,description:createFormRef.value?.getCleanDescription?.() ?? createForm.value.description}; const saved=saveRequirementDraft(userId.value,projectId.value,{id:activeDraftId,request_id:createRequestId,form}); activeDraftId=saved.id; createBaseline=JSON.stringify(createForm.value); createError.value=''; ElMessage.success('已保存到本地草稿箱'); return true }
  catch { createError.value='本地草稿保存失败，浏览器存储可能不可用或空间不足。内容仍保留在表单中。'; return false }
}
function restoreDraft(draft) {
  if (!isActive() || !permissions.value.create) return
  createFormKey.value++
  createForm.value=JSON.parse(JSON.stringify({...draft.form,custom_values:draft.form.custom_values || {}})); if(metadata.value.workflow_enabled)createForm.value.status='draft'
  activeDraftId=draft.id; createRequestId=draft.request_id || newRequestId(); createSprintPreset=createForm.value.sprint_id || null; createBaseline=JSON.stringify(createForm.value)
  createError.value=''; continuousCreate.value=false; draftsVisible.value=false; createVisible.value=true
}
async function removeDraft(draft) {
  const context=contextSequence
  try { await confirmRequirement(`删除本地草稿「${draft.form.title || '未命名需求'}」？`,'删除草稿',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'}); if(!isActive()||context!==contextSequence)return; deleteRequirementDraft(userId.value,projectId.value,draft.id); drafts.value=getRequirementDrafts(userId.value,projectId.value) }
  catch(e) { if(e instanceof Error && context===contextSequence)draftError.value='草稿删除失败，请检查浏览器存储后重试。' }
}
async function confirmCreateLeave() {
  if (creating.value) return false
  if (!createDirty.value) return true
  try { await confirmRequirement('未创建的内容将丢失，确定放弃吗？','放弃新建需求',{type:'warning',confirmButtonText:'放弃',cancelButtonText:'继续编辑'}); return true } catch { return false }
}
async function closeCreate(done) { if (await confirmCreateLeave()) { createVisible.value = false; if (typeof done === 'function') done() } }
async function submitCreate() {
  if (!isActive() || creating.value || !createVisible.value || !permissions.value.create) return false
  const context = contextSequence
  creating.value = true; createError.value = ''
  try {
    if (!(await createFormRef.value?.validate()) || !isActive() || context !== contextSequence || !createVisible.value) return false
    const response = await createRequirement({...createForm.value,status:metadata.value.workflow_enabled ? 'draft' : createForm.value.status,title:createForm.value.title.trim(),description:createFormRef.value.getCleanDescription(),project_id:projectId.value,client_request_id:createRequestId},{silentError:true})
    if (context !== contextSequence) return true
    if (activeDraftId) { try { deleteRequirementDraft(userId.value,projectId.value,activeDraftId) } catch { ElMessage.warning('需求已创建，但本地草稿清理失败。请勿重复恢复提交。') } }
    if (continuousCreate.value) {
      resetCreateForm(false); await nextTick()
      if (!isActive() || context !== contextSequence) return true
      try { await createFormRef.value?.resetEditorState?.() }
      catch { if (context === contextSequence) { createVisible.value=false; continuousCreate.value=false; ElMessage.warning('需求已创建，编辑器重置失败，请重新打开新建窗口。') } }
      if (!isActive() || context !== contextSequence) return true
      if (createVisible.value) ElMessage.success('需求已创建，可继续填写下一条')
    } else createVisible.value = false
    await loadRequirements(true); loadOverview(); loadGroups()
    if (!isActive() || context !== contextSequence) return true
    const match = await getRequirementNeighbors(response.data.id,apiParams(),{silentError:true}).catch(() => null)
    if (context !== contextSequence) return true
    notice.value = {text:match && !match.data.matches ? '创建成功；该需求不符合当前范围或筛选条件。' : '需求创建成功。',id:response.data.id,duration:3000}; return true
  } catch (e) { if (context === contextSequence) createError.value = errorMessage(e,'创建失败，内容已保留，请重试'); return false }
  finally { if (context === contextSequence) creating.value = false }
}
async function guardLeave(to) {
  if (!isActive()) return true
  if (createVisible.value && !(await confirmCreateLeave())) return false
  if (detailRef.value && (to.path !== route.path || String(to.query.detail || '') !== String(route.query.detail || '')) && !(await detailRef.value.confirmLeave())) return false
  if (createVisible.value) createVisible.value = false
  return true
}
onBeforeRouteLeave(async to => { const allowed = await guardLeave(to); if (allowed) rememberListPosition(); return allowed }); onBeforeRouteUpdate(guardLeave)
function beforeUnload(event) { if (createDirty.value || creating.value) { event.preventDefault(); event.returnValue = '' } }
watch(() => JSON.stringify(state.value), (query, previousQuery) => {
  if (!isActive()) return
  clearSelection()
  clearTimeout(searchTimer); keywordInput.value = state.value.keyword; notice.value = null
  const previous = JSON.parse(previousQuery), current = state.value
  if (Object.keys(current).some(key => !['page','per_page'].includes(key) && JSON.stringify(current[key]) !== JSON.stringify(previous[key]))) savedNeighbors = {}
  if (!detailId.value || current.scope !== 'recent' || previous.scope !== 'recent') recentQueryIds.value = getRecentRequirements(userId.value,projectId.value)
  if (detailId.value) { sessionAnchor = null; triggerElement = null; hasListMutation = true }
  if (requestedListQuery !== listQueryKey()) loadRequirements(); loadGroups(); if (detailId.value) refreshNeighbors()
})
watch(detailId, async (id,oldId) => { if (!isActive()) return; neighborSequence++; selectedDetail.value = null; neighborMessage.value = ''; neighbors.value = {previous_id:null,next_id:null}; neighborsLoading.value = false; if (id) { refreshNeighbors(id); await nextTick(); if (isActive() && id === detailId.value) detailCloseRef.value?.$el?.focus({preventScroll:true}) }; if (!id && oldId) await restoreAnchor(hasListMutation ? captureAnchor() : sessionAnchor,true) })
const sprintDialogVisible = ref(false), sprintFormVisible = ref(false), sprintFormRef = ref(null), sprintSubmitting = ref(false)
const sprintForm = ref({id:null,name:'',dateRange:null,status:'planning',goal:''})
const sprintRules = {name:[{required:true,message:'请输入冲刺名称',trigger:'blur'}],dateRange:[{required:true,message:'请选择时间范围',trigger:'change'}]}
const sprintStatusLabel = value => ({planning:'规划中',active:'进行中',completed:'已完成',cancelled:'已取消'}[value] || value)
const sprintStatusType = value => ({planning:'info',active:'primary',completed:'success',cancelled:'danger'}[value] || 'info')
const tagDialogVisible = ref(false), newTagName = ref(''), newTagColor = ref('#3370FF')
function onConfigurationSaved() {
  if (!isActive()) return
  refreshAll()
  if (detailRef.value?.isDirty) notice.value={text:'字段与流程配置已更新；当前未保存内容已保留，请保存或取消后重新载入详情。'}
  else if (detailId.value) detailRef.value?.reload()
}
const configurationVisible = ref(false), editingTag=ref(null), tagSaving=ref(false), tagError=ref('')
async function saveTag() {
  if (!isActive() || !canManageTags.value || tagSaving.value || !editingTag.value) return
  if (!editingTag.value.name.trim()) {tagError.value='请输入标签名称';return}
  if (!/^#[0-9a-fA-F]{6}$/.test(editingTag.value.color || '')) {tagError.value='请选择有效的标签颜色';return}
  const context=contextSequence, tag={...editingTag.value}; tagSaving.value=true;tagError.value=''
  try {await updateTag(tag.id,{name:tag.name.trim(),color:tag.color},{silentError:true});if (!isActive() || context!==contextSequence)return;editingTag.value=null;await loadTags();loadRequirements(true);if(detailId.value && !detailRef.value?.isDirty)detailRef.value?.reload()}catch(e){if(context===contextSequence)tagError.value=errorMessage(e,'标签保存失败，内容已保留')}finally{if(context===contextSequence)tagSaving.value=false}
}
function handleManage(command) { if (command === 'sprint') sprintDialogVisible.value = true; else if (command === 'configuration' && permissions.value.manage) configurationVisible.value = true; else if (command === 'tags' && canManageTags.value) tagDialogVisible.value = true }
async function loadSprints() { if (!isActive()) return; const context = contextSequence; const response = await getSprints({project_id:projectId.value}); if (isActive() && context === contextSequence) sprints.value = response.data || [] }
async function loadTags() { if (!isActive()) return; const context = contextSequence; const response = await getTags(); if (isActive() && context === contextSequence) allTags.value = response.data || [] }
function openCreateSprint() { sprintForm.value = {id:null,name:'',dateRange:null,status:'planning',goal:''}; sprintFormVisible.value = true }
function openEditSprint(row) { sprintForm.value = {id:row.id,name:row.name,dateRange:[row.start_date?.slice(0,10),row.end_date?.slice(0,10)],status:row.status,goal:row.goal || ''}; sprintFormVisible.value = true }
async function submitSprint() {
  if (!isActive() || sprintSubmitting.value) return
  const context = contextSequence
  if (!(await sprintFormRef.value?.validate().catch(() => false)) || !isActive() || context !== contextSequence || sprintSubmitting.value) return
  sprintSubmitting.value = true
  try { const form = sprintForm.value, data = {name:form.name,project_id:projectId.value,start_date:form.dateRange[0],end_date:form.dateRange[1],status:form.status,goal:form.goal}; if (form.id) await updateSprint(form.id,data); else await createSprint(data); if (!isActive() || context !== contextSequence) return; sprintFormVisible.value = false; await loadSprints(); if (!isActive() || context !== contextSequence) return; await loadRequirements(true); ElMessage.success('冲刺已保存') } catch { /* request helper shows failure */ } finally { if (context === contextSequence) sprintSubmitting.value = false }
}
async function deleteSprintConfirm(row) { if (!isActive()) return; const context = contextSequence; try { await confirmRequirement(`确定删除冲刺「${row.name}」？`,'删除确认',{type:'warning'}); if (!isActive() || context !== contextSequence) return; await deleteSprint(row.id); if (!isActive() || context !== contextSequence) return; await loadSprints(); if (isActive() && context === contextSequence) await loadRequirements(true) } catch { /* cancel or request feedback */ } }
async function addTag() { if (!isActive()) return; const context = contextSequence; if (!newTagName.value.trim()) return ElMessage.warning('请输入标签名称'); try { await createTag({name:newTagName.value.trim(),color:newTagColor.value}); if (!isActive() || context !== contextSequence) return; newTagName.value = ''; loadTags() } catch { /* request feedback */ } }
async function removeTag(tag) { if (!isActive()) return; const context = contextSequence; try { await confirmRequirement(`确定删除标签「${tag.name}」？`,'删除确认',{type:'warning'}); if (!isActive() || context !== contextSequence) return; await deleteTag(tag.id); if (!isActive() || context !== contextSequence) return; await loadTags(); if (isActive() && context === contextSequence) await loadRequirements(true) } catch { /* cancel or request feedback */ } }
watch(() => [projectId.value, userId.value], () => {
  contextSequence++; listSequence++; overviewSequence++; optionsSequence++; neighborSequence++; groupSequence++; queryNavigationSequence++; pendingNavigationQuery=null
  clearTimeout(searchTimer)
  projection.reset(); requirements.value = []; total.value = 0; overview.value = {}; overviewLoading.value = true; overviewError.value = false
  clearSelection(); groups.value = []; groupsTotal.value = 0; groupsError.value = false; groupsLoading.value = false
  metadata.value = {statuses:[],priorities:[],permissions:{}}; metadataError.value = ''; optionsError.value = ''; listError.value = ''; errorStatus.value = null
  sprints.value = []; members.value = []; allTags.value = []; selectedDetail.value = null; savedNeighbors = {}; neighbors.value = {previous_id:null,next_id:null}; neighborMessage.value = ''; neighborsLoading.value = false; neighborDirection.value = ''
  notice.value = null; sessionAnchor = null; triggerElement = null; hasListMutation = false; rowSaveContexts.clear(); pendingRowFocus = null; independentFocusId = null; returnAnchor = getRequirementListSession(userId.value,projectId.value,route.fullPath); restoreReturnFocus = false
  preferences.value = getRequirementPreferences(userId.value,projectId.value)
  keywordInput.value = state.value.keyword; filterVisible.value = false; displayVisible.value = false; createVisible.value = false; creating.value = false; createError.value = ''
  sprintDialogVisible.value = false; sprintFormVisible.value = false; sprintSubmitting.value = false; tagDialogVisible.value = false; configurationVisible.value = false
  personalSaving.value=[]; draftsVisible.value=false; drafts.value=[]; draftError.value=''; activeDraftId=null; continuousCreate.value=false; editingTag.value=null; tagSaving.value=false; tagError.value=''
  refreshAll()
}, {flush:'sync'})
onMounted(() => { refreshAll(); window.addEventListener('beforeunload',beforeUnload) })
onBeforeUnmount(() => { disposed = true; projection.reset(); queryNavigationSequence++;pendingNavigationQuery=null; clearTimeout(searchTimer); contextSequence++; listSequence++; neighborSequence++; overviewSequence++; optionsSequence++; groupSequence++; window.removeEventListener('beforeunload',beforeUnload) })
</script>
<style scoped>
.detail-backdrop{position:absolute;inset:0;z-index:19;background:transparent}
.requirement-layout{display:flex;flex:1;min-height:0;overflow:hidden;color:var(--el-text-color-primary);--el-border-radius-base:6px}
.workbench{position:relative;min-width:0;flex:1;padding:20px 24px 16px;background:var(--el-bg-color-page);display:flex;flex-direction:column;gap:16px;overflow:hidden}
.page-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-shrink:0}.page-heading h1{margin:0;font-size:20px;font-weight:600;line-height:28px}.page-caption{font-size:12px;color:var(--el-text-color-regular);margin-top:4px;display:block}.heading-actions{display:flex;gap:10px;align-items:center}.heading-actions .el-button{margin:0}.icon-right{margin-left:6px}
.overview{flex-shrink:0}.section-label{font-size:12px;color:var(--el-text-color-regular);display:block;margin-bottom:8px}.overview-cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.overview-card{background:var(--el-bg-color);border:1px solid var(--el-border-color-light);border-radius:8px;padding:12px 16px;display:flex;align-items:center;justify-content:space-between;cursor:pointer;color:var(--el-text-color-primary);font:inherit;text-align:left;transition:border-color .15s}.overview-card:hover{border-color:var(--el-color-primary)}.overview-card:focus-visible{outline:2px solid var(--el-color-primary)}.overview-card strong{font-size:24px;font-weight:600;line-height:30px}.card-label{font-size:13px;display:flex;gap:8px;align-items:center}.card-label i{width:7px;height:7px;border-radius:50%;background:var(--el-color-info)}.card-label .unfinished{background:var(--el-color-warning)}.card-label .testing{background:var(--el-color-primary)}.card-label .participating{background:var(--el-color-primary-light-3)}.overview-error{padding:12px 16px;border:1px solid var(--el-border-color-light);border-radius:8px;background:var(--el-bg-color);color:var(--el-text-color-regular);font-size:13px}
.list-panel{display:flex;flex-direction:column;min-height:0;flex:1;border:1px solid var(--el-border-color-light);border-radius:10px;background:var(--el-bg-color);overflow:hidden}.scope-tabs{display:flex;align-items:center;padding:0 20px;border-bottom:1px solid var(--el-border-color-light);gap:24px;flex-shrink:0}.scope-tabs button{font:inherit;font-size:14px;line-height:48px;cursor:pointer;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--el-text-color-regular);padding:0 2px;white-space:nowrap}.scope-tabs button.active{color:var(--app-accent-text, var(--el-color-primary));border-bottom-color:var(--el-color-primary);font-weight:600}.scope-tabs button:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:-3px}.local-hint{font-size:12px;color:var(--el-text-color-placeholder);margin-left:auto}
.view-switches{display:flex;align-items:center;gap:12px;padding:12px 16px 0;flex-wrap:wrap}.view-switches>.el-select{width:150px}.create-footer{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.create-footer>.el-checkbox{margin-right:auto}.create-footer .el-button{margin-left:0}.local-drafts-note{font-size:12px;color:var(--el-text-color-regular);line-height:20px}.draft-row{display:flex;align-items:center;gap:8px;padding:12px 0;border-bottom:1px solid var(--el-border-color-light)}.draft-row>div{flex:1;min-width:0}.draft-row strong{display:block;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.draft-row span{font-size:12px;color:var(--el-text-color-placeholder)}.draft-error{color:var(--el-color-danger);font-size:12px}.tag-management-row{display:flex;align-items:center;gap:8px;padding:8px 0}.tag-management-row .el-button{margin:0}.tag-preview{color:var(--el-text-color-primary);background:var(--el-fill-color-light);border-color:var(--el-border-color-light)}.tag-preview i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;border:1px solid var(--el-border-color)}.group-select{width:140px}.group-navigation{display:flex;gap:8px;align-items:center;overflow:auto;padding:8px 16px;border-bottom:1px solid var(--el-border-color-light);flex-shrink:0;font-size:12px}.group-navigation>span{white-space:nowrap;color:var(--el-text-color-regular)}.group-navigation button{border:1px solid var(--el-border-color-light);background:var(--el-bg-color);border-radius:5px;padding:5px 8px;white-space:nowrap;color:var(--el-text-color-regular);cursor:pointer}.group-navigation button.active{border-color:var(--el-color-primary);color:var(--app-accent-text, var(--el-color-primary));background:var(--el-color-primary-light-9)}.group-navigation b{margin-left:5px}.group-error{color:var(--el-color-danger)}.query-toolbar{display:flex;align-items:center;gap:8px;padding:14px 16px;flex-shrink:0}.query-toolbar .el-button{margin:0}.search-input{width:260px;max-width:35%;min-width:160px}.sort-select{width:200px}.toolbar-spacer{flex:1}.condition-chips{display:flex;align-items:center;flex-wrap:wrap;gap:8px;padding:0 16px 12px}.filter-editor{display:grid;gap:8px}.filter-editor strong,.display-settings strong{font-size:14px}.filter-editor p,.display-settings p{font-size:12px;color:var(--el-text-color-placeholder);margin:0 0 6px}.filter-editor label{font-size:12px;color:var(--el-text-color-regular);display:flex;align-items:center;justify-content:space-between}.filter-editor .el-checkbox{height:20px}.popover-footer{display:flex;justify-content:flex-end;gap:8px;margin-top:10px}.popover-footer .el-button{margin:0}.display-settings{display:flex;flex-direction:column;gap:10px}.column-option{display:flex;align-items:center;justify-content:space-between;height:28px}.column-option .el-button{padding:4px;margin:0}.column-option .el-checkbox{height:28px}.density-label{font-size:12px;color:var(--el-text-color-regular);border-top:1px solid var(--el-border-color-light);padding-top:12px}
.table-area{flex:1;min-height:0;position:relative}.list-skeleton{padding:24px;box-sizing:border-box}.requirement-table{--el-table-header-bg-color:var(--el-fill-color-light);--el-table-header-text-color:var(--el-text-color-regular);--el-table-border-color:var(--el-border-color-lighter);--el-table-row-hover-bg-color:var(--el-color-primary-light-9);font-size:14px}.requirement-table :deep(th.el-table__cell){height:40px;font-weight:500}.requirement-table :deep(td.el-table__cell){height:44px;padding:2px 0}.requirement-table.compact :deep(td.el-table__cell){height:36px;padding:2px 0}.requirement-table :deep(.selected-requirement td.el-table__cell){background:var(--el-color-primary-light-9)}.requirement-name{border:0;background:transparent;display:flex;align-items:center;gap:10px;text-align:left;max-width:100%;font:inherit;cursor:pointer;color:var(--el-text-color-primary);padding:0;line-height:20px}.requirement-name:hover .req-title{color:var(--app-accent-text, var(--el-color-primary))}.requirement-name:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:-2px;border-radius:4px}.name-copy{min-width:0;display:flex;flex-direction:column}.req-title{font-size:14px;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}.req-number{font-size:11px;color:var(--el-text-color-placeholder);line-height:15px}.req-icon{width:22px;height:22px;border-radius:4px;background:var(--el-color-primary-light-9);color:var(--app-accent-text, var(--el-color-primary));display:flex;align-items:center;justify-content:center;flex-shrink:0}.req-icon svg{width:14px;height:14px}.compact .name-copy{flex-direction:row;align-items:center;gap:8px}.compact .req-title{min-width:0}.compact .req-number{order:-1;flex-shrink:0}.muted{color:var(--el-text-color-placeholder)}.list-footer{display:flex;align-items:center;justify-content:space-between;padding:12px 72px 12px 16px;border-top:1px solid var(--el-border-color-light);font-size:12px;color:var(--el-text-color-regular);gap:12px;flex-shrink:0}.query-notice{display:flex;align-items:center;gap:8px;background:var(--el-color-primary-light-9);padding:6px 16px;font-size:12px;color:var(--app-accent-text, var(--el-color-primary))}.query-notice>span{flex:1}.query-notice .el-button{margin:0}.options-error{flex-shrink:0}.error-state{height:100%;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;color:var(--el-text-color-regular)}.error-state>.el-icon{font-size:30px;color:var(--el-text-color-placeholder)}.error-state h3{font-size:16px;color:var(--el-text-color-primary);margin:0}.error-state p{font-size:13px;margin:0;max-width:80%;text-align:center}.danger-option{color:var(--el-color-danger)}
.detail-panel{position:absolute;top:0;right:0;bottom:0;width:65%;min-width:580px;background:var(--el-bg-color);z-index:20;display:flex;flex-direction:column;border-left:1px solid var(--el-border-color-light);box-shadow:-8px 0 24px #1f232912;overflow:hidden}.detail-header{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:18px 20px;border-bottom:1px solid var(--el-border-color-light);flex-shrink:0}.detail-title{min-width:0}.detail-title h2{font-size:16px;line-height:24px;margin:4px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}.detail-summary{font-size:12px;color:var(--el-text-color-regular)}.detail-navigation{display:flex;gap:4px;flex-shrink:0}.detail-navigation .el-button{margin:0;padding:8px}.neighbor-message{margin:0;padding:8px 20px;background:var(--el-color-warning-light-9);color:var(--el-color-warning);font-size:12px}.detail-panel :deep(.requirement-detail-content){min-height:0;flex:1;overflow:auto}
@media(max-width:1280px){.workbench{padding:16px;gap:12px}.sort-select{width:182px}.query-toolbar{gap:6px}.search-input{width:220px}.overview-card{padding:10px 12px}}
@media(max-width:960px){.detail-panel{width:100%;min-width:0}.page-caption{display:none}.query-toolbar{flex-wrap:wrap}.search-input{max-width:none;flex:1}.sort-select{width:180px}.toolbar-spacer{display:none}.overview-cards{gap:8px}.overview-card{align-items:flex-start;flex-direction:column;gap:6px}.local-hint{display:none}.list-footer{flex-wrap:wrap}.scope-tabs{gap:18px;padding:0 16px}}
@media(max-width:600px){.workbench{padding:12px 8px;gap:10px}.overview-card{padding:8px}.card-label{font-size:12px;gap:4px}.overview-card strong{font-size:20px}.heading-actions{gap:6px}.page-heading h1{font-size:18px}.scope-tabs{gap:16px;padding:0 12px}.scope-tabs button{font-size:13px}.query-toolbar{padding:12px}.search-input{width:100%;min-width:100%;flex-basis:100%}.sort-select{flex:1;min-width:160px}.detail-header{padding:12px}.detail-navigation{gap:0}.list-footer{padding:8px 8px 48px}.list-footer :deep(.el-pagination){gap:4px}}
</style>

<style>
.create-requirement-dialog { width: min(760px, calc(100vw - 32px)) !important; margin: 5vh auto !important; max-height: 90vh; display: flex; flex-direction: column; }
.create-requirement-dialog .el-dialog__header, .create-requirement-dialog .el-dialog__footer { flex-shrink: 0; }
.create-requirement-dialog .el-dialog__body { min-height: 0; overflow-y: auto; flex: 1; }
</style>
