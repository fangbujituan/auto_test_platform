<template>
  <main-layout>
    <div class="automation-layout">
      <!-- 左侧功能模块栏 -->
      <project-sidebar
        active-module="automation"
        :project-id="projectId"
        :project-name="projectName"
        @stay="loadTree()"
      />

      <!-- 中间目录树 -->
      <automation-folder-tree
        ref="treeRef"
        :tree-data="treeData"
        :loading="treeLoading"
        @select-task="handleSelectTask"
        @add-folder="handleAddFolder"
        @add-automation="handleAddAutomation"
        @folder-action="handleFolderAction"
        @task-action="handleTaskAction"
      />

      <!-- 右侧详情面板 -->
      <div class="right-area" v-loading="taskLoading">
        <div v-if="!currentTask" class="empty-state">
          <el-empty description="选择左侧场景用例，查看和编排测试步骤" :image-size="100">
            <el-button type="primary" @click="handleAddAutomation(null)">新建场景用例</el-button>
          </el-empty>
        </div>
        <automation-detail-panel
          v-else
          ref="detailRef"
          :task="currentTask"
          :cases="currentCases"
          :environments="environmentList"
          :folder-options="folderOptions"
          :saving="saving"
          @save="handleSaveTask"
          @execute="handleExecuteCurrent"
          @show-history="showHistory(currentTask)"
          @add-step="handleAddStep"
          @edit-step="handleEditStep"
          @import-api="openImport('api')"
          @import-case="openImport('case')"
          @toggle-step="handleToggleStep"
          @remove-case="handleRemoveCase"
          @reorder-cases="handleReorderCases"
        />
        <div v-if="activeRun" class="managed-run-status">
          <el-tag :type="runPresentation(activeRun).type">{{ runPresentation(activeRun).label }}</el-tag>
          <span>验证：{{ runPresentation(activeRun).verdictLabel }}</span>
          <span>步骤：{{ activeRun.result?.steps?.length ?? 0 }} / {{ activeRun.source?.planned_steps ?? '动态编排' }}</span>
          <el-button size="small" @click="showExecDetail({ id: activeRun.legacy_execution_id })">查看报告</el-button>
          <span>报告：{{ activeRun.report_status || 'pending' }}</span>
          <el-button v-if="runPresentation(activeRun).canCancel" size="small" @click="handleCancelRun(activeRun)">取消运行</el-button>
        </div>
      </div>
    </div>

    <!-- 创建/编辑目录对话框 -->
    <el-dialog
      v-model="folderDialogVisible"
      :title="folderDialogTitle"
      width="500px"
      destroy-on-close
    >
      <el-form
        :model="folderForm"
        :rules="{ name: [{ required: true, message: '请输入目录名称', trigger: 'blur' }] }"
        label-width="80px"
      >
        <el-form-item label="目录名称" prop="name">
          <el-input v-model="folderForm.name" placeholder="请输入目录名称" />
        </el-form-item>
        <el-form-item label="目录描述">
          <el-input v-model="folderForm.description" type="textarea" :rows="3" placeholder="请输入目录描述（可选）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="folderDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="folderSubmitting" @click="submitFolderForm">确定</el-button>
      </template>
    </el-dialog>

    <!-- 创建自动化任务对话框 -->
    <el-dialog
      v-model="newTaskDialogVisible"
      title="新建场景用例"
      width="520px"
      destroy-on-close
    >
      <el-form
        :model="newTaskForm"
        :rules="{ name: [{ required: true, message: '请输入任务名称', trigger: 'blur' }] }"
        label-width="80px"
      >
        <el-form-item label="场景名称" prop="name">
          <el-input v-model="newTaskForm.name" placeholder="请输入场景名称" />
        </el-form-item>
        <el-form-item label="场景描述">
          <el-input v-model="newTaskForm.description" type="textarea" :rows="2" placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="newTaskDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="newTaskSubmitting" @click="submitNewTask">创建</el-button>
      </template>
    </el-dialog>

    <!-- 导入接口对话框 -->
    <import-api-dialog
      v-model:visible="importDialogVisible"
      :project-id="projectId"
      :kind="importKind"
      :submitting="importSubmitting"
      @confirm="handleImportConfirm"
    />

    <AutomationStepEditor v-model:visible="stepEditorVisible" :step="editingStep" :kind="stepKind" :saving="stepSubmitting" :database-connections="databaseConnections" @save="handleStepSave" />
    <AutomationScenarioPicker v-model:visible="scenarioPickerVisible" :project-id="projectId" :mode="scenarioMode" :exclude-task-id="currentTask?.id" :submitting="stepSubmitting" @confirm="handleScenarioConfirm" />

    <automation-run-dialog v-model:visible="runDialogVisible" :task="currentTask" :project-id="projectId" :dirty="!!detailRef?.dirty" :environments="environmentList" :save-draft="saveDraft" @accepted="handleRunAccepted" />

    <!-- 执行历史对话框 -->
    <el-dialog
      v-model="historyDialogVisible"
      :title="`执行历史 - ${historyTask?.name || ''}`"
      width="900px"
      destroy-on-close
    >
      <div class="stats-row" v-if="statistics">
        <el-card shadow="never" class="stat-card">
          <div class="stat-value">{{ statistics.execution_count }}</div>
          <div class="stat-label">近30天执行次数</div>
        </el-card>
        <el-card shadow="never" class="stat-card">
          <div class="stat-value">{{ formatRate(statistics.avg_pass_rate) }}</div>
          <div class="stat-label">各次有效通过率的平均值（样本 {{ statistics.verified_execution_count ?? 0 }} 次）</div>
        </el-card>
        <el-card shadow="never" class="stat-card">
          <div class="stat-value">{{ statistics.avg_duration == null ? 'N/A' : statistics.avg_duration.toFixed(1) + 's' }}</div>
          <div class="stat-label">平均耗时</div>
        </el-card>
      </div>

      <el-table :data="executionList" stripe v-loading="historyLoading" style="margin-top: 16px" size="small">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="runPresentation(row).type" size="small">{{ runPresentation(row).label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="触发方式" width="100">
          <template #default="{ row }">
            <el-tag size="small" type="info">{{ triggerLabel(row.trigger_source) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="通过/失败/错误" width="140">
          <template #default="{ row }">
            <span style="color: var(--el-color-success)">{{ row.passed_count }}</span> /
            <span style="color: var(--el-color-danger)">{{ row.failed_count }}</span> /
            <span style="color: var(--el-color-warning)">{{ row.error_count }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="duration" label="耗时" width="90">
          <template #default="{ row }">{{ row.duration ? row.duration.toFixed(1) + 's' : '-' }}</template>
        </el-table-column>
        <el-table-column prop="created_at" label="执行时间" width="170" />
        <el-table-column label="门禁 / 报告" width="150">
          <template #default="{ row }">{{ row.gate || 'blocked' }} / {{ row.report_status || 'unknown' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="125" align="center">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="showExecDetail(row)">详情</el-button>
            <el-button v-if="runPresentation(row).canCancel" link size="small" @click="handleCancelRun(row)">取消</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-wrap" style="margin-top: 12px">
        <el-pagination
          v-model:current-page="historyPage"
          :page-size="10"
          :total="historyTotal"
          layout="total, prev, pager, next"
          @current-change="loadExecutions"
        />
      </div>
    </el-dialog>

    <!-- 执行详情对话框 -->
    <el-dialog v-model="execDialogVisible" title="执行详情" width="850px" destroy-on-close>
      <automation-report v-if="execDetail" :report="execDetail" :project-id="projectId" />
      <el-empty v-else description="加载中..." />
    </el-dialog>
  </main-layout>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'

import MainLayout from '../components/MainLayout.vue'
import ProjectSidebar from '../components/ProjectSidebar.vue'
import AutomationFolderTree from '../components/automation/AutomationFolderTree.vue'
import AutomationDetailPanel from '../components/automation/AutomationDetailPanel.vue'
import ImportApiDialog from '../components/automation/ImportApiDialog.vue'
import AutomationReport from '../components/automation/AutomationReport.vue'
import AutomationRunDialog from '../components/automation/AutomationRunDialog.vue'
import AutomationStepEditor from '../components/automation/AutomationStepEditor.vue'
import AutomationScenarioPicker from '../components/automation/AutomationScenarioPicker.vue'
import { useAutomationRun } from '../composables/useAutomationRun'

import {
  getAutomation, createAutomation, updateAutomation, deleteAutomation,
  getExecutions, getExecutionDetail, getExecutionStatistics,
  importAutomationCases, deleteAutomationCase, reorderAutomationCases, getAutomationCases, updateAutomationStep,
  createAutomationStep, importAutomationScenario, getAutomationDatabaseConnections
} from '../api/automation'
import { getAutomationFolderTree, createFolder, updateFolder, deleteFolder } from '../api/folder'
import { getEnvironments } from '../api/envVariable'
import { runPresentation, formatRate } from '../utils/apiEngine'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => parseInt(route.params.projectId))
const projectName = computed(() => route.query.projectName || '项目详情')
const { activeRun, watchRun, restore: restoreRun, reset: resetRun, cancel: cancelRun } = useAutomationRun(
  () => ElMessage.warning('运行查询暂时中断，可重新选择任务恢复；请勿重复提交'))
const detailRef = ref(null)
const runDialogVisible = ref(false)
const saveDraft = () => handleSaveTask(detailRef.value.getDraft())
const handleRunAccepted = ({ taskId, run }) => {
  if (currentTask.value?.id !== taskId) return
  if (run?.run_id) { resetRun(taskId); activeRun.value = run; watchRun(run.run_id, taskId) }
  else showHistory(currentTask.value)
}

// ============ 目录树 ============
const treeRef = ref(null)
const treeData = ref([])
const treeLoading = ref(false)

const loadTree = async () => {
  treeLoading.value = true
  try {
    const res = await getAutomationFolderTree(projectId.value)
    treeData.value = res.data || []
  } catch (e) {
    console.error('加载目录树失败:', e)
    ElMessage.error('加载目录树失败')
  } finally {
    treeLoading.value = false
  }
}

// 仅用于"目录"下拉选择（去除 task 节点）
const folderOptions = computed(() => {
  const walk = (nodes) => nodes
    .filter(n => n.type === 'folder' && !n.is_virtual)
    .map(n => ({
      raw_id: n.raw_id,
      name: n.name,
      children: n.children ? walk(n.children) : []
    }))
  return walk(treeData.value || [])
})

// ============ 环境 ============
const environmentList = ref([])
const loadEnvironments = async () => {
  try {
    const res = await getEnvironments(projectId.value)
    environmentList.value = res.data || []
  } catch (e) { console.error(e) }
}

// ============ 当前选中任务 ============
const currentTask = ref(null)
const currentCases = ref([])
const saving = ref(false)
const taskLoading = ref(false)

let selectionVersion = 0
const loadTaskDetail = async (taskId) => {
  const version = ++selectionVersion
  taskLoading.value = true
  resetRun(taskId)
  try {
    const res = await getAutomation(projectId.value, taskId)
    if (version !== selectionVersion) return
    currentTask.value = res.data
    currentCases.value = res.data?.cases || []
    router.replace({ query: { ...route.query, task_id: String(taskId) } })
    treeRef.value?.setCurrentKey(`automation_${taskId}`)
    restoreRun(projectId.value, taskId)
  } catch (e) {
    console.error('加载任务详情失败:', e)
    ElMessage.error('加载任务详情失败')
  } finally {
    if (version === selectionVersion) taskLoading.value = false
  }
}

const handleSelectTask = async (data) => {
  if (saving.value || !data?.raw_id || data.raw_id === currentTask.value?.id) return
  if (detailRef.value?.dirty) {
    try { await ElMessageBox.confirm('当前修改尚未保存，切换将放弃这些修改。', '未保存配置', { confirmButtonText: '放弃并切换', cancelButtonText: '留在当前任务' }) }
    catch { return }
  }
  await loadTaskDetail(data.raw_id)
}

const handleSaveTask = async (formData) => {
  if (!currentTask.value) return
  if (!formData.name?.trim()) { ElMessage.warning('请输入任务名称'); return false }
  const taskId = currentTask.value.id
  saving.value = true
  try {
    const payload = { ...formData }
    if (payload.trigger_type !== 'cron') delete payload.cron_expression
    await updateAutomation(projectId.value, taskId, payload)
    ElMessage.success('保存成功')
    if (currentTask.value?.id === taskId) await loadTaskDetail(taskId)
    await loadTree()
    return true
  } catch (e) {
    console.error('保存失败:', e)
    return false
  } finally {
    saving.value = false
  }
}

const handleExecuteCurrent = () => { if (currentTask.value) runDialogVisible.value = true }

// ============ 步骤管理 ============
const importDialogVisible = ref(false)
const importKind = ref('api')
const importSubmitting = ref(false)
let importTaskId = null
let importLocation = { parent_id: null, branch: 'children' }
const openImport = (kind, parentId = null, branch = 'children') => {
  if (!currentTask.value) return
  importKind.value = kind
  importTaskId = currentTask.value.id
  importLocation = { parent_id: parentId, branch }
  importDialogVisible.value = true
}

const stepEditorVisible = ref(false)
const editingStep = ref(null)
const stepKind = ref('http')
const stepSubmitting = ref(false)
const databaseConnections = ref([])
const scenarioPickerVisible = ref(false)
const scenarioMode = ref('import')
let stepTarget = { taskId: null, parent_id: null, branch: 'children' }
const loadDatabaseConnections = async () => {
  databaseConnections.value = []
  try { databaseConnections.value = (await getAutomationDatabaseConnections(projectId.value)).data || [] }
  catch { ElMessage.error('加载数据库连接失败，请稍后重试') }
}
const handleAddStep = ({ kind, parentId = null, branch = 'children' }) => {
  if (!currentTask.value?.permissions?.update) return
  if (['api', 'case'].includes(kind)) { openImport(kind, parentId, branch); return }
  stepTarget = { taskId: currentTask.value.id, parent_id: parentId, branch }
  editingStep.value = null
  if (['scenario', 'scenario-import'].includes(kind)) {
    scenarioMode.value = kind === 'scenario' ? 'reference' : 'import'
    scenarioPickerVisible.value = true
    return
  }
  stepKind.value = kind
  if (kind === 'database') loadDatabaseConnections()
  stepEditorVisible.value = true
}
const handleEditStep = row => {
  if (!currentTask.value?.permissions?.update) return
  stepTarget = { taskId: currentTask.value.id, parent_id: row.parent_id ?? null, branch: row.branch || 'children' }
  editingStep.value = row
  stepKind.value = row.step_type || row.ref?.kind || row.ref_type
  if (stepKind.value === 'database') loadDatabaseConnections()
  stepEditorVisible.value = true
}
const handleStepSave = async data => {
  if (stepSubmitting.value) return
  const target = { ...stepTarget }, stepId = editingStep.value?.id
  stepSubmitting.value = true
  try {
    if (stepId) await updateAutomationStep(projectId.value, target.taskId, stepId, data)
    else await createAutomationStep(projectId.value, target.taskId, { ...data, parent_id: target.parent_id, branch: target.branch })
    stepEditorVisible.value = false
    await reloadSteps(target.taskId)
    ElMessage.success(stepId ? '步骤已保存' : '步骤已添加')
  } catch (error) { console.error('保存步骤失败:', error) }
  finally { stepSubmitting.value = false }
}
const handleScenarioConfirm = async sourceTaskId => {
  if (stepSubmitting.value) return
  const target = { ...stepTarget }
  stepSubmitting.value = true
  try {
    if (scenarioMode.value === 'import') await importAutomationScenario(projectId.value, target.taskId, { source_task_id: sourceTaskId, parent_id: target.parent_id, branch: target.branch })
    else await createAutomationStep(projectId.value, target.taskId, { step_type: 'scenario', config: { task_id: sourceTaskId }, parent_id: target.parent_id, branch: target.branch })
    scenarioPickerVisible.value = false
    await reloadSteps(target.taskId)
    ElMessage.success(scenarioMode.value === 'import' ? '场景步骤已复制导入' : '场景引用已添加')
  } catch (error) { console.error('添加场景失败:', error) }
  finally { stepSubmitting.value = false }
}
const reloadSteps = async taskId => {
  const response = await getAutomationCases(projectId.value, taskId)
  if (currentTask.value?.id === taskId) currentCases.value = response.data || []
}
const handleToggleStep = async (row, enabled) => {
  const taskId = currentTask.value.id
  await updateAutomationStep(projectId.value, taskId, row.id, { enabled })
  await reloadSteps(taskId)
}

const handleImportConfirm = async (items) => {
  if (!currentTask.value) {
    ElMessage.warning('请先选择一个任务')
    return
  }
  if (importSubmitting.value) return
  const taskId = importTaskId
  importSubmitting.value = true
  try {
    await importAutomationCases(projectId.value, taskId, {
      items, append: true, ...importLocation
    })
    ElMessage.success(`已导入 ${items.length} 个步骤`)
    importDialogVisible.value = false
    await reloadSteps(taskId)
  } catch (e) {
    console.error('导入失败:', e)
  } finally { importSubmitting.value = false }
}

const handleRemoveCase = async (row) => {
  if (!currentTask.value) return
  const taskId = currentTask.value.id
  try {
    await deleteAutomationCase(projectId.value, taskId, row.id)
    ElMessage.success('已移除')
    await reloadSteps(taskId)
  } catch (e) {
    console.error('移除失败:', e)
  }
}

const handleReorderCases = async (newList) => {
  if (!currentTask.value) return
  const taskId = currentTask.value.id
  // 预先 UI 排序，调接口同步
  currentCases.value = newList
  const order = newList.map((row, idx) => ({ id: row.id, sort_order: idx + 1 }))
  try {
    await reorderAutomationCases(projectId.value, taskId, order)
  } catch (e) {
    console.error('调整顺序失败:', e)
    await reloadSteps(taskId)
  }
}

// ============ 目录 CRUD ============
const folderDialogVisible = ref(false)
const folderDialogTitle = ref('新建目录')
const folderSubmitting = ref(false)
const folderEditing = ref(null)
const folderParent = ref(null)
const folderForm = ref({ name: '', description: '' })

const handleAddFolder = (parent) => {
  folderEditing.value = null
  folderParent.value = parent || null
  folderDialogTitle.value = parent ? `新建子目录（在 ${parent.name} 下）` : '新建目录'
  folderForm.value = { name: '', description: '' }
  folderDialogVisible.value = true
}

const handleFolderAction = async ({ command, data }) => {
  if (command === 'rename') {
    folderEditing.value = data
    folderParent.value = null
    folderDialogTitle.value = '重命名目录'
    folderForm.value = { name: data.name, description: data.description || '' }
    folderDialogVisible.value = true
  } else if (command === 'delete') {
    try {
      await ElMessageBox.confirm(
        `确定删除目录「${data.name}」？目录下的任务将变为「未分类」。`,
        '删除确认',
        { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
      )
      await deleteFolder(projectId.value, data.raw_id)
      ElMessage.success('已删除')
      await loadTree()
    } catch (e) { if (e !== 'cancel') console.error(e) }
  }
}

const submitFolderForm = async () => {
  if (!folderForm.value.name?.trim()) {
    ElMessage.warning('请输入目录名称')
    return
  }
  folderSubmitting.value = true
  try {
    if (folderEditing.value) {
      await updateFolder(projectId.value, folderEditing.value.raw_id, folderForm.value)
      ElMessage.success('已更新')
    } else {
      await createFolder(projectId.value, {
        ...folderForm.value,
        type: 'automation',
        parent_id: folderParent.value?.raw_id || null
      })
      ElMessage.success('已创建')
    }
    folderDialogVisible.value = false
    await loadTree()
  } catch (e) {
    console.error('操作失败:', e)
  } finally {
    folderSubmitting.value = false
  }
}

// ============ 任务 CRUD ============
const newTaskDialogVisible = ref(false)
const newTaskSubmitting = ref(false)
const newTaskParent = ref(null)
const newTaskForm = ref({ name: '', description: '' })

const handleAddAutomation = (parent) => {
  newTaskParent.value = parent || null
  newTaskForm.value = { name: '', description: '' }
  newTaskDialogVisible.value = true
}

const submitNewTask = async () => {
  if (!newTaskForm.value.name?.trim()) {
    ElMessage.warning('请输入任务名称')
    return
  }
  newTaskSubmitting.value = true
  try {
    const res = await createAutomation(projectId.value, {
      name: newTaskForm.value.name,
      description: newTaskForm.value.description,
      folder_id: newTaskParent.value?.raw_id || null,
      trigger_type: 'manual',
      loop_count: 1,
      fail_strategy: 'continue',
      interval_seconds: 0
    })
    ElMessage.success('创建成功')
    newTaskDialogVisible.value = false
    await loadTree()
    if (res.data?.id) {
      await loadTaskDetail(res.data.id)
    }
  } catch (e) {
    console.error('创建失败:', e)
  } finally {
    newTaskSubmitting.value = false
  }
}

const handleTaskAction = async ({ command, data }) => {
  if (!data?.raw_id) return
  if (command === 'execute') {
    await handleSelectTask(data)
    if (currentTask.value?.id === data.raw_id) runDialogVisible.value = true
  } else if (command === 'history') {
    showHistory({ id: data.raw_id, name: data.name })
  } else if (command === 'delete') {
    try {
      await ElMessageBox.confirm(`确定删除任务「${data.name}」？此操作不可恢复。`, '删除确认', {
        type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消'
      })
      await deleteAutomation(projectId.value, data.raw_id)
      ElMessage.success('已删除')
      if (currentTask.value?.id === data.raw_id) {
        resetRun()
        selectionVersion += 1
        currentTask.value = null
        currentCases.value = []
      }
      await loadTree()
    } catch (e) { if (e !== 'cancel') console.error(e) }
  }
}

// ============ 历史 ============
const historyDialogVisible = ref(false)
const historyTask = ref(null)
const historyLoading = ref(false)
const executionList = ref([])
const historyPage = ref(1)
const historyTotal = ref(0)
const statistics = ref(null)

const showHistory = async (task) => {
  historyTask.value = task
  historyPage.value = 1
  executionList.value = []
  statistics.value = null
  historyDialogVisible.value = true
  await Promise.all([loadExecutions(), loadStatistics(task.id)])
}

const loadExecutions = async () => {
  if (!historyTask.value) return
  const taskId = historyTask.value.id
  const page = historyPage.value
  historyLoading.value = true
  try {
    const res = await getExecutions(taskId, {
      page: historyPage.value, per_page: 10
    })
    if (historyTask.value?.id !== taskId || historyPage.value !== page) return
    executionList.value = res.data || []
    historyTotal.value = res.total || 0
  } catch (e) { console.error(e) }
  finally { historyLoading.value = false }
}

const loadStatistics = async (taskId) => {
  try {
    const res = await getExecutionStatistics(taskId)
    if (historyTask.value?.id === taskId) statistics.value = res.data
  } catch (e) { console.error(e) }
}

const execDialogVisible = ref(false)
const execDetail = ref(null)
let detailVersion = 0
const showExecDetail = async (row) => {
  const version = ++detailVersion
  execDialogVisible.value = true
  execDetail.value = null
  try {
    const res = await getExecutionDetail(row.id)
    if (version === detailVersion) execDetail.value = res.data
  } catch (e) { console.error(e) }
}

const handleCancelRun = async run => {
  await cancelRun(run)
  if (historyDialogVisible.value) await loadExecutions()
}

onBeforeRouteLeave(async () => {
  if (!detailRef.value?.dirty) return true
  try { await ElMessageBox.confirm('当前配置尚未保存，确定离开？', '未保存配置'); return true }
  catch { return false }
})

// ============ 标签辅助 ============
const triggerLabel = (t) => ({ manual: '手动', cron: '定时', webhook: 'Webhook' })[t] || t || '-'

// ============ 初始化 ============
onMounted(() => {
  loadTree()
  loadEnvironments()
  const taskId = Number(route.query.task_id)
  if (Number.isInteger(taskId) && taskId > 0) loadTaskDetail(taskId)
})
</script>

<style scoped>
.managed-run-status { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 12px 20px; border-top: 1px solid var(--el-border-color-lighter); }
.automation-layout {
  display: flex;
  height: 100%;
  overflow: hidden;
}
.right-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: var(--el-bg-color-page);
}
.empty-state {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--el-bg-color);
}
.stats-row {
  display: flex;
  gap: 12px;
}
.stat-card {
  flex: 1;
  text-align: center;
}
.stat-value {
  font-size: 24px;
  font-weight: 600;
  color: var(--app-accent-text, var(--el-color-primary));
}
.stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}
.pagination-wrap {
  display: flex;
  justify-content: flex-end;
}
</style>
